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

SHELL_TEMPLATE = r"""<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>HARNKIT Console</title>
<style>
  :root {
    --bg: #0b1220; --surface: #111a2e; --border: #24324d;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8;
    --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; height: 100dvh; background: var(--bg); color: var(--text); font: 14px/1.4 system-ui, -apple-system, sans-serif; overflow-wrap: break-word; }
  body { display: flex; flex-direction: column; }
  header {
    display: flex; align-items: center; gap: 10px 14px; flex-wrap: wrap;
    padding: max(10px, env(safe-area-inset-top, 0px)) max(14px, env(safe-area-inset-right, 0px)) 10px max(14px, env(safe-area-inset-left, 0px));
    background: var(--surface); border-bottom: 1px solid var(--border); flex-shrink: 0;
  }
  .brand { font-weight: 700; letter-spacing: .04em; color: var(--accent); white-space: nowrap; }
  .ver { font-size: 11px; font-weight: 600; color: var(--accent); background: rgba(56,189,248,.12); border: 1px solid rgba(56,189,248,.35); padding: 2px 7px; border-radius: 999px; white-space: nowrap; }
  .proj { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px; min-width: 0; }
  nav { display: flex; gap: 6px; margin-left: auto; flex-wrap: wrap; min-width: 0; }
  nav button {
    background: transparent; color: var(--muted); border: 1px solid transparent;
    padding: 6px 12px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13px; white-space: nowrap; flex-shrink: 0;
  }
  nav button:hover { color: var(--text); border-color: var(--border); }
  nav button.active { background: rgba(56, 189, 248, .15); color: var(--accent); border-color: rgba(56, 189, 248, .4); }
  nav button:disabled { opacity: .4; cursor: not-allowed; }
  main { flex: 1; position: relative; min-height: 0; }
  #overview-pane { padding: clamp(12px, 3vw, 24px); max-width: 1100px; margin: 0 auto; overflow: auto; height: 100%; }
  #overview-pane h2 { text-wrap: balance; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr)); gap: 14px; margin-top: 16px; }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 16px; display: flex; flex-direction: column; gap: 8px; min-width: 0;
  }
  .card h3 { margin: 0; font-size: 14px; color: var(--muted); font-weight: 600; text-wrap: balance; }
  .metric { font-size: 28px; font-weight: 700; }
  .sub { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; width: fit-content; }
  .pill.ok { background: rgba(34,197,94,.18); color: var(--ok); }
  .pill.warn { background: rgba(245,158,11,.18); color: var(--warn); }
  .pill.off { background: rgba(148,163,184,.18); color: var(--muted); }
  .open-btn {
    margin-top: auto; background: rgba(56,189,248,.12); color: var(--accent);
    border: 1px solid rgba(56,189,248,.35); border-radius: 8px; padding: 6px 10px;
    cursor: pointer; font-weight: 600; font-size: 12px;
  }
  .open-btn:hover { background: rgba(56,189,248,.22); }
  @media (max-width: 720px) {
    header { gap: 8px 10px; padding-bottom: 8px; }
    .proj { order: 3; flex: 1 0 100%; max-width: 100%; font-size: 11px; }
    nav { order: 4; flex: 1 0 100%; margin-left: 0; flex-wrap: nowrap; overflow-x: auto; padding-bottom: 2px; scrollbar-width: thin; }
  }
  @media (pointer: coarse) {
    nav button, .open-btn { min-block-size: 44px; min-inline-size: 44px; }
  }
  iframe#panel-frame { width: 100%; height: 100%; border: 0; display: none; background: var(--bg); }
  .spinner {
    width: 30px; height: 30px; border: 3px solid rgba(56, 189, 248, .2);
    border-top-color: var(--accent); border-radius: 50%;
    animation: hk-spin .8s linear infinite; flex-shrink: 0;
  }
  .spinner.sm { width: 16px; height: 16px; border-width: 2px; }
  @keyframes hk-spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spinner { animation: none; border-top-color: var(--accent); } }
  .panel-loader {
    position: absolute; inset: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 12px;
    background: var(--bg); color: var(--muted); font-size: 13px; z-index: 10;
  }
  .ov-loading { display: flex; align-items: center; gap: 10px; color: var(--muted); font-size: 13px; padding: 18px 0; grid-column: 1 / -1; }
</style>
</head>
<body>
<header>
  <span class="brand">HARNKIT Console</span>
  <span class="ver" id="ver-label">v__VERSION__</span>
  <span class="proj" id="proj-label">__PROJECT__</span>
  <nav id="tabs">
    <button data-tab="overview">Overview</button>
    <button data-tab="ltm">LTM</button>
    <button data-tab="backup">Backup</button>
    <button data-tab="observability">Observability</button>
    <button data-tab="team">Team</button>
  </nav>
</header>
<main>
  <section id="overview-pane">
    <h2 style="margin:0" id="ov-title">System Overview</h2>
    <p class="sub" id="ov-sub"></p>
    <div class="grid" id="ov-grid"></div>
  </section>
  <div id="panel-loader" class="panel-loader" role="status" aria-live="polite" style="display:none">
    <div class="spinner" aria-hidden="true"></div>
    <span id="panel-loader-txt"></span>
  </div>
  <iframe id="panel-frame" title="HARNKIT Panel"></iframe>
</main>
<script>
const INIT_TAB = __INIT_TAB__;
const LANG = __LANG_JSON__;
const STATIC_OV = __STATIC_OV__;
const T = LANG === 'it' ? {
  title: 'Panoramica Sistema', sub: 'Server locale unificato su 127.0.0.1',
  open: 'Apri pannello', unavail: 'Non disponibile', ready: 'Attivo',
  ltm: 'Memoria Locale (LTM)', backup: 'Backup', obs: 'Observability & Log', team: 'Team Docs (Git)',
  loadingPanel: 'Caricamento pannello…', loadingOverview: 'Caricamento panoramica…',
} : {
  title: 'System Overview', sub: 'Unified local server bound to 127.0.0.1',
  open: 'Open panel', unavail: 'Unavailable', ready: 'Ready',
  ltm: 'Local Memory (LTM)', backup: 'Backups', obs: 'Observability & Logs', team: 'Team Docs (Git)',
  loadingPanel: 'Loading panel…', loadingOverview: 'Loading overview…',
};
document.getElementById('ov-title').textContent = T.title;
document.getElementById('ov-sub').textContent = T.sub;
document.getElementById('panel-loader-txt').textContent = T.loadingPanel;

const _frameEl = document.getElementById('panel-frame');
const _loaderEl = document.getElementById('panel-loader');
_frameEl.addEventListener('load', () => {
  if (_frameEl.dataset.loaded) {
    _loaderEl.style.display = 'none';
    if (activeTab !== 'overview') _frameEl.style.display = 'block';
  }
});

let activeTab = INIT_TAB;
function switchTab(tab) {
  activeTab = tab;
  document.querySelectorAll('#tabs button').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === tab);
  });
  const ov = document.getElementById('overview-pane');
  const frame = _frameEl;
  const loader = _loaderEl;
  if (tab === 'overview') {
    ov.style.display = 'block';
    frame.style.display = 'none';
    loader.style.display = 'none';
    loadOverview();
  } else {
    ov.style.display = 'none';
    const targetSrc = '/panel/' + encodeURIComponent(tab);
    if (frame.dataset.loaded !== tab) {
      frame.style.display = 'none';
      loader.style.display = 'flex';
      frame.src = targetSrc;
      frame.dataset.loaded = tab;
    } else {
      loader.style.display = 'none';
      frame.style.display = 'block';
    }
  }
}

function makeCard(title, metric, sub, statusCls, statusTxt, tabKey, disabled) {
  const card = document.createElement('div');
  card.className = 'card';
  const h = document.createElement('h3'); h.textContent = title;
  const pill = document.createElement('span'); pill.className = 'pill ' + statusCls; pill.textContent = statusTxt;
  const m = document.createElement('div'); m.className = 'metric'; m.textContent = metric;
  const s = document.createElement('div'); s.className = 'sub'; s.textContent = sub;
  const btn = document.createElement('button'); btn.className = 'open-btn'; btn.textContent = T.open;
  btn.disabled = !!disabled;
  btn.addEventListener('click', () => switchTab(tabKey));
  card.append(h, pill, m, s, btn);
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
    makeCard(T.ltm, String(ltm.checkpoints ?? '—'), ltm.detail || '', ltm.available ? (ltm.health === 'healthy' ? 'ok' : 'warn') : 'off', ltm.available ? (ltm.health || T.ready) : T.unavail, 'ltm', !ltm.available),
    makeCard(T.backup, String(bk.count ?? '—'), bk.detail || '', bk.available ? 'ok' : 'off', bk.available ? T.ready : T.unavail, 'backup', !bk.available),
    makeCard(T.obs, String(ob.events ?? '—'), ob.detail || '', ob.available ? ((ob.errors || 0) > 0 ? 'warn' : 'ok') : 'off', ob.available ? ((ob.errors || 0) > 0 ? `${ob.errors} err` : T.ready) : T.unavail, 'observability', !ob.available),
    makeCard(T.team, String(tm.docs ?? '—'), tm.detail || '', tm.available ? 'ok' : 'off', tm.available ? T.ready : T.unavail, 'team', !tm.available),
  );
  document.querySelectorAll('#tabs button').forEach(b => {
    const k = b.dataset.tab;
    if (k !== 'overview' && data[k] && !data[k].available) b.disabled = true;
  });
}

async function loadOverview() {
  if (STATIC_OV) { renderOverview(STATIC_OV); return; }
  const grid = document.getElementById('ov-grid');
  if (!grid.children.length) {
    const wait = document.createElement('div');
    wait.className = 'ov-loading';
    wait.setAttribute('role', 'status');
    const sp = document.createElement('span');
    sp.className = 'spinner sm';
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
}

document.querySelectorAll('#tabs button').forEach(b => {
  b.addEventListener('click', () => { if (!b.disabled) switchTab(b.dataset.tab); });
});
switchTab(INIT_TAB);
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


def _inject_api_prefix(page_html: str, prefix: str) -> str:
    """Rewrite same-origin fetch('/api/...') calls inside an embedded panel to /api/<tab>/..."""
    shim = (
        "<script>(function(){"
        "const _orig=window.fetch.bind(window);"
        f"const _pfx={json.dumps(prefix)};"
        "window.fetch=function(u,opts){"
        "if(typeof u==='string'&&u.startsWith('/api/')){u=_pfx+u.slice(4);}"
        "return _orig(u,opts);"
        "};})();</script>"
    )
    if "<head>" in page_html:
        return page_html.replace("<head>", "<head>" + shim, 1)
    return shim + page_html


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

    return {
        "project_root": project_root,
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
        .replace("__VERSION__", html.escape(str(ctx.get("version") or detect_version(ctx["project_root"]))))
        .replace("__PROJECT__", html.escape(ctx["project_root"].name or str(ctx["project_root"])))
        .replace("__INIT_TAB__", json.dumps(tab))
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
            project_root: Path = ctx["project_root"]
            lang: str = ctx["lang"]

            if path in ("/", "/index.html"):
                req_tab = (qs.get("tab") or [""])[0].strip().lower()
                eff_tab = req_tab if req_tab in VALID_TABS else init_tab
                _send_html(self, render_shell(ctx, init_tab=eff_tab))
                return
            if path == "/api/overview":
                _send_json(self, 200, collect_overview(ctx))
                return

            if path.startswith("/panel/"):
                tab = path.removeprefix("/panel/").strip("/")
                if tab == "ltm" and ctx.get("ltm_mod"):
                    _send_html(self, _inject_api_prefix(ctx["ltm_mod"].render_html(None), "/api/ltm"))
                    return
                if tab == "backup" and ctx.get("bk_mod"):
                    entries, _ = ctx["bk_mod"].collect_backups(ctx["backup_root"], project_root, ctx["scan_dir"])
                    _send_html(self, _inject_api_prefix(ctx["bk_mod"].render_html({"lang": lang, "backups": entries}), "/api/backup"))
                    return
                if tab == "observability" and ctx.get("obs_mod"):
                    logs, fc, tb = ctx["obs_mod"].read_logs(ctx["obs_target"])
                    page = ctx["obs_mod"].render_html(logs, lang=lang, file_count=fc, total_bytes=tb, retention_days=ctx["retention_days"])
                    _send_html(self, _inject_api_prefix(page, "/api/observability"))
                    return
                if tab == "team" and ctx.get("team_mod"):
                    cfg = ctx.get("team_cfg") or {}
                    root = ctx["team_mod"].docs_root_from_cfg(cfg)
                    docs = ctx["team_mod"].collect_docs(root)
                    info = {"git_url": cfg.get("git_url"), "branch": cfg.get("branch"), "docs_root": str(root) if root else None}
                    _send_html(self, _inject_api_prefix(ctx["team_mod"].render_html(docs, info, lang=lang), "/api/team"))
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

    project_root = Path(args.project).expanduser().resolve() if args.project.strip() else Path.cwd().resolve()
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
