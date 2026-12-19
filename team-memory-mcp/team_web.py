#!/usr/bin/env python3
"""team_web.py — AI-KIT Shared Team Docs Web UI (Git-backed team-memory viewer & search).

Stdlib-only local web server (127.0.0.1) to browse, search, and sync shared
team documentation from team-memory-mcp's Git repository cache.

Examples:
  python team-memory-mcp/team_web.py --project .
  python team-memory-mcp/team_web.py --git-url https://github.com/org/team-memory.git --branch main
  python team-memory-mcp/team_web.py --project . --export-html tmp/shared-docs.html
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import locale
import os
import re
import subprocess
import sys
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


def resolve_project_root(path_arg: str) -> Path | None:
    if path_arg.strip():
        p = Path(path_arg).expanduser().resolve()
        return p if p.is_dir() else None
    cwd = Path.cwd().resolve()
    if (cwd / ".mcp.json").is_file() or (cwd / ".harnkit" / "config.json").is_file() or (cwd / ".ai-kit.json").is_file():
        return cwd
    return None


def resolve_team_config(
    project: Path | None,
    git_url: str = "",
    branch: str = "",
    subdir: str = "",
    cache_dir: str = "",
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "git_url": git_url or os.environ.get("TEAM_MEMORY_GIT_URL", ""),
        "branch": branch or os.environ.get("TEAM_MEMORY_BRANCH", ""),
        "subdir": subdir or os.environ.get("TEAM_MEMORY_SUBDIR", ""),
        "cache_dir": cache_dir or os.environ.get("TEAM_MEMORY_LOCAL_CACHE", ""),
        "git_config_env": {},
    }
    if project:
        mcp_path = project / ".mcp.json"
        if mcp_path.is_file():
            try:
                data = json.loads(mcp_path.read_text(encoding="utf-8", errors="replace"))
                env = (data.get("mcpServers") or {}).get("team-memory", {}).get("env") or {}
                cfg["git_url"] = cfg["git_url"] or str(env.get("TEAM_MEMORY_GIT_URL", ""))
                cfg["branch"] = cfg["branch"] or str(env.get("TEAM_MEMORY_BRANCH", ""))
                cfg["subdir"] = cfg["subdir"] or str(env.get("TEAM_MEMORY_SUBDIR", ""))
                cfg["cache_dir"] = cfg["cache_dir"] or str(env.get("TEAM_MEMORY_LOCAL_CACHE", ""))
                raw_g_env = {k: str(v) for k, v in env.items() if k.startswith("GIT_CONFIG_")}
                filtered_pairs: list[tuple[str, str]] = []
                try:
                    cnt = int(raw_g_env.get("GIT_CONFIG_COUNT", "0") or "0")
                except ValueError:
                    cnt = 0
                for idx in range(max(0, min(cnt, 16))):
                    gk = raw_g_env.get(f"GIT_CONFIG_KEY_{idx}", "").strip().lower()
                    gv = raw_g_env.get(f"GIT_CONFIG_VALUE_{idx}", "")
                    if gk in ("user.name", "user.email"):
                        filtered_pairs.append((gk, gv))
                cfg["git_config_env"] = {}
                if filtered_pairs:
                    cfg["git_config_env"]["GIT_CONFIG_COUNT"] = str(len(filtered_pairs))
                    for idx, (gk, gv) in enumerate(filtered_pairs):
                        cfg["git_config_env"][f"GIT_CONFIG_KEY_{idx}"] = gk
                        cfg["git_config_env"][f"GIT_CONFIG_VALUE_{idx}"] = gv
            except (OSError, json.JSONDecodeError):
                pass
        for rel_cfg in (".harnkit/config.json", ".ai-kit.json"):
            aikit_path = project / rel_cfg
            if aikit_path.is_file():
                try:
                    ak = json.loads(aikit_path.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(ak, dict):
                        cfg["git_url"] = cfg["git_url"] or str(ak.get("team_memory_git_url", ""))
                        cfg["branch"] = cfg["branch"] or str(ak.get("team_memory_branch", ""))
                        cfg["subdir"] = cfg["subdir"] or str(ak.get("team_memory_subdir", ""))
                except (OSError, json.JSONDecodeError):
                    pass

    cfg["branch"] = cfg["branch"] or "main"
    if not cfg["cache_dir"] and cfg["git_url"]:
        key = hashlib.sha256(f"{cfg['git_url']}::{cfg['branch']}".encode("utf-8")).hexdigest()[:12]
        cfg["cache_dir"] = str(Path.home() / ".cache" / "ai-kit-team-memory" / key)
    return cfg


def docs_root_from_cfg(cfg: dict[str, str]) -> Path | None:
    if not cfg.get("cache_dir"):
        return None
    base = Path(cfg["cache_dir"]).expanduser().resolve()
    sub = cfg.get("subdir", "").strip("/\\")
    if not sub:
        return base
    resolved = (base / sub).resolve()
    if not resolved.is_relative_to(base):
        return None
    return resolved


def sync_repo(cfg: dict[str, Any]) -> dict[str, Any]:
    """Ensure local cache repo is cloned and pulled using server.py's GitMemoryBackend."""
    if not cfg.get("git_url"):
        return {"ok": False, "error": "TEAM_MEMORY_GIT_URL non configurato (.mcp.json / .harnkit/config.json / --git-url)"}
    server_dir = Path(__file__).resolve().parent
    if str(server_dir) not in sys.path:
        sys.path.insert(0, str(server_dir))
    try:
        import server as tm_server  # noqa: WPS433

        backend = tm_server.GitMemoryBackend(
            git_url=cfg["git_url"],
            branch=cfg["branch"],
            cache_dir=cfg["cache_dir"] or None,
            subdir=cfg["subdir"],
            extra_env=cfg.get("git_config_env") or {},
        )
        with backend._cache_lock():
            backend.ensure_repo()
        return {"ok": True, "docs_root": str(backend.docs_root), "branch": backend.branch}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _extract_authors(content: str, file_path: Path, docs_root: Path) -> list[str]:
    authors: list[str] = []
    for m in re.finditer(r'<!--\s*ai-kit:author="([^"]+)"', content):
        for part in m.group(1).split(";"):
            p = part.strip()
            if p and p not in authors:
                authors.append(p)
    for m in re.finditer(r"^\s*[-*]?\s*\*\*(?:Author|Autore)\*\*:\s*(.+)$", content, re.MULTILINE):
        p = m.group(1).strip()
        if p and p not in authors:
            authors.append(p)
    if not authors:
        try:
            res = subprocess.run(
                ["git", "log", "-1", "--format=%an <%ae>", "--", str(file_path)],
                cwd=str(docs_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4,
            )
            if res.returncode == 0 and res.stdout.strip():
                authors.append(res.stdout.strip())
        except Exception:
            pass
    return authors or ["unknown"]


def collect_docs(docs_root: Path | None) -> list[dict[str, Any]]:
    if not docs_root or not docs_root.is_dir():
        return []
    docs_root_resolved = docs_root.resolve()
    docs: list[dict[str, Any]] = []
    for f in sorted(docs_root.rglob("*.md"), key=lambda p: p.as_posix().lower()):
        if ".git" in f.parts or f.is_symlink():
            continue
        try:
            if not f.resolve().is_relative_to(docs_root_resolved):
                continue
        except OSError:
            continue
        rel = f.relative_to(docs_root).as_posix()
        try:
            content = f.read_text(encoding="utf-8", errors="replace")
            mtime = f.stat().st_mtime
        except OSError:
            continue
        authors = _extract_authors(content, f, docs_root)
        docs.append({
            "path": rel,
            "size": len(content.encode("utf-8")),
            "lines": len(content.splitlines()),
            "mtime": mtime,
            "authors": authors,
            "content": content,
        })
    return docs


HTML_TEMPLATE = r"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>AI-KIT Shared Team Docs</title>
<style>
  :root { --bg:#0f172a; --panel:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); height:100vh; display:flex; flex-direction:column; }
  header { position:sticky; top:0; z-index:20; padding:12px 20px; border-bottom:1px solid var(--border); background:#0b1220; display:flex; gap:12px; align-items:center; justify-content:space-between; flex-wrap:wrap; }
  .hdr-left { display:flex; align-items:center; gap:10px; }
  h1 { margin:0; font-size:17px; }
  .meta { font-size:12px; color:var(--muted); }
  .controls { display:flex; gap:8px; align-items:center; }
  input, select, button { background:var(--panel); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:7px 11px; font-size:13px; }
  button { cursor:pointer; }
  button:hover { border-color:var(--accent); }
  .layout { flex:1; display:flex; min-height:0; }
  aside.sidebar { inline-size:300px; flex-shrink:0; border-inline-end:1px solid var(--border); overflow:auto; padding:12px; background:#111a2e; display:flex; flex-direction:column; gap:10px; position:sticky; inset-block-start:58px; block-size:calc(100dvh - 58px); transition:margin-inline-start .2s ease; }
  body.sb-collapsed aside.sidebar { margin-inline-start:-300px; }
  @media (prefers-reduced-motion: reduce) { aside.sidebar { transition:none; } }
  .sb-filters { display:flex; flex-direction:column; gap:8px; padding-bottom:10px; border-bottom:1px solid var(--border); }
  .sb-filters input, .sb-filters select { width:100%; }
  .doc-item { padding:8px 10px; border-radius:6px; cursor:pointer; font-size:13px; margin-bottom:4px; word-break:break-word; }
  .doc-item:hover { background:#1e293b; }
  .doc-item.active { background:#0369a1; color:#fff; }
  .doc-sub { font-size:11px; color:var(--muted); }
  .doc-item.active .doc-sub { color:#bae6fd; }
  main { overflow:auto; padding:24px 32px; }
  pre { background:#0b1220; border:1px solid var(--border); border-radius:8px; padding:14px; overflow:auto; white-space:pre-wrap; font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:13px; line-height:1.5; }
  .empty { color:var(--muted); padding:24px; }
  @media (max-width: 780px) { .layout { grid-template-columns:1fr; grid-template-rows:220px 1fr; } }
</style>
</head>
<body>
<header>
  <div class="hdr-left">
    <button id="btn-sb" onclick="const c=document.body.classList.toggle('sb-collapsed');this.setAttribute('aria-expanded',String(!c))" aria-expanded="true" aria-controls="sidebar" aria-label="Toggle sidebar">&#9776;</button>
    <div>
      <h1>AI-KIT Shared Team Docs</h1>
      <div class="meta" id="meta"></div>
    </div>
  </div>
  <div class="controls">
    <button onclick="pullRepo()">Sync Git (Pull)</button>
  </div>
</header>
<div class="layout">
  <aside id="sidebar" class="sidebar" aria-label="Document filters">
    <div class="sb-filters">
      <input id="q" type="text" placeholder="Cerca nei file condivisi..." />
      <select id="projectFilter"><option value="all">All projects</option></select>
      <select id="folderFilter"><option value="all">All folders</option></select>
      <select id="authorFilter"><option value="all">All accounts</option></select>
    </div>
    <div id="list"></div>
  </aside>
  <main id="viewer"><div class="empty">Seleziona un documento o configura team-memory.</div></main>
</div>
<script>
const INIT = __INITIAL_DATA__;
const LANG = INIT.lang || 'en';
if (LANG === 'en') {
  document.getElementById('q').placeholder = 'Search shared docs...';
}
let DOCS = INIT.docs || [];
let CURRENT_DOCS = [];
let INFO = INIT.info || {};
let ACTIVE = DOCS.length ? DOCS[0].path : null;

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function populateFolders() {
  const pSel = document.getElementById('projectFilter');
  const pPrev = pSel.value || 'all';
  const projs = Array.from(new Set(DOCS.map(d => d.project || INFO.project_name || INFO.branch || 'default'))).sort();
  const pLbl = LANG === 'it' ? 'Tutti i progetti' : 'All projects';
  pSel.innerHTML = `<option value="all">${esc(pLbl)}</option>` + projs.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('');
  pSel.value = projs.includes(pPrev) ? pPrev : 'all';

  const sel = document.getElementById('folderFilter');
  const prev = sel.value || 'all';
  const folders = Array.from(new Set(DOCS.map(d => d.path.includes('/') ? d.path.split('/')[0] : '(root)'))).sort();
  const lbl = LANG === 'it' ? 'Tutte le cartelle' : 'All folders';
  sel.innerHTML = `<option value="all">${esc(lbl)}</option>` + folders.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join('');
  sel.value = folders.includes(prev) ? prev : 'all';

  const aSel = document.getElementById('authorFilter');
  const aPrev = aSel.value || 'all';
  const authors = Array.from(new Set(DOCS.flatMap(d => d.authors || ['unknown']))).sort();
  const aLbl = LANG === 'it' ? 'Tutti gli account' : 'All accounts';
  aSel.innerHTML = `<option value="all">${esc(aLbl)}</option>` + authors.map(a => `<option value="${esc(a)}">${esc(a)}</option>`).join('');
  aSel.value = authors.includes(aPrev) ? aPrev : 'all';
}
function render() {
  document.getElementById('meta').textContent = `${DOCS.length} file · branch ${INFO.branch || 'main'} · ${INFO.docs_root || 'non configurato'}`;
  const q = document.getElementById('q').value.trim().toLowerCase();
  const pr = document.getElementById('projectFilter').value;
  const fld = document.getElementById('folderFilter').value;
  const auth = document.getElementById('authorFilter').value;
  const filtered = DOCS.filter(d => {
    const dp = d.project || INFO.project_name || INFO.branch || 'default';
    if (pr !== 'all' && dp !== pr) return false;
    const df = d.path.includes('/') ? d.path.split('/')[0] : '(root)';
    if (fld !== 'all' && df !== fld) return false;
    const dAuths = d.authors || ['unknown'];
    if (auth !== 'all' && !dAuths.includes(auth)) return false;
    return !q || d.path.toLowerCase().includes(q) || d.content.toLowerCase().includes(q) || dAuths.some(a => a.toLowerCase().includes(q));
  });
  CURRENT_DOCS = filtered;
  const list = document.getElementById('list');
  list.innerHTML = filtered.map((d, i) => {
    const cls = d.path === ACTIVE ? 'doc-item active' : 'doc-item';
    const aText = (d.authors || []).join(', ');
    return `<div class="${cls}" onclick="selectDoc(${i})"><div>${esc(d.path)}</div><div class="doc-sub">${d.lines} righe · ${d.size} B · ${esc(aText)}</div></div>`;
  }).join('') || '<div class="empty">Nessun documento trovato.</div>';
  const cur = filtered.find(d => d.path === ACTIVE) || filtered[0];
  if (cur) {
    ACTIVE = cur.path;
    const curAuth = (cur.authors || []).join(', ');
    document.getElementById('viewer').innerHTML = `<h2>${esc(cur.path)}</h2><div class="meta" style="margin-bottom:10px">Account: ${esc(curAuth)}</div><pre>${esc(cur.content)}</pre>`;
  } else {
    document.getElementById('viewer').innerHTML = '<div class="empty">Nessun documento disponibile.</div>';
  }
}
function selectDoc(idx) { const d = CURRENT_DOCS[idx]; if (d) { ACTIVE = d.path; render(); } }
async function pullRepo() {
  const res = await fetch('/api/pull', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
  const data = await res.json();
  if (!data.ok) return alert('Sync fallito: ' + (data.error || 'errore'));
  const r2 = await fetch('/api/docs');
  const d2 = await r2.json();
  DOCS = d2.docs || []; INFO = d2.info || {};
  populateFolders();
  render();
}
document.getElementById('q').addEventListener('input', render);
document.getElementById('projectFilter').addEventListener('change', render);
document.getElementById('folderFilter').addEventListener('change', render);
document.getElementById('authorFilter').addEventListener('change', render);
populateFolders();
render();
</script>
</body>
</html>
"""


def render_html(docs: list[dict[str, Any]], info: dict[str, Any], lang: str = "en") -> str:
    payload = json.dumps({"lang": lang, "docs": docs, "info": info}, ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__INITIAL_DATA__", payload)


def handle_get(path: str, qs: dict[str, list[str]], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    del qs
    cfg = ctx.get("team_cfg") or {}
    if path == "/api/docs":
        root = docs_root_from_cfg(cfg)
        docs = collect_docs(root)
        info = {"git_url": cfg.get("git_url"), "branch": cfg.get("branch"), "docs_root": str(root) if root else None}
        return 200, {"docs": docs, "info": info}
    return 404, {"error": "not found"}


def handle_post(path: str, body: dict[str, Any], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    del body
    cfg = ctx.get("team_cfg") or {}
    if path == "/api/pull":
        sync_res = sync_repo(cfg)
        return (200 if sync_res.get("ok") else 502), sync_res
    return 404, {"error": "not found"}


def build_digest(docs: list[dict[str, Any]], cfg: dict[str, str]) -> dict[str, Any]:
    decisions = next((d for d in docs if d["path"] == "decisions.md"), None)
    lessons = next((d for d in docs if d["path"] == "lessons.md"), None)
    handoffs = [d for d in docs if d["path"].startswith("handoffs/") and not d["path"].endswith("README.md")]
    return {
        "branch": cfg.get("branch", "main"),
        "docs_count": len(docs),
        "decisions_headings": [ln for ln in (decisions["content"].splitlines() if decisions else []) if ln.startswith(("## ", "### "))][-10:],
        "lessons_headings": [ln for ln in (lessons["content"].splitlines() if lessons else []) if ln.startswith(("## ", "### "))][-10:],
        "handoffs": [h["path"] for h in handoffs[-10:]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-KIT Shared Team Docs Web UI.")
    parser.add_argument("--project", default="", help="Project root to read .mcp.json / .ai-kit.json")
    parser.add_argument("--git-url", default="", help="Team memory Git URL")
    parser.add_argument("--branch", default="", help="Team memory Git branch")
    parser.add_argument("--subdir", default="", help="Team memory repo subfolder")
    parser.add_argument("--cache-dir", default="", help="Override local cache directory")
    parser.add_argument("--pull", action="store_true", help="Pull latest docs from Git before serving")
    parser.add_argument("--digest", action="store_true", help="Print JSON team activity digest and exit")
    parser.add_argument("--port", type=int, default=0, help="HTTP port (0 = auto-select)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--export-html", default="", help="Export static HTML snapshot and exit")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="UI language")
    args = parser.parse_args()

    lang = detect_lang(args.lang)
    proj = resolve_project_root(args.project)
    cfg = resolve_team_config(proj, args.git_url, args.branch, args.subdir, args.cache_dir)
    if args.pull:
        sync_repo(cfg)

    root = docs_root_from_cfg(cfg)
    docs = collect_docs(root)
    info = {"git_url": cfg.get("git_url"), "branch": cfg.get("branch"), "docs_root": str(root) if root else None}

    if args.digest:
        print(json.dumps(build_digest(docs, cfg), indent=2, ensure_ascii=False))
        return 0

    if args.export_html:
        out_path = Path(args.export_html).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_html(docs, info, lang=lang), encoding="utf-8")
        print(json.dumps({"action": "export_html", "path": str(out_path), "count": len(docs)}))
        return 0

    for _res in (
        Path(__file__).resolve().parent.parent / "harnkit" / "resources",
        Path(__file__).resolve().parent.parent / "ai-kit" / "resources",
    ):
        if _res.is_dir() and str(_res) not in sys.path:
            sys.path.insert(0, str(_res))
    from harnkit_ui import main as ui_main  # noqa: WPS433
    ui_argv = ["--tab", "team", "--port", str(args.port), "--lang", args.lang]
    if proj:
        ui_argv.extend(["--project", str(proj)])
    if args.no_browser:
        ui_argv.append("--no-browser")
    return ui_main(ui_argv)


if __name__ == "__main__":
    try:
        for _res in (
            Path(__file__).resolve().parent.parent / "harnkit" / "resources",
            Path(__file__).resolve().parent.parent / "ai-kit" / "resources",
        ):
            if _res.is_dir() and str(_res) not in sys.path:
                sys.path.insert(0, str(_res))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("team_web.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
