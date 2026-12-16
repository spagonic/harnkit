#!/usr/bin/env python3
"""observability_web.py — AI-KIT Observability & Structured Logs Web UI.

Stdlib-only local web server (127.0.0.1) to search, filter, inspect, rotate,
and purge daily NDJSON execution logs (~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl).

Examples:
  python scripts/observability_web.py
  python scripts/observability_web.py --purge-days 7
  python scripts/observability_web.py --export-html tmp/observability.html
"""

from __future__ import annotations

import argparse
import ctypes
import http.server
import json
import locale
import os
import sys
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from ai_kit_log import default_log_dir, get_retention_days, purge_old_logs


def detect_lang(override: str = "auto") -> str:
    if override in ("en", "it"):
        return override
    for var in ("AI_KIT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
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


def _list_log_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if not target.is_dir():
        return []
    files = [
        p for p in target.iterdir()
        if p.is_file() and p.name.startswith("ai-kit") and (p.name.endswith(".jsonl") or ".jsonl." in p.name)
    ]
    return sorted(files, key=lambda p: p.name, reverse=True)


def _resolve_target(log_file_arg: str = "", log_dir_arg: str = "") -> Path:
    if log_file_arg.strip():
        return Path(log_file_arg).expanduser().resolve()
    if log_dir_arg.strip():
        return Path(log_dir_arg).expanduser().resolve()
    env_f = os.environ.get("AI_KIT_LOG_FILE", "").strip()
    if env_f:
        return Path(env_f).expanduser().resolve()
    return default_log_dir()


def read_logs(target: Path) -> tuple[list[dict[str, Any]], int, int]:
    files = _list_log_files(target)
    entries: list[dict[str, Any]] = []
    total_bytes = 0
    for fpath in files:
        try:
            total_bytes += fpath.stat().st_size
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        file_entries: list[dict[str, Any]] = []
        for idx, line in enumerate(lines):
            raw = line.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    obj["_file"] = fpath.name
                    obj["_idx"] = idx
                    obj["_key"] = f"{fpath.name}:{idx}"
                    file_entries.append(obj)
            except json.JSONDecodeError:
                continue
        file_entries.reverse()
        entries.extend(file_entries)
    return entries, len(files), total_bytes


def delete_log_keys(target: Path, keys: list[str]) -> int:
    by_file: dict[str, set[int]] = {}
    for k in keys:
        if ":" in k:
            fname, idx_s = k.rsplit(":", 1)
        else:
            fname, idx_s = target.name, k
        try:
            by_file.setdefault(fname, set()).add(int(idx_s))
        except ValueError:
            continue

    base_dir = target.parent if target.is_file() else target
    removed = 0
    for fname, idx_set in by_file.items():
        if not idx_set:
            continue
        fpath = (base_dir / fname).resolve()
        if fpath.parent != base_dir.resolve() or not fpath.is_file():
            continue
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        kept = [ln for i, ln in enumerate(lines) if i not in idx_set]
        removed += len(lines) - len(kept)
        tmp = fpath.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        os.replace(tmp, fpath)
    return removed


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>AI-KIT Observability Logs</title>
<style>
  :root { --bg:#0f172a; --panel:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --err:#ef4444; --warn:#f59e0b; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); }
  header { position:sticky; top:0; z-index:20; padding:14px 24px; border-bottom:1px solid var(--border); background:#0b1220; display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between; }
  .hdr-left { display:flex; align-items:center; gap:10px; }
  h1 { margin:0; font-size:18px; }
  .stats { display:flex; flex-wrap:wrap; gap:14px; font-size:13px; color:var(--muted); }
  .stats b { color:var(--text); }
  .shell { display:flex; min-height:calc(100vh - 58px); }
  aside.sidebar { inline-size:280px; flex-shrink:0; position:sticky; inset-block-start:58px; block-size:calc(100dvh - 58px); overflow-y:auto; background:#111a2e; border-inline-end:1px solid var(--border); padding:16px; display:flex; flex-direction:column; gap:12px; transition:margin-inline-start .2s ease; }
  body.sb-collapsed aside.sidebar { margin-inline-start:-280px; }
  @media (prefers-reduced-motion: reduce) { aside.sidebar { transition:none; } }
  .f-group { display:flex; flex-direction:column; gap:5px; }
  .f-group label { font-size:11px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); font-weight:600; }
  .f-group input, .f-group select { inline-size:100%; }
  .sb-sep { border-top:1px solid var(--border); margin:4px 0; }
  main { flex:1; min-inline-size:0; padding:20px 24px; }
  .table-wrapper { overflow:auto; max-inline-size:100%; max-block-size:calc(100dvh - 140px); border:1px solid var(--border); border-radius:8px; background:var(--panel); }
  thead { position:sticky; inset-block-start:0; z-index:1; }
  .toolbar { display:flex; flex-wrap:wrap; gap:10px; margin-bottom:16px; align-items:center; justify-content:space-between; }
  .toolbar-grp { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
  input, select, button { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:8px 12px; font-size:13px; }
  input[type="number"] { width:72px; }
  button { cursor:pointer; font-weight:500; }
  button:hover { border-color:var(--accent); }
  button.danger { background:#7f1d1d; border-color:var(--err); }
  @media (max-width:860px) { aside.sidebar { position:fixed; left:0; z-index:30; box-shadow:4px 0 24px rgba(0,0,0,.5); } }
  table { width:100%; border-collapse:collapse; background:var(--panel); border-radius:8px; overflow:hidden; border:1px solid var(--border); }
  th, td { padding:9px 12px; text-align:left; border-bottom:1px solid var(--border); font-size:13px; }
  th { background:#162032; color:var(--muted); }
  tr:hover td { background:#263349; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
  .b-ok { background:#065f46; color:#6ee7b7; }
  .b-error { background:#7f1d1d; color:#fca5a5; }
  .b-interrupted { background:#78350f; color:#fcd34d; }
  .mono { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:var(--muted); word-break:break-all; }
  .tel-panel { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:14px 16px; margin-bottom:14px; }
  .tel-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; flex-wrap:wrap; }
  .tel-head h2 { margin:0; font-size:14px; color:var(--accent); letter-spacing:.03em; }
  .tel-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:10px; margin-bottom:12px; }
  .tel-kpi { background:#0b1220; border:1px solid var(--border); border-radius:8px; padding:10px 12px; }
  .tel-kpi.highlight { border-color:#10b981; background:linear-gradient(180deg, rgba(16,185,129,.12), #0b1220 75%); }
  .tel-kpi span { display:block; font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .tel-kpi b { display:block; font-size:18px; margin-top:4px; color:var(--text); }
  .tel-kpi .kpi-sub { font-size:11px; color:var(--muted); margin-top:4px; }
  .cache-bar { height:6px; background:#1e293b; border-radius:999px; overflow:hidden; margin-top:6px; }
  .cache-bar-fill { height:100%; background:linear-gradient(90deg,#10b981,#34d399); border-radius:999px; }
  .tel-charts { display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:12px; }
  .tel-chart { background:#0b1220; border:1px solid var(--border); border-radius:8px; padding:10px 12px; }
  .tel-chart h3 { margin:0 0 8px; font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .bar-row { display:grid; grid-template-columns:110px 1fr 70px; align-items:center; gap:8px; font-size:12px; margin-bottom:6px; }
  .prov-card { border-top:1px solid var(--border); padding:8px 0; font-size:12px; }
  .prov-card:first-child { border-top:none; padding-top:0; }
  .prov-meta { color:var(--muted); font-size:11px; margin-top:3px; display:flex; flex-wrap:wrap; gap:10px; }
  .bar-track { height:8px; background:#1e293b; border-radius:999px; overflow:hidden; }
  .bar-fill { height:100%; border-radius:999px; background:linear-gradient(90deg,#38bdf8,#10b981); transition:width .3s ease; }
  .bar-fill.violet { background:linear-gradient(90deg,#8b5cf6,#38bdf8); }
</style>
</head>
<body>
<header>
  <div class="hdr-left">
    <button id="btn-sb" onclick="toggleSidebar()" aria-expanded="true" aria-controls="sidebar" aria-label="Toggle filters">&#9776;</button>
    <h1>HARNKIT Observability &amp; Telemetry</h1>
  </div>
  <div class="stats">
    <span>Total: <b id="st-total">0</b></span>
    <span>Errors: <b id="st-err">0</b></span>
    <span>Avg: <b id="st-avg">0 ms</b></span>
    <span>Files: <b id="st-files">0</b></span>
    <span>Size: <b id="st-size">0 B</b></span>
    <span>Selected: <b id="st-sel">0</b></span>
  </div>
</header>
<div class="shell">
  <aside id="sidebar" class="sidebar" aria-label="Filters">
    <div class="f-group">
      <label id="lbl-q" for="q">Search</label>
      <input id="q" type="text" placeholder="Search script, project, argv, error..." />
    </div>
    <div class="f-group">
      <label id="lbl-st" for="status">Status</label>
      <select id="status">
        <option value="all">All statuses</option>
        <option value="ok">ok</option>
        <option value="error">error</option>
        <option value="interrupted">interrupted</option>
      </select>
    </div>
    <div class="f-group">
      <label id="lbl-sc" for="scriptFilter">Script</label>
      <select id="scriptFilter"><option value="all">All scripts</option></select>
    </div>
    <div class="f-group">
      <label id="lbl-pr" for="projectFilter">Project</label>
      <select id="projectFilter"><option value="all">All projects</option></select>
    </div>
    <button onclick="resetFilters()" id="btn-reset">Reset filters</button>
    <div class="sb-sep"></div>
    <div class="f-group">
      <label id="lbl-ret" for="purge-days">Retention (days)</label>
      <div class="toolbar-grp">
        <input id="purge-days" type="number" min="1" value="7" title="Retention days" />
        <button onclick="purgeOld()" id="btn-purge">Purge &gt;Nd</button>
      </div>
    </div>
    <button class="danger" onclick="clearAll()" id="btn-clr">Clear all</button>
  </aside>
  <main>
    <div class="toolbar">
      <div class="toolbar-grp">
        <button onclick="selectAllVisible()" id="btn-sel">Select visible</button>
        <button class="danger" onclick="deleteSelected()" id="btn-del">Delete selected</button>
      </div>
    </div>
    <section id="telemetry-panel" class="tel-panel" aria-label="Harness Telemetry">
      <div class="tel-head">
        <h2 id="tel-title">Harness Telemetry (Real Transcripts)</h2>
        <div class="toolbar-grp">
          <select id="tel-provider" onchange="renderTelemetry()" aria-label="Harness filter">
            <option value="">All Harnesses</option>
          </select>
          <select id="tel-days" onchange="loadTelemetry(this.value)" aria-label="Telemetry window">
            <option value="7">7d</option>
            <option value="30" selected>30d</option>
            <option value="90">90d</option>
          </select>
        </div>
      </div>
      <div class="tel-kpis" id="tel-kpis"></div>
      <div class="tel-charts">
        <div class="tel-chart"><h3 id="tel-prov-lbl">Tool Calls by Harness</h3><div id="tel-providers"></div></div>
        <div class="tel-chart"><h3 id="tel-skill-lbl">Skill Activations</h3><div id="tel-skills"></div></div>
      </div>
    </section>
    <div class="table-wrapper" tabindex="0" role="region" aria-label="Observability logs">
    <table>
    <thead>
      <tr>
        <th><input type="checkbox" onchange="toggleAll(this.checked)" /></th>
        <th>Timestamp</th>
        <th>Script</th>
        <th>Status</th>
        <th>Duration</th>
        <th>Project / Args</th>
      </tr>
    </thead>
    <tbody id="rows"></tbody>
  </table>
    </div>
  </main>
</div>
<script>
const INIT = __INITIAL_DATA__;
const LANG = INIT.lang || 'en';
document.getElementById('purge-days').value = INIT.retention_days || 7;
if (LANG === 'it') {
  document.getElementById('lbl-q').textContent = 'Ricerca';
  document.getElementById('q').placeholder = 'Cerca script, progetto, parametri, errori...';
  document.getElementById('lbl-st').textContent = 'Stato';
  document.querySelector('#status option[value="all"]').textContent = 'Tutti gli stati';
  document.getElementById('lbl-sc').textContent = 'Script';
  document.querySelector('#scriptFilter option[value="all"]').textContent = 'Tutti gli script';
  document.getElementById('lbl-pr').textContent = 'Progetto';
  document.querySelector('#projectFilter option[value="all"]').textContent = 'Tutti i progetti';
  document.getElementById('btn-reset').textContent = 'Reset filtri';
  document.getElementById('lbl-ret').textContent = 'Retention (giorni)';
  document.getElementById('btn-sel').textContent = 'Seleziona visibili';
  document.getElementById('btn-del').textContent = 'Elimina selezionati';
  document.getElementById('btn-purge').textContent = 'Purge >Ng';
  document.getElementById('btn-clr').textContent = 'Svuota log';
}
function toggleSidebar() {
  const collapsed = document.body.classList.toggle('sb-collapsed');
  document.getElementById('btn-sb').setAttribute('aria-expanded', String(!collapsed));
}
function resetFilters() {
  document.getElementById('q').value = '';
  document.getElementById('status').value = 'all';
  document.getElementById('scriptFilter').value = 'all';
  document.getElementById('projectFilter').value = 'all';
  render();
}
let LOGS = INIT.logs || [];
let FILE_COUNT = INIT.file_count || 0;
let TOTAL_BYTES = INIT.total_bytes || 0;
const SELECTED = new Set();

function fmtBytes(n) {
  const units = ['B','KB','MB','GB'];
  let v = Number(n || 0), i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return (i === 0 ? Math.round(v) : v.toFixed(1)) + ' ' + units[i];
}
function esc(s) { return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function populateSelect(id, allLabel, values) {
  const sel = document.getElementById(id);
  const prev = sel.value || 'all';
  sel.innerHTML = `<option value="all">${esc(allLabel)}</option>` + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
  sel.value = values.includes(prev) ? prev : 'all';
}
function populateFilters() {
  const scripts = Array.from(new Set(LOGS.map(l => l.script).filter(Boolean))).sort();
  const projects = Array.from(new Set(LOGS.map(l => l.project).filter(Boolean))).sort();
  populateSelect('scriptFilter', LANG === 'it' ? 'Tutti gli script' : 'All scripts', scripts);
  populateSelect('projectFilter', LANG === 'it' ? 'Tutti i progetti' : 'All projects', projects);
}
function filtered() {
  const q = document.getElementById('q').value.trim().toLowerCase();
  const st = document.getElementById('status').value;
  const sc = document.getElementById('scriptFilter').value;
  const pr = document.getElementById('projectFilter').value;
  return LOGS.filter(l => {
    if (st !== 'all' && l.status !== st) return false;
    if (sc !== 'all' && l.script !== sc) return false;
    if (pr !== 'all' && l.project !== pr) return false;
    if (!q) return true;
    return [l.script, l.project, (l.argv||[]).join(' '), l.error || '', l.timestamp, l._file || ''].join(' ').toLowerCase().includes(q);
  });
}
function render() {
  const list = filtered();
  document.getElementById('rows').innerHTML = list.map(l => {
    const key = l._key || String(l._idx);
    const chk = SELECTED.has(key) ? 'checked' : '';
    const args = (l.argv || []).join(' ');
    const err = l.error ? `<div style="color:#fca5a5">${esc(l.error)}</div>` : '';
    return `<tr>
      <td><input type="checkbox" ${chk} onchange="toggleOne('${esc(key)}', this.checked)" /></td>
      <td class="mono">${esc(l.timestamp)}</td>
      <td><b>${esc(l.script)}</b> <span class="mono">(${esc(l.os || '')})</span></td>
      <td><span class="badge b-${esc(l.status)}">${esc(l.status)}</span></td>
      <td>${Number(l.duration_ms || 0).toFixed(1)} ms</td>
      <td><div class="mono">${esc(l.project || '')}</div><div class="mono">${esc(args)}</div>${err}</td>
    </tr>`;
  }).join('');
  const errs = list.filter(l => l.status === 'error').length;
  const avg = list.length ? (list.reduce((a, b) => a + (b.duration_ms || 0), 0) / list.length) : 0;
  document.getElementById('st-total').textContent = list.length;
  document.getElementById('st-err').textContent = errs;
  document.getElementById('st-avg').textContent = avg.toFixed(1) + ' ms';
  document.getElementById('st-files').textContent = FILE_COUNT;
  document.getElementById('st-size').textContent = fmtBytes(TOTAL_BYTES);
  document.getElementById('st-sel').textContent = SELECTED.size;
}
function toggleOne(key, on) { if (on) SELECTED.add(key); else SELECTED.delete(key); render(); }
function toggleAll(on) { filtered().forEach(l => { const k = l._key || String(l._idx); on ? SELECTED.add(k) : SELECTED.delete(k); }); render(); }
function selectAllVisible() { toggleAll(true); }
async function refresh() {
  const res = await fetch('/api/logs');
  const data = await res.json();
  LOGS = data.logs || [];
  FILE_COUNT = data.file_count || 0;
  TOTAL_BYTES = data.total_bytes || 0;
  populateFilters();
  render();
}
async function deleteSelected() {
  const keys = Array.from(SELECTED);
  if (!keys.length) return;
  await fetch('/api/delete', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({keys}) });
  SELECTED.clear();
  await refresh();
}
async function purgeOld() {
  const days = Math.max(1, parseInt(document.getElementById('purge-days').value || '7', 10));
  await fetch('/api/purge-old', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({days}) });
  SELECTED.clear();
  await refresh();
}
async function clearAll() {
  if (!confirm(LANG === 'it' ? 'Svuotare tutti i log?' : 'Clear all logs?')) return;
  await fetch('/api/clear', { method:'POST', headers:{'Content-Type':'application/json'}, body:'{}' });
  SELECTED.clear();
  await refresh();
}
['q','status','scriptFilter','projectFilter'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('input', render);
  el.addEventListener('change', render);
});
populateFilters();
render();
function fmtNum(n) { return Number(n || 0).toLocaleString(); }
let TEL_DATA = null;
function loadTelemetry(days) {
  fetch(`/api/telemetry?days=${encodeURIComponent(days || 30)}`).then(r => r.json()).then(t => {
    if (!t || !t.totals) return;
    TEL_DATA = t;
    const sel = document.getElementById('tel-provider');
    const prev = sel.value;
    const allLbl = LANG === 'it' ? 'Tutti gli harness' : 'All Harnesses';
    const provs = (t.providers || []).filter(p => p.sessions > 0 || p.tool_calls > 0 || p.input_tokens > 0);
    sel.innerHTML = `<option value="">${allLbl}</option>` + provs.map(p => `<option value="${esc(p.provider)}">${esc(p.provider)} (${fmtNum(p.sessions)})</option>`).join('');
    if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
    renderTelemetry();
  }).catch(() => {});
}
function renderTelemetry() {
  const t = TEL_DATA;
  if (!t || !t.totals) return;
  const chosen = document.getElementById('tel-provider').value;
  const provMatch = chosen ? (t.providers || []).find(p => p.provider === chosen) : null;
  const tot = provMatch ? {
    sessions: provMatch.sessions,
    tool_calls: provMatch.tool_calls,
    errors: provMatch.errors,
    input_tokens: provMatch.input_tokens,
    output_tokens: provMatch.output_tokens,
    cache_read_tokens: provMatch.cache_read_tokens,
    cache_hit_pct: provMatch.cache_hit_pct != null ? provMatch.cache_hit_pct : 0,
    fresh_input_tokens: Math.max(0, (provMatch.input_tokens || 0) - (provMatch.cache_read_tokens || 0)),
    token_providers: provMatch.tokens_reported ? [provMatch.provider] : [],
  } : t.totals;
  const hitPct = tot.cache_hit_pct != null ? Number(tot.cache_hit_pct) : (tot.input_tokens > 0 ? Math.round((tot.cache_read_tokens / tot.input_tokens) * 1000) / 10 : 0);
  const freshIn = tot.fresh_input_tokens != null ? Number(tot.fresh_input_tokens) : Math.max(0, (tot.input_tokens || 0) - (tot.cache_read_tokens || 0));
  const tokSrc = (tot.token_providers && tot.token_providers.length) ? tot.token_providers.join(', ') : 'none';
  const noTokMsg = LANG === 'it' ? 'token API non loggati localmente' : 'API tokens not logged locally';
  document.getElementById('tel-kpis').innerHTML = `
    <div class="tel-kpi"><span>Sessions</span><b>${fmtNum(tot.sessions)}</b></div>
    <div class="tel-kpi"><span>Tool Calls</span><b>${fmtNum(tot.tool_calls)} <small style="font-size:11px;color:var(--muted)">(${tot.errors} err)</small></b></div>
    <div class="tel-kpi"><span>API Tokens (In / Out)</span><b>${fmtNum(tot.input_tokens)} / ${fmtNum(tot.output_tokens)}</b><div class="kpi-sub">${fmtNum(freshIn)} fresh · src: ${esc(tokSrc)}</div></div>
    <div class="tel-kpi highlight">
      <span>Prompt Cache Hit</span>
      <b>${hitPct}%</b>
      <div class="cache-bar"><div class="cache-bar-fill" style="width:${Math.min(100, Math.max(0, hitPct))}%"></div></div>
      <div class="kpi-sub">${fmtNum(tot.cache_read_tokens)} cached / ${fmtNum(tot.input_tokens)} in</div>
    </div>`;
  const activeProvs = (provMatch ? [provMatch] : (t.providers || []).filter(p => p.sessions > 0 || p.tool_calls > 0));
  const maxCalls = Math.max(1, ...activeProvs.map(p => p.tool_calls || 0));
  document.getElementById('tel-providers').innerHTML = activeProvs.length
    ? activeProvs.map(p => {
        const pct = Math.max(4, Math.round((p.tool_calls / maxCalls) * 100));
        const tokDetail = p.tokens_reported
          ? `<span>in: <b>${fmtNum(p.input_tokens)}</b></span><span>out: <b>${fmtNum(p.output_tokens)}</b></span><span>cached: <b>${fmtNum(p.cache_read_tokens)}</b>${p.cache_hit_pct != null ? ` (${p.cache_hit_pct}%)` : ''}</span>`
          : `<span>${noTokMsg}</span>`;
        return `<div class="prov-card">
          <div class="bar-row" style="margin-bottom:2px"><span><b>${esc(p.provider)}</b></span><div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div><span style="text-align:right">${fmtNum(p.tool_calls)} calls</span></div>
          <div class="prov-meta"><span>sessions: <b>${fmtNum(p.sessions)}</b></span>${tokDetail}</div>
        </div>`;
      }).join('')
    : '<div class="meta">No local transcripts in window.</div>';
  const skillSrc = provMatch ? (provMatch.skills || {}) : (t.skills || {});
  const skills = Object.entries(skillSrc).sort((a, b) => b[1] - a[1]);
  const maxSk = Math.max(1, ...skills.map(s => s[1]));
  document.getElementById('tel-skills').innerHTML = skills.length
    ? skills.map(([k, v]) => {
        const pct = Math.max(4, Math.round((v / maxSk) * 100));
        return `<div class="bar-row"><span>${esc(k)}</span><div class="bar-track"><div class="bar-fill violet" style="width:${pct}%"></div></div><span style="text-align:right">${fmtNum(v)}</span></div>`;
      }).join('')
    : '<div class="meta">No skill hits in window.</div>';
}
loadTelemetry(30);
</script>
</body>
</html>
"""


def render_html(
    logs: list[dict[str, Any]],
    lang: str = "en",
    file_count: int = 0,
    total_bytes: int = 0,
    retention_days: int = 7,
) -> str:
    payload = json.dumps(
        {
            "lang": lang,
            "logs": logs,
            "file_count": file_count,
            "total_bytes": total_bytes,
            "retention_days": retention_days,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__INITIAL_DATA__", payload)


def make_handler(target: Path, lang: str = "en", retention_days: int = 7):
    class ObsHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length", "0") or "0")
            return json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            logs, fcount, tbytes = read_logs(target)
            if parsed.path == "/":
                body = render_html(
                    logs, lang=lang, file_count=fcount, total_bytes=tbytes, retention_days=retention_days
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/api/logs":
                qs = urllib.parse.parse_qs(parsed.query)
                f_script = (qs.get("script") or [""])[0].strip()
                f_project = (qs.get("project") or [""])[0].strip()
                f_status = (qs.get("status") or [""])[0].strip()
                out_logs = [
                    item for item in logs
                    if (not f_script or item.get("script") == f_script)
                    and (not f_project or item.get("project") == f_project)
                    and (not f_status or item.get("status") == f_status)
                ]
                self._send_json(
                    200,
                    {
                        "log_target": str(target),
                        "file_count": fcount,
                        "total_bytes": tbytes,
                        "total": len(out_logs),
                        "logs": out_logs,
                    },
                )
                return
            if parsed.path == "/api/telemetry":
                qs = urllib.parse.parse_qs(parsed.query)
                days = max(1, int((qs.get("days") or ["30"])[0] or "30"))
                try:
                    here = Path(__file__).resolve().parent
                    for cand in (
                        here,
                        Path.home() / ".agents" / "skills" / "harnkit" / "resources",
                        Path.home() / ".agents" / "skills" / "ai-kit" / "resources",
                    ):
                        if cand.is_dir() and str(cand) not in sys.path:
                            sys.path.insert(0, str(cand))
                    import transcript_telemetry  # noqa: WPS433

                    self._send_json(200, transcript_telemetry.collect_telemetry(days=days))
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            body = self._read_json()
            if parsed.path == "/api/delete":
                keys = [str(k) for k in (body.get("keys") or body.get("indices") or [])]
                removed = delete_log_keys(target, keys)
                self._send_json(200, {"removed": removed})
                return
            if parsed.path == "/api/purge-old":
                days = max(1, int(body.get("days", retention_days)))
                log_dir = target.parent if target.is_file() else target
                res = purge_old_logs(log_dir=log_dir, retention_days=days)
                self._send_json(200, res)
                return
            if parsed.path == "/api/clear":
                for fpath in _list_log_files(target):
                    fpath.write_text("", encoding="utf-8")
                self._send_json(200, {"cleared": True})
                return
            self._send_json(404, {"error": "not found"})

    return ObsHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-KIT Observability Logs Web UI.")
    parser.add_argument("--log-file", default="", help="Override NDJSON log file")
    parser.add_argument("--log-dir", default="", help="Override NDJSON log directory (default: ~/.ai-kit-logs)")
    parser.add_argument("--purge-days", type=int, default=-1, help="Purge daily log files older than N days and exit")
    parser.add_argument("--port", type=int, default=0, help="HTTP port (0 = auto-select)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--export-html", default="", help="Export static HTML snapshot and exit")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="UI language")
    args = parser.parse_args()

    lang = detect_lang(args.lang)
    target = _resolve_target(args.log_file, args.log_dir)
    retention_days = get_retention_days()

    if args.purge_days >= 0:
        log_dir = target.parent if target.is_file() else target
        res = purge_old_logs(log_dir=log_dir, retention_days=args.purge_days)
        print(json.dumps({"action": "purge_old", **res}))
        return 0

    if args.export_html:
        out_path = Path(args.export_html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        logs, fcount, tbytes = read_logs(target)
        out_path.write_text(
            render_html(logs, lang=lang, file_count=fcount, total_bytes=tbytes, retention_days=retention_days),
            encoding="utf-8",
        )
        print(json.dumps({"action": "export_html", "path": str(out_path), "count": len(logs)}))
        return 0

    handler = make_handler(target, lang=lang, retention_days=retention_days)
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
        port = httpd.server_address[1]
        url = f"http://127.0.0.1:{port}/"
        print(json.dumps({"action": "serve", "url": url, "log_target": str(target), "retention_days": retention_days}))
        if not args.no_browser and not os.environ.get("CI"):
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
