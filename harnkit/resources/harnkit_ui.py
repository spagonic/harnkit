#!/usr/bin/env python3
"""HARNKIT Unified Local Web UI Server (single HTTP server, tabbed shell).

Centralizes local security enforcement (loopback-only bind, Host/Origin/Referer
validation, Content-Type enforcement, body cap, security headers) and mounts
domain panels dynamically:
  - /panel/ltm           -> /api/ltm/*           (ltm_web.py)
  - /panel/backup        -> /api/backup/*        (backup_web.py)
  - /panel/observability -> /api/observability/* (observability_web.py)
  - /panel/team          -> /api/team/*          (team_web.py, optional)

Zero third-party dependencies (100% Python stdlib).
"""
from __future__ import annotations

import argparse
import html
import importlib.util
import json
import locale
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BODY_BYTES = 2 * 1024 * 1024
VALID_TABS = ("overview", "ltm", "backup", "observability", "team")

SHELL_CSS = r"""
  @media (prefers-reduced-motion: no-preference) {
    @view-transition { navigation: auto; }
  }
  :root {
    color-scheme: dark;
    accent-color: #38bdf8;
    scrollbar-color: #334155 #0b1220;
    --hk-bg: #0b1220; --hk-surface: #111a2e; --hk-panel: #1e293b;
    --hk-border: #24324d; --hk-border-strong: #334155;
    --hk-text: #e2e8f0; --hk-muted: #94a3b8; --hk-accent: #38bdf8;
    --hk-on-accent: #0b1220;
    --hk-ok: #22c55e; --hk-warn: #f59e0b; --hk-err: #ef4444;
    --hk-radius-ctrl: 6px; --hk-radius-panel: 8px; --hk-radius-card: 12px; --hk-radius-pill: 999px;
    --hk-ease: 120ms ease-out;
    /* Shared tokens mirrored into all MPA panels */
    --bg: #0b1220; --panel: #111a2e; --panel-2: #0f172a; --border: #24324d;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8;
    --ok: #22c55e; --warn: #f59e0b; --err: #ef4444; --danger: #ef4444;
  }
  @supports not (scrollbar-color: auto) {
    ::-webkit-scrollbar { width: 10px; height: 10px; }
    ::-webkit-scrollbar-thumb { background: #334155; border-radius: 999px; }
    ::-webkit-scrollbar-track { background: #0b1220; }
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; min-height: 100dvh; max-width: 100%; overflow-x: clip;
    background: var(--hk-bg);
    color: var(--hk-text);
    font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    overflow-wrap: break-word;
    -webkit-font-smoothing: antialiased;
  }
  /* Unified single-header shell (Stitch DESIGN.md) */
  header.hk-shell-header {
    position: sticky; top: 0; z-index: 40;
    width: 100%; max-width: 100%;
    display: flex; align-items: center; gap: 10px 16px; flex-wrap: wrap;
    min-height: 54px;
    padding: max(8px, env(safe-area-inset-top, 0px)) max(16px, env(safe-area-inset-right, 0px)) 8px max(16px, env(safe-area-inset-left, 0px));
    background: var(--hk-surface);
    border-bottom: 1px solid var(--hk-border);
    box-shadow: 0 1px 0 rgba(255, 255, 255, 0.03), 0 8px 24px rgba(2, 6, 23, 0.35);
    view-transition-name: hk-shell-header;
  }
  header.hk-shell-header .hk-brand {
    display: inline-flex; align-items: center; gap: 8px;
    font-size: 15px; font-weight: 700; letter-spacing: .02em;
    color: #f8fafc; white-space: nowrap; text-decoration: none;
  }
  header.hk-shell-header .hk-brand::before {
    content: ""; width: 8px; height: 8px; border-radius: 999px;
    background: var(--hk-accent); box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.2);
  }
  header.hk-shell-header .hk-ver {
    font-size: 12px; font-weight: 600; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    color: var(--hk-accent); background: rgba(56, 189, 248, .12);
    border: 1px solid rgba(56, 189, 248, .35);
    padding: 2px 8px; border-radius: var(--hk-radius-pill); white-space: nowrap;
  }
  header.hk-shell-header .hk-proj {
    color: var(--hk-muted); font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px; min-width: 0;
    padding: 2px 8px; background: rgba(15, 23, 42, 0.7); border: 1px solid var(--hk-border); border-radius: var(--hk-radius-ctrl);
  }
  header.hk-shell-header .hk-proj-select {
    color: #e2e8f0; font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    max-width: 260px; min-width: 140px; height: 32px; padding: 4px 10px;
    background: #0f172a; border: 1px solid var(--hk-border-strong); border-radius: var(--hk-radius-ctrl);
    cursor: pointer;
  }
  header.hk-shell-header .hk-proj-select:focus-visible { outline: 2px solid var(--hk-accent); outline-offset: 2px; }
  .hk-reg-section { margin-top: 28px; padding-top: 20px; border-top: 1px solid var(--hk-border); }
  .hk-reg-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
  .hk-reg-head h2 { margin: 0; font-size: 16px; font-weight: 600; color: #f8fafc; }
  .hk-reg-search {
    min-height: 36px; width: min(320px, 100%); padding: 6px 12px;
    background: #0f172a; color: var(--hk-text);
    border: 1px solid var(--hk-border-strong); border-radius: var(--hk-radius-ctrl); font-size: 13px;
  }
  .hk-reg-search:focus-visible { outline: 2px solid var(--hk-accent); outline-offset: 2px; }
  .hk-reg-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 260px), 1fr)); gap: 12px; }
  .hk-reg-card {
    background: var(--hk-surface); border: 1px solid var(--hk-border); border-radius: var(--hk-radius-panel);
    padding: 14px; display: flex; flex-direction: column; gap: 6px; text-align: left; cursor: pointer;
    color: var(--hk-text); transition: border-color var(--hk-ease), background-color var(--hk-ease);
  }
  .hk-reg-card:hover { border-color: var(--hk-accent); background: #162036; }
  .hk-reg-card.active { border-color: var(--hk-accent); background: rgba(56, 189, 248, 0.08); }
  .hk-reg-card .rc-name { font-size: 14px; font-weight: 600; color: #f8fafc; }
  .hk-reg-card .rc-path { font-size: 12px; color: var(--hk-muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; overflow-wrap: anywhere; }
  .hk-reg-card .rc-pills { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
  .hk-reg-metrics {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px;
    margin-top: 6px; padding-top: 8px; border-top: 1px solid var(--hk-border);
  }
  .hk-rm { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .hk-rm .rm-lbl { font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; color: var(--hk-muted); }
  .hk-rm .rm-val { font-size: 13px; font-weight: 600; color: #f8fafc; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .hk-rm .rm-val .rm-u { font-size: 11px; font-weight: 400; color: var(--hk-muted); margin-left: 2px; }
  .hk-rm .rm-val.warn { color: #fbbf24; }
  .hk-rm .rm-val.muted { color: var(--hk-muted); font-weight: 400; }
  nav.hk-nav { display: flex; gap: 4px; margin-left: auto; flex-wrap: nowrap; overflow-x: auto; min-width: 0; scrollbar-width: thin; }
  nav.hk-nav a {
    position: relative; display: inline-flex; align-items: center;
    background: transparent; color: var(--hk-muted); border: 1px solid transparent;
    padding: 7px 11px; border-radius: var(--hk-radius-panel); text-decoration: none;
    font-weight: 500; font-size: 13px; white-space: nowrap; flex-shrink: 0;
    transition: color var(--hk-ease), background-color var(--hk-ease), border-color var(--hk-ease);
  }
  nav.hk-nav a:hover { color: #f8fafc; background: rgba(30, 41, 59, 0.65); border-color: var(--hk-border); }
  nav.hk-nav a:focus-visible, .open-btn:focus-visible { outline: 2px solid var(--hk-accent); outline-offset: 2px; }
  nav.hk-nav a.active {
    background: rgba(56, 189, 248, .12); color: #7dd3fc; font-weight: 600;
    border-color: rgba(56, 189, 248, .35);
  }
  nav.hk-nav a.active::after {
    content: ""; position: absolute; inset: auto 10px -1px;
    border-block-end: 2px solid var(--hk-accent); border-radius: 2px;
  }
  nav.hk-nav a[aria-disabled="true"] { opacity: .4; pointer-events: none; }

  /* Overview page */
  #overview-pane { padding: clamp(16px, 3vw, 28px); max-width: 1200px; margin: 0 auto; }
  #overview-pane h1 { margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -.01em; color: #f8fafc; text-wrap: balance; }
  #ov-sub { margin: 6px 0 0; font-size: 13px; color: var(--hk-muted); }
  .hk-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 16px; margin-top: 20px; }
  .hk-card {
    background: var(--hk-surface); border: 1px solid var(--hk-border); border-radius: var(--hk-radius-card);
    padding: 20px; display: flex; flex-direction: column; gap: 10px; min-width: 0;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04), 0 6px 18px rgba(2, 6, 23, 0.28);
    transition: border-color var(--hk-ease), transform var(--hk-ease), box-shadow var(--hk-ease);
  }
  .hk-card:hover { border-color: var(--hk-border-strong); box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06), 0 10px 26px rgba(2, 6, 23, 0.42); }
  .hk-card h2 { margin: 0; font-size: 13px; color: var(--hk-muted); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; text-wrap: balance; }
  .hk-metric { display: flex; align-items: baseline; gap: 6px; font-size: 32px; font-weight: 600; line-height: 1.1; letter-spacing: -.02em; color: #f8fafc; font-variant-numeric: tabular-nums; flex-wrap: wrap; }
  .hk-metric .hk-unit { font-size: 13px; font-weight: 500; letter-spacing: 0; color: var(--hk-muted); }
  .hk-sub { font-size: 12px; color: var(--hk-muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; overflow-wrap: anywhere; }
  .hk-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 10px; border-radius: var(--hk-radius-pill);
    font-size: 12px; font-weight: 600; width: fit-content; border: 1px solid transparent;
  }
  .hk-pill::before { content: ""; width: 6px; height: 6px; border-radius: 999px; background: currentColor; }
  .hk-pill.ok { background: rgba(34, 197, 94, .14); color: #4ade80; border-color: rgba(34, 197, 94, .3); }
  .hk-pill.warn { background: rgba(245, 158, 11, .14); color: #fbbf24; border-color: rgba(245, 158, 11, .3); }
  .hk-pill.off { background: rgba(148, 163, 184, .14); color: var(--hk-muted); border-color: var(--hk-border); }
  .open-btn {
    margin-top: auto; display: inline-flex; align-items: center; justify-content: center;
    min-height: 36px; padding: 8px 14px;
    background: var(--hk-panel); color: #e2e8f0; text-decoration: none;
    border: 1px solid var(--hk-border-strong); border-radius: var(--hk-radius-ctrl);
    cursor: pointer; font-weight: 500; font-size: 13px;
    transition: background-color var(--hk-ease), border-color var(--hk-ease), color var(--hk-ease);
  }
  .open-btn:hover { background: rgba(56, 189, 248, .14); border-color: var(--hk-accent); color: #7dd3fc; }
  .open-btn[aria-disabled="true"] { opacity: .4; pointer-events: none; }

  /* Embedded MPA panel unification (Stitch DESIGN.md across LTM, Backup, Observability, Team) */
  .hk-subbar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px;
    padding: 8px clamp(12px, 2vw, 20px); min-height: 46px;
    background: rgba(15, 23, 42, 0.85); border-bottom: 1px solid var(--hk-border);
  }
  .hk-subbar .hdr-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .hk-subbar .meta, .hk-subbar #projPath { font-size: 12px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color: var(--hk-muted); }
  .hk-subbar .stats { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 13px; color: var(--hk-muted); }
  .hk-subbar .stats b { color: #f8fafc; font-weight: 600; font-variant-numeric: tabular-nums; }
  .hk-panel-body { display: flex; flex-direction: column; min-height: calc(100dvh - 54px); width: 100%; max-width: 100%; min-width: 0; background: var(--hk-bg); }
  .hk-panel-body .shell, .hk-panel-body .layout, .hk-panel-body main { min-width: 0; max-width: 100%; }
  /* Top bar is the single source of truth for project switching — hide duplicate inner selectors */
  .hk-panel-body .f-group:has(#projectFilter),
  .hk-panel-body #projectFilter,
  .hk-panel-body #tel-scope { display: none; }
  .hk-subbar { width: 100%; max-width: 100%; min-width: 0; }
  .hk-panel-body .table-wrapper { min-width: 0; max-width: 100%; }
  .hk-panel-body aside.sidebar {
    inline-size: min(260px, 85vw);
    inset-block-start: 54px; block-size: calc(100dvh - 54px);
    background: var(--hk-surface); border-inline-end: 1px solid var(--hk-border);
    padding: 16px; gap: 14px;
  }
  .hk-panel-body .f-group label { font-size: 12px; letter-spacing: .05em; color: var(--hk-muted); font-weight: 600; }
  .hk-panel-body input[type="text"],
  .hk-panel-body input[type="number"],
  .hk-panel-body select {
    min-height: 38px; padding: 7px 12px;
    background: #0f172a; color: var(--hk-text);
    border: 1px solid var(--hk-border-strong); border-radius: var(--hk-radius-ctrl);
    font-size: 13px;
    transition: border-color var(--hk-ease), box-shadow var(--hk-ease);
  }
  .hk-panel-body input:focus-visible,
  .hk-panel-body select:focus-visible {
    outline: none; border-color: var(--hk-accent);
    box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.18);
  }
  .hk-panel-body button {
    min-height: 36px; border-radius: var(--hk-radius-ctrl);
    font-size: 13px; font-weight: 500;
    transition: background-color var(--hk-ease), border-color var(--hk-ease), color var(--hk-ease);
  }
  .hk-panel-body button.primary { background: var(--hk-accent); border-color: var(--hk-accent); color: var(--hk-on-accent); font-weight: 600; }
  .hk-panel-body button.primary:hover { background: #7dd3fc; border-color: #7dd3fc; }
  .hk-panel-body .card,
  .hk-panel-body .stat,
  .hk-panel-body .tel-panel {
    background: var(--hk-surface); border: 1px solid var(--hk-border);
    border-radius: var(--hk-radius-card);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
  }
  .hk-panel-body .stat .val,
  .hk-panel-body .tel-kpi b { font-size: 22px; font-weight: 600; color: #f8fafc; font-variant-numeric: tabular-nums; }
  .hk-panel-body .tel-kpi,
  .hk-panel-body .tel-chart { background: #0f172a; border: 1px solid var(--hk-border); border-radius: var(--hk-radius-panel); }
  .hk-panel-body .table-wrapper {
    background: var(--hk-surface); border: 1px solid var(--hk-border);
    border-radius: var(--hk-radius-panel);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.03);
  }
  .hk-panel-body table { background: transparent; font-size: 13px; }
  .hk-panel-body th {
    background: var(--hk-panel); color: var(--hk-muted);
    font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em;
    border-bottom: 1px solid var(--hk-border-strong); padding: 10px 12px;
  }
  .hk-panel-body td { border-bottom: 1px solid var(--hk-border); padding: 10px 12px; }
  .hk-panel-body #recordsBody td:nth-child(2), .hk-panel-body #recordsBody td:nth-child(3) { white-space: nowrap; }
  .hk-panel-body tr:hover td { background: rgba(56, 189, 248, 0.05); }
  .hk-panel-body .badge,
  .hk-panel-body .pill { font-size: 12px; border-radius: var(--hk-radius-pill); }

  @media (max-width: 720px) {
    header.hk-shell-header { gap: 8px 10px; padding-bottom: 8px; }
    header.hk-shell-header .hk-proj { order: 3; flex: 1 0 100%; max-width: 100%; }
    nav.hk-nav { order: 4; flex: 1 0 100%; margin-left: 0; padding-bottom: 2px; }
  }
  @media (pointer: coarse) {
    nav.hk-nav a, .open-btn, .hk-panel-body button, .hk-panel-body select, .hk-panel-body input[type="text"], .hk-panel-body input[type="number"] {
      min-block-size: 44px; min-inline-size: 44px;
    }
  }
  .spinner {
    width: 16px; height: 16px; border: 2px solid rgba(56, 189, 248, .2);
    border-top-color: var(--hk-accent); border-radius: 50%;
    animation: hk-spin .8s linear infinite; flex-shrink: 0;
  }
  @keyframes hk-spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) {
    .spinner { animation: none; }
    .hk-card, nav.hk-nav a, .open-btn, .hk-panel-body button, .hk-panel-body input, .hk-panel-body select { transition: none; }
  }
  .ov-loading { display: flex; align-items: center; gap: 10px; color: var(--hk-muted); font-size: 13px; padding: 18px 0; grid-column: 1 / -1; }
"""

