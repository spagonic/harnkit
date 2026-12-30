#!/usr/bin/env python3
"""ltm_web.py — Zero-dependency Web UI for AI-KIT Local Long-Term Memory (LTM).

Serves an interactive HTML dashboard on http://127.0.0.1:<port> to:
  - Search, filter, and inspect checkpoints, open threads, sessions, and events
  - Select and delete unwanted/obsolete records (with auto-regenerate)
  - Detect duplicates, bloat, and divergent/conflicting checkpoints
  - Harmonize & compact LTM in one click (dry-run preview or apply)
  - Optionally export a self-contained read-only HTML snapshot (--export-html)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>HARNKIT LTM Explorer &amp; Harmonizer</title>
<style>
  :root {
    color-scheme: dark;
    accent-color: #38bdf8;
    scrollbar-color: #334155 #0b1220;
    --bg: #0f172a; --panel: #1e293b; --panel-2: #0b1220; --border: #334155;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --ok: #22c55e;
    --warn: #f59e0b; --danger: #ef4444;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); overflow-wrap: break-word; }
  header { position: sticky; top: 0; z-index: 20; padding: 12px clamp(12px, 3vw, 24px); border-bottom: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: 10px 12px; align-items: center; justify-content: space-between; background: var(--panel-2); }
  .hdr-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  header h1 { margin: 0; font-size: clamp(16px, 2.5vw, 18px); letter-spacing: .2px; text-wrap: balance; }
  .badge { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e293b; border: 1px solid var(--border); }
  .badge.ok { color: var(--ok); border-color: rgba(34,197,94,.4); }
  .badge.warn { color: var(--warn); border-color: rgba(245,158,11,.4); }
  .shell { display: flex; min-block-size: calc(100dvh - 60px); position: relative; }
  aside.sidebar { inline-size: min(270px, 85vw); flex-shrink: 0; position: sticky; inset-block-start: 60px; block-size: calc(100dvh - 60px); overflow-y: auto; background: #111a2e; border-inline-end: 1px solid var(--border); padding: 16px; display: flex; flex-direction: column; gap: 12px; transition: margin-inline-start .2s ease, transform .2s ease; }
  body.sb-collapsed aside.sidebar { margin-inline-start: -270px; }
  .sb-backdrop { display: none; position: fixed; inset: 0; z-index: 25; background: rgba(2,6,23,.6); }
  @media (prefers-reduced-motion: reduce) { aside.sidebar { transition: none; } }
  .f-group { display: flex; flex-direction: column; gap: 5px; }
  .f-group label { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); font-weight: 600; }
  .f-group input, .f-group select { inline-size: 100%; }
  main { flex: 1; min-inline-size: 0; padding: clamp(12px, 3vw, 20px); display: grid; gap: 14px; align-content: start; }
  .table-wrapper { overflow: auto; max-inline-size: 100%; max-block-size: 520px; border: 1px solid var(--border); border-radius: 8px; -webkit-overflow-scrolling: touch; container-type: inline-size; }
  thead { position: sticky; top: 0; z-index: 2; background: var(--panel); }
  @media (max-width: 860px) {
    aside.sidebar { position: fixed; inset-block: 0; inset-inline-start: 0; block-size: 100dvh; z-index: 30; margin-inline-start: 0; box-shadow: 4px 0 24px rgba(0,0,0,.5); transform: translateX(0); padding-top: max(16px, env(safe-area-inset-top, 0px)); }
    body.sb-collapsed aside.sidebar { margin-inline-start: 0; transform: translateX(-100%); pointer-events: none; }
    body:not(.sb-collapsed) .sb-backdrop { display: block; }
  }
  @media (pointer: coarse) {
    button, .tab, select, input[type="text"], input[type="number"] { min-block-size: 44px; }
    #btn-sb { min-inline-size: 44px; }
    input[type="text"], input[type="number"], select { font-size: 16px; }
  }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr)); gap: 10px; }
  .stat { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; min-width: 0; }
  .stat .label { font-size: 12px; color: var(--muted); }
  .stat .val { font-size: 22px; font-weight: 700; margin-top: 4px; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: clamp(12px, 2.5vw, 16px); min-width: 0; }
  .toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }
  input[type="text"], input[type="number"], select {
    background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 8px 12px; font-size: 14px;
  }
  .toolbar input[type="text"] { flex: 1 1 200px; min-width: 0; max-width: 100%; }
  .f-group input[type="text"] { flex: 0 0 auto; min-width: 0; max-width: 100%; }
  button:focus-visible, .tab:focus-visible, input:focus-visible, select:focus-visible, .table-wrapper:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  button {
    background: #0284c7; color: #fff; border: none; border-radius: 8px; padding: 8px 14px;
    font-size: 13px; font-weight: 600; cursor: pointer;
  }
  button.secondary { background: #334155; }
  button.warn { background: #d97706; }
  button.danger { background: #dc2626; }
  button:disabled { opacity: .45; cursor: not-allowed; }
  .tabs { display: flex; gap: 8px; flex-wrap: nowrap; overflow-x: auto; margin-bottom: 12px; padding-bottom: 2px; scrollbar-width: thin; }
  .tab { position: relative; flex: none; background: var(--panel-2); border: 1px solid var(--border); color: var(--muted); padding: 6px 12px; border-radius: 8px; cursor: pointer; font-size: 13px; white-space: nowrap; }
  .tab.active, .tab[aria-selected="true"] { color: #fff; border-color: var(--accent); background: rgba(56,189,248,.14); }
  .tab.active::after, .tab[aria-selected="true"]::after { content: ""; position: absolute; inset: auto 6px -1px; border-block-end: 2px solid var(--accent); }
  table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { position: sticky; top: 0; z-index: 2; background: var(--panel); color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; white-space: nowrap; }
  th.sortable { cursor: pointer; user-select: none; }
  th.sortable:hover { color: var(--text); }
  th.sortable.active { color: var(--accent); }
  .sort-ind { display: inline-block; margin-left: 5px; font-size: 10px; opacity: .55; }
  th.sortable.active .sort-ind { opacity: 1; }
  tr:hover td { background: rgba(255,255,255,.02); }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }
  .pill { display: inline-block; padding: 2px 7px; border-radius: 6px; background: var(--panel-2); border: 1px solid var(--border); font-size: 11px; margin: 2px 4px 2px 0; overflow-wrap: anywhere; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr)); gap: 14px; }
  pre { background: var(--panel-2); border: 1px solid var(--border); border-radius: 8px; padding: 12px; overflow: auto; max-height: 280px; font-size: 12px; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
  .msg { padding: 10px 12px; border-radius: 8px; background: rgba(56,189,248,.12); border: 1px solid rgba(56,189,248,.35); font-size: 13px; margin-bottom: 10px; display: none; }
  .msg.show { display: block; }
  .muted { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<header>
  <div class="hdr-left">
    <button class="secondary" id="btn-sb" onclick="const c=document.body.classList.toggle('sb-collapsed');this.setAttribute('aria-expanded',String(!c))" aria-expanded="true" aria-controls="sidebar" aria-label="Toggle filters">&#9776;</button>
    <div>
      <h1>HARNKIT LTM Explorer &amp; Harmonizer</h1>
      <div class="muted" id="projPath"></div>
    </div>
  </div>
  <div id="healthBadges"></div>
</header>
<div class="shell">
  <div class="sb-backdrop" onclick="document.body.classList.add('sb-collapsed');document.getElementById('btn-sb').setAttribute('aria-expanded','false')" aria-hidden="true"></div>
  <aside id="sidebar" class="sidebar" aria-label="Filters">
    <div class="f-group">
      <label for="searchBox">Search</label>
      <input type="text" id="searchBox" placeholder="Cerca per ID, summary, file, tag...">
    </div>
    <div class="f-group">
      <label for="projectFilter">Progetto</label>
      <select id="projectFilter"><option value="all">Tutti i progetti</option></select>
    </div>
    <div class="f-group">
      <label for="fileFilter">File / Path</label>
      <select id="fileFilter"><option value="all">Tutti i file</option></select>
    </div>
    <button class="secondary" onclick="document.getElementById('searchBox').value='';document.getElementById('projectFilter').value='all';document.getElementById('fileFilter').value='all';renderTable();">Reset filtri</button>
  </aside>
  <main>
  <section id="statusMsg" class="msg"></section>
  <section class="stats" id="statsBar"></section>

  <section class="card">
    <div class="tabs" id="storeTabs" role="tablist" aria-label="LTM stores">
      <button type="button" class="tab active" role="tab" aria-selected="true" tabindex="0" data-store="checkpoints">Checkpoints</button>
      <button type="button" class="tab" role="tab" aria-selected="false" tabindex="-1" data-store="threads">Open Threads</button>
      <button type="button" class="tab" role="tab" aria-selected="false" tabindex="-1" data-store="sessions">Sessions</button>
      <button type="button" class="tab" role="tab" aria-selected="false" tabindex="-1" data-store="events">Events</button>
    </div>
    <div class="toolbar">
      <button class="secondary" id="selectAllBtn">Seleziona filtrati</button>
      <button class="secondary" id="clearSelBtn">Deseleziona</button>
      <button class="danger" id="deleteBtn" disabled>Elimina selezionati (0)</button>
    </div>
    <div class="table-wrapper" tabindex="0" role="region" aria-label="LTM records">
      <table>
        <thead>
          <tr>
            <th style="width:32px;"></th>
            <th class="sortable" data-sort="id" onclick="toggleSort('id')">ID<span class="sort-ind">⇅</span></th>
            <th class="sortable active" data-sort="ts" onclick="toggleSort('ts')">Timestamp<span class="sort-ind">▼</span></th>
            <th class="sortable" data-sort="text" onclick="toggleSort('text')">Contenuto<span class="sort-ind">⇅</span></th>
            <th class="sortable" data-sort="files_count" onclick="toggleSort('files_count')">File / Dettagli<span class="sort-ind">⇅</span></th>
          </tr>
        </thead>
        <tbody id="recordsBody"></tbody>
      </table>
    </div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h3 style="margin-top:0;">Riarmonizzazione &amp; Conflitti</h3>
      <p class="muted">Rileva duplicati, checkpoint divergenti sugli stessi file e limita lo storico attivo per evitare sovraccarico di contesto.</p>
      <div class="toolbar">
        <label class="muted">Keep last: <input type="number" id="keepLast" value="20" min="1" max="200" style="width:76px;"></label>
        <label class="muted"><input type="checkbox" id="resolveThreads"> Chiudi thread &gt;14gg</label>
        <label class="muted"><input type="checkbox" id="compactEvents" checked> Compact events</label>
      </div>
      <div class="toolbar">
        <button class="secondary" id="previewHarmBtn">Anteprima (Dry Run)</button>
        <button class="warn" id="applyHarmBtn">Applica Riarmonizzazione</button>
      </div>
      <pre id="harmonizeOut">Caricamento analisi...</pre>
    </div>

    <div class="card">
      <h3 style="margin-top:0;">Contesto Attivo (<code>last-recall.md</code>)</h3>
      <p class="muted">Ciò che ogni agente AI carica automaticamente a inizio sessione.</p>
      <pre id="lastRecallPre"></pre>
    </div>
  </section>
  </main>
</div>

<script>
const STATIC_DATA = __STATIC_DATA__;
const LANG = __LANG_JSON__;
const LTM_I18N = LANG === 'it' ? {
  lblSearch: 'Ricerca', searchPh: 'Cerca per ID, riepilogo, file, tag...',
  lblProj: 'Progetto', allProj: 'Tutti i progetti',
  lblFile: 'File / Path', allFiles: 'Tutti i file', reset: 'Reset filtri',
  selFilt: 'Seleziona filtrati', clearSel: 'Deseleziona', delSel: n => `Elimina selezionati (${n})`,
  thId: 'ID', thTs: 'Data/Ora', thText: 'Contenuto', thFiles: 'File / Dettagli',
  harmTitle: 'Riarmonizzazione & Conflitti',
  harmDesc: 'Rileva duplicati, checkpoint divergenti sugli stessi file e limita lo storico attivo per evitare sovraccarico di contesto.',
  keepLast: 'Mantieni ultimi:', resolveThreads: 'Chiudi thread >14g', compactEvents: 'Compatta eventi',
  dryRun: 'Anteprima (Dry Run)', applyHarm: 'Applica Riarmonizzazione',
  ctxTitle: 'Contesto Attivo (last-recall.md)',
  ctxDesc: 'Ciò che ogni agente AI carica automaticamente a inizio sessione.',
  loading: 'Caricamento analisi...', conflicts: 'Conflitti rilevati',
} : {
  lblSearch: 'Search', searchPh: 'Search by ID, summary, file, tag...',
  lblProj: 'Project', allProj: 'All projects',
  lblFile: 'File / Path', allFiles: 'All files', reset: 'Reset filters',
  selFilt: 'Select filtered', clearSel: 'Clear', delSel: n => `Delete selected (${n})`,
  thId: 'ID', thTs: 'Timestamp', thText: 'Content', thFiles: 'Files / Details',
  harmTitle: 'Harmonize & Conflicts',
  harmDesc: 'Detects duplicates, divergent checkpoints on the same files, and caps active history to avoid context bloat.',
  keepLast: 'Keep last:', resolveThreads: 'Close threads >14d', compactEvents: 'Compact events',
  dryRun: 'Preview (Dry Run)', applyHarm: 'Apply Harmonize',
  ctxTitle: 'Active Context (last-recall.md)',
  ctxDesc: 'Automatically loaded by AI agents at session start.',
  loading: 'Loading analysis...', conflicts: 'Conflicts detected',
};
(function applyLtmI18n() {
  const s = document.querySelector('label[for="searchBox"]'); if (s) s.textContent = LTM_I18N.lblSearch;
  document.getElementById('searchBox').placeholder = LTM_I18N.searchPh;
  const lp = document.querySelector('label[for="projectFilter"]'); if (lp) lp.textContent = LTM_I18N.lblProj;
  const ap = document.querySelector('#projectFilter option[value="all"]'); if (ap) ap.textContent = LTM_I18N.allProj;
  const lf = document.querySelector('label[for="fileFilter"]'); if (lf) lf.textContent = LTM_I18N.lblFile;
  const af = document.querySelector('#fileFilter option[value="all"]'); if (af) af.textContent = LTM_I18N.allFiles;
  const rb = document.querySelector('aside button.secondary'); if (rb) rb.textContent = LTM_I18N.reset;
  document.getElementById('selectAllBtn').textContent = LTM_I18N.selFilt;
  document.getElementById('clearSelBtn').textContent = LTM_I18N.clearSel;
  document.getElementById('deleteBtn').textContent = LTM_I18N.delSel(0);
  const thMap = { id: LTM_I18N.thId, ts: LTM_I18N.thTs, text: LTM_I18N.thText, files_count: LTM_I18N.thFiles };
  Object.entries(thMap).forEach(([k, v]) => { const th = document.querySelector(`th.sortable[data-sort="${k}"]`); if (th && th.firstChild) th.firstChild.textContent = v; });
  const cards = document.querySelectorAll('.grid-2 .card');
  if (cards[0]) {
    cards[0].querySelector('h3').textContent = LTM_I18N.harmTitle;
    cards[0].querySelector('p.muted').textContent = LTM_I18N.harmDesc;
    const labels = cards[0].querySelectorAll('.toolbar label');
    if (labels[0] && labels[0].firstChild) labels[0].firstChild.textContent = LTM_I18N.keepLast + ' ';
    if (labels[1] && labels[1].lastChild) labels[1].lastChild.textContent = ' ' + LTM_I18N.resolveThreads;
    if (labels[2] && labels[2].lastChild) labels[2].lastChild.textContent = ' ' + LTM_I18N.compactEvents;
    document.getElementById('previewHarmBtn').textContent = LTM_I18N.dryRun;
    document.getElementById('applyHarmBtn').textContent = LTM_I18N.applyHarm;
    document.getElementById('harmonizeOut').textContent = LTM_I18N.loading;
  }
  if (cards[1]) {
    cards[1].querySelector('h3').textContent = LTM_I18N.ctxTitle;
    cards[1].querySelector('p.muted').textContent = LTM_I18N.ctxDesc;
  }
})();
let STATE = null;
let CURRENT_STORE = "checkpoints";
let SORT_KEY = "ts";
let SORT_DIR = "desc";
const SELECTED = new Set();

function toggleSort(key) {
  if (SORT_KEY === key) SORT_DIR = SORT_DIR === "asc" ? "desc" : "asc";
  else { SORT_KEY = key; SORT_DIR = (key === "ts" || key === "files_count") ? "desc" : "asc"; }
  renderTable();
}
function updateSortHeaders() {
  document.querySelectorAll("th.sortable[data-sort]").forEach(th => {
    const k = th.getAttribute("data-sort");
    const active = k === SORT_KEY;
    th.classList.toggle("active", active);
    th.setAttribute("aria-sort", active ? (SORT_DIR === "asc" ? "ascending" : "descending") : "none");
    const ind = th.querySelector(".sort-ind");
    if (ind) ind.textContent = active ? (SORT_DIR === "asc" ? "▲" : "▼") : "⇅";
  });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
}

function showMsg(text) {
  const el = document.getElementById("statusMsg");
  el.textContent = text;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 6000);
}

function recordId(store, r) {
  if (store === "threads") return r.thread_id || r.id || "";
  if (store === "sessions") return r.session_id || r.id || "";
  return r.id || "";
}

function populateFileFilter() {
  if (!STATE) return;
  const pSel = document.getElementById("projectFilter");
  const pPrev = pSel.value || "all";
  const list = STATE.stores[CURRENT_STORE] || [];
  const projs = Array.from(new Set([STATE.project_root, ...list.map(r => r.project).filter(Boolean)])).filter(Boolean).sort();
  pSel.innerHTML = `<option value="all">${esc(LTM_I18N.allProj)}</option>` + projs.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
  pSel.value = projs.includes(pPrev) ? pPrev : "all";

  const sel = document.getElementById("fileFilter");
  const prev = sel.value || "all";
  const files = Array.from(new Set(list.flatMap(r => r.changed_files || r.linked_files || []))).sort();
  sel.innerHTML = `<option value="all">${esc(LTM_I18N.allFiles)}</option>` + files.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join("");
  sel.value = files.includes(prev) ? prev : "all";
}

function filteredRecords() {
  if (!STATE) return [];
  const q = document.getElementById("searchBox").value.trim().toLowerCase();
  const pf = document.getElementById("projectFilter").value;
  const ff = document.getElementById("fileFilter").value;
  const list = STATE.stores[CURRENT_STORE] || [];
  const out = [...list].reverse().filter(r => {
    if (pf !== "all" && (r.project || STATE.project_root) !== pf) return false;
    if (ff !== "all") {
      const files = r.changed_files || r.linked_files || [];
      if (!files.includes(ff)) return false;
    }
    return !q || JSON.stringify(r).toLowerCase().includes(q);
  });
  const dir = SORT_DIR === "asc" ? 1 : -1;
  out.sort((a, b) => {
    if (SORT_KEY === "files_count") {
      const ac = (a.changed_files || a.linked_files || []).length;
      const bc = (b.changed_files || b.linked_files || []).length;
      return (ac - bc) * dir;
    }
    if (SORT_KEY === "id") {
      return String(recordId(CURRENT_STORE, a)).localeCompare(String(recordId(CURRENT_STORE, b)), undefined, { numeric: true, sensitivity: "base" }) * dir;
    }
    if (SORT_KEY === "text") {
      const at = String(a.summary || a.detail || a.action || "");
      const bt = String(b.summary || b.detail || b.action || "");
      return at.localeCompare(bt, undefined, { numeric: true, sensitivity: "base" }) * dir;
    }
    const ats = String(a.ts || a.ts_opened || a.ts_start || "");
    const bts = String(b.ts || b.ts_opened || b.ts_start || "");
    return ats.localeCompare(bts) * dir;
  });
  return out;
}

function renderStats() {
  const s = STATE.stores;
  const h = STATE.health || {};
  const sem = (h.semantic_coverage || {}).status || "unknown";
  document.getElementById("projPath").textContent = STATE.project_root + (STATIC_DATA ? " (snapshot statico read-only)" : "");
  document.getElementById("healthBadges").innerHTML =
    `<span class="badge ${h.overall === 'healthy' ? 'ok' : 'warn'}">overall: ${esc(h.overall || 'unknown')}</span> ` +
    `<span class="badge ${sem === 'pass' ? 'ok' : 'warn'}">semantic: ${esc(sem)}</span>`;
  document.getElementById("statsBar").innerHTML = [
    ["Checkpoints", s.checkpoints.length],
    ["Open Threads", s.threads.filter(t => t.status === "open").length + " / " + s.threads.length],
    ["Sessions", s.sessions.length],
    ["Events", s.events.length],
    [LTM_I18N.conflicts, (STATE.harmonize_preview.conflicts || []).length],
  ].map(([k, v]) => `<div class="stat"><div class="label">${esc(k)}</div><div class="val">${esc(v)}</div></div>`).join("");
  document.getElementById("lastRecallPre").textContent = STATE.last_recall || "(vuoto)";
  document.getElementById("harmonizeOut").textContent = JSON.stringify(STATE.harmonize_preview, null, 2);
  populateFileFilter();
}

function renderTable() {
  updateSortHeaders();
  const rows = filteredRecords();
  const tbody = document.getElementById("recordsBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">Nessun record trovato.</td></tr>`;
    updateDeleteBtn();
    return;
  }
  tbody.innerHTML = rows.map(r => {
    const id = recordId(CURRENT_STORE, r);
    const ts = r.ts || r.ts_opened || r.ts_start || "";
    const text = r.summary || r.detail || r.action || JSON.stringify(r);
    const files = (r.changed_files || r.linked_files || []).map(f => `<span class="pill mono">${esc(f)}</span>`).join("");
    const extra = r.status ? `<span class="pill">${esc(r.status)}</span>` : "";
    const checked = SELECTED.has(id) ? "checked" : "";
    const disabled = STATIC_DATA ? "disabled" : "";
    return `<tr>
      <td><input type="checkbox" class="rowChk" data-id="${esc(id)}" ${checked} ${disabled}></td>
      <td class="mono">${esc(id)}</td>
      <td class="mono muted">${esc(ts)}</td>
      <td>${esc(text)}</td>
      <td>${extra}${files}</td>
    </tr>`;
  }).join("");
  document.querySelectorAll(".rowChk").forEach(cb => {
    cb.addEventListener("change", e => {
      const id = e.target.dataset.id;
      if (e.target.checked) SELECTED.add(id); else SELECTED.delete(id);
      updateDeleteBtn();
    });
  });
  updateDeleteBtn();
}

function updateDeleteBtn() {
  const btn = document.getElementById("deleteBtn");
  btn.textContent = LTM_I18N.delSel(SELECTED.size);
  btn.disabled = Boolean(STATIC_DATA) || SELECTED.size === 0;
}

async function loadState() {
  if (STATIC_DATA) {
    STATE = STATIC_DATA;
    document.getElementById("previewHarmBtn").disabled = true;
    document.getElementById("applyHarmBtn").disabled = true;
  } else {
    const res = await fetch("/api/state");
    STATE = await res.json();
  }
  renderStats();
  renderTable();
}

async function postJson(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  });
  return await res.json();
}

const storeTabBtns = Array.from(document.querySelectorAll(".tab"));
function activateStoreTab(btn, focusTab = false) {
  storeTabBtns.forEach(b => {
    const active = b === btn;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
    b.tabIndex = active ? 0 : -1;
  });
  if (focusTab) btn.focus();
  btn.scrollIntoView({ block: "nearest", inline: "nearest" });
  CURRENT_STORE = btn.dataset.store;
  SELECTED.clear();
  renderTable();
}
storeTabBtns.forEach((btn, idx) => {
  btn.addEventListener("click", () => activateStoreTab(btn));
  btn.addEventListener("keydown", e => {
    let next = idx;
    if (e.key === "ArrowRight") next = (idx + 1) % storeTabBtns.length;
    else if (e.key === "ArrowLeft") next = (idx - 1 + storeTabBtns.length) % storeTabBtns.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = storeTabBtns.length - 1;
    else return;
    e.preventDefault();
    activateStoreTab(storeTabBtns[next], true);
  });
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && window.matchMedia("(max-width: 860px)").matches && !document.body.classList.contains("sb-collapsed")) {
    document.body.classList.add("sb-collapsed");
    document.getElementById("btn-sb").setAttribute("aria-expanded", "false");
  }
});

document.getElementById("searchBox").addEventListener("input", renderTable);

document.getElementById("selectAllBtn").addEventListener("click", () => {
  filteredRecords().forEach(r => {
    const id = recordId(CURRENT_STORE, r);
    if (id) SELECTED.add(id);
  });
  renderTable();
});

document.getElementById("clearSelBtn").addEventListener("click", () => {
  SELECTED.clear();
  renderTable();
});

document.getElementById("deleteBtn").addEventListener("click", async () => {
  if (!SELECTED.size) return;
  if (!confirm(`Eliminare ${SELECTED.size} record da "${CURRENT_STORE}" e rigenerare il runtime?`)) return;
  const resp = await postJson("/api/delete", {store: CURRENT_STORE, ids: [...SELECTED]});
  SELECTED.clear();
  showMsg("Eliminati: " + JSON.stringify(resp.deleted || resp));
  await loadState();
});

async function runHarmonize(confirmApply) {
  const payload = {
    keep_last: parseInt(document.getElementById("keepLast").value || "20", 10),
    resolve_threads: document.getElementById("resolveThreads").checked,
    compact: document.getElementById("compactEvents").checked,
    confirm: confirmApply,
  };
  if (confirmApply && !confirm("Applicare riarmonizzazione su LTM e rigenerare il runtime?")) return;
  const resp = await postJson("/api/harmonize", payload);
  document.getElementById("harmonizeOut").textContent = JSON.stringify(resp, null, 2);
  if (confirmApply) {
    showMsg("Riarmonizzazione completata.");
    await loadState();
  }
}

document.getElementById("projectFilter").addEventListener("change", renderTable);
document.getElementById("fileFilter").addEventListener("change", renderTable);
document.getElementById("previewHarmBtn").addEventListener("click", () => runHarmonize(false));
document.getElementById("applyHarmBtn").addEventListener("click", () => runHarmonize(true));

if (window.matchMedia('(max-width: 860px)').matches) {
  document.body.classList.add('sb-collapsed');
  document.getElementById('btn-sb').setAttribute('aria-expanded', 'false');
}
loadState();
</script>
</body>
</html>
"""


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return items


