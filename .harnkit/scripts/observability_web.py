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
import json
import locale
import os
import sys
import tempfile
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
    try:
        raw_items = list(target.iterdir())
    except OSError:
        return []
    files = [
        p for p in raw_items
        if p.is_file()
        and not p.is_symlink()
        and p.name.startswith("ai-kit")
        and not p.name.endswith((".lock", ".tmp"))
        and (p.name.endswith(".jsonl") or ".jsonl." in p.name)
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
    allowed_files = {p.resolve() for p in _list_log_files(target)}
    removed = 0
    for fname, idx_set in by_file.items():
        if not idx_set:
            continue
        try:
            fpath = (base_dir / fname).resolve()
        except (ValueError, OSError):
            continue
        if fpath not in allowed_files or fpath.parent != base_dir.resolve() or not fpath.is_file():
            continue
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        kept = [ln for i, ln in enumerate(lines) if i not in idx_set]
        removed += len(lines) - len(kept)
        fd, tmp_name = tempfile.mkstemp(dir=str(fpath.parent), prefix=f".{fpath.name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(kept) + ("\n" if kept else ""))
            os.replace(tmp, fpath)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    return removed


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta name="color-scheme" content="dark" />
<title>HARNKIT Observability Logs</title>
<style>
  :root { color-scheme:dark; accent-color:#38bdf8; scrollbar-color:#334155 #0b1220; --bg:#0f172a; --panel:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --err:#ef4444; --warn:#f59e0b; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); overflow-wrap:break-word; }
  header { position:sticky; top:0; z-index:20; padding:12px clamp(12px, 3vw, 24px); border-bottom:1px solid var(--border); background:#0b1220; display:flex; flex-wrap:wrap; gap:10px 12px; align-items:center; justify-content:space-between; }
  .hdr-left { display:flex; align-items:center; gap:10px; min-width:0; }
  h1 { margin:0; font-size:clamp(16px, 2.5vw, 18px); text-wrap:balance; }
  .stats { display:flex; flex-wrap:wrap; gap:6px 14px; font-size:13px; color:var(--muted); }
  .stats b { color:var(--text); }
  .shell { display:flex; min-height:calc(100vh - 58px); min-height:calc(100dvh - 58px); position:relative; }
  aside.sidebar { inline-size:min(280px, 85vw); flex-shrink:0; position:sticky; inset-block-start:58px; block-size:calc(100dvh - 58px); overflow-y:auto; background:#111a2e; border-inline-end:1px solid var(--border); padding:16px; display:flex; flex-direction:column; gap:12px; transition:margin-inline-start .2s ease, transform .2s ease; }
  body.sb-collapsed aside.sidebar { margin-inline-start:-280px; }
  .sb-backdrop { display:none; position:fixed; inset:0; z-index:25; background:rgba(2,6,23,.6); }
  @media (prefers-reduced-motion: reduce) { aside.sidebar { transition:none; } }
  .f-group { display:flex; flex-direction:column; gap:5px; }
  .f-group label { font-size:11px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); font-weight:600; }
  .f-group input, .f-group select { inline-size:100%; }
  .sb-sep { border-top:1px solid var(--border); margin:4px 0; }
  main { flex:1; min-inline-size:0; padding:clamp(12px, 3vw, 20px) clamp(12px, 3vw, 24px); }
  .table-wrapper { overflow:auto; max-inline-size:100%; max-block-size:calc(100dvh - 140px); border:1px solid var(--border); border-radius:8px; background:var(--panel); -webkit-overflow-scrolling:touch; container-type:inline-size; }
  button:focus-visible, input:focus-visible, select:focus-visible, .table-wrapper:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  thead { position:sticky; top:0; z-index:2; }
  .toolbar { display:flex; flex-wrap:wrap; gap:10px; margin-bottom:16px; align-items:center; justify-content:space-between; }
  .toolbar-grp { display:flex; flex-wrap:wrap; gap:8px; align-items:center; min-width:0; }
  input, select, button { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:8px 12px; font-size:13px; max-width:100%; }
  input[type="number"] { width:72px; }
  button { cursor:pointer; font-weight:500; }
  button:hover { border-color:var(--accent); }
  button.danger { background:#7f1d1d; border-color:var(--err); }
  @media (max-width:860px) {
    aside.sidebar { position:fixed; inset-block:0; inset-inline-start:0; block-size:100dvh; z-index:30; margin-inline-start:0; box-shadow:4px 0 24px rgba(0,0,0,.5); transform:translateX(0); padding-top:max(16px, env(safe-area-inset-top, 0px)); }
    body.sb-collapsed aside.sidebar { margin-inline-start:0; transform:translateX(-100%); pointer-events:none; }
    body:not(.sb-collapsed) .sb-backdrop { display:block; }
  }
  @media (pointer:coarse) {
    button, select, input:not([type="checkbox"], [type="radio"]) { min-block-size:44px; }
    #btn-sb { min-inline-size:44px; }
    input, select { font-size:16px; }
  }
  table { width:100%; border-collapse:separate; border-spacing:0; background:var(--panel); font-variant-numeric:tabular-nums; }
  th, td { padding:9px 12px; text-align:left; border-bottom:1px solid var(--border); font-size:13px; }
  th { position:sticky; top:0; z-index:2; background:#162032; color:var(--muted); white-space:nowrap; }
  th.sortable { cursor:pointer; user-select:none; }
  th.sortable:hover { color:var(--text); }
  th.sortable.active { color:var(--accent); }
  .sort-ind { display:inline-block; margin-left:5px; font-size:10px; opacity:.55; }
  th.sortable.active .sort-ind { opacity:1; }
  tr:hover td { background:#263349; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
  .b-ok { background:#065f46; color:#6ee7b7; }
  .b-error { background:#7f1d1d; color:#fca5a5; }
  .b-interrupted { background:#78350f; color:#fcd34d; }
  .mono { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; color:var(--muted); word-break:break-all; }
  .tel-panel { background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:14px 16px; margin-bottom:14px; }
  .tel-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; flex-wrap:wrap; }
  .tel-head h2 { margin:0; font-size:14px; color:var(--accent); letter-spacing:.03em; }
  .tel-kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 150px),1fr)); gap:10px; margin-bottom:12px; }
  .tel-kpi { background:#0b1220; border:1px solid var(--border); border-radius:8px; padding:10px 12px; min-width:0; }
  .tel-kpi.highlight { border-color:#10b981; background:linear-gradient(180deg, rgba(16,185,129,.12), #0b1220 75%); }
  .tel-kpi span { display:block; font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .tel-kpi b { display:block; font-size:18px; margin-top:4px; color:var(--text); font-variant-numeric:tabular-nums; }
  .tel-kpi .kpi-sub { font-size:11px; color:var(--muted); margin-top:4px; }
  .cache-bar { height:6px; background:#1e293b; border-radius:999px; overflow:hidden; margin-top:6px; }
  .cache-bar-fill { height:100%; background:linear-gradient(90deg,#10b981,#34d399); border-radius:999px; }
  .tel-charts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 260px),1fr)); gap:12px; }
  .tel-chart { background:#0b1220; border:1px solid var(--border); border-radius:8px; padding:10px 12px; min-width:0; }
  .tel-chart h3 { margin:0 0 8px; font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .bar-row { display:grid; grid-template-columns:minmax(72px, 110px) minmax(0, 1fr) minmax(52px, 70px); align-items:center; gap:8px; font-size:12px; margin-bottom:6px; }
  @media (max-width:480px) { .bar-row { grid-template-columns:minmax(64px, 88px) minmax(0, 1fr) minmax(44px, 56px); gap:6px; font-size:11px; } }
  .prov-card { border-top:1px solid var(--border); padding:8px 0; font-size:12px; }
  .prov-card:first-child { border-top:none; padding-top:0; }
  .prov-meta { color:var(--muted); font-size:11px; margin-top:3px; display:flex; flex-wrap:wrap; gap:10px; }
  .bar-track { height:8px; background:#1e293b; border-radius:999px; overflow:hidden; }
  .bar-fill { height:100%; border-radius:999px; background:linear-gradient(90deg,#38bdf8,#10b981); transition:width .3s ease; }
  .bar-fill.violet { background:linear-gradient(90deg,#8b5cf6,#38bdf8); }
  .spinner { display:inline-block; width:14px; height:14px; border:2px solid rgba(56,189,248,.22); border-top-color:var(--accent); border-radius:50%; animation:obs-spin .75s linear infinite; vertical-align:middle; }
  @keyframes obs-spin { to { transform:rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spinner { animation:none; border-top-color:var(--accent); } }
  .tel-title-wrap { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .tel-status { display:inline-flex; align-items:center; gap:6px; font-size:12px; color:var(--muted); min-height:18px; }
  .tel-status.err { color:#fca5a5; }
  .tel-panel.is-loading .tel-kpis, .tel-panel.is-loading .tel-charts { opacity:.42; pointer-events:none; transition:opacity .15s ease; }
  .tel-loading-box { grid-column:1 / -1; display:flex; align-items:center; gap:10px; padding:14px 12px; border:1px dashed var(--border); border-radius:8px; background:#0b1220; color:var(--muted); font-size:13px; }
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
  <div class="sb-backdrop" onclick="toggleSidebar()" aria-hidden="true"></div>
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
        <div class="tel-title-wrap">
          <h2 id="tel-title">Harness Telemetry (Real Transcripts)</h2>
          <span id="tel-status" class="tel-status" role="status" aria-live="polite"></span>
        </div>
        <div class="toolbar-grp">
          <select id="tel-scope" onchange="loadTelemetry()" aria-label="Project scope">
            <option value="all" selected>All Projects</option>
            <option value="project">This Project</option>
          </select>
          <select id="tel-mode" onchange="loadTelemetry()" aria-label="Billing mode">
            <option value="api" selected>API</option>
            <option value="subscription">Subscription</option>
          </select>
          <select id="tel-provider" onchange="renderTelemetry()" aria-label="Harness filter">
            <option value="">All Harnesses</option>
          </select>
          <select id="tel-days" onchange="loadTelemetry()" aria-label="Telemetry window">
            <option value="7">7d</option>
            <option value="30" selected>30d</option>
            <option value="90">90d</option>
          </select>
          <button id="btn-upd-pricing" onclick="updatePricing()" title="Fetch latest public model rates into local cache">Update rates</button>
        </div>
      </div>
      <div class="tel-kpis" id="tel-kpis"></div>
      <div class="tel-charts">
        <div class="tel-chart"><h3 id="tel-prov-lbl">Tool Calls by Harness</h3><div id="tel-providers"></div></div>
        <div class="tel-chart"><h3 id="tel-skill-lbl">Skill Activations</h3><div id="tel-skills"></div></div>
      </div>
    </section>
    <section id="ai-ops-panel" class="tel-panel" aria-label="AI Governance and Ops" style="margin-top:14px">
      <div class="tel-head">
        <div>
          <h2 id="aiops-title" style="margin:0">AI Governance &amp; Ops</h2>
          <div style="font-size:12px;color:var(--muted);margin-top:2px">Live policy, eval, drift, supply-chain security, handoff &amp; audit chain checks</div>
        </div>
        <div class="toolbar-grp">
          <button onclick="runAllAiChecks()" style="background:#0284c7;border-color:#38bdf8;color:#fff;font-weight:600">Run All Checks</button>
          <button onclick="runAiGet('/api/ai/eval', 'Eval')">Eval</button>
          <button onclick="runAiGet('/api/ai/drift', 'Drift')">Drift</button>
          <button onclick="runAiPost('/api/ai/drift/fix', {}, 'Drift Fix')">Fix Drift</button>
          <button onclick="runAiGet('/api/ai/skill-audit', 'Skill Audit')">Skill Audit</button>
          <button onclick="runAiGet('/api/ai/handoffs', 'Handoffs')">Handoffs</button>
          <button onclick="runAiGet('/api/ai/guard/verify', 'Guard Verify')">Guard Verify</button>
        </div>
      </div>
      <div id="ai-ops-summary" class="tel-kpis" style="margin-top:10px"></div>
      <div class="toolbar-grp" style="margin:12px 0">
        <input id="ai-ctx-q" type="text" placeholder="Context BM25 query (e.g. backup policy)" style="flex:1 1 200px;min-width:min(100%,200px)" />
        <button onclick="runAiContext()">Search Context</button>
        <input id="ai-guard-cmd" type="text" placeholder="Guard check cmd (e.g. git status)" style="flex:1 1 200px;min-width:min(100%,200px)" />
        <button onclick="runAiGuardCheck()">Check Cmd</button>
      </div>
      <div id="ai-ops-view" style="margin-top:8px">
        <div style="padding:14px;border:1px dashed var(--border);border-radius:8px;color:var(--muted);font-size:13px">Select a check above or click <b>Run All Checks</b> to inspect live governance status.</div>
      </div>
      <details id="ai-ops-raw-wrap" style="margin-top:10px;display:none">
        <summary style="cursor:pointer;font-size:12px;color:var(--muted)">Raw JSON payload</summary>
        <pre id="ai-ops-out" style="margin:6px 0 0;padding:10px;background:#020617;color:#cbd5e1;border:1px solid #334155;border-radius:8px;font-size:11px;max-height:220px;overflow:auto;white-space:pre-wrap"></pre>
      </details>
    </section>
    <div class="table-wrapper" tabindex="0" role="region" aria-label="Observability logs">
    <table>
    <thead>
      <tr>
        <th><input type="checkbox" onchange="toggleAll(this.checked)" /></th>
        <th class="sortable active" data-sort="timestamp" onclick="toggleSort('timestamp')">Timestamp<span class="sort-ind">▼</span></th>
        <th class="sortable" data-sort="script" onclick="toggleSort('script')">Script<span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="status" onclick="toggleSort('status')">Status<span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="duration_ms" onclick="toggleSort('duration_ms')">Duration<span class="sort-ind">⇅</span></th>
        <th class="sortable" data-sort="project" onclick="toggleSort('project')">Project / Args<span class="sort-ind">⇅</span></th>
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
  const _upBtn = document.getElementById('btn-upd-pricing');
  if (_upBtn) _upBtn.textContent = 'Aggiorna tariffe';
  const _hdrMap = { timestamp: 'Data/Ora', script: 'Script', status: 'Stato', duration_ms: 'Durata', project: 'Progetto / Parametri' };
  Object.entries(_hdrMap).forEach(([k, lbl]) => {
    const th = document.querySelector(`th.sortable[data-sort="${k}"]`);
    if (th && th.firstChild) th.firstChild.textContent = lbl;
  });
  const _stMap = { 'st-total': 'Totale', 'st-err': 'Errori', 'st-avg': 'Media', 'st-files': 'File', 'st-size': 'Dimensione', 'st-sel': 'Selezionati' };
  Object.entries(_stMap).forEach(([id, lbl]) => {
    const sp = document.getElementById(id)?.parentElement;
    if (sp && sp.firstChild) sp.firstChild.textContent = lbl + ': ';
  });
  const _setTxt = (sel, txt) => { const el = document.querySelector(sel); if (el) el.textContent = txt; };
  _setTxt('#tel-title', 'Telemetria Harness (Trascrizioni Reali)');
  _setTxt('#tel-prov-lbl', 'Chiamate Tool per Harness');
  _setTxt('#tel-skill-lbl', 'Attivazioni Skill');
  _setTxt('#tel-scope option[value="all"]', 'Tutti i progetti');
  _setTxt('#tel-scope option[value="project"]', 'Questo progetto');
  _setTxt('#tel-mode option[value="subscription"]', 'Abbonamento');
  _setTxt('#tel-provider option[value=""]', 'Tutti gli harness');
  _setTxt('#aiops-title', 'Governance AI & Operazioni');
  const _aiSub = document.querySelector('#aiops-title + div');
  if (_aiSub) _aiSub.textContent = 'Controlli live su policy, eval, drift, sicurezza supply-chain, handoff e catena audit';
  const _aiBtns = {
    'Run All Checks': 'Esegui tutti i controlli',
    'Eval': 'Eval',
    'Drift': 'Drift',
    'Fix Drift': 'Correggi Drift',
    'Skill Audit': 'Audit Skill',
    'Handoffs': 'Handoff',
    'Guard Verify': 'Verifica Guard',
    'Search Context': 'Cerca contesto',
    'Check Cmd': 'Controlla cmd',
  };
  document.querySelectorAll('#ai-ops-panel button').forEach(b => {
    const tr = _aiBtns[b.textContent.trim()];
    if (tr) b.textContent = tr;
  });
  const _ctxQ = document.getElementById('ai-ctx-q');
  if (_ctxQ) _ctxQ.placeholder = 'Query BM25 contesto (es. policy backup)';
  const _grdC = document.getElementById('ai-guard-cmd');
  if (_grdC) _grdC.placeholder = 'Comando da verificare (es. git status)';
  const _aiEmpty = document.querySelector('#ai-ops-view > div');
  if (_aiEmpty) _aiEmpty.innerHTML = 'Seleziona un controllo sopra oppure clicca <b>Esegui tutti i controlli</b> per ispezionare lo stato di governance live.';
  const _rawSum = document.querySelector('#ai-ops-raw-wrap summary');
  if (_rawSum) _rawSum.textContent = 'Payload JSON grezzo';
}
const OBS_T = LANG === 'it' ? {
  sessions: 'Sessioni', toolCalls: 'Chiamate Tool', apiTokens: 'Token API (In / Out)',
  estCost: 'Costo Stimato', apiEquiv: 'Valore API-equiv', cacheSavings: 'Risparmio cache',
  rates: 'tariffe', promptCache: 'Cache Hit Prompt', cached: 'in cache', fresh: 'nuovi',
  src: 'fonte', calls: 'chiamate', sessionsLbl: 'sessioni',
  noTranscripts: 'Nessuna trascrizione locale nel periodo.',
  noSkills: 'Nessuna attivazione skill nel periodo.',
  pending: 'In attesa', clickToCheck: 'Clicca per verificare',
  evalLbl: 'Eval Agente', driftLbl: 'Drift Doc', auditLbl: 'Audit Skill',
  handoffsLbl: 'Handoff', chainLbl: 'Catena Audit',
  noTok: 'token API non loggati localmente',
} : {
  sessions: 'Sessions', toolCalls: 'Tool Calls', apiTokens: 'API Tokens (In / Out)',
  estCost: 'Est Cost', apiEquiv: 'API-equiv Value', cacheSavings: 'Cache savings',
  rates: 'rates', promptCache: 'Prompt Cache Hit', cached: 'cached', fresh: 'fresh',
  src: 'src', calls: 'calls', sessionsLbl: 'sessions',
  noTranscripts: 'No local transcripts in window.',
  noSkills: 'No skill hits in window.',
  pending: 'Pending', clickToCheck: 'Click to check',
  evalLbl: 'Agent Eval', driftLbl: 'Doc Drift', auditLbl: 'Skill Audit',
  handoffsLbl: 'Handoffs', chainLbl: 'Audit Chain',
  noTok: 'API tokens not logged locally',
};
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
let SORT_KEY = 'timestamp';
let SORT_DIR = 'desc';
const SELECTED = new Set();

function toggleSort(key) {
  if (SORT_KEY === key) SORT_DIR = SORT_DIR === 'asc' ? 'desc' : 'asc';
  else { SORT_KEY = key; SORT_DIR = (key === 'timestamp' || key === 'duration_ms') ? 'desc' : 'asc'; }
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
  const out = LOGS.filter(l => {
    if (st !== 'all' && l.status !== st) return false;
    if (sc !== 'all' && l.script !== sc) return false;
    if (pr !== 'all' && l.project !== pr) return false;
    if (!q) return true;
    return [l.script, l.project, (l.argv||[]).join(' '), l.error || '', l.timestamp, l._file || ''].join(' ').toLowerCase().includes(q);
  });
  const dir = SORT_DIR === 'asc' ? 1 : -1;
  out.sort((a, b) => {
    const av = a[SORT_KEY];
    const bv = b[SORT_KEY];
    if (SORT_KEY === 'duration_ms') return ((Number(av) || 0) - (Number(bv) || 0)) * dir;
    return String(av || '').localeCompare(String(bv || ''), undefined, { numeric: true, sensitivity: 'base' }) * dir;
  });
  return out;
}
const MAX_RENDER_ROWS = 200;
document.getElementById('rows').addEventListener('change', (ev) => {
  const el = ev.target;
  if (el && el.classList && el.classList.contains('row-chk')) {
    toggleOne(el.getAttribute('data-key') || '', el.checked);
  }
});
function render() {
  updateSortHeaders();
  const list = filtered();
  const shown = list.slice(0, MAX_RENDER_ROWS);
  document.getElementById('rows').innerHTML = shown.map(l => {
    const key = l._key || String(l._idx);
    const chk = SELECTED.has(key) ? 'checked' : '';
    const args = (l.argv || []).join(' ');
    const err = l.error ? `<div style="color:#fca5a5">${esc(l.error)}</div>` : '';
    return `<tr>
      <td><input type="checkbox" ${chk} data-key="${esc(key)}" class="row-chk" /></td>
      <td class="mono">${esc(l.timestamp)}</td>
      <td><b>${esc(l.script)}</b> <span class="mono">(${esc(l.os || '')})</span></td>
      <td><span class="badge b-${esc(l.status)}">${esc(l.status)}</span></td>
      <td>${Number(l.duration_ms || 0).toFixed(1)} ms</td>
      <td><div class="mono">${esc(l.project || '')}</div><div class="mono">${esc(args)}</div>${err}</td>
    </tr>`;
  }).join('');
  const errs = list.filter(l => l.status === 'error').length;
  const avg = list.length ? (list.reduce((a, b) => a + (b.duration_ms || 0), 0) / list.length) : 0;
  document.getElementById('st-total').textContent = list.length > MAX_RENDER_ROWS ? `${MAX_RENDER_ROWS}/${list.length}` : list.length;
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
let TEL_REQ_ID = 0;
function setTelStatus(msg, kind) {
  const el = document.getElementById('tel-status');
  if (!el) return;
  el.className = 'tel-status' + (kind === 'err' ? ' err' : '');
  if (!msg) { el.innerHTML = ''; return; }
  const spin = kind === 'loading' ? '<span class="spinner" aria-hidden="true"></span>' : '';
  el.innerHTML = `${spin}<span>${esc(msg)}</span>`;
}
function updatePricing() {
  const btn = document.getElementById('btn-upd-pricing');
  const panel = document.getElementById('telemetry-panel');
  if (btn) btn.disabled = true;
  if (panel) panel.classList.add('is-loading');
  setTelStatus(LANG === 'it' ? 'Aggiornamento tariffe…' : 'Updating rates…', 'loading');
  fetch('/api/telemetry/update-pricing', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
  }).then(async r => {
    const d = await r.json().catch(() => null);
    if (!r.ok || !d || !d.ok) throw new Error((d && d.error) ? d.error : `HTTP ${r.status}`);
    return d;
  }).then(d => {
    if (btn) btn.disabled = false;
    const msg = LANG === 'it'
      ? `Tariffe aggiornate (${fmtNum(d.models_count || 0)} modelli)`
      : `Rates updated (${fmtNum(d.models_count || 0)} models)`;
    setTelStatus(msg, 'ok');
    loadTelemetry();
  }).catch(err => {
    if (btn) btn.disabled = false;
    if (panel) panel.classList.remove('is-loading');
    const prefix = LANG === 'it' ? 'Errore tariffe: ' : 'Rates error: ';
    setTelStatus(prefix + String(err && err.message ? err.message : err), 'err');
  });
}
function loadTelemetry(daysArg) {
  const reqId = ++TEL_REQ_ID;
  const panel = document.getElementById('telemetry-panel');
  const kpis = document.getElementById('tel-kpis');
  const days = daysArg || (document.getElementById('tel-days') ? document.getElementById('tel-days').value : 30);
  const scope = document.getElementById('tel-scope') ? document.getElementById('tel-scope').value : 'all';
  const mode = document.getElementById('tel-mode') ? document.getElementById('tel-mode').value : 'api';
  const loadingMsg = LANG === 'it' ? `Caricamento (${days}g)…` : `Loading (${days}d)…`;
  if (panel) panel.classList.add('is-loading');
  setTelStatus(loadingMsg, 'loading');
  if (!TEL_DATA && kpis) {
    kpis.innerHTML = `<div class="tel-loading-box"><span class="spinner" aria-hidden="true"></span><span>${esc(loadingMsg)}</span></div>`;
  }
  const url = `/api/telemetry?days=${encodeURIComponent(days)}&scope=${encodeURIComponent(scope)}&billing_mode=${encodeURIComponent(mode)}`;
  fetch(url).then(async r => {
    const t = await r.json().catch(() => null);
    if (!r.ok) {
      throw new Error((t && t.error) ? t.error : `HTTP ${r.status}`);
    }
    return t;
  }).then(t => {
    if (reqId !== TEL_REQ_ID) return;
    if (panel) panel.classList.remove('is-loading');
    if (!t || !t.totals) {
      setTelStatus(LANG === 'it' ? 'Risposta telemetria non valida' : 'Invalid telemetry response', 'err');
      return;
    }
    setTelStatus('', '');
    TEL_DATA = t;
    const sel = document.getElementById('tel-provider');
    const prev = sel.value;
    const allLbl = LANG === 'it' ? 'Tutti gli harness' : 'All Harnesses';
    const provs = (t.providers || []).filter(p => p.sessions > 0 || p.tool_calls > 0 || p.input_tokens > 0);
    sel.innerHTML = `<option value="">${allLbl}</option>` + provs.map(p => `<option value="${esc(p.provider)}">${esc(p.provider)} (${fmtNum(p.sessions)})</option>`).join('');
    if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
    renderTelemetry();
  }).catch(err => {
    if (reqId !== TEL_REQ_ID) return;
    if (panel) panel.classList.remove('is-loading');
    const prefix = LANG === 'it' ? 'Errore telemetria: ' : 'Telemetry error: ';
    setTelStatus(prefix + String(err && err.message ? err.message : err), 'err');
  });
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
    cache_hit_pct: provMatch.cache_hit_pct != null ? provMatch.cache_hit_pct : (provMatch.input_tokens > 0 ? Math.round((provMatch.cache_read_tokens / provMatch.input_tokens) * 1000) / 10 : 0),
    fresh_input_tokens: Math.max(0, (provMatch.input_tokens || 0) - (provMatch.cache_read_tokens || 0)),
    estimated_cost_usd: provMatch.estimated_cost_usd != null ? provMatch.estimated_cost_usd : 0,
    estimated_cost_eur: provMatch.estimated_cost_eur != null ? provMatch.estimated_cost_eur : 0,
    cache_savings_usd: provMatch.cache_savings_usd != null ? provMatch.cache_savings_usd : 0,
    token_providers: (provMatch.tokens_reported || provMatch.input_tokens > 0 || provMatch.output_tokens > 0) ? [provMatch.provider] : [],
  } : t.totals;
  const hitPct = tot.cache_hit_pct != null ? Number(tot.cache_hit_pct) : (tot.input_tokens > 0 ? Math.round((tot.cache_read_tokens / tot.input_tokens) * 1000) / 10 : 0);
  const freshIn = tot.fresh_input_tokens != null ? Number(tot.fresh_input_tokens) : Math.max(0, (tot.input_tokens || 0) - (tot.cache_read_tokens || 0));
  const derivedSrc = (tot.token_providers && tot.token_providers.length)
    ? tot.token_providers
    : (t.providers || []).filter(p => (p.input_tokens || 0) > 0 || (p.output_tokens || 0) > 0).map(p => p.provider);
  const tokSrc = derivedSrc.length ? derivedSrc.join(', ') : 'none';
  const mode = t.billing_mode || 'api';
  const costTitle = mode === 'subscription' ? OBS_T.apiEquiv : OBS_T.estCost;
  const estUsd = Number(tot.estimated_cost_usd || 0).toFixed(2);
  const estEur = Number(tot.estimated_cost_eur || 0).toFixed(2);
  const savUsd = Number(tot.cache_savings_usd || 0).toFixed(2);
  const pSrc = t.pricing_source || 'default';
  const pDate = t.pricing_updated_at ? String(t.pricing_updated_at).slice(0, 10) : '';
  const rateHint = pSrc === 'cache' && pDate ? `cache ${pDate}` : pSrc;
  const noTokMsg = OBS_T.noTok;
  document.getElementById('tel-kpis').innerHTML = `
    <div class="tel-kpi"><span>${OBS_T.sessions}</span><b>${fmtNum(tot.sessions)}</b></div>
    <div class="tel-kpi"><span>${OBS_T.toolCalls}</span><b>${fmtNum(tot.tool_calls)} <small style="font-size:11px;color:var(--muted)">(${tot.errors} err)</small></b></div>
    <div class="tel-kpi"><span>${OBS_T.apiTokens}</span><b>${fmtNum(tot.input_tokens)} / ${fmtNum(tot.output_tokens)}</b><div class="kpi-sub">${fmtNum(freshIn)} ${OBS_T.fresh} · ${OBS_T.src}: ${esc(tokSrc)}</div></div>
    <div class="tel-kpi"><span>${costTitle}</span><b>$${estUsd} <small style="font-size:11px;color:var(--muted)">(€${estEur})</small></b><div class="kpi-sub">${OBS_T.cacheSavings}: $${savUsd} · ${OBS_T.rates}: ${esc(rateHint)}</div></div>
    <div class="tel-kpi highlight">
      <span>${OBS_T.promptCache}</span>
      <b>${hitPct}%</b>
      <div class="cache-bar"><div class="cache-bar-fill" style="width:${Math.min(100, Math.max(0, hitPct))}%"></div></div>
      <div class="kpi-sub">${fmtNum(tot.cache_read_tokens)} ${OBS_T.cached} / ${fmtNum(tot.input_tokens)} in</div>
    </div>`;
  const activeProvs = (provMatch ? [provMatch] : (t.providers || []).filter(p => p.sessions > 0 || p.tool_calls > 0));
  const maxCalls = Math.max(1, ...activeProvs.map(p => p.tool_calls || 0));
  document.getElementById('tel-providers').innerHTML = activeProvs.length
    ? activeProvs.map(p => {
        const pct = Math.max(4, Math.round((p.tool_calls / maxCalls) * 100));
        const hasTok = Boolean(p.tokens_reported || (p.input_tokens || 0) > 0 || (p.output_tokens || 0) > 0);
        const pHit = p.cache_hit_pct != null ? p.cache_hit_pct : ((p.input_tokens || 0) > 0 ? Math.round(((p.cache_read_tokens || 0) / p.input_tokens) * 1000) / 10 : null);
        const tokDetail = hasTok
          ? `<span>in: <b>${fmtNum(p.input_tokens)}</b></span><span>out: <b>${fmtNum(p.output_tokens)}</b></span><span>${OBS_T.cached}: <b>${fmtNum(p.cache_read_tokens)}</b>${pHit != null ? ` (${pHit}%)` : ''}</span>`
          : `<span>${noTokMsg}</span>`;
        return `<div class="prov-card">
          <div class="bar-row" style="margin-bottom:2px"><span><b>${esc(p.provider)}</b></span><div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div><span style="text-align:right">${fmtNum(p.tool_calls)} ${OBS_T.calls}</span></div>
          <div class="prov-meta"><span>${OBS_T.sessionsLbl}: <b>${fmtNum(p.sessions)}</b></span>${tokDetail}</div>
        </div>`;
      }).join('')
    : `<div class="meta">${OBS_T.noTranscripts}</div>`;
  const skillSrc = provMatch ? (provMatch.skills || {}) : (t.skills || {});
  const skills = Object.entries(skillSrc).sort((a, b) => b[1] - a[1]);
  const maxSk = Math.max(1, ...skills.map(s => s[1]));
  document.getElementById('tel-skills').innerHTML = skills.length
    ? skills.map(([k, v]) => {
        const pct = Math.max(4, Math.round((v / maxSk) * 100));
        return `<div class="bar-row"><span>${esc(k)}</span><div class="bar-track"><div class="bar-fill violet" style="width:${pct}%"></div></div><span style="text-align:right">${fmtNum(v)}</span></div>`;
      }).join('')
    : `<div class="meta">${OBS_T.noSkills}</div>`;
}
loadTelemetry(30);
const AI_STATUS = {};
function badgeHtml(txt, kind) {
  const cls = kind === 'ok' ? 'b-ok' : (kind === 'warn' ? 'b-interrupted' : 'b-error');
  return `<span class="badge ${cls}">${esc(txt)}</span>`;
}
function renderAiSummary() {
  const el = document.getElementById('ai-ops-summary');
  if (!el) return;
  const defs = [
    { key: 'Eval', label: OBS_T.evalLbl },
    { key: 'Drift', label: OBS_T.driftLbl },
    { key: 'Skill Audit', label: OBS_T.auditLbl },
    { key: 'Handoffs', label: OBS_T.handoffsLbl },
    { key: 'Guard Verify', label: OBS_T.chainLbl },
  ];
  el.innerHTML = defs.map(d => {
    const s = AI_STATUS[d.key];
    if (!s) return `<div class="tel-kpi"><span>${d.label}</span><b style="color:var(--muted);font-size:14px">${OBS_T.pending}</b><div class="kpi-sub">${OBS_T.clickToCheck}</div></div>`;
    return `<div class="tel-kpi"><span>${d.label}</span><b style="font-size:16px">${esc(s.value)}</b><div class="kpi-sub">${badgeHtml(s.badge, s.kind)} ${esc(s.sub || '')}</div></div>`;
  }).join('');
}
function updateAiSummaryFromResult(label, data) {
  if (!data || typeof data !== 'object') return;
  if (label === 'Eval' && data.summary) {
    AI_STATUS['Eval'] = { value: `${data.summary.passed}/${data.summary.total} passed`, badge: data.ok ? 'PASS' : 'FAIL', kind: data.ok ? 'ok' : 'err', sub: `~${fmtNum(data.summary.total_estimated_tokens)} tok` };
  } else if (label === 'Drift') {
    AI_STATUS['Drift'] = { value: `${data.drift_count || 0} missing`, badge: data.ok ? 'OK' : 'DRIFT', kind: data.ok ? 'ok' : 'warn', sub: `${data.scanned_docs || 0} docs` };
  } else if (label === 'Drift Fix') {
    AI_STATUS['Drift'] = { value: `${data.remaining_drift_count || 0} missing`, badge: data.ok ? 'OK' : 'PARTIAL', kind: data.ok ? 'ok' : 'warn', sub: `fixed ${data.fixed_count || 0}` };
  } else if (label === 'Skill Audit') {
    AI_STATUS['Skill Audit'] = { value: `${data.high || 0} high / ${data.medium || 0} med`, badge: data.ok ? 'PASS' : 'FAIL', kind: data.ok ? 'ok' : 'err', sub: `${data.scanned_files || 0} files` };
  } else if (label === 'Handoffs') {
    const cnt = (data.handoffs || []).length;
    AI_STATUS['Handoffs'] = { value: `${cnt} packets`, badge: 'READY', kind: 'ok', sub: 'multi-harness' };
  } else if (label === 'Guard Verify') {
    AI_STATUS['Guard Verify'] = { value: `${data.entries || 0} entries`, badge: data.ok ? 'INTACT' : 'TAMPERED', kind: data.ok ? 'ok' : 'err', sub: data.broken_at ? `broken @ ${data.broken_at}` : 'SHA-256 chain' };
  }
  renderAiSummary();
}
function renderAiStructured(label, data) {
  if (!data || data.error) {
    return `<div style="padding:12px;border-radius:8px;border:1px solid var(--err);background:rgba(239,68,68,.08)">${badgeHtml('ERROR', 'err')} ${esc((data && data.error) || 'Unknown error')}</div>`;
  }
  if (label === 'Eval') {
    const rows = (data.results || []).map(r => `<tr><td class="mono">${esc(r.id)}</td><td class="mono">${esc(r.file)}</td><td>${badgeHtml(r.ok ? 'PASS' : 'FAIL', r.ok ? 'ok' : 'err')}</td><td>~${fmtNum(r.estimated_tokens)}</td><td>${esc((r.issues || []).join('; ') || '—')}</td></tr>`).join('');
    return `<div style="margin-bottom:8px;font-size:13px">${badgeHtml(data.ok ? 'PASS' : 'FAIL', data.ok ? 'ok' : 'err')} Suite <b>${esc(data.suite || 'default')}</b> · ~${fmtNum((data.summary || {}).total_estimated_tokens || 0)} total tokens</div><table><thead><tr><th>Check ID</th><th>File</th><th>Status</th><th>Est. Tokens</th><th>Issues</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
  if (label === 'Drift') {
    if (!(data.findings || []).length) return `<div style="padding:12px;border-radius:8px;border:1px solid #166534;background:rgba(34,197,94,.08)">${badgeHtml('OK', 'ok')} Zero stale path references across <b>${fmtNum(data.scanned_docs || 0)}</b> documents.</div>`;
    const rows = data.findings.map(f => `<tr><td class="mono">${esc(f.doc)}:${esc(f.line)}</td><td class="mono">${esc(f.missing_path)}</td><td class="mono">${esc(f.hint || '—')}</td></tr>`).join('');
    return `<div style="margin-bottom:8px;font-size:13px">${badgeHtml('DRIFT', 'warn')} Found <b>${data.drift_count}</b> stale references in ${data.scanned_docs} docs.</div><table><thead><tr><th>Location</th><th>Missing Path</th><th>Suggested Move</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
  if (label === 'Drift Fix') {
    const fxRows = (data.fixed || []).map(fx => `<tr><td class="mono">${esc(fx.doc)}</td><td class="mono">${esc(fx.from)}</td><td class="mono">${esc(fx.to)}</td><td>x${esc(fx.count)}</td></tr>`).join('');
    return `<div style="margin-bottom:8px;font-size:13px">${badgeHtml(data.ok ? 'OK' : 'PARTIAL', data.ok ? 'ok' : 'warn')} Fixed <b>${data.fixed_count || 0}</b> refs · Remaining: <b>${data.remaining_drift_count || 0}</b></div>${fxRows ? `<table><thead><tr><th>Doc</th><th>Old Path</th><th>New Path</th><th>Count</th></tr></thead><tbody>${fxRows}</tbody></table>` : ''}`;
  }
  if (label === 'Skill Audit') {
    if (!(data.findings || []).length) return `<div style="padding:12px;border-radius:8px;border:1px solid #166534;background:rgba(34,197,94,.08)">${badgeHtml('PASS', 'ok')} Clean supply-chain audit across <b>${fmtNum(data.scanned_files || 0)}</b> files (0 high, 0 medium).</div>`;
    const rows = data.findings.map(f => `<tr><td>${badgeHtml(String(f.severity || '').toUpperCase(), f.severity === 'high' ? 'err' : 'warn')}</td><td class="mono">${esc(f.rule)}</td><td class="mono">${esc(f.file)}:${esc(f.line)}</td><td class="mono">${esc(f.snippet)}</td></tr>`).join('');
    return `<div style="margin-bottom:8px;font-size:13px">${badgeHtml(data.ok ? 'PASS' : 'FAIL', data.ok ? 'ok' : 'err')} Scanned ${data.scanned_files} files · <b>${data.high}</b> high, <b>${data.medium}</b> medium</div><table><thead><tr><th>Severity</th><th>Rule</th><th>Location</th><th>Snippet</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
  if (label === 'Handoffs') {
    const list = data.handoffs || [];
    if (!list.length) return `<div style="padding:12px;border-radius:8px;border:1px solid var(--border);color:var(--muted);font-size:13px">${badgeHtml('EMPTY', 'ok')} No handoff packets yet. Create one via CLI: <span class="mono">harnkit handoff create --objective "..."</span></div>`;
    const rows = list.map(h => `<tr><td class="mono">${esc(h.id)}</td><td>${esc(h.from_harness)} → ${esc(h.to_harness)}</td><td>${badgeHtml(h.status || 'open', 'ok')}</td><td>${esc(h.objective)}</td></tr>`).join('');
    return `<table><thead><tr><th>ID</th><th>Route</th><th>Status</th><th>Objective</th></tr></thead><tbody>${rows}</tbody></table>`;
  }
  if (label === 'Guard Verify') {
    return `<div style="padding:14px;border-radius:8px;border:1px solid ${data.ok ? '#166534' : 'var(--err)'};background:${data.ok ? 'rgba(34,197,94,.08)' : 'rgba(239,68,68,.08)'}">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:6px">${badgeHtml(data.ok ? 'CHAIN INTACT' : 'TAMPERED', data.ok ? 'ok' : 'err')} <b>${fmtNum(data.entries || 0)}</b> verified entries</div>
      <div class="mono" style="font-size:12px">Ledger: ${esc(data.path || '—')}${data.broken_at ? ` · Broken at line ${esc(data.broken_at)} (${esc(data.reason || '')})` : ''}</div>
    </div>`;
  }
  if (label === 'Guard Check') {
    const d = String(data.decision || 'allow').toLowerCase();
    const kind = d === 'block' ? 'err' : (d === 'warn' ? 'warn' : 'ok');
    const rules = [...(data.blocks || []), ...(data.warnings || [])];
    return `<div style="padding:14px;border-radius:8px;border:1px solid var(--border);background:#0b1220">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:6px">${badgeHtml(d.toUpperCase(), kind)} <span class="mono" style="font-size:12px">sha256: ${esc((data.command_sha256 || '').slice(0, 16))}…</span></div>
      <div style="font-size:13px;color:var(--muted)">Triggered rules: <b>${esc(rules.length ? rules.join(', ') : 'none (safe)')}</b></div>
    </div>`;
  }
  if (label === 'Context BM25') {
    const chunks = data.chunks || [];
    if (!chunks.length) return `<div style="padding:12px;color:var(--muted)">No matching chunks for query <b>${esc(data.query || '')}</b>.</div>`;
    return `<div style="margin-bottom:8px;font-size:13px">${badgeHtml('PACKED', 'ok')} <b>${chunks.length}</b> chunks · ~${fmtNum(data.used_tokens || 0)} / ${fmtNum(data.budget_tokens || 0)} tokens</div>` +
      chunks.map(c => `<div style="padding:10px 12px;margin-bottom:8px;border:1px solid var(--border);border-radius:8px;background:#0b1220"><div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:6px"><span class="mono" style="color:var(--accent)">${esc(c.path)}</span><span style="color:var(--muted)">score ${esc(c.score)} · ~${esc(c.estimated_tokens)} tok</span></div><div style="font-size:12px;white-space:pre-wrap;color:#e2e8f0">${esc(c.text)}</div></div>`).join('');
  }
  return `<div class="mono">${esc(JSON.stringify(data, null, 2))}</div>`;
}
function showAiOut(label, data) {
  updateAiSummaryFromResult(label, data);
  const view = document.getElementById('ai-ops-view');
  if (view) view.innerHTML = renderAiStructured(label, data);
  const wrap = document.getElementById('ai-ops-raw-wrap');
  const el = document.getElementById('ai-ops-out');
  if (wrap) wrap.style.display = 'block';
  if (el) el.textContent = JSON.stringify(data, null, 2);
}
async function runAiGet(url, label, renderView = true) {
  if (renderView) {
    const view = document.getElementById('ai-ops-view');
    if (view) view.innerHTML = `<div style="padding:12px;color:var(--muted);font-size:13px">Running ${esc(label)}…</div>`;
  }
  try {
    const r = await fetch(url);
    const d = await r.json();
    if (renderView) showAiOut(label, d);
    else updateAiSummaryFromResult(label, d);
  } catch (e) {
    if (renderView) showAiOut(label, { ok: false, error: String(e) });
  }
}
async function runAllAiChecks() {
  await Promise.all([
    runAiGet('/api/ai/eval', 'Eval', false),
    runAiGet('/api/ai/drift', 'Drift', false),
    runAiGet('/api/ai/skill-audit', 'Skill Audit', false),
    runAiGet('/api/ai/handoffs', 'Handoffs', false),
    runAiGet('/api/ai/guard/verify', 'Guard Verify', false),
  ]);
  runAiGet('/api/ai/eval', 'Eval', true);
}
async function runAiPost(url, payload, label) {
  const view = document.getElementById('ai-ops-view');
  if (view) view.innerHTML = `<div style="padding:12px;color:var(--muted);font-size:13px">Running ${esc(label)}…</div>`;
  try {
    const r = await fetch(url, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload || {}) });
    showAiOut(label, await r.json());
  } catch (e) {
    showAiOut(label, { ok: false, error: String(e) });
  }
}
function runAiContext() {
  const q = (document.getElementById('ai-ctx-q').value || '').trim();
  if (!q) { showAiOut('Context BM25', { ok: false, error: 'Enter a query' }); return; }
  runAiGet(`/api/ai/context?q=${encodeURIComponent(q)}&budget=400`, 'Context BM25');
}
function runAiGuardCheck() {
  const cmd = (document.getElementById('ai-guard-cmd').value || '').trim();
  if (!cmd) { showAiOut('Guard Check', { ok: false, error: 'Enter a command' }); return; }
  runAiPost('/api/ai/guard/check', { cmd }, 'Guard Check');
}
renderAiSummary();
if (window.matchMedia('(max-width: 860px)').matches) {
  document.body.classList.add('sb-collapsed');
  document.getElementById('btn-sb').setAttribute('aria-expanded', 'false');
}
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


def _import_resource_mod(mod_name: str):
    """Import a HARNKIT resource module with strict priority order (never stale ai-kit legacy)."""
    here = Path(__file__).resolve().parent
    cands = (
        here,
        here.parent.parent / "harnkit" / "resources",
        Path.home() / ".agents" / "skills" / "harnkit" / "resources",
        Path.home() / ".agents" / "skills" / "ai-kit" / "resources",
    )
    chosen_dir: Path | None = None
    for cand in cands:
        if (cand / f"{mod_name}.py").is_file():
            chosen_dir = cand
            break
    if chosen_dir is not None:
        c_str = str(chosen_dir)
        if c_str in sys.path:
            sys.path.remove(c_str)
        sys.path.insert(0, c_str)
        old_mod = sys.modules.get(mod_name)
        if old_mod is not None:
            old_file = getattr(old_mod, "__file__", "") or ""
            if old_file and Path(old_file).resolve().parent != chosen_dir.resolve():
                del sys.modules[mod_name]
    return __import__(mod_name)


def handle_get(path: str, qs: dict[str, list[str]], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    target: Path = ctx["obs_target"]
    project_root = Path(ctx.get("project_root") or Path.cwd()).resolve()
    logs, fcount, tbytes = read_logs(target)
    if path == "/api/logs":
        f_script = (qs.get("script") or [""])[0].strip()
        f_project = (qs.get("project") or [""])[0].strip()
        f_status = (qs.get("status") or [""])[0].strip()
        out_logs = [
            item for item in logs
            if (not f_script or item.get("script") == f_script)
            and (not f_project or item.get("project") == f_project)
            and (not f_status or item.get("status") == f_status)
        ]
        return 200, {
            "log_target": str(target),
            "file_count": fcount,
            "total_bytes": tbytes,
            "total": len(out_logs),
            "logs": out_logs,
        }
    if path == "/api/telemetry":
        try:
            days = max(1, min(36500, int((qs.get("days") or ["30"])[0] or "30")))
        except (ValueError, OverflowError):
            return 400, {"ok": False, "error": "invalid days"}
        scope = ((qs.get("scope") or ["all"])[0] or "all").strip().lower()
        mode = ((qs.get("billing_mode") or [""])[0] or "").strip().lower() or None
        if mode and mode not in ("api", "subscription", "hybrid"):
            return 400, {"ok": False, "error": "invalid billing_mode"}
        proj_arg = project_root if scope == "project" else None
        try:
            transcript_telemetry = _import_resource_mod("transcript_telemetry")
            return 200, transcript_telemetry.collect_telemetry(
                days=days,
                project=proj_arg,
                billing_mode=mode,
            )
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/eval":
        try:
            agent_eval = _import_resource_mod("agent_eval")
            suite = agent_eval.default_suite(project_root)
            return 200, agent_eval.run_eval_suite(project_root, suite)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/drift":
        try:
            context_pack = _import_resource_mod("context_pack")
            return 200, context_pack.detect_drift(project_root)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/context":
        query = ((qs.get("q") or [""])[0] or "").strip()
        if not query:
            return 400, {"ok": False, "error": "missing query param 'q'"}
        try:
            budget = max(40, min(8000, int((qs.get("budget") or ["400"])[0] or "400")))
        except (ValueError, OverflowError):
            return 400, {"ok": False, "error": "invalid budget"}
        try:
            context_pack = _import_resource_mod("context_pack")
            return 200, context_pack.pack_context(project_root, query, budget_tokens=budget)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/skill-audit":
        try:
            skill_audit = _import_resource_mod("skill_audit")
            return 200, skill_audit.audit_project(project_root)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/handoffs":
        try:
            handoff = _import_resource_mod("handoff")
            return 200, {"ok": True, "handoffs": handoff.list_handoffs(project_root)}
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/guard/verify":
        try:
            runtime_guard = _import_resource_mod("runtime_guard")
            return 200, runtime_guard.verify_audit(project_root)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    return 404, {"error": "not found"}


def handle_post(path: str, body: dict[str, Any], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    target: Path = ctx["obs_target"]
    project_root = Path(ctx.get("project_root") or Path.cwd()).resolve()
    retention_days: int = int(ctx.get("retention_days", 7))
    if path == "/api/telemetry/update-pricing":
        try:
            transcript_telemetry = _import_resource_mod("transcript_telemetry")
            return 200, transcript_telemetry.refresh_pricing_cache()
        except Exception as exc:
            return 502, {"ok": False, "error": str(exc)}
    if path == "/api/ai/drift/fix":
        try:
            context_pack = _import_resource_mod("context_pack")
            return 200, context_pack.fix_drift(project_root)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/ai/guard/check":
        cmd = str(body.get("cmd") or "").strip()
        if not cmd:
            return 400, {"ok": False, "error": "missing 'cmd'"}
        try:
            runtime_guard = _import_resource_mod("runtime_guard")
            return 200, runtime_guard.evaluate_command(cmd, project=project_root)
        except Exception as exc:
            return 500, {"ok": False, "error": str(exc)}
    if path == "/api/delete":
        raw_keys = body.get("keys")
        if raw_keys is None:
            raw_keys = body.get("indices") or []
        if not isinstance(raw_keys, list):
            return 400, {"error": "keys must be a list"}
        keys = [str(k) for k in raw_keys]
        return 200, {"removed": delete_log_keys(target, keys)}
    if path == "/api/purge-old":
        raw_d = body.get("days", retention_days)
        if isinstance(raw_d, bool):
            return 400, {"error": "invalid days"}
        try:
            days = max(1, min(36500, int(raw_d)))
        except (TypeError, ValueError, OverflowError):
            return 400, {"error": "invalid days"}
        log_dir = target.parent if target.is_file() else target
        return 200, purge_old_logs(log_dir=log_dir, retention_days=days)
    if path == "/api/clear":
        for fpath in _list_log_files(target):
            fpath.write_text("", encoding="utf-8")
        return 200, {"cleared": True}
    return 404, {"error": "not found"}


def main() -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Observability domain module (serves via harnkit_ui.py).")
    parser.add_argument("--log-file", default="", help="Override NDJSON log file")
    parser.add_argument("--log-dir", default="", help="Override NDJSON log directory (default: ~/.ai-kit-logs)")
    parser.add_argument("--purge-days", type=int, default=-1, help="Purge daily log files older than N days and exit")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port")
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

    from harnkit_ui import main as ui_main  # noqa: WPS433
    ui_argv = ["--tab", "observability", "--port", str(args.port), "--retention-days", str(retention_days), "--lang", args.lang]
    if args.log_file:
        ui_argv.extend(["--log-file", args.log_file])
    if args.log_dir:
        ui_argv.extend(["--log-dir", args.log_dir])
    if args.no_browser:
        ui_argv.append("--no-browser")
    return ui_main(ui_argv)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