SHELL_TEMPLATE = r"""<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>HARNKIT Console</title>
<style>__SHELL_CSS__</style>
</head>
<body>
__SHELL_HEADER__
<main id="overview-pane">
  <h1 id="ov-title">System Overview</h1>
  <p class="hk-sub" id="ov-sub"></p>
  <div class="hk-grid" id="ov-grid"></div>
  <section class="hk-reg-section" id="reg-section" aria-label="Registered projects">
    <div class="hk-reg-head">
      <h2 id="reg-title">Registered Projects</h2>
      <input type="search" id="reg-search" class="hk-reg-search" placeholder="Search projects..." aria-label="Search registered projects">
    </div>
    <div class="hk-reg-grid" id="reg-grid"></div>
  </section>
</main>
<script>
const LANG = __LANG_JSON__;
const STATIC_OV = __STATIC_OV__;
const T = LANG === 'it' ? {
  title: 'Panoramica Sistema', sub: 'Server locale unificato su 127.0.0.1',
  open: 'Apri pannello', unavail: 'Non disponibile', ready: 'Attivo',
  ltm: 'Memoria Locale (LTM)', backup: 'Backup', obs: 'Observability & Log', team: 'Team Docs (Git)',
  loadingOverview: 'Caricamento panoramica…',
  uChk: 'checkpoint', uBk: 'backup', uEv: 'eventi', uDoc: 'doc',
  regTitle: 'Progetti registrati', regSearch: 'Cerca progetto per nome o path…',
  regEmpty: 'Nessun progetto trovato.', regActive: 'attivo',
} : {
  title: 'System Overview', sub: 'Unified local server bound to 127.0.0.1',
  open: 'Open panel', unavail: 'Unavailable', ready: 'Ready',
  ltm: 'Local Memory (LTM)', backup: 'Backups', obs: 'Observability & Logs', team: 'Team Docs (Git)',
  loadingOverview: 'Loading overview…',
  uChk: 'checkpoints', uBk: 'backups', uEv: 'events', uDoc: 'docs',
  regTitle: 'Registered Projects', regSearch: 'Search project by name or path…',
  regEmpty: 'No matching projects.', regActive: 'active',
};
document.getElementById('ov-title').textContent = T.title;
document.getElementById('ov-sub').textContent = T.sub;
document.getElementById('reg-title').textContent = T.regTitle;
document.getElementById('reg-search').placeholder = T.regSearch;
let REG_DATA = { active: '', projects: [] };

function makeCard(title, metric, unit, sub, statusCls, statusTxt, tabKey, disabled) {
  const card = document.createElement('div');
  card.className = 'hk-card';
  const h = document.createElement('h2'); h.textContent = title;
  const pill = document.createElement('span'); pill.className = 'hk-pill ' + statusCls; pill.textContent = statusTxt;
  const m = document.createElement('div'); m.className = 'hk-metric';
  m.append(document.createTextNode(metric));
  if (unit && metric !== '—') {
    const u = document.createElement('span'); u.className = 'hk-unit'; u.textContent = unit;
    m.append(u);
  }
  const s = document.createElement('div'); s.className = 'hk-sub'; s.textContent = sub;
  const link = document.createElement('a'); link.className = 'open-btn'; link.textContent = T.open;
  link.href = '/' + encodeURIComponent(tabKey);
  if (disabled) link.setAttribute('aria-disabled', 'true');
  card.append(h, pill, m, s, link);
  return card;
}

function renderOverview(data) {
  const grid = document.getElementById('ov-grid');
  grid.replaceChildren();
  const ltm = data.ltm || {};
  const bk = data.backup || {};
  const ob = data.observability || {};
  const tm = data.team || {};
  grid.append(
    makeCard(T.ltm, String(ltm.checkpoints ?? '—'), T.uChk, ltm.detail || '', ltm.available ? (ltm.health === 'healthy' ? 'ok' : 'warn') : 'off', ltm.available ? (ltm.health || T.ready) : T.unavail, 'ltm', !ltm.available),
    makeCard(T.backup, String(bk.count ?? '—'), T.uBk, bk.detail || '', bk.available ? 'ok' : 'off', bk.available ? T.ready : T.unavail, 'backup', !bk.available),
    makeCard(T.obs, String(ob.events ?? '—'), T.uEv, ob.detail || '', ob.available ? ((ob.errors || 0) > 0 ? 'warn' : 'ok') : 'off', ob.available ? ((ob.errors || 0) > 0 ? `${ob.errors} err` : T.ready) : T.unavail, 'observability', !ob.available),
    makeCard(T.team, String(tm.docs ?? '—'), T.uDoc, tm.detail || '', tm.available ? 'ok' : 'off', tm.available ? T.ready : T.unavail, 'team', !tm.available),
  );
  document.querySelectorAll('nav.hk-nav a[data-tab]').forEach(a => {
    const k = a.dataset.tab;
    if (k !== 'overview' && data[k] && !data[k].available) a.setAttribute('aria-disabled', 'true');
  });
}

async function loadOverview() {
  if (STATIC_OV) { renderOverview(STATIC_OV); document.getElementById('reg-section').style.display = 'none'; return; }
  const grid = document.getElementById('ov-grid');
  if (!grid.children.length) {
    const wait = document.createElement('div');
    wait.className = 'ov-loading';
    wait.setAttribute('role', 'status');
    const sp = document.createElement('span');
    sp.className = 'spinner';
    sp.setAttribute('aria-hidden', 'true');
    const tx = document.createElement('span');
    tx.textContent = T.loadingOverview;
    wait.append(sp, tx);
    grid.replaceChildren(wait);
  }
  try {
    const res = await fetch('/api/overview');
    if (res.ok) renderOverview(await res.json());
  } catch (e) { /* keep existing */ }
  try {
    const rp = await fetch('/api/projects');
    if (rp.ok) { REG_DATA = await rp.json(); renderProjects(); }
  } catch (e) { /* ignore */ }
}

function renderProjects() {
  const grid = document.getElementById('reg-grid');
  const q = (document.getElementById('reg-search').value || '').trim().toLowerCase();
  const list = (REG_DATA.projects || []).filter(p => !q || p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q));
  document.getElementById('reg-title').textContent = `${T.regTitle} (${list.length})`;
  grid.replaceChildren();
  if (!list.length) {
    const emp = document.createElement('div'); emp.className = 'hk-sub'; emp.textContent = T.regEmpty;
    grid.append(emp); return;
  }
  for (const p of list) {
    const isAct = p.path === REG_DATA.active;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'hk-reg-card' + (isAct ? ' active' : '');
    const nm = document.createElement('div'); nm.className = 'rc-name'; nm.textContent = p.name;
    const pt = document.createElement('div'); pt.className = 'rc-path'; pt.textContent = p.path;
    const pills = document.createElement('div'); pills.className = 'rc-pills';
    if (isAct) { const s = document.createElement('span'); s.className = 'hk-pill ok'; s.textContent = T.regActive; pills.append(s); }
    if (p.has_ltm) { const s = document.createElement('span'); s.className = 'hk-pill off'; s.textContent = 'LTM'; pills.append(s); }
    if (p.has_team) { const s = document.createElement('span'); s.className = 'hk-pill off'; s.textContent = 'Team'; pills.append(s); }
    if (p.has_backup) { const s = document.createElement('span'); s.className = 'hk-pill off'; s.textContent = 'Backup'; pills.append(s); }
    const m = p.metrics || {};
    const mRow = document.createElement('div'); mRow.className = 'hk-reg-metrics';
    const addM = (lbl, val, unit, cls) => {
      const box = document.createElement('div'); box.className = 'hk-rm';
      const l = document.createElement('span'); l.className = 'rm-lbl'; l.textContent = lbl;
      const v = document.createElement('span'); v.className = 'rm-val' + (cls ? ' ' + cls : '');
      v.append(document.createTextNode(val));
      if (unit && val !== '—') {
        const u = document.createElement('span'); u.className = 'rm-u'; u.textContent = unit;
        v.append(u);
      }
      box.append(l, v); mRow.append(box);
    };
    addM('LTM', p.has_ltm ? String(m.checkpoints ?? 0) : '—', 'chk', p.has_ltm ? '' : 'muted');
    addM('BK', String(m.backups ?? 0), 'bk', '');
    const errs = m.errors || 0;
    addM('LOG', String(m.logs ?? 0), errs > 0 ? `ev·${errs}!` : 'ev', errs > 0 ? 'warn' : '');
    addM('DOC', p.has_team ? String(m.team_docs ?? 0) : '—', 'md', p.has_team ? '' : 'muted');
    btn.append(nm, pt, mRow, pills);
    btn.addEventListener('click', () => {
      if (window.hkSwitchProject) window.hkSwitchProject(p.path);
    });
    grid.append(btn);
  }
}
document.getElementById('reg-search').addEventListener('input', renderProjects);
loadOverview();
</script>
</body>
</html>
"""