def _ltm_dir(project_root: Path) -> Path:
    hk_ltm = project_root / ".harnkit" / "ltm"
    if (hk_ltm / "bin" / "ltm.py").is_file():
        return hk_ltm
    if (project_root / "ltm" / "bin" / "ltm.py").is_file():
        return project_root / "ltm"
    return hk_ltm if hk_ltm.is_dir() else project_root / "ltm"


def run_ltm(project_root: Path, *args: str) -> dict[str, Any]:
    ltm_py = _ltm_dir(project_root) / "bin" / "ltm.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(ltm_py), *args],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"rc": 124, "error": "ltm.py timed out after 30s"}
    out = proc.stdout.strip() or proc.stderr.strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                pass
    return {"rc": proc.returncode, "output": out}


def collect_state(project_root: Path) -> dict[str, Any]:
    ltm_root = _ltm_dir(project_root)
    store = ltm_root / "store"
    runtime = ltm_root / "runtime"
    harm = run_ltm(project_root, "harmonize", "--dry-run")
    health = run_ltm(project_root, "health")
    last_recall = (runtime / "last-recall.md").read_text(encoding="utf-8", errors="replace") if (runtime / "last-recall.md").is_file() else ""
    return {
        "project_root": str(project_root),
        "stores": {
            "checkpoints": read_jsonl(store / "checkpoints.jsonl"),
            "threads": read_jsonl(store / "open_threads.jsonl"),
            "sessions": read_jsonl(store / "sessions.jsonl"),
            "events": read_jsonl(store / "events.jsonl"),
        },
        "health": health,
        "harmonize_preview": harm.get("plan", harm),
        "last_recall": last_recall,
    }


