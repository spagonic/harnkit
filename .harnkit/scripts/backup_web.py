#!/usr/bin/env python3
"""backup_web.py — AI-KIT Backup Web UI (search, inspect, purge global & local backups).

Stdlib-only local web server (127.0.0.1) for inspecting, searching, and purging
AI-KIT backups across global (~/.ai-kit-backups/) and local (<workspace>/.ai-kit-backup/).

Examples:
  python scripts/backup_web.py
  python scripts/backup_web.py --project . --scan-dir ~/projects --no-browser
  python scripts/backup_web.py --export-html tmp/backups.html
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import locale
import math
import os
import shutil
from pathlib import Path
from typing import Any


def detect_lang(override: str = "auto") -> str:
    if override in ("en", "it"):
        return override
    env_lang = os.environ.get("AI_KIT_LANG", "").strip().lower()
    if env_lang.startswith("it"):
        return "it"
    if env_lang.startswith("en"):
        return "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var, "").lower().startswith("it"):
            return "it"
    if os.name == "nt":
        try:
            if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x10:
                return "it"
        except Exception:
            pass
    try:
        if (locale.getlocale()[0] or "").lower().startswith("it"):
            return "it"
    except Exception:
        pass
    return "en"


def resolve_project_root(path_arg: str) -> Path:
    if path_arg.strip():
        return Path(path_arg).expanduser().resolve()
    script_dir = Path(__file__).resolve().parent
    if script_dir.name == "scripts" and script_dir.parent.is_dir():
        return script_dir.parent.resolve()
    return Path.cwd().resolve()


def parse_timestamp(dir_name: str, fallback_ts: float) -> dt.datetime:
    # Supports YYYYMMDD-HHMMSS, YYYYMMDD-HHMMSS-N, and skills-YYYYMMDD-HHMMSS
    cleaned = dir_name.removeprefix("skills-")
    for fmt in ("%Y%m%d-%H%M%S",):
        try:
            return dt.datetime.strptime(cleaned[:15], fmt)
        except ValueError:
            continue
    return dt.datetime.fromtimestamp(fallback_ts)


def dir_size_bytes(path: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for item in path.rglob("*"):
        if item.is_file():
            if item.name == ".backup-meta.json":
                continue
            try:
                total += item.stat().st_size
                count += 1
            except OSError:
                pass
    return total, count


def read_meta(backup_dir: Path) -> dict[str, Any]:
    meta_file = backup_dir / ".backup-meta.json"
    if meta_file.is_file():
        try:
            return json.loads(meta_file.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def collect_backups(
    global_root: Path,
    project_root: Path | None = None,
    scan_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], set[Path]]:
    """Collect backups from global_root, local project/.ai-kit-backup, and optional scan_dir.

    Returns (entries, allowed_backup_dirs) where allowed_backup_dirs is the exact set
    of resolved backup directories that may be inspected or purged via the API.
    """
    entries: list[dict[str, Any]] = []
    allowed: set[Path] = set()
    now = dt.datetime.now()

    def add_entry(backup_dir: Path, scope: str, project_name: str, project_path: str, parent_root: Path) -> None:
        if backup_dir.is_symlink():
            return
        resolved = backup_dir.resolve()
        if not resolved.is_relative_to(parent_root.resolve()):
            return
        if resolved in allowed or not resolved.is_dir():
            return
        allowed.add(resolved)
        meta = read_meta(resolved)
        ts = parse_timestamp(resolved.name, resolved.stat().st_mtime)
        age_days = round((now - ts).total_seconds() / 86400.0, 2)
        size_b, file_cnt = dir_size_bytes(resolved)
        entries.append(
            {
                "scope": scope,
                "name": resolved.name,
                "project_name": project_name,
                "project_path": str(meta.get("project") or project_path),
                "reason": str(meta.get("reason") or ""),
                "created_at": str(meta.get("created_at") or ts.strftime("%Y-%m-%dT%H:%M:%S")),
                "age_days": age_days,
                "files_count": int(meta["files_count"]) if isinstance(meta.get("files_count"), (int, str)) and not isinstance(meta.get("files_count"), bool) else file_cnt,
                "size_bytes": size_b,
                "path": str(resolved),
            }
        )

    if global_root.is_dir():
        g_resolved = global_root.resolve()
        for container in sorted(global_root.iterdir(), key=lambda p: p.name.lower()):
            if container.is_symlink() or not container.is_dir():
                continue
            if container.name.startswith("skills-"):
                add_entry(container, "skills", "global-skills", str(Path.home() / ".agents" / "skills"), g_resolved)
            else:
                proj_label = container.name.rsplit("-", 1)[0] if "-" in container.name else container.name
                c_resolved = container.resolve()
                if not c_resolved.is_relative_to(g_resolved):
                    continue
                for sub in sorted(container.iterdir(), key=lambda p: p.name, reverse=True):
                    if sub.is_dir() and not sub.is_symlink():
                        add_entry(sub, "global", proj_label, "", c_resolved)

    def _has_local_bk(p: Path) -> bool:
        return (p / ".harnkit" / "backup").is_dir() or (p / ".ai-kit-backup").is_dir()

    local_roots: list[Path] = []
    if project_root and _has_local_bk(project_root):
        local_roots.append(project_root)
    if scan_dir and scan_dir.is_dir():
        if _has_local_bk(scan_dir) and scan_dir.resolve() not in {p.resolve() for p in local_roots}:
            local_roots.append(scan_dir)
        for child in sorted(scan_dir.iterdir(), key=lambda p: p.name.lower()):
            if child.is_symlink() or not child.is_dir():
                continue
            try:
                child_res = child.resolve()
                if not child_res.is_relative_to(scan_dir.resolve()):
                    continue
            except OSError:
                continue
            if _has_local_bk(child_res):
                if child_res not in {p.resolve() for p in local_roots}:
                    local_roots.append(child_res)

    for proj in local_roots:
        for bk_dir in (proj / ".harnkit" / "backup", proj / ".ai-kit-backup"):
            if bk_dir.is_symlink() or not bk_dir.is_dir():
                continue
            bk_resolved = bk_dir.resolve()
            if not bk_resolved.is_relative_to(proj.resolve()):
                continue
            for sub in sorted(bk_dir.iterdir(), key=lambda p: p.name, reverse=True):
                if sub.is_dir() and not sub.is_symlink():
                    add_entry(sub, "local", proj.name, str(proj.resolve()), bk_resolved)

    entries.sort(key=lambda e: e["created_at"], reverse=True)
    return entries, allowed


HTML_TEMPLATE = r"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta name="color-scheme" content="dark" />
<title>HARNKIT Backup Manager</title>
<style>
  :root {
    color-scheme: dark;
    accent-color: #38bdf8;
    scrollbar-color: #334155 #0b1220;
    --bg: #0f172a; --panel: #1e293b; --border: #334155;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8;
    --danger: #ef4444; --warn: #f59e0b; --ok: #22c55e;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); overflow-wrap: break-word; }
  header { position: sticky; top: 0; z-index: 20; padding: 12px clamp(12px, 3vw, 24px); border-bottom: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: 10px 12px; align-items: center; justify-content: space-between; background: #0b1220; }
  .hdr-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  h1 { margin: 0; font-size: clamp(16px, 2.5vw, 18px); text-wrap: balance; }
  .stats { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 13px; color: var(--muted); }
  .stats b { color: var(--text); }
  .shell { display: flex; min-height: calc(100vh - 58px); min-height: calc(100dvh - 58px); position: relative; }
  aside.sidebar { inline-size: min(280px, 85vw); flex-shrink: 0; position: sticky; inset-block-start: 58px; block-size: calc(100dvh - 58px); overflow-y: auto; background: #111a2e; border-inline-end: 1px solid var(--border); padding: 16px; display: flex; flex-direction: column; gap: 12px; transition: margin-inline-start .2s ease, transform .2s ease; }
  body.sb-collapsed aside.sidebar { margin-inline-start: -280px; }
  .sb-backdrop { display: none; position: fixed; inset: 0; z-index: 25; background: rgba(2,6,23,.6); }
  @media (prefers-reduced-motion: reduce) { aside.sidebar { transition: none; } }
  .f-group { display: flex; flex-direction: column; gap: 5px; }
  .f-group label { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); font-weight: 600; }
  .f-group input, .f-group select { inline-size: 100%; }
  .sb-sep { border-top: 1px solid var(--border); margin: 4px 0; }
  main { flex: 1; min-inline-size: 0; padding: clamp(12px, 3vw, 20px) clamp(12px, 3vw, 24px); }
  .table-wrapper { overflow: auto; max-inline-size: 100%; max-block-size: calc(100dvh - 140px); border: 1px solid var(--border); border-radius: 8px; background: var(--panel); -webkit-overflow-scrolling: touch; container-type: inline-size; }
  button:focus-visible, input:focus-visible, select:focus-visible, .table-wrapper:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  thead { position: sticky; top: 0; z-index: 2; }
  .toolbar { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; align-items: center; }
  input, select, button { background: var(--panel); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 8px 12px; font-size: 13px; }
  button { cursor: pointer; font-weight: 500; }
  button:hover { border-color: var(--accent); }
  button.danger { background: #7f1d1d; border-color: var(--danger); }
  button.danger:hover { background: #991b1b; }
  button.primary { background: #0369a1; border-color: var(--accent); }
  @media (max-width: 860px) {
    aside.sidebar { position: fixed; inset-block: 0; inset-inline-start: 0; block-size: 100dvh; z-index: 30; margin-inline-start: 0; box-shadow: 4px 0 24px rgba(0,0,0,.5); transform: translateX(0); padding-top: max(16px, env(safe-area-inset-top, 0px)); }
    body.sb-collapsed aside.sidebar { margin-inline-start: 0; transform: translateX(-100%); pointer-events: none; }
    body:not(.sb-collapsed) .sb-backdrop { display: block; }
    .modal { padding: 12px; }
    .modal-card { max-height: 90dvh; }
  }
  @media (pointer: coarse) {
    button, select, input:not([type="checkbox"], [type="radio"]) { min-block-size: 44px; }
    #btn-sb { min-inline-size: 44px; }
    input, select { font-size: 16px; }
  }
  table { width: 100%; border-collapse: separate; border-spacing: 0; background: var(--panel); font-variant-numeric: tabular-nums; }
  th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); font-size: 13px; }
  th { position: sticky; top: 0; z-index: 2; background: #162032; color: var(--muted); font-weight: 600; white-space: nowrap; }
  th.sortable { cursor: pointer; user-select: none; }
  th.sortable:hover { color: var(--text); }
  th.sortable.active { color: var(--accent); }
  .sort-ind { display: inline-block; margin-left: 5px; font-size: 10px; opacity: .55; }
  th.sortable.active .sort-ind { opacity: 1; }
  tr:hover td { background: #263349; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .b-global { background: #1e3a8a; color: #93c5fd; }
  .b-local { background: #065f46; color: #6ee7b7; }
  .b-skills { background: #581c87; color: #d8b4fe; }
  .b-old { background: #78350f; color: #fcd34d; margin-left: 6px; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  td .mono { white-space: normal; }
  td.nowrap { white-space: nowrap; }
  .stats b { font-variant-numeric: tabular-nums; }
  .modal { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.7); align-items: center; justify-content: center; padding: 24px; }
  .modal.open { display: flex; }
  .modal-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; max-width: 820px; width: 100%; max-height: 80vh; display: flex; flex-direction: column; }
  .modal-head { padding: 14px 18px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
  .modal-body { padding: 14px 18px; overflow: auto; font-family: ui-monospace, monospace; font-size: 12px; }
  .msg { margin-bottom: 12px; padding: 10px 14px; border-radius: 6px; background: #162032; border: 1px solid var(--border); font-size: 13px; display: none; }
</style>
</head>
<body>
<header>
  <div class="hdr-left">
    <button id="btn-sb" onclick="const c=document.body.classList.toggle('sb-collapsed');this.setAttribute('aria-expanded',String(!c))" aria-expanded="true" aria-controls="sidebar" aria-label="Toggle filters">&#9776;</button>
    <h1>HARNKIT Backup Manager</h1>
  </div>
  <div class="stats">
    <span><span id="lbl-st-count">Total</span>: <b id="st-count">0</b></span>
    <span><span id="lbl-st-size">Size</span>: <b id="st-size">0 B</b></span>
    <span><span id="lbl-st-sel">Selected</span>: <b id="st-sel">0</b></span>
  </div>
</header>
<div class="shell">
  <div class="sb-backdrop" onclick="document.body.classList.add('sb-collapsed');document.getElementById('btn-sb').setAttribute('aria-expanded','false')" aria-hidden="true"></div>
  <aside id="sidebar" class="sidebar" aria-label="Filters">
    <div class="f-group">
      <label id="lbl-q" for="q">Search</label>
      <input id="q" type="text" placeholder="Search by project, reason, path, timestamp..." />
    </div>
    <div class="f-group">
      <label id="lbl-scope" for="scope">Scope</label>
      <select id="scope">
        <option value="all">All scopes</option>
        <option value="global">Global (~/.ai-kit-backups)</option>
        <option value="local">Local (.ai-kit-backup)</option>
        <option value="skills">Skills (skills-*)</option>
      </select>
    </div>
    <div class="f-group">
      <label id="lbl-project" for="projectFilter">Project</label>
      <select id="projectFilter"><option value="all">All projects</option></select>
    </div>
    <div class="f-group">
      <label id="lbl-minAge" for="minAge">Min age (days)</label>
      <input id="minAge" type="number" min="0" value="0" />
    </div>
    <button id="btn-reset" onclick="resetFilters()">Reset filters</button>
    <div class="sb-sep"></div>
    <button id="btn-sel-old" onclick="selectOld()">Select &gt; 7d</button>
    <button id="btn-prune-old" class="danger" onclick="pruneOlder()">Purge &gt; N d</button>
  </aside>
  <main>
    <div id="msg" class="msg"></div>
    <div class="toolbar">
      <button id="btn-sel-vis" onclick="selectAllVisible()">Select visible</button>
      <button id="btn-purge-sel" class="danger" onclick="purgeSelected()">Purge selected</button>
    </div>
    <div class="table-wrapper" tabindex="0" role="region" aria-label="Backups">
    <table>
    <thead>
      <tr>
        <th><input id="chkAll" type="checkbox" onchange="toggleAll(this.checked)" aria-label="Select all" /></th>
        <th class="sortable" data-sort="scope" onclick="toggleSort('scope')"><span id="th-scope">Scope</span><span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="project_name" onclick="toggleSort('project_name')"><span id="th-proj">Project</span><span class="sort-ind">⇅</span></th>
        <th class="sortable active" data-sort="created_at" onclick="toggleSort('created_at')"><span id="th-created">Created</span><span class="sort-ind">▼</span></th>
        <th class="sortable" data-sort="age_days" onclick="toggleSort('age_days')"><span id="th-age">Age</span><span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="reason" onclick="toggleSort('reason')"><span id="th-reason">Reason</span><span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="size_bytes" onclick="toggleSort('size_bytes')"><span id="th-size">Files / Size</span><span class="sort-ind">⇅</span></th>
        <th id="th-actions">Actions</th>
      </tr>
    </thead>
    <tbody id="rows"></tbody>
  </table>
    </div>
  </main>
</div>
<div id="modal" class="modal" onclick="if(event.target===this)closeModal()">
  <div class="modal-card">
    <div class="modal-head">
      <b id="modal-title">Backup contents</b>
      <button id="modal-close-btn" onclick="closeModal()">Close</button>
    </div>
    <div id="modal-body" class="modal-body"></div>
  </div>
</div>
<script>
const STATIC_DATA = __INITIAL_DATA__;
const LANG = STATIC_DATA.lang || 'en';
const I18N = {
  en: {
    total: 'Total', size: 'Size', selected: 'Selected',
    lblSearch: 'Search', search: 'Search by project, reason, path, timestamp...',
    lblScope: 'Scope', all: 'All scopes', lblProject: 'Project', lblMinAge: 'Min age (days)',
    reset: 'Reset filters', selVis: 'Select visible', selOld: 'Select > 7d',
    purgeSel: 'Purge selected', pruneOld: 'Purge > N d', files: 'Files',
    thScope: 'Scope', thProj: 'Project', thCreated: 'Created', thAge: 'Age',
    thReason: 'Reason', thSize: 'Files / Size', thActions: 'Actions',
    modalTitle: 'Backup contents', close: 'Close', ageUnit: 'd', fileWord: 'file(s)',
    empty: 'Empty', noneSel: 'No backups selected.',
    confirmPurge: n => `Permanently delete ${n} selected backup(s)?`,
    confirmPrune: (sc, d) => `Delete all backups (scope=${sc}) older than ${d} days?`,
    purgedMsg: (n, sz) => `Removed ${n} backup(s), freed ${sz}.`,
    prunedMsg: (n, sz) => `Prune complete: removed ${n} backup(s), freed ${sz}.`,
  },
  it: {
    total: 'Totale', size: 'Dimensione', selected: 'Selezionati',
    lblSearch: 'Ricerca', search: 'Cerca per progetto, motivo, path, timestamp...',
    lblScope: 'Scope', all: 'Tutti gli scope', lblProject: 'Progetto', lblMinAge: 'Età min (giorni)',
    reset: 'Reset filtri', selVis: 'Seleziona visibili', selOld: 'Seleziona > 7g',
    purgeSel: 'Purge selezionati', pruneOld: 'Purge > N g', files: 'File',
    thScope: 'Scope', thProj: 'Progetto', thCreated: 'Creato', thAge: 'Età',
    thReason: 'Motivo', thSize: 'File / Dimensione', thActions: 'Azioni',
    modalTitle: 'Contenuto backup', close: 'Chiudi', ageUnit: 'g', fileWord: 'file',
    empty: 'Vuoto', noneSel: 'Nessun backup selezionato.',
    confirmPurge: n => `Eliminare definitivamente ${n} backup selezionati?`,
    confirmPrune: (sc, d) => `Eliminare tutti i backup (scope=${sc}) con età >= ${d} giorni?`,
    purgedMsg: (n, sz) => `Rimossi ${n} backup, liberati ${sz}.`,
    prunedMsg: (n, sz) => `Prune completato: rimossi ${n} backup, liberati ${sz}.`,
  }
}[LANG] || {};
(function applyI18n(){
  const set = (id, v) => { const el = document.getElementById(id); if (el && v) el.textContent = v; };
  set('lbl-st-count', I18N.total); set('lbl-st-size', I18N.size); set('lbl-st-sel', I18N.selected);
  set('lbl-q', I18N.lblSearch); document.getElementById('q').placeholder = I18N.search;
  set('lbl-scope', I18N.lblScope); document.querySelector('#scope option[value="all"]').textContent = I18N.all;
  set('lbl-project', I18N.lblProject); set('lbl-minAge', I18N.lblMinAge);
  set('btn-reset', I18N.reset); set('btn-sel-old', I18N.selOld); set('btn-prune-old', I18N.pruneOld);
  set('btn-sel-vis', I18N.selVis); set('btn-purge-sel', I18N.purgeSel);
  set('th-scope', I18N.thScope); set('th-proj', I18N.thProj); set('th-created', I18N.thCreated);
  set('th-age', I18N.thAge); set('th-reason', I18N.thReason); set('th-size', I18N.thSize);
  set('th-actions', I18N.thActions); set('modal-title', I18N.modalTitle); set('modal-close-btn', I18N.close);
})();
let BACKUPS = STATIC_DATA.backups || [];
let CURRENT_LIST = [];
let SORT_KEY = 'created_at';
let SORT_DIR = 'desc';
const SELECTED = new Set();

function toggleSort(key) {
  if (SORT_KEY === key) SORT_DIR = SORT_DIR === 'asc' ? 'desc' : 'asc';
  else { SORT_KEY = key; SORT_DIR = (key === 'created_at' || key === 'size_bytes' || key === 'age_days') ? 'desc' : 'asc'; }
  render();
}
function updateSortHeaders() {
  document.querySelectorAll('th.sortable[data-sort]').forEach(th => {
    const k = th.getAttribute('data-sort');
    const active = k === SORT_KEY;
    th.classList.toggle('active', active);
    th.setAttribute('aria-sort', active ? (SORT_DIR === 'asc' ? 'ascending' : 'descending') : 'none');
    const ind = th.querySelector('.sort-ind');
    if (ind) ind.textContent = active ? (SORT_DIR === 'asc' ? '▲' : '▼') : '⇅';
  });
}

function fmtBytes(b) {
  if (b < 1024) return b + ' B';
  const u = ['KB','MB','GB']; let i = -1;
  do { b /= 1024; i++; } while (b >= 1024 && i < u.length - 1);
  return b.toFixed(1) + ' ' + u[i];
}
function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function showMsg(txt) {
  const m = document.getElementById('msg');
  m.textContent = txt; m.style.display = 'block';
}
function populateProjects() {
  const sel = document.getElementById('projectFilter');
  const prev = sel.value || 'all';
  const projs = Array.from(new Set(BACKUPS.map(b => b.project_name).filter(Boolean))).sort();
  const lbl = LANG === 'it' ? 'Tutti i progetti' : 'All projects';
  sel.innerHTML = `<option value="all">${esc(lbl)}</option>` + projs.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('');
  sel.value = projs.includes(prev) ? prev : 'all';
}
function resetFilters() {
  document.getElementById('q').value = '';
  document.getElementById('scope').value = 'all';
  document.getElementById('projectFilter').value = 'all';
  document.getElementById('minAge').value = '0';
  render();
}
function filtered() {
  const q = document.getElementById('q').value.trim().toLowerCase();
  const sc = document.getElementById('scope').value;
  const pr = document.getElementById('projectFilter').value;
  const minAge = parseFloat(document.getElementById('minAge').value || '0') || 0;
  const out = BACKUPS.filter(b => {
    if (sc !== 'all' && b.scope !== sc) return false;
    if (pr !== 'all' && b.project_name !== pr) return false;
    if (b.age_days < minAge) return false;
    if (!q) return true;
    return [b.project_name, b.project_path, b.reason, b.name, b.path, b.created_at].join(' ').toLowerCase().includes(q);
  });
  const dir = SORT_DIR === 'asc' ? 1 : -1;
  out.sort((a, b) => {
    const av = a[SORT_KEY];
    const bv = b[SORT_KEY];
    if (SORT_KEY === 'size_bytes' || SORT_KEY === 'age_days' || SORT_KEY === 'files_count') {
      return ((Number(av) || 0) - (Number(bv) || 0)) * dir;
    }
    return String(av || '').localeCompare(String(bv || ''), undefined, { numeric: true, sensitivity: 'base' }) * dir;
  });
  return out;
}
function render() {
  updateSortHeaders();
  const list = filtered();
  CURRENT_LIST = list;
  const tbody = document.getElementById('rows');
  tbody.innerHTML = list.map((b, i) => {
    const chk = SELECTED.has(b.path) ? 'checked' : '';
    const oldBadge = b.age_days >= 7 ? `<span class="badge b-old">&gt;7${I18N.ageUnit || 'd'}</span>` : '';
    return `<tr>
      <td><input type="checkbox" ${chk} onchange="toggleOne(${i}, this.checked)" /></td>
      <td><span class="badge b-${esc(b.scope)}">${esc(b.scope)}</span></td>
      <td><b>${esc(b.project_name)}</b><div class="mono">${esc(b.path)}</div></td>
      <td class="nowrap">${esc(b.created_at)}</td>
      <td class="nowrap">${b.age_days.toFixed(1)} ${I18N.ageUnit || 'd'}${oldBadge}</td>
      <td>${esc(b.reason || '—')}</td>
      <td class="nowrap">${b.files_count} ${I18N.fileWord || 'file(s)'} · ${fmtBytes(b.size_bytes)}</td>
      <td><button onclick="inspectBackup(${i})">${I18N.files || 'Files'}</button></td>
    </tr>`;
  }).join('');
  document.getElementById('st-count').textContent = list.length;
  document.getElementById('st-size').textContent = fmtBytes(list.reduce((a, b) => a + b.size_bytes, 0));
  document.getElementById('st-sel').textContent = SELECTED.size;
}
function toggleOne(idx, on) { const p = CURRENT_LIST[idx]?.path; if (!p) return; if (on) SELECTED.add(p); else SELECTED.delete(p); render(); }
function toggleAll(on) { filtered().forEach(b => on ? SELECTED.add(b.path) : SELECTED.delete(b.path)); render(); }
function selectAllVisible() { toggleAll(true); }
function selectOld() { BACKUPS.filter(b => b.age_days >= 7).forEach(b => SELECTED.add(b.path)); render(); }
async function refresh() {
  const res = await fetch('/api/backups');
  const data = await res.json();
  BACKUPS = data.backups || [];
  populateProjects();
  render();
}
async function inspectBackup(idx) {
  const p = CURRENT_LIST[idx]?.path;
  if (!p) return;
  const res = await fetch('/api/backup-files?path=' + encodeURIComponent(p));
  const data = await res.json();
  document.getElementById('modal-title').textContent = p;
  document.getElementById('modal-body').innerHTML = (data.files || []).map(f => `<div>${esc(f.path)} (${fmtBytes(f.size)})</div>`).join('') || 'Vuoto';
  document.getElementById('modal').classList.add('open');
}
function closeModal() { document.getElementById('modal').classList.remove('open'); }
async function purgeSelected() {
  const paths = Array.from(SELECTED);
  if (!paths.length) return alert('Nessun backup selezionato.');
  if (!confirm(`Eliminare definitivamente ${paths.length} backup selezionati?`)) return;
  const res = await fetch('/api/purge', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({paths}) });
  const data = await res.json();
  paths.forEach(p => SELECTED.delete(p));
  showMsg(`Rimossi ${data.removed.length} backup, liberati ${fmtBytes(data.freed_bytes || 0)}.`);
  await refresh();
}
async function pruneOlder() {
  const days = parseInt(document.getElementById('minAge').value || '7', 10) || 7;
  const sc = document.getElementById('scope').value;
  if (!confirm(`Eliminare tutti i backup (scope=${sc}) con età >= ${days} giorni?`)) return;
  const res = await fetch('/api/prune-old', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({retention_days: days, scope: sc}) });
  const data = await res.json();
  showMsg(`Prune completato: rimossi ${data.removed.length} backup, liberati ${fmtBytes(data.freed_bytes || 0)}.`);
  await refresh();
}
['q','scope','projectFilter','minAge'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('input', render);
  el.addEventListener('change', render);
});
populateProjects();
if (window.matchMedia('(max-width: 860px)').matches) {
  document.body.classList.add('sb-collapsed');
  document.getElementById('btn-sb').setAttribute('aria-expanded', 'false');
}
render();
</script>
</body>
</html>
"""