def detect_version(project_root: Path | None = None) -> str:
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "scripts" / "ai_kit_setup.py",
        Path.home() / ".agents" / "skills" / "harnkit" / "scripts" / "ai_kit_setup.py",
        Path.home() / ".agents" / "skills" / "ai-kit" / "scripts" / "ai_kit_setup.py",
    ]
    for cand in candidates:
        if cand.is_file():
            try:
                text = cand.read_text(encoding="utf-8", errors="replace")
                m = re.search(r'^AI_KIT_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
                if m:
                    return m.group(1).strip()
            except OSError:
                pass
    if project_root:
        for cfg_cand in (project_root / ".harnkit" / "config.json", project_root / ".ai-kit.json"):
            if cfg_cand.is_file():
                try:
                    data = json.loads(cfg_cand.read_text(encoding="utf-8", errors="replace"))
                    ver = str(data.get("harnkit_version") or data.get("ai_kit_version") or "").strip()
                    if ver:
                        return ver
                except (OSError, json.JSONDecodeError):
                    pass
    return "unknown"


def detect_lang(override: str = "auto") -> str:
    if override in ("en", "it"):
        return override
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        val = (os.environ.get(var) or "").lower()
        if val.startswith("it"):
            return "it"
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("it"):
            return "it"
    except Exception:
        pass
    return "en"


def _load_module(name: str, path: Path) -> Any | None:
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_first(candidates: list[Path]) -> Path | None:
    for p in candidates:
        if p.is_file():
            return p
    return None


_NAV_ITEMS = (
    ("overview", "Overview", "Panoramica"),
    ("ltm", "LTM", "LTM"),
    ("backup", "Backup", "Backup"),
    ("observability", "Observability", "Observability"),
    ("team", "Team", "Team"),
)


def _is_harnkit_project(path: Path) -> bool:
    return path.is_dir() and ((path / ".harnkit" / "config.json").is_file() or (path / ".ai-kit.json").is_file())


def _registry_path() -> Path:
    for env_name in ("HARNKIT_PROJECTS_REGISTRY", "AI_KIT_PROJECTS_REGISTRY"):
        override = os.environ.get(env_name, "").strip()
        if override:
            return Path(override).expanduser()
    return Path.home() / ".harnkit-projects.json"


def load_registered_projects(extra: Path | None = None) -> list[Path]:
    """Read valid HARNKIT projects from ~/.harnkit-projects.json (read-only, fail-closed)."""
    reg_path = _registry_path()
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        try:
            res = p.expanduser().resolve()
        except OSError:
            return
        key = str(res)
        if key in seen or not res.is_dir():
            return
        if _is_harnkit_project(res) or (extra is not None and res == extra.resolve()):
            seen.add(key)
            found.append(res)

    if reg_path.is_file():
        try:
            data = json.loads(reg_path.read_text(encoding="utf-8", errors="replace"))
            raw_list = data.get("projects", []) if isinstance(data, dict) else []
            if isinstance(raw_list, list):
                for raw in raw_list:
                    if isinstance(raw, str) and raw.strip():
                        _add(Path(raw))
        except (OSError, json.JSONDecodeError):
            pass

    if extra is not None:
        _add(extra)

    found.sort(key=lambda p: p.name.lower())
    return found


def _count_jsonl_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return sum(1 for ln in fh if ln.strip())
    except OSError:
        return 0


def _registry_entries(ctx: dict[str, Any]) -> dict[str, Any]:
    projects: list[Path] = ctx.get("registry_projects") or [ctx["project_root"]]
    active = str(ctx["project_root"].resolve())
    # Single pass for backups & logs (fast, no N+1 disk scans)
    all_backups: list[dict[str, Any]] = []
    bk_mod = ctx.get("bk_mod")
    if bk_mod:
        try:
            all_backups, _ = bk_mod.collect_backups(ctx["backup_root"], ctx["project_root"], ctx["scan_dir"])
        except Exception:
            all_backups = []
    all_logs: list[dict[str, Any]] = []
    obs_mod = ctx.get("obs_mod")
    if obs_mod:
        try:
            all_logs, _, _ = obs_mod.read_logs(ctx["obs_target"])
        except Exception:
            all_logs = []
    team_mod = ctx.get("team_mod")
    items = []
    for p in projects:
        pr = p.resolve()
        hk_chk = pr / ".harnkit" / "ltm" / "store" / "checkpoints.jsonl"
        lg_chk = pr / "ltm" / "store" / "checkpoints.jsonl"
        has_ltm = (pr / ".harnkit" / "ltm" / "bin" / "ltm.py").is_file() or (pr / "ltm" / "bin" / "ltm.py").is_file()
        chk_count = _count_jsonl_lines(hk_chk if hk_chk.is_file() else lg_chk) if has_ltm else 0
        has_team = (pr / ".mcp.json").is_file()
        team_docs = 0
        if has_team and team_mod:
            try:
                tcfg = team_mod.resolve_team_config(pr)
                troot = team_mod.docs_root_from_cfg(tcfg)
                if troot and troot.is_dir():
                    team_docs = sum(1 for md in troot.rglob("*.md") if ".git" not in md.parts)
            except Exception:
                team_docs = 0
        has_backup = (pr / ".harnkit" / "backup").is_dir() or (pr / ".ai-kit-backup").is_dir()
        # Global backups from single pass + local backup dirs for THIS project (deduped by resolved path)
        seen_bk: set[str] = {str(e.get("path") or "") for e in _filter_backups_for_project(all_backups, pr)}
        for local_bk in (pr / ".harnkit" / "backup", pr / ".ai-kit-backup"):
            if local_bk.is_dir() and not local_bk.is_symlink():
                try:
                    for sub in local_bk.iterdir():
                        if sub.is_dir() and not sub.is_symlink():
                            seen_bk.add(str(sub.resolve()))
                except OSError:
                    pass
        p_bks_count = len(seen_bk)
        p_logs = _filter_logs_for_project(all_logs, pr)
        p_errs = sum(1 for r in p_logs if str(r.get("status", "")).lower() in ("error", "fail", "failed"))
        items.append({
            "name": p.name or str(p),
            "path": str(pr),
            "has_ltm": has_ltm,
            "has_team": has_team,
            "has_backup": has_backup,
            "metrics": {
                "checkpoints": chk_count,
                "backups": p_bks_count,
                "logs": len(p_logs),
                "errors": p_errs,
                "team_docs": team_docs,
            },
        })
    return {
        "active": active,
        "active_name": ctx["project_root"].name or active,
        "registry_path": str(_registry_path()),
        "count": len(items),
        "projects": items,
    }


def _switch_active_project(ctx: dict[str, Any], target_raw: str) -> tuple[bool, int, str]:
    """Switch active project in ctx strictly against the loaded registry allowlist."""
    raw = (target_raw or "").strip()
    if not raw:
        return False, 400, "missing project"
    try:
        resolved = Path(raw).expanduser().resolve()
    except OSError:
        return False, 400, "invalid project path"
    allowed: list[Path] = ctx.get("registry_projects") or [ctx["project_root"]]
    allowed_set = {p.resolve() for p in allowed}
    if resolved not in allowed_set:
        return False, 403, "project not in registry allowlist"
    if ctx["project_root"].resolve() == resolved:
        return True, 200, "unchanged"
    ctx["project_root"] = resolved
    team_mod = ctx.get("team_mod")
    ctx["team_cfg"] = team_mod.resolve_team_config(resolved) if team_mod else {}
    ctx["version"] = detect_version(resolved)
    ctx.pop("_ov_cache", None)
    return True, 200, "switched"


def _render_shell_header(ctx: dict[str, Any], active_tab: str) -> str:
    ver = html.escape(str(ctx.get("version") or detect_version(ctx["project_root"])))
    active_resolved = ctx["project_root"].resolve()
    projects: list[Path] = ctx.get("registry_projects") or [active_resolved]
    if len(projects) > 1:
        opts = []
        for p in projects:
            pr = p.resolve()
            sel = " selected" if pr == active_resolved else ""
            lbl = html.escape(p.name or str(pr))
            val = html.escape(str(pr))
            opts.append(f'<option value="{val}"{sel}>{lbl}</option>')
        proj_ctrl = (
            f'<select class="hk-proj-select" id="hk-proj-select" '
            f'aria-label="Active project" title="Switch HARNKIT project">'
            f'{"".join(opts)}</select>'
            f'<script>(function(){{'
            f'window.hkSwitchProject=async function(p){{'
            f'if(!p)return;'
            f'const r=await fetch("/api/select-project",{{"method":"POST","headers":{{"Content-Type":"application/json"}},"body":JSON.stringify({{project:p}})}});'
            f'if(r.ok){{const u=new URL(location.href);u.searchParams.set("project",p);location.href=u.toString();}}'
            f'}};'
            f'const s=document.getElementById("hk-proj-select");'
            f'if(s)s.addEventListener("change",function(){{window.hkSwitchProject(this.value);}});'
            f'}})();</script>'
        )
    else:
        proj = html.escape(ctx["project_root"].name or str(ctx["project_root"]))
        proj_ctrl = f'<span class="hk-proj" id="proj-label">{proj}</span>'
    links: list[str] = []
    lang = ctx.get("lang", "en")
    for key, lbl_en, lbl_it in _NAV_ITEMS:
        label = lbl_it if lang == "it" else lbl_en
        is_act = key == active_tab
        cls = ' class="active"' if is_act else ""
        cur = ' aria-current="page"' if is_act else ""
        links.append(f'<a href="/{key}" data-tab="{key}"{cls}{cur}>{label}</a>')
    nav_html = "".join(links)
    return (
        f'<header class="hk-shell-header">'
        f'<a class="hk-brand" href="/overview">HARNKIT Console</a>'
        f'<span class="hk-ver" id="ver-label">v{ver}</span>'
        f'{proj_ctrl}'
        f'<nav class="hk-nav" aria-label="HARNKIT sections">{nav_html}</nav>'
        f'</header>'
    )


def _rewrite_api_prefix(html_src: str, api_prefix: str) -> str:
    """Deterministically rewrite panel /api/ literal paths at render time (no fetch monkey-patch)."""
    return (
        html_src
        .replace("'/api/", f"'{api_prefix}/")
        .replace('"/api/', f'"{api_prefix}/')
        .replace("`/api/", f"`{api_prefix}/")
    )


def _compose_mpa_page(ctx: dict[str, Any], tab: str, panel_html: str, api_prefix: str) -> str:
    """Compose a standalone panel HTML into the shared HARNKIT MPA shell without iframe."""
    src = _rewrite_api_prefix(panel_html, api_prefix)
    styles = re.findall(r"<style[^>]*>(.*?)</style>", src, flags=re.IGNORECASE | re.DOTALL)
    body_match = re.search(r"<body[^>]*>(.*)</body>", src, flags=re.IGNORECASE | re.DOTALL)
    body_inner = body_match.group(1) if body_match else src
    title_match = re.search(r"<title[^>]*>(.*?)</title>", src, flags=re.IGNORECASE | re.DOTALL)
    page_title = html.unescape(title_match.group(1).strip()) if title_match else f"HARNKIT — {tab.title()}"

    # Replace the panel's inner <header>...</header> with a compact <div class="hk-subbar">
    # and remove the redundant <h1> so each page has one single app header & single landmark.
    def _to_subbar(m: re.Match[str]) -> str:
        inner = re.sub(r"<h1[^>]*>.*?</h1>", "", m.group(1), flags=re.IGNORECASE | re.DOTALL)
        return f'<div class="hk-subbar">{inner}</div>'

    body_inner = re.sub(r"<header[^>]*>(.*?)</header>", _to_subbar, body_inner, count=1, flags=re.IGNORECASE | re.DOTALL)
    lang = html.escape(ctx["lang"])
    shell_hdr = _render_shell_header(ctx, tab)
    combined_panel_css = "\n".join(styles)
    return (
        f'<!doctype html>\n<html lang="{lang}">\n<head>\n'
        f'<meta charset="utf-8">\n'
        f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        f'<meta name="color-scheme" content="dark">\n'
        f'<title>{html.escape(page_title)}</title>\n'
        f'<style>{combined_panel_css}</style>\n'
        f'<style>{SHELL_CSS}</style>\n'
        f'</head>\n<body>\n{shell_hdr}\n<div class="hk-panel-body">\n{body_inner}\n</div>\n</body>\n</html>\n'
    )


def _validate_local_request(handler: BaseHTTPRequestHandler, require_json_post: bool = False) -> tuple[bool, int, str]:
    host_hdr = (handler.headers.get("Host") or "").strip().lower()
    if host_hdr:
        host_only = (urllib.parse.urlsplit(f"//{host_hdr}").hostname or "").lower()
        if host_only not in ALLOWED_HOSTS:
            return False, 403, "forbidden host"
    if require_json_post:
        for hdr_name in ("Origin", "Referer"):
            hdr_val = (handler.headers.get(hdr_name) or "").strip()
            if hdr_val:
                parsed_hdr = urllib.parse.urlparse(hdr_val)
                if (parsed_hdr.hostname or "").lower() not in ALLOWED_HOSTS:
                    return False, 403, f"forbidden {hdr_name.lower()}"
        ctype = (handler.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            return False, 415, "Content-Type must be application/json"
    return True, 200, ""


def _drain_small_body(handler: BaseHTTPRequestHandler) -> None:
    try:
        length = int(handler.headers.get("Content-Length", "0") or 0)
    except ValueError:
        return
    if 0 < length <= 65536:
        handler.rfile.read(length)


def _read_json_body(handler: BaseHTTPRequestHandler) -> tuple[dict[str, Any] | None, int, str]:
    try:
        length = int(handler.headers.get("Content-Length", "0") or 0)
    except ValueError:
        return None, 400, "invalid Content-Length"
    if length < 0 or length > MAX_BODY_BYTES:
        return None, 413, "payload too large"
    raw = handler.rfile.read(length) if length > 0 else b"{}"
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, 400, "invalid json"
    if not isinstance(parsed, dict):
        return None, 400, "json body must be an object"
    return parsed, 200, ""


def load_context(
    project_root: Path,
    *,
    backup_root: Path | None = None,
    scan_dir: Path | None = None,
    log_file: str = "",
    log_dir: str = "",
    retention_days: int = 7,
    lang: str = "en",
) -> dict[str, Any]:
    here = Path(__file__).resolve().parent
    res_roots = [
        project_root / ".harnkit" / "scripts",
        here,
        Path.home() / ".agents" / "skills" / "harnkit" / "resources",
        Path.home() / ".agents" / "skills" / "ai-kit" / "resources",
    ]
    ltm_path = _find_first([
        project_root / ".harnkit" / "ltm" / "bin" / "ltm_web.py",
        project_root / "ltm" / "bin" / "ltm_web.py",
        *[r / "ltm_web.py" for r in res_roots],
    ])
    bk_path = _find_first([r / "backup_web.py" for r in res_roots])
    obs_path = _find_first([r / "observability_web.py" for r in res_roots])
    team_path = _find_first([
        here.parent.parent / "team-memory-mcp" / "team_web.py",
        project_root / "team-memory-mcp" / "team_web.py",
        Path.home() / ".agents" / "skills" / "team-memory-mcp" / "team_web.py",
    ])

    ltm_mod = _load_module("harnkit_dom_ltm", ltm_path) if ltm_path else None
    bk_mod = _load_module("harnkit_dom_backup", bk_path) if bk_path else None
    obs_mod = _load_module("harnkit_dom_obs", obs_path) if obs_path else None
    team_mod = _load_module("harnkit_dom_team", team_path) if team_path else None

    eff_bk_root = backup_root or (Path.home() / ".ai-kit-backups")
    obs_target = obs_mod._resolve_target(log_file, log_dir) if obs_mod else (Path.home() / ".ai-kit-logs")
    team_cfg = team_mod.resolve_team_config(project_root) if team_mod else {}

    registry_projects = load_registered_projects(extra=project_root)
    return {
        "project_root": project_root,
        "registry_projects": registry_projects,
        "version": detect_version(project_root),
        "lang": lang,
        "ltm_mod": ltm_mod,
        "bk_mod": bk_mod,
        "obs_mod": obs_mod,
        "team_mod": team_mod,
        "backup_root": eff_bk_root,
        "scan_dir": scan_dir,
        "obs_target": obs_target,
        "retention_days": retention_days,
        "team_cfg": team_cfg,
    }


_OV_CACHE_TTL_S = 5.0


def _filter_backups_for_project(entries: list[dict[str, Any]], project_root: Path) -> list[dict[str, Any]]:
    p_name = (project_root.name or "").lower()
    p_str = str(project_root.resolve()).lower()
    if not p_name:
        return entries
    return [
        e for e in entries
        if (e.get("project_name") or "").lower() == p_name
        or (e.get("project_path") or "").lower() == p_str
        or (e.get("project_path") or "").lower().startswith(p_str + os.sep)
    ]


def _filter_logs_for_project(logs: list[dict[str, Any]], project_root: Path) -> list[dict[str, Any]]:
    p_name = (project_root.name or "").lower()
    p_str = str(project_root.resolve()).lower()
    if not p_name:
        return logs
    return [
        r for r in logs
        if (r.get("project") or "").lower() in (p_name, p_str)
        or (r.get("project") or "").lower().startswith(p_str + os.sep)
    ]


def collect_overview(ctx: dict[str, Any], force: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    cached = ctx.get("_ov_cache")
    if not force and isinstance(cached, tuple) and (now - cached[0]) < _OV_CACHE_TTL_S:
        return cached[1]
    project_root: Path = ctx["project_root"]
    out: dict[str, Any] = {
        "version": ctx.get("version") or detect_version(project_root),
        "project_root": str(project_root),
    }

    ltm_mod = ctx.get("ltm_mod")
    if ltm_mod and (ltm_mod._ltm_dir(project_root) / "bin" / "ltm.py").is_file():
        try:
            st = ltm_mod.collect_state(project_root)
            health = st.get("health", {})
            out["ltm"] = {
                "available": True,
                "checkpoints": len(st.get("stores", {}).get("checkpoints", [])),
                "health": health.get("health") or health.get("status") or "ready",
                "detail": str(ltm_mod._ltm_dir(project_root)),
            }
        except Exception as exc:
            out["ltm"] = {"available": True, "checkpoints": "—", "health": "warn", "detail": str(exc)}
    else:
        out["ltm"] = {"available": False, "detail": "LTM not initialized"}

    bk_mod = ctx.get("bk_mod")
    if bk_mod:
        try:
            entries, _ = bk_mod.collect_backups(ctx["backup_root"], project_root, ctx["scan_dir"])
            entries = _filter_backups_for_project(entries, project_root)
            total_mb = sum(e.get("size_bytes", 0) for e in entries) / (1024 * 1024)
            out["backup"] = {
                "available": True,
                "count": len(entries),
                "detail": f"{total_mb:.1f} MB total",
            }
        except Exception as exc:
            out["backup"] = {"available": True, "count": "—", "detail": str(exc)}
    else:
        out["backup"] = {"available": False, "detail": "backup_web.py missing"}

    obs_mod = ctx.get("obs_mod")
    if obs_mod:
        try:
            logs, fcount, _ = obs_mod.read_logs(ctx["obs_target"])
            logs = _filter_logs_for_project(logs, project_root)
            errs = sum(1 for r in logs if str(r.get("status", "")).lower() in ("error", "fail", "failed"))
            out["observability"] = {
                "available": True,
                "events": len(logs),
                "errors": errs,
                "detail": f"{fcount} file(s)",
            }
        except Exception as exc:
            out["observability"] = {"available": True, "events": "—", "errors": 0, "detail": str(exc)}
    else:
        out["observability"] = {"available": False, "detail": "observability_web.py missing"}

    team_mod = ctx.get("team_mod")
    team_cfg = ctx.get("team_cfg") or {}
    if team_mod and team_cfg.get("git_url"):
        try:
            root = team_mod.docs_root_from_cfg(team_cfg)
            docs = team_mod.collect_docs(root)
            out["team"] = {
                "available": True,
                "docs": len(docs),
                "detail": f"{team_cfg.get('branch', 'main')} — {team_cfg.get('git_url')}",
            }
        except Exception as exc:
            out["team"] = {"available": True, "docs": "—", "detail": str(exc)}
    else:
        out["team"] = {"available": False, "detail": "team-memory not configured"}

    ctx["_ov_cache"] = (now, out)
    return out


def render_shell(ctx: dict[str, Any], init_tab: str = "overview", static_overview: dict[str, Any] | None = None) -> str:
    tab = init_tab if init_tab in VALID_TABS else "overview"
    lang = ctx["lang"]
    ov_json = json.dumps(static_overview, ensure_ascii=False).replace("</", "<\\/") if static_overview is not None else "null"
    return (
        SHELL_TEMPLATE
        .replace("__LANG__", html.escape(lang))
        .replace("__SHELL_CSS__", SHELL_CSS)
        .replace("__SHELL_HEADER__", _render_shell_header(ctx, tab))
        .replace("__LANG_JSON__", json.dumps(lang))
        .replace("__STATIC_OV__", ov_json)
    )


def _send_bytes(handler: BaseHTTPRequestHandler, status: int, content_type: str, raw: bytes, no_store: bool = False) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(raw)))
    if no_store:
        handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.end_headers()
    handler.wfile.write(raw)


def _send_json(handler: BaseHTTPRequestHandler, status: int, data: Any) -> None:
    _send_bytes(handler, status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8"), no_store=True)


def _send_html(handler: BaseHTTPRequestHandler, page: str, status: int = 200) -> None:
    _send_bytes(handler, status, "text/html; charset=utf-8", page.encode("utf-8"))


def make_handler(ctx: dict[str, Any], init_tab: str = "overview"):
    class UnifiedHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            ok, err_code, err_msg = _validate_local_request(self, require_json_post=False)
            if not ok:
                _send_json(self, err_code, {"error": err_msg})
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            req_proj = (qs.get("project") or [""])[0].strip()
            if req_proj and path in ("/", "/index.html", "/overview", "/ltm", "/backup", "/observability", "/team"):
                sw_ok, sw_code, sw_msg = _switch_active_project(ctx, req_proj)
                if not sw_ok:
                    _send_json(self, sw_code, {"error": sw_msg})
                    return
            project_root: Path = ctx["project_root"]
            lang: str = ctx["lang"]

            if path == "/api/projects":
                _send_json(self, 200, _registry_entries(ctx))
                return

            if path in ("/", "/index.html"):
                req_tab = (qs.get("tab") or [""])[0].strip().lower()
                eff_tab = req_tab if req_tab in VALID_TABS else init_tab
                if eff_tab != "overview":
                    self.send_response(302)
                    self.send_header("Location", f"/{eff_tab}")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                _send_html(self, render_shell(ctx, init_tab="overview"))
                return
            if path == "/overview":
                _send_html(self, render_shell(ctx, init_tab="overview"))
                return
            if path == "/api/overview":
                _send_json(self, 200, collect_overview(ctx))
                return

            if path.startswith("/panel/"):
                tab = path.removeprefix("/panel/").strip("/")
                if tab in VALID_TABS:
                    self.send_response(302)
                    self.send_header("Location", f"/{tab}")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                _send_json(self, 404, {"error": f"panel '{tab}' unavailable"})
                return

            if path in ("/ltm", "/backup", "/observability", "/team"):
                tab = path.lstrip("/")
                if tab == "ltm" and ctx.get("ltm_mod"):
                    try:
                        ltm_html = ctx["ltm_mod"].render_html(None, lang=lang)
                    except TypeError:
                        ltm_html = ctx["ltm_mod"].render_html(None)
                    _send_html(self, _compose_mpa_page(ctx, tab, ltm_html, "/api/ltm"))
                    return
                if tab == "backup" and ctx.get("bk_mod"):
                    entries, _ = ctx["bk_mod"].collect_backups(ctx["backup_root"], project_root, ctx["scan_dir"])
                    filtered_bk = _filter_backups_for_project(entries, project_root)
                    _send_html(self, _compose_mpa_page(ctx, tab, ctx["bk_mod"].render_html({"lang": lang, "backups": filtered_bk}), "/api/backup"))
                    return
                if tab == "observability" and ctx.get("obs_mod"):
                    logs, fc, tb = ctx["obs_mod"].read_logs(ctx["obs_target"])
                    filtered_logs = _filter_logs_for_project(logs, project_root)
                    page = ctx["obs_mod"].render_html(filtered_logs, lang=lang, file_count=fc, total_bytes=tb, retention_days=ctx["retention_days"])
                    # Default telemetry scope to active project in Console mode
                    page = page.replace('<option value="all" selected>All Projects</option>\n            <option value="project">This Project</option>',
                                        '<option value="all">All Projects</option>\n            <option value="project" selected>This Project</option>')
                    _send_html(self, _compose_mpa_page(ctx, tab, page, "/api/observability"))
                    return
                if tab == "team" and ctx.get("team_mod"):
                    cfg = ctx.get("team_cfg") or {}
                    root = ctx["team_mod"].docs_root_from_cfg(cfg)
                    docs = ctx["team_mod"].collect_docs(root)
                    info = {"git_url": cfg.get("git_url"), "branch": cfg.get("branch"), "docs_root": str(root) if root else None}
                    _send_html(self, _compose_mpa_page(ctx, tab, ctx["team_mod"].render_html(docs, info, lang=lang), "/api/team"))
                    return
                _send_json(self, 404, {"error": f"panel '{tab}' unavailable"})
                return

            for prefix, mod_key in (
                ("/api/ltm/", "ltm_mod"),
                ("/api/backup/", "bk_mod"),
                ("/api/observability/", "obs_mod"),
                ("/api/team/", "team_mod"),
            ):
                if path.startswith(prefix):
                    mod = ctx.get(mod_key)
                    if not mod:
                        _send_json(self, 404, {"error": f"module '{mod_key}' unavailable"})
                        return
                    sub_path = "/api/" + path.removeprefix(prefix)
                    code, payload = mod.handle_get(sub_path, qs, ctx)
                    if code == 200 and isinstance(payload, dict):
                        if mod_key == "bk_mod" and sub_path == "/api/backups" and isinstance(payload.get("backups"), list):
                            fb = _filter_backups_for_project(payload["backups"], project_root)
                            payload = {
                                **payload,
                                "backups": fb,
                                "total_count": len(fb),
                                "total_bytes": sum(e.get("size_bytes", 0) for e in fb),
                            }
                        elif mod_key == "obs_mod" and sub_path == "/api/logs" and isinstance(payload.get("logs"), list):
                            if not qs.get("project") and not qs.get("script"):
                                fl = _filter_logs_for_project(payload["logs"], project_root)
                                payload = {**payload, "logs": fl, "total": len(fl)}
                    _send_json(self, code, payload)
                    return

            _send_json(self, 404, {"error": "not found"})

        def do_POST(self) -> None:
            ok, err_code, err_msg = _validate_local_request(self, require_json_post=True)
            if not ok:
                _drain_small_body(self)
                _send_json(self, err_code, {"error": err_msg})
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            body, b_code, b_err = _read_json_body(self)
            if body is None:
                _send_json(self, b_code, {"error": b_err})
                return

            if path == "/api/select-project":
                sw_ok, sw_code, sw_msg = _switch_active_project(ctx, str(body.get("project") or ""))
                if not sw_ok:
                    _send_json(self, sw_code, {"error": sw_msg})
                    return
                _send_json(self, 200, {"ok": True, "status": sw_msg, "active": str(ctx["project_root"].resolve())})
                return

            for prefix, mod_key in (
                ("/api/ltm/", "ltm_mod"),
                ("/api/backup/", "bk_mod"),
                ("/api/observability/", "obs_mod"),
                ("/api/team/", "team_mod"),
            ):
                if path.startswith(prefix):
                    mod = ctx.get(mod_key)
                    if not mod:
                        _send_json(self, 404, {"error": f"module '{mod_key}' unavailable"})
                        return
                    sub_path = "/api/" + path.removeprefix(prefix)
                    code, payload = mod.handle_post(sub_path, body, ctx)
                    _send_json(self, code, payload)
                    return

            _send_json(self, 404, {"error": "not found"})

    return UnifiedHandler


def _probe_running_console(port: int, project_root: Path, timeout: float = 0.5) -> str:
    """Check if a HARNKIT Console instance is already listening on 127.0.0.1:<port>."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        if sock.connect_ex(("127.0.0.1", port)) != 0:
            return "free"
    url = f"http://127.0.0.1:{port}/api/overview"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(data, dict) or "version" not in data:
            return "other_service"
        running_proj = str(data.get("project_root") or "")
        if running_proj and Path(running_proj).resolve() == project_root.resolve():
            return "same"
        return "other_project"
    except (urllib.error.URLError, json.JSONDecodeError, OSError, ValueError):
        return "other_service"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Unified Local Web UI Console.")
    parser.add_argument("--project", default="", help="Project root path (default: cwd)")
    parser.add_argument("--tab", choices=VALID_TABS, default="overview", help="Initial tab to open")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--export-html", default="", help="Write standalone read-only HTML snapshot and exit")
    parser.add_argument("--backup-root", default="", help="Override global backup root")
    parser.add_argument("--scan-dir", default="", help="Optional parent dir to scan for local backups")
    parser.add_argument("--log-file", default="", help="Override NDJSON log file path")
    parser.add_argument("--log-dir", default="", help="Override NDJSON log dir path")
    parser.add_argument("--retention-days", type=int, default=7, help="Default log retention days")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="UI language")
    args = parser.parse_args(argv)

    if args.project.strip():
        project_root = Path(args.project).expanduser().resolve()
    else:
        cwd = Path.cwd().resolve()
        if _is_harnkit_project(cwd):
            project_root = cwd
        else:
            reg = load_registered_projects()
            project_root = reg[0] if reg else cwd
    lang = detect_lang(args.lang)
    ctx = load_context(
        project_root,
        backup_root=Path(args.backup_root).expanduser().resolve() if args.backup_root.strip() else None,
        scan_dir=Path(args.scan_dir).expanduser().resolve() if args.scan_dir.strip() else None,
        log_file=args.log_file,
        log_dir=args.log_dir,
        retention_days=max(1, args.retention_days),
        lang=lang,
    )

    if args.export_html.strip():
        out_path = Path(args.export_html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_shell(ctx, init_tab=args.tab, static_overview=collect_overview(ctx)), encoding="utf-8")
        print(json.dumps({"exported": str(out_path)}))
        return 0

    if args.port > 0:
        probe = _probe_running_console(args.port, project_root)
        if probe == "same":
            url = f"http://127.0.0.1:{args.port}/" + (f"?tab={urllib.parse.quote(args.tab)}" if args.tab != "overview" else "")
            print(json.dumps({"status": "reused", "url": url, "tab": args.tab, "version": ctx["version"]}))
            if not args.no_browser and not os.environ.get("CI"):
                webbrowser.open(url)
            return 0
        if probe in ("other_project", "other_service"):
            print(f"[INFO] Port {args.port} busy ({probe}); binding to a free local port.", file=sys.stderr)
            args.port = 0

    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(ctx, init_tab=args.tab))
    except OSError:
        if args.port <= 0:
            raise
        print(f"[INFO] Port {args.port} busy; binding to a free local port.", file=sys.stderr)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ctx, init_tab=args.tab))

    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/" + (f"?tab={urllib.parse.quote(args.tab)}" if args.tab != "overview" else "")
    print(f"HARNKIT Console v{ctx['version']} running at {url} (tab={args.tab}, Ctrl+C to stop)")
    if not args.no_browser and not os.environ.get("CI"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    try:
        _here = Path(__file__).resolve().parent
        if str(_here) not in sys.path:
            sys.path.insert(0, str(_here))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("harnkit_ui.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