def render_html(static_data: dict[str, Any] | None = None, lang: str = "en") -> str:
    payload = (
        json.dumps(static_data, ensure_ascii=False).replace("</", "<\\/")
        if static_data is not None
        else "null"
    )
    eff_lang = lang if lang in ("en", "it") else "en"
    return (
        HTML_TEMPLATE
        .replace("__STATIC_DATA__", payload)
        .replace("__LANG_JSON__", json.dumps(eff_lang))
    )


def handle_get(path: str, qs: dict[str, list[str]], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    del qs
    if path == "/api/state":
        return 200, collect_state(ctx["project_root"])
    return 404, {"error": "not found"}


def handle_post(path: str, body: dict[str, Any], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    project_root: Path = ctx["project_root"]
    if path == "/api/delete":
        store = str(body.get("store", "checkpoints"))
        if store not in {"checkpoints", "threads", "sessions", "events"}:
            return 400, {"error": "invalid store"}
        raw_ids = body.get("ids")
        if not isinstance(raw_ids, list):
            return 400, {"error": "ids must be a list"}
        ids = [str(i).strip() for i in raw_ids if str(i).strip()]
        if not ids:
            return 400, {"error": "no ids provided"}
        if any(i.startswith("-") for i in ids):
            return 400, {"error": "invalid id"}
        return 200, run_ltm(project_root, "delete", "--store", store, "--ids", *ids, "--confirm")
    if path == "/api/harmonize":
        try:
            keep_last = max(0, int(body.get("keep_last", 20)))
        except (TypeError, ValueError):
            return 400, {"error": "invalid keep_last"}
        cmd = ["harmonize", "--keep-last", str(keep_last)]
        if body.get("resolve_threads"):
            cmd.append("--resolve-threads")
        if body.get("compact"):
            cmd.append("--compact")
        if body.get("confirm"):
            cmd.append("--confirm")
        else:
            cmd.append("--dry-run")
        return 200, run_ltm(project_root, *cmd)
    return 404, {"error": "not found"}


def resolve_project(explicit: str) -> Path:
    if explicit.strip():
        return Path(explicit).expanduser().resolve()
    here = Path(__file__).resolve()
    if here.parent.name == "bin" and here.parent.parent.name == "ltm":
        if here.parent.parent.parent.name == ".harnkit":
            return here.parent.parent.parent.parent.resolve()
        return here.parent.parent.parent.resolve()
    return Path.cwd().resolve()


def main() -> int:
    parser = argparse.ArgumentParser(description="Web UI & Harmonizer for AI-KIT LTM.")
    parser.add_argument("--project", default="", help="Project root containing ltm/ (default: auto-detected)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--export-html", default="", help="Write standalone read-only HTML snapshot and exit")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="UI language")
    args = parser.parse_args()

    project_root = resolve_project(args.project)
    if not (_ltm_dir(project_root) / "bin" / "ltm.py").is_file():
        print(f"Error: .harnkit/ltm/bin/ltm.py (or ltm/bin/ltm.py) not found in {project_root}", file=sys.stderr)
        return 1

    if args.export_html.strip():
        out_path = Path(args.export_html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        state = collect_state(project_root)
        state["lang"] = args.lang
        out_path.write_text(render_html(state), encoding="utf-8")
        print(json.dumps({"exported": str(out_path)}))
        return 0

    from harnkit_ui import main as ui_main  # noqa: WPS433
    ui_argv = ["--project", str(project_root), "--tab", "ltm", "--port", str(args.port), "--lang", args.lang]
    if args.no_browser:
        ui_argv.append("--no-browser")
    return ui_main(ui_argv)


if __name__ == "__main__":
    try:
        _p = Path(__file__).resolve()
        for _cand in (_p.parent, _p.parent.parent.parent / "scripts"):
            if (_cand / "ai_kit_log.py").is_file() and str(_cand) not in sys.path:
                sys.path.insert(0, str(_cand))
                break
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("ltm_web.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