def render_html(initial_data: dict[str, Any]) -> str:
    payload = json.dumps(initial_data, ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__INITIAL_DATA__", payload)


def handle_get(path: str, qs: dict[str, list[str]], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    global_root: Path = ctx["backup_root"]
    project_root: Path | None = ctx.get("project_root")
    scan_dir: Path | None = ctx.get("scan_dir")
    if path == "/api/backups":
        q = (qs.get("q", [""])[0] or "").strip().lower()
        scope = (qs.get("scope", ["all"])[0] or "all").strip().lower()
        try:
            min_age = float(qs.get("min_age_days", ["0"])[0] or 0)
        except ValueError:
            return 400, {"error": "invalid min_age_days"}
        if not math.isfinite(min_age) or min_age < 0:
            return 400, {"error": "min_age_days must be finite and >= 0"}
        entries, _ = collect_backups(global_root, project_root, scan_dir)
        out = [
            e for e in entries
            if (scope == "all" or e["scope"] == scope)
            and e["age_days"] >= min_age
            and (not q or q in " ".join([e["project_name"], e["project_path"], e["reason"], e["name"], e["path"]]).lower())
        ]
        return 200, {
            "backups": out,
            "total_count": len(out),
            "total_size_bytes": sum(e["size_bytes"] for e in out),
            "global_root": str(global_root),
            "project_root": str(project_root) if project_root else None,
        }
    if path == "/api/backup-files":
        raw_path = qs.get("path", [""])[0]
        _, allowed = collect_backups(global_root, project_root, scan_dir)
        target = Path(raw_path).resolve() if raw_path else None
        if not target or target not in allowed:
            return 403, {"error": "invalid or unauthorized backup path"}
        files = [
            {"path": f.relative_to(target).as_posix(), "size": f.stat().st_size}
            for f in sorted(target.rglob("*")) if f.is_file()
        ]
        return 200, {"path": str(target), "files": files}
    return 404, {"error": "not found"}


def handle_post(path: str, body: dict[str, Any], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    global_root: Path = ctx["backup_root"]
    project_root: Path | None = ctx.get("project_root")
    scan_dir: Path | None = ctx.get("scan_dir")
    entries, allowed = collect_backups(global_root, project_root, scan_dir)
    if path == "/api/purge":
        dry_run = bool(body.get("dry_run", False))
        raw_paths = body.get("paths", [])
        if not isinstance(raw_paths, list):
            return 400, {"error": "paths must be a list"}
        removed: list[str] = []
        errors: list[str] = []
        freed = 0
        seen_targets: set[Path] = set()
        by_path = {e["path"]: e for e in entries}
        for raw in raw_paths:
            try:
                target = Path(str(raw)).resolve()
            except (ValueError, OSError):
                errors.append(f"invalid path: {str(raw)}")
                continue
            if target in seen_targets:
                continue
            seen_targets.add(target)
            if target not in allowed:
                errors.append(f"unauthorized: {str(raw)}")
                continue
            try:
                if not dry_run and target.exists():
                    shutil.rmtree(target)
                freed += by_path.get(str(target), {}).get("size_bytes", 0)
                removed.append(str(target))
            except OSError as exc:
                errors.append(f"delete failed: {exc}")
        return 200, {"dry_run": dry_run, "removed": removed, "freed_bytes": freed, "errors": errors}
    if path == "/api/prune-old":
        raw_days = body.get("retention_days", 7)
        if isinstance(raw_days, bool):
            return 400, {"error": "invalid retention_days"}
        try:
            days = float(raw_days)
        except (TypeError, ValueError):
            return 400, {"error": "invalid retention_days"}
        if not math.isfinite(days) or days < 0:
            return 400, {"error": "retention_days must be finite and >= 0"}
        scope = str(body.get("scope", "all")).lower()
        if scope not in {"all", "global", "local", "skills"}:
            return 400, {"error": "invalid scope"}
        dry_run = bool(body.get("dry_run", False))
        removed = []
        freed = 0
        errors = []
        for e in entries:
            if (scope == "all" or e["scope"] == scope) and e["age_days"] >= days:
                target = Path(e["path"]).resolve()
                if target in allowed:
                    try:
                        if not dry_run and target.exists():
                            shutil.rmtree(target)
                        freed += e["size_bytes"]
                        removed.append(e["path"])
                    except OSError as exc:
                        errors.append(f"delete failed: {exc}")
        return 200, {"dry_run": dry_run, "retention_days": days, "removed": removed, "freed_bytes": freed, "errors": errors}
    return 404, {"error": "not found"}


def main() -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Backup domain module (serves via harnkit_ui.py).")
    parser.add_argument("--project", default="", help="Project root path (default: auto-detected)")
    parser.add_argument("--backup-root", default="", help="Global backup root (default: ~/.ai-kit-backups)")
    parser.add_argument("--scan-dir", default="", help="Optional parent dir to also scan local .ai-kit-backup folders")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--export-html", default="", help="Export static HTML snapshot and exit")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="UI language")
    args = parser.parse_args()

    lang = detect_lang(args.lang)
    project_root = resolve_project_root(args.project)
    global_root = Path(args.backup_root).expanduser().resolve() if args.backup_root.strip() else (Path.home() / ".ai-kit-backups")
    scan_dir = Path(args.scan_dir).expanduser().resolve() if args.scan_dir.strip() else None

    if args.export_html:
        entries, _ = collect_backups(global_root, project_root, scan_dir)
        out_path = Path(args.export_html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_html({"lang": lang, "backups": entries}), encoding="utf-8")
        print(json.dumps({"action": "export_html", "path": str(out_path), "count": len(entries)}))
        return 0

    from harnkit_ui import main as ui_main  # noqa: WPS433
    ui_argv = ["--project", str(project_root), "--tab", "backup", "--backup-root", str(global_root), "--port", str(args.port), "--lang", args.lang]
    if scan_dir:
        ui_argv.extend(["--scan-dir", str(scan_dir)])
    if args.no_browser:
        ui_argv.append("--no-browser")
    return ui_main(ui_argv)


if __name__ == "__main__":
    try:
        import sys as _sys
        _here = str(Path(__file__).resolve().parent)
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("backup_web.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
