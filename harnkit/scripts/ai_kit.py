#!/usr/bin/env python3
"""ai_kit.py — Unified HARNKIT CLI & chat-command dispatcher (/harnkit <command>).

Cross-platform entry point for all HARNKIT tools:
  help           Show available commands and usage
  ui             Launch unified HARNKIT Console Web UI (harnkit_ui.py)
  local-doc      Launch LTM panel in HARNKIT Console (alias for `ui --tab ltm`)
  shared-doc     Launch Team Docs panel in HARNKIT Console (alias for `ui --tab team`)
  version        Check global & workspace versions (self_update.py)
  backup         Create backup (if --reason given) and launch Backup panel in HARNKIT Console
  observability  Launch Observability panel in HARNKIT Console
  setup          Run HARNKIT setup/migration wizard (ai_kit_setup.py)
  doctor         Verify global skills, project rules, LTM, and MCP health (check_install.py)
  ltm            Pass-through to project LTM CLI (.harnkit/ltm/bin/ltm.py)
  mcp-probe      Probe configured MCP servers in .mcp.json (mcp_probe.py)
"""

from __future__ import annotations

import argparse
import ctypes
import json
import locale
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS_DIR.parent
RESOURCES_DIR = SKILL_ROOT / "resources"

def _harnkit_version() -> str:
    setup_py = SCRIPTS_DIR / "ai_kit_setup.py"
    if setup_py.is_file():
        try:
            text = setup_py.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'^AI_KIT_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    return "unknown"


COMMANDS_EN: list[tuple[str, str]] = [
    ("help", "List available commands and options"),
    ("prereqs", "Pre-check OS prerequisites and install guide (prereq_check.py)"),
    ("ui", "Launch unified HARNKIT Console Web UI (--tab overview|ltm|backup|observability|team)"),
    ("local-doc", "Launch LTM local memory panel in HARNKIT Console (alias for `ui --tab ltm`)"),
    ("shared-doc", "Launch Team Docs panel in HARNKIT Console (alias for `ui --tab team`)"),
    ("version", "Show global, workspace, and remote versions (read-only)"),
    ("projects", "List all registered HARNKIT projects & versions, auto-pruning deleted ones"),
    ("update", "Apply updates to global skills and workspace(s) (--all, --scan-dir, --projects, --wizard-mode)"),
    ("backup", "Create backup (if --reason) and launch Backup panel in HARNKIT Console"),
    ("observability", "Launch Observability panel in HARNKIT Console to search/filter/purge JSONL logs"),
    ("setup", "Run project setup/migration wizard (ai_kit_setup.py)"),
    ("doctor", "Full health check for global skills, project, LTM & MCP (check_install.py)"),
    ("ci-check", "CI/PR gate: strict check + org policy (.harnkit/policy.json) + secret scan"),
    ("secret-scan", "Scan files or staged Git diff for secrets/PII (secret_guard.py)"),
    ("hooks", "Install/uninstall/check pre-commit & pre-push Git hooks (hooks_mgr.py)"),
    ("digest", "Team shared activity digest on team-memory (team_web.py --digest)"),
    ("doc-merge", "Detect redundant/conflicting docs & merge safely (doc_merge.py)"),
    ("promote", "Promote local LTM checkpoint/concept to shared docs (doc_merge.py --promote)"),
    ("sync", "Check/sync global skills & harness alignment with provenance (sync_mgr.py)"),
    ("telemetry", "Real harness transcript telemetry: tokens, tool calls, skill usage"),
    ("ltm", "Pass-through to LTM CLI (health, search, sessions, harmonize, ...)"),
    ("mcp-probe", "Probe configured MCP servers in .mcp.json (mcp_probe.py)"),
    ("install-cli", "Install global `harnkit` terminal command (Windows/macOS/Linux)"),
]

COMMANDS_IT: list[tuple[str, str]] = [
    ("help", "Elenca comandi disponibili e parametri"),
    ("prereqs", "Pre-check prerequisiti di sistema e guida installazione (prereq_check.py)"),
    ("ui", "Avvia Web UI unificata HARNKIT Console (--tab overview|ltm|backup|observability|team)"),
    ("local-doc", "Avvia pannello LTM nella HARNKIT Console (alias di `ui --tab ltm`)"),
    ("shared-doc", "Avvia pannello Team Docs nella HARNKIT Console (alias di `ui --tab team`)"),
    ("version", "Mostra versione globale, workspace e remota (sola lettura)"),
    ("projects", "Elenca tutti i progetti HARNKIT registrati con versioni e auto-pulizia eliminati"),
    ("update", "Applica aggiornamenti a skill globali e workspace (--all, --scan-dir, --projects, --wizard-mode)"),
    ("backup", "Esegue backup (se --reason) e apre pannello Backup nella HARNKIT Console"),
    ("observability", "Apre pannello Observability nella HARNKIT Console per log JSONL"),
    ("setup", "Avvia wizard setup/migrazione progetto (ai_kit_setup.py)"),
    ("doctor", "Diagnostica completa skill globali, progetto, LTM e MCP (check_install.py)"),
    ("ci-check", "Gate CI/PR: verifica strict + org policy (.harnkit/policy.json) + secret scan"),
    ("secret-scan", "Scansione segreti/PII su file o staged Git (secret_guard.py)"),
    ("hooks", "Installa/rimuovi/verifica Git hooks pre-commit e pre-push (hooks_mgr.py)"),
    ("digest", "Riepilogo attività team condivisa su team-memory (team_web.py --digest)"),
    ("doc-merge", "Rileva doc ridondanti/in conflitto e unisce in sicurezza (doc_merge.py)"),
    ("promote", "Promuove un concetto/checkpoint LTM locale verso doc condivisa (doc_merge.py --promote)"),
    ("sync", "Verifica/sincronizza skill globali e allineamento harness con provenienza (sync_mgr.py)"),
    ("telemetry", "Telemetria reale da transcript harness: token API, tool call, uso skill"),
    ("ltm", "Passthrough CLI LTM (health, search, sessions, harmonize, ...)"),
    ("mcp-probe", "Testa server MCP configurati in .mcp.json (mcp_probe.py)"),
    ("install-cli", "Installa comando globale `harnkit` per terminale (Windows/macOS/Linux)"),
]

COMMANDS = COMMANDS_EN  # Backward-compatible alias


def detect_lang(override: str = "auto", project: Path | None = None) -> str:
    if override in ("en", "it"):
        return override
    env_lang = os.environ.get("AI_KIT_LANG", "").strip().lower()
    if env_lang.startswith("it"):
        return "it"
    if env_lang.startswith("en"):
        return "en"
    for cfg_cand in (project / ".harnkit" / "config.json", project / ".ai-kit.json") if project else ():
        if cfg_cand.is_file():
            try:
                cfg_lang = str(json.loads(cfg_cand.read_text(encoding="utf-8")).get("language", "")).strip().lower()
                if cfg_lang in ("en", "it"):
                    return cfg_lang
            except Exception:
                pass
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


def _upsert_profile_block(profile_path: Path, block: str) -> bool:
    start, end = "# >>> HARNKIT CLI >>>", "# <<< HARNKIT CLI <<<"
    # Clean legacy AI-KIT CLI block if present
    legacy_start, legacy_end = "# >>> AI-KIT CLI >>>", "# <<< AI-KIT CLI <<<"
    wrapped = f"{start}\n{block.rstrip()}\n{end}\n"
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    text = profile_path.read_text(encoding="utf-8", errors="replace") if profile_path.is_file() else ""
    if legacy_start in text and legacy_end in text:
        text = re.sub(re.escape(legacy_start) + r"[\s\S]*?" + re.escape(legacy_end) + r"\r?\n?", "", text)
    if start in text and end in text:
        new_text = re.sub(re.escape(start) + r"[\s\S]*?" + re.escape(end) + r"\r?\n?", lambda _m: wrapped, text)
    else:
        new_text = (text.rstrip() + "\n\n" if text.strip() else "") + wrapped
    if new_text == text:
        return False
    profile_path.write_text(new_text, encoding="utf-8")
    return True


def _ensure_windows_user_path(bin_dir: Path) -> bool:
    """Ensure bin_dir is in Windows HKCU\\Environment\\Path so harnkit.cmd works in any shell."""
    if os.name != "nt":
        return False
    try:
        import winreg  # noqa: WPS433

        target = str(bin_dir)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                cur_val, val_type = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                cur_val, val_type = "", winreg.REG_EXPAND_SZ
            parts = [p.strip() for p in str(cur_val).split(";") if p.strip()]
            if any(p.rstrip("\\/").lower() == target.rstrip("\\/").lower() for p in parts):
                return False
            new_val = f"{cur_val.rstrip(';')};{target}" if cur_val.strip() else target
            winreg.SetValueEx(key, "Path", 0, val_type if val_type in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ, new_val)
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None)
        except Exception:
            pass
        return True
    except Exception:
        return False


def _sync_skills_from_clone() -> list[str]:
    """When install-cli is run from a cloned repo, copy harnkit/caveman/team-memory-mcp to ~/.agents/skills/."""
    import shutil  # noqa: WPS433

    skills_root = (Path.home() / ".agents" / "skills").resolve()
    repo_root = SKILL_ROOT.parent.resolve()
    if repo_root == skills_root or not (repo_root / "caveman").is_dir():
        return []
    skills_root.mkdir(parents=True, exist_ok=True)
    synced: list[str] = []
    for pkg in ("harnkit", "caveman", "team-memory-mcp"):
        src = repo_root / pkg
        dst = skills_root / pkg
        if not src.is_dir():
            continue
        shutil.copytree(
            src,
            dst,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        # Best-effort cleanup of stale files without deleting `dst` itself (avoids Windows WinError 32).
        for old_item in sorted(dst.rglob("*"), key=lambda p: -len(str(p))):
            if "__pycache__" in old_item.parts:
                continue
            rel = old_item.relative_to(dst)
            if not (src / rel).exists():
                try:
                    if old_item.is_file() or old_item.is_symlink():
                        old_item.unlink()
                    elif old_item.is_dir() and not any(old_item.iterdir()):
                        old_item.rmdir()
                except (OSError, subprocess.TimeoutExpired):
                    pass
        synced.append(str(dst))
    return synced


def install_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="harnkit install-cli", description="Install global `harnkit` terminal command (plus `ai-kit` compatibility alias).")
    ap.add_argument("--bin-dir", type=Path, default=None, help="Override target shim directory")
    ap.add_argument("--no-profile", action="store_true", help="Do not modify shell profile ($PROFILE / .bashrc / .zshrc)")
    ap.add_argument("--json", action="store_true", help="Output JSON result")
    args = ap.parse_args(argv)

    is_win = os.name == "nt"
    bin_dir = (args.bin_dir or (Path.home() / (".agents/bin" if is_win else ".local/bin"))).expanduser().resolve()
    bin_dir.mkdir(parents=True, exist_ok=True)

    synced_skills: list[str] = []
    target_py = (SCRIPTS_DIR / "ai_kit.py").resolve()
    if not args.no_profile and args.bin_dir is None:
        synced_skills = _sync_skills_from_clone()
        global_ai_kit = (Path.home() / ".agents" / "skills" / "harnkit" / "scripts" / "ai_kit.py").resolve()
        if global_ai_kit.is_file():
            target_py = global_ai_kit

    created: list[str] = []

    sh_q = shlex.quote(target_py.as_posix())
    ps_q = str(target_py).replace("'", "''")
    for cmd_name, extra_env in (("harnkit", ""), ("ai-kit", "HARNKIT_LEGACY_ALIAS=1 ")):
        sh_path = bin_dir / cmd_name
        sh_path.write_text(
            "#!/usr/bin/env sh\n"
            f'if command -v python3 >/dev/null 2>&1; then exec env {extra_env}python3 {sh_q} "$@"; fi\n'
            f'exec env {extra_env}python {sh_q} "$@"\n',
            encoding="utf-8",
            newline="\n",
        )
        if not is_win:
            os.chmod(sh_path, 0o755)  # noqa: S103 — executable CLI shim
        created.append(str(sh_path))

    if is_win:
        for cmd_name, extra_set in (("harnkit", ""), ("ai-kit", "setlocal\r\nset HARNKIT_LEGACY_ALIAS=1\r\n")):
            cmd_content = f'@echo off\r\n{extra_set}python "{target_py}" %*\r\n'
            cmd_path = bin_dir / f"{cmd_name}.cmd"
            cmd_path.write_text(cmd_content, encoding="utf-8", newline="")
            created.append(str(cmd_path))
            local_app = os.environ.get("LOCALAPPDATA", "").strip()
            if args.bin_dir is None and local_app:
                win_apps = Path(local_app) / "Microsoft" / "WindowsApps"
                if win_apps.is_dir():
                    try:
                        wa_cmd = win_apps / f"{cmd_name}.cmd"
                        wa_cmd.write_text(cmd_content, encoding="utf-8", newline="")
                        created.append(str(wa_cmd))
                    except OSError:
                        pass

    profiles_updated: list[str] = []
    if not args.no_profile:
        if is_win:
            ps_block = (
                f"function harnkit {{ python '{ps_q}' @args }}\n"
                f"function ai-kit {{ $env:HARNKIT_LEGACY_ALIAS=\"1\"; try {{ python '{ps_q}' @args }} finally {{ Remove-Item Env:HARNKIT_LEGACY_ALIAS -ErrorAction SilentlyContinue }} }}"
            )
            ps_candidates: list[Path] = []
            for shell_exe in ("pwsh", "powershell"):
                try:
                    pr = subprocess.run([shell_exe, "-NoProfile", "-Command", "$PROFILE"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, check=False)
                    if pr.returncode == 0 and pr.stdout.strip():
                        ps_candidates.append(Path(pr.stdout.strip().splitlines()[-1].strip()))
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if not ps_candidates:
                ps_candidates.append(Path.home() / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1")
            seen_prof: set[Path] = set()
            for prof in ps_candidates:
                res_p = prof.resolve()
                if res_p not in seen_prof:
                    seen_prof.add(res_p)
                    if _upsert_profile_block(prof, ps_block):
                        profiles_updated.append(str(prof))
        else:
            path_line = f"export PATH={shlex.quote(str(bin_dir))}:$PATH"
            for rc in (Path.home() / ".zshrc", Path.home() / ".bashrc", Path.home() / ".profile"):
                if rc.is_file():
                    if _upsert_profile_block(rc, path_line):
                        profiles_updated.append(str(rc))
            if not profiles_updated and str(bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
                rc = Path.home() / (".zshrc" if "zsh" in os.environ.get("SHELL", "") else ".bashrc")
                if _upsert_profile_block(rc, path_line):
                    profiles_updated.append(str(rc))

    win_path_updated = False
    if not args.no_profile and args.bin_dir is None and is_win:
        win_path_updated = _ensure_windows_user_path(bin_dir)

    payload = {
        "status": "installed",
        "os": "windows" if is_win else "posix",
        "shims": created,
        "profiles_updated": profiles_updated,
        "windows_user_path_updated": win_path_updated,
        "skills_synced": synced_skills,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"[OK] Comando globale `harnkit` (alias `ai-kit`) installato in: {', '.join(created)}")
        if profiles_updated:
            print(f"[OK] Profili shell aggiornati: {', '.join(profiles_updated)} (riavvia terminale per usare `harnkit` ovunque)")
        else:
            print("[OK] Profilo shell già aggiornato (o --no-profile). Riavvia terminale e usa `harnkit help`.")
    return 0


def _print_ltm_human(subcmd: str, raw: str) -> None:
    """Render ltm.py JSON output as a readable summary while keeping raw fallback."""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError:
        print(raw)
        return
    if not isinstance(data, dict):
        print(raw)
        return

    if subcmd == "health":
        overall = str(data.get("overall", "unknown")).upper()
        print(f"[{overall}] LTM Health ({data.get('state', '')})")
        print(f"  Ledger integrity : {data.get('ledger_integrity')}")
        print(f"  Budget / E2E     : {data.get('budget_status')} / {data.get('e2e_probe')}")
        print(f"  Mode             : {data.get('hook_status')}")
        sem = data.get("semantic_coverage") or {}
        if sem:
            print(f"  Last checkpoint  : {sem.get('last_checkpoint_age_hours')}h ago ({sem.get('status')})")
        return

    for k, v in data.items():
        if isinstance(v, list):
            print(f"  {k} ({len(v)}):")
            for item in v[:15]:
                if isinstance(item, dict):
                    summary = item.get("summary") or item.get("path") or item.get("session_id") or item.get("id") or json.dumps(item, ensure_ascii=False)
                    print(f"    - {summary}")
                else:
                    print(f"    - {item}")
            if len(v) > 15:
                print(f"    ... (+{len(v) - 15} more)")
        elif isinstance(v, dict):
            compact = ", ".join(f"{sk}={sv}" for sk, sv in v.items())
            print(f"  {k}: {compact}")
        else:
            print(f"  {k}: {v}")


def _resolve_project(project_arg: str) -> Path:
    return Path(project_arg).expanduser().resolve() if project_arg.strip() else Path.cwd().resolve()


def _is_harnkit_project(proj: Path) -> bool:
    return any(
        (proj / rel).exists()
        for rel in (".harnkit/config.json", ".ai-kit.json", "AGENTS.md", ".harnkit/ltm", "ltm")
    )


def _require_project(cmd: str, proj: Path, lang: str) -> bool:
    if _is_harnkit_project(proj):
        return True
    msg = (
        f"[INFO] `{cmd}` richiede un progetto HARNKIT. Spostati in un progetto, passa `--project <path>`, oppure inizializza con `harnkit setup`."
        if lang == "it"
        else f"[INFO] `{cmd}` requires a HARNKIT project. Run inside a project, pass `--project <path>`, or initialize with `harnkit setup`."
    )
    print(msg, file=sys.stderr)
    return False


def _run(cmd: list[str], cwd: Path | None = None, lang: str = "en") -> int:
    proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=2)
        print("\n[OK] Arrestato (Ctrl+C)." if lang == "it" else "\n[OK] Stopped (Ctrl+C).")
        return 0


def print_help(as_json: bool = False, lang: str = "en") -> int:
    ver = _harnkit_version()
    items = COMMANDS_IT if lang == "it" else COMMANDS_EN
    if as_json:
        print(json.dumps({"version": ver, "lang": lang, "commands": [{"name": k, "description": v} for k, v in items]}, indent=2, ensure_ascii=False))
        return 0
    print(f"HARNKIT v{ver} Unified CLI (/harnkit <command> [args])\n")
    for name, desc in items:
        print(f"  {name:<14} {desc}")
    print("\nOpzioni globali: --project <path>  --lang <auto|en|it>  --version" if lang == "it" else "\nGlobal options: --project <path>  --lang <auto|en|it>  --version")
    print("Esempi:" if lang == "it" else "Examples:")
    print("  harnkit ui")
    print("  harnkit ui --tab backup")
    print("  harnkit local-doc")
    print("  harnkit shared-doc --pull")
    print("  harnkit version")
    print("  harnkit update --scan-dir ~/projects")
    print("  harnkit backup --reason \"pre-refactor\"")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("command", nargs="?", default="help")
    parser.add_argument("--project", default="", help="Target project path (default: cwd)")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="Output language")
    parser.add_argument("-v", "-V", "--version", action="store_true", help="Print HARNKIT version and exit")
    known, rest = parser.parse_known_args(argv)

    cmd = known.command.lower().strip()
    proj = _resolve_project(known.project)
    lang = detect_lang(known.lang, proj)

    if os.environ.get("HARNKIT_LEGACY_ALIAS") == "1" and "--json" not in rest:
        print(
            "[NOTICE] AI-KIT è ora HARNKIT! Usa `harnkit <comando>` oppure `/harnkit <comando>`."
            if lang == "it"
            else "[NOTICE] AI-KIT has been renamed to HARNKIT! Use `harnkit <command>` or `/harnkit <command>`.",
            file=sys.stderr,
        )

    if known.version or cmd in ("-v", "-V", "--version"):
        ver = _harnkit_version()
        if "--json" in rest:
            print(json.dumps({"version": ver}))
        else:
            print(f"HARNKIT v{ver}")
        return 0

    if cmd in ("help", "-h", "--help"):
        return print_help(as_json=("--json" in rest), lang=lang)

    if cmd not in ("version", "projects") and "--json" not in rest:
        print(f"[HARNKIT v{_harnkit_version()}]", file=sys.stderr)

    if cmd in ("prereqs", "prereq"):
        prereq_py = SCRIPTS_DIR / "prereq_check.py"
        return _run([sys.executable, str(prereq_py), "--lang", lang, *rest], cwd=proj, lang=lang)

    if cmd == "ui":
        ui_py = next((p for p in (proj / ".harnkit" / "scripts" / "harnkit_ui.py", RESOURCES_DIR / "harnkit_ui.py") if p.is_file()), RESOURCES_DIR / "harnkit_ui.py")
        ui_args = list(rest) if "--lang" in rest else ["--lang", lang, *rest]
        if "--project" not in ui_args:
            ui_args = ["--project", str(proj), *ui_args]
        return _run([sys.executable, str(ui_py), *ui_args], cwd=proj, lang=lang)

    if cmd == "local-doc":
        if not _require_project(cmd, proj, lang):
            return 2
        if "--export-html" in rest:
            ltm_web = next((p for p in (proj / ".harnkit" / "ltm" / "bin" / "ltm_web.py", proj / "ltm" / "bin" / "ltm_web.py", RESOURCES_DIR / "ltm_web.py") if p.is_file()), None)
            if not ltm_web:
                print(f"[ERR] {proj / '.harnkit' / 'ltm' / 'bin' / 'ltm_web.py'} non trovato. Esegui prima `/harnkit setup`.", file=sys.stderr)
                return 1
            lw_args = list(rest) if "--lang" in rest else ["--lang", lang, *rest]
            return _run([sys.executable, str(ltm_web), *lw_args], cwd=proj, lang=lang)
        ui_py = next((p for p in (proj / ".harnkit" / "scripts" / "harnkit_ui.py", RESOURCES_DIR / "harnkit_ui.py") if p.is_file()), RESOURCES_DIR / "harnkit_ui.py")
        ui_args = ["--project", str(proj), "--tab", "ltm", *(list(rest) if "--lang" in rest else ["--lang", lang, *rest])]
        return _run([sys.executable, str(ui_py), *ui_args], cwd=proj, lang=lang)

    if cmd == "shared-doc":
        if not _require_project(cmd, proj, lang):
            return 2
        if "--export-html" in rest or "--digest" in rest or "--pull" in rest:
            team_web = SKILL_ROOT.parent / "team-memory-mcp" / "team_web.py"
            if not team_web.is_file():
                print(f"[ERR] {team_web} non trovato.", file=sys.stderr)
                return 1
            tw_args = list(rest) if "--lang" in rest else ["--lang", lang, *rest]
            return _run([sys.executable, str(team_web), "--project", str(proj), *tw_args], cwd=proj, lang=lang)
        ui_py = next((p for p in (proj / ".harnkit" / "scripts" / "harnkit_ui.py", RESOURCES_DIR / "harnkit_ui.py") if p.is_file()), RESOURCES_DIR / "harnkit_ui.py")
        ui_args = ["--project", str(proj), "--tab", "team", *(list(rest) if "--lang" in rest else ["--lang", lang, *rest])]
        return _run([sys.executable, str(ui_py), *ui_args], cwd=proj, lang=lang)

    if cmd == "version":
        self_update = SCRIPTS_DIR / "self_update.py"
        args = [a for a in rest if a != "--apply"]
        if not any(a in args for a in ("--check", "--status")):
            args = ["--status", *args]
        if "--project" not in args and "--scan-dir" not in args and "--projects" not in args:
            args = ["--project", str(proj), *args]
        return _run([sys.executable, str(self_update), *args], cwd=proj, lang=lang)

    if cmd == "projects":
        self_update = SCRIPTS_DIR / "self_update.py"
        args = [a for a in rest if a != "--apply"]
        if "--status" not in args:
            args = ["--status", *args]
        if "--all" not in args:
            args = ["--all", *args]
        return _run([sys.executable, str(self_update), *args], cwd=proj, lang=lang)

    if cmd == "update":
        self_update = SCRIPTS_DIR / "self_update.py"
        args = [a for a in rest if a != "--apply"]
        has_scope = any(a == f or a.startswith(f + "=") for a in args for f in ("--project", "--scan-dir", "--projects", "--all"))
        val_flags = {"--repo", "--branch", "--skills-root", "--token", "--base-url", "--project", "--ttl-hours", "--wizard-mode", "--projects", "--scan-dir", "--policy-url"}
        has_pos = any(
            not a.startswith("-") and (i == 0 or args[i - 1] not in val_flags)
            for i, a in enumerate(args)
        )
        cmd_args = ["--apply", *([] if (has_scope or has_pos) else ["--project", str(proj)]), *args]
        if not any(a == "--wizard-mode" or a.startswith("--wizard-mode=") for a in cmd_args) and sys.stdin.isatty():
            cmd_args.extend(["--wizard-mode", "auto"])
        return _run([sys.executable, str(self_update), *cmd_args], cwd=proj, lang=lang)

    if cmd == "backup":
        bk_py = next((p for p in (proj / ".harnkit" / "scripts" / "backup.py", proj / "scripts" / "backup.py", RESOURCES_DIR / "backup.py") if p.is_file()), RESOURCES_DIR / "backup.py")
        bk_web = next((p for p in (proj / ".harnkit" / "scripts" / "backup_web.py", proj / "scripts" / "backup_web.py", RESOURCES_DIR / "backup_web.py") if p.is_file()), RESOURCES_DIR / "backup_web.py")

        no_web = "--no-web" in rest
        web_args = [a for a in rest if a != "--no-web"]
        reason = ""
        if "--reason" in web_args:
            idx = web_args.index("--reason")
            if idx + 1 < len(web_args):
                reason = web_args[idx + 1]
                web_args = web_args[:idx] + web_args[idx + 2:]
            else:
                web_args = web_args[:idx]
        else:
            for i, wa in enumerate(list(web_args)):
                if wa.startswith("--reason="):
                    reason = wa.split("=", 1)[1]
                    web_args = web_args[:i] + web_args[i + 1:]
                    break

        if reason or no_web:
            if not _require_project(cmd, proj, lang):
                return 2
            bk_cmd = [sys.executable, str(bk_py), "--project", str(proj)]
            if reason:
                bk_cmd += ["--reason", reason]
            rc = _run(bk_cmd, cwd=proj, lang=lang)
            if rc != 0 or no_web:
                return rc
        bw_args = list(web_args) if "--lang" in web_args else ["--lang", lang, *web_args]
        return _run([sys.executable, str(bk_web), "--project", str(proj), *bw_args], cwd=proj, lang=lang)

    if cmd == "setup":
        setup_py = SCRIPTS_DIR / "ai_kit_setup.py"
        setup_val_flags = {
            "--profile", "--backup-location", "--tmp-dir", "--language", "--lang", "--caveman-level",
            "--team-git-url", "--team-branch", "--team-subdir", "--team-gh-user", "--team-git-email",
            "--policy-url", "--author", "--harnesses", "--mcp-server-path", "--log-retention-days",
        }
        pos_args: list[Path] = []
        skip_next = False
        for a in rest:
            if skip_next:
                skip_next = False
                continue
            if a in setup_val_flags:
                skip_next = True
                continue
            if not a.startswith("-"):
                pos_args.append(Path(a))
        has_dir_arg = bool(pos_args)
        lang_args = ["--lang", known.lang] if known.lang != "auto" else []
        target_args = rest if (has_dir_arg and not known.project) else [str(proj), *rest]
        rc = _run([sys.executable, str(setup_py), *target_args, *lang_args], cwd=proj, lang=lang)
        if rc == 0 and "--dry-run" not in rest:
            try:
                import self_update as _su  # noqa: WPS433
                if not has_dir_arg or known.project.strip():
                    _su.register_project(proj)
                for d in pos_args:
                    if d.expanduser().is_dir():
                        _su.register_project(d)
            except Exception:
                pass
        return rc

    if cmd in ("doctor", "check"):
        check_py = SCRIPTS_DIR / "check_install.py"
        args = [a for a in rest if a != "--no-mcp"]
        is_harnkit_proj = any((proj / rel).is_file() for rel in (".harnkit/config.json", ".ai-kit.json", "AGENTS.md"))
        if "--project" not in args and (known.project.strip() or is_harnkit_proj):
            args = ["--project", str(proj), *args]
        elif "--project" not in args and "--json" not in args:
            print(f"[INFO] {proj} is not a HARNKIT project — running global health check only.", file=sys.stderr)
        if "--with-mcp" not in args and "--no-mcp" not in rest:
            args = ["--with-mcp", *args]
        if "--strict" not in args:
            args = ["--strict", *args]
        rc = _run([sys.executable, str(check_py), *args], cwd=proj, lang=lang)
        try:
            import self_update as _su  # noqa: WPS433
            if is_harnkit_proj or known.project.strip():
                _su.register_project(proj)
        except Exception:
            pass
        return rc

    if cmd == "ci-check":
        if not _require_project(cmd, proj, lang):
            return 2
        check_py = SCRIPTS_DIR / "check_install.py"
        return _run([sys.executable, str(check_py), "--project", str(proj), "--strict", "--policy", "--scan-secrets", *rest], cwd=proj, lang=lang)

    if cmd == "secret-scan":
        if not rest and not known.project.strip() and not _require_project(cmd, proj, lang):
            return 2
        sg_py = next((p for p in (proj / ".harnkit" / "scripts" / "secret_guard.py", proj / "scripts" / "secret_guard.py", RESOURCES_DIR / "secret_guard.py") if p.is_file()), RESOURCES_DIR / "secret_guard.py")
        return _run([sys.executable, str(sg_py), *rest], cwd=proj, lang=lang)

    if cmd == "digest":
        if not _require_project(cmd, proj, lang):
            return 2
        team_web = SKILL_ROOT.parent / "team-memory-mcp" / "team_web.py"
        if not team_web.is_file():
            print(f"[ERR] team_web.py not found: {team_web}", file=sys.stderr)
            return 1
        return _run([sys.executable, str(team_web), "--project", str(proj), "--digest", *rest], cwd=proj, lang=lang)

    if cmd == "doc-merge":
        if not _require_project(cmd, proj, lang):
            return 2
        dm_py = next((p for p in (proj / ".harnkit" / "scripts" / "doc_merge.py", proj / "scripts" / "doc_merge.py", RESOURCES_DIR / "doc_merge.py") if p.is_file()), RESOURCES_DIR / "doc_merge.py")
        dm_args = list(rest) if "--project" in rest else ["--project", str(proj), *rest]
        return _run([sys.executable, str(dm_py), *dm_args], cwd=proj, lang=lang)

    if cmd == "promote":
        if not _require_project(cmd, proj, lang):
            return 2
        dm_py = next((p for p in (proj / ".harnkit" / "scripts" / "doc_merge.py", proj / "scripts" / "doc_merge.py", RESOURCES_DIR / "doc_merge.py") if p.is_file()), RESOURCES_DIR / "doc_merge.py")
        pm_args = ["--promote", *(list(rest) if "--project" in rest else ["--project", str(proj), *rest])]
        return _run([sys.executable, str(dm_py), *pm_args], cwd=proj, lang=lang)

    if cmd == "sync":
        sync_py = SCRIPTS_DIR / "sync_mgr.py"
        s_args = list(rest) if "--project" in rest else ["--project", str(proj), *rest]
        return _run([sys.executable, str(sync_py), *s_args], cwd=proj, lang=lang)

    if cmd == "telemetry":
        if "--web" in rest:
            obs_web = next((p for p in (proj / ".harnkit" / "scripts" / "observability_web.py", proj / "scripts" / "observability_web.py", RESOURCES_DIR / "observability_web.py") if p.is_file()), RESOURCES_DIR / "observability_web.py")
            w_args = [a for a in rest if a != "--web"]
            if "--lang" not in w_args:
                w_args = ["--lang", lang, *w_args]
            return _run([sys.executable, str(obs_web), *w_args], cwd=proj, lang=lang)
        tel_py = next((p for p in (proj / ".harnkit" / "scripts" / "transcript_telemetry.py", proj / "scripts" / "transcript_telemetry.py", RESOURCES_DIR / "transcript_telemetry.py") if p.is_file()), RESOURCES_DIR / "transcript_telemetry.py")
        return _run([sys.executable, str(tel_py), *rest], cwd=proj, lang=lang)

    if cmd == "ltm":
        if not _require_project(cmd, proj, lang):
            return 2
        ltm_py = proj / ".harnkit" / "ltm" / "bin" / "ltm.py"
        if not ltm_py.is_file():
            ltm_py = proj / "ltm" / "bin" / "ltm.py"
        if not ltm_py.is_file():
            print(f"[ERR] {proj / '.harnkit' / 'ltm' / 'bin' / 'ltm.py'} non trovato. Esegui prima `/harnkit setup`.", file=sys.stderr)
            return 1
        want_json = "--json" in rest
        ltm_args = [a for a in rest if a != "--json"]
        if want_json:
            return _run([sys.executable, str(ltm_py), *ltm_args], cwd=proj, lang=lang)
        try:
            proc = subprocess.run([sys.executable, str(ltm_py), *ltm_args], cwd=str(proj), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"[ERR] ltm.py failed: {exc}", file=sys.stderr)
            return 124 if isinstance(exc, subprocess.TimeoutExpired) else 1
        if proc.stderr.strip():
            print(proc.stderr.strip(), file=sys.stderr)
        if proc.stdout.strip():
            subcmd = ltm_args[0].lower() if ltm_args else ""
            _print_ltm_human(subcmd, proc.stdout)
        return proc.returncode

    if cmd == "mcp-probe":
        if not _require_project(cmd, proj, lang):
            return 2
        probe_py = next((p for p in (proj / ".harnkit" / "scripts" / "mcp_probe.py", proj / "scripts" / "mcp_probe.py", RESOURCES_DIR / "mcp_probe.py") if p.is_file()), RESOURCES_DIR / "mcp_probe.py")
        probe_args = list(rest)
        cfg_file: Path | None = None
        if "--config" not in probe_args:
            for cand in (proj / ".mcp.json", proj / ".vscode" / "mcp.json"):
                if cand.is_file():
                    cfg_file = cand
                    probe_args.extend(["--config", str(cand)])
                    break
            if cfg_file is None:
                msg = (
                    f"[INFO] Nessun .mcp.json trovato in {proj}. `team-memory-mcp` è opzionale: esegui `harnkit setup -i` per abilitarlo con un repo Git."
                    if lang == "it"
                    else f"[INFO] No .mcp.json found in {proj}. `team-memory-mcp` is optional: run `harnkit setup -i` to enable it with a Git repo."
                )
                print(msg)
                return 1
        if "--server" not in probe_args and cfg_file is not None:
            try:
                cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
                srvs = cfg_data.get("mcpServers") or cfg_data.get("servers") or {}
                if "team-memory" in srvs:
                    probe_args.extend(["--server", "team-memory"])
                elif srvs:
                    probe_args.extend(["--server", next(iter(srvs))])
            except Exception:
                pass
        return _run([sys.executable, str(probe_py), *probe_args], cwd=proj, lang=lang)

    if cmd == "install-cli":
        return install_cli(rest)

    if cmd == "hooks":
        if not _require_project(cmd, proj, lang):
            return 2
        hooks_py = SCRIPTS_DIR / "hooks_mgr.py"
        h_args = list(rest) if "--project" in rest else [*rest, "--project", str(proj)]
        return _run([sys.executable, str(hooks_py), *h_args], cwd=proj, lang=lang)

    if cmd == "observability":
        obs_web = next((p for p in (proj / ".harnkit" / "scripts" / "observability_web.py", proj / "scripts" / "observability_web.py", RESOURCES_DIR / "observability_web.py") if p.is_file()), RESOURCES_DIR / "observability_web.py")
        ow_args = list(rest) if "--lang" in rest else ["--lang", lang, *rest]
        return _run([sys.executable, str(obs_web), *ow_args], cwd=proj, lang=lang)

    print(f"[ERR] Comando sconosciuto: {cmd}\n", file=sys.stderr)
    print_help(lang=lang)
    return 2


if __name__ == "__main__":
    try:
        if str(RESOURCES_DIR) not in sys.path:
            sys.path.insert(0, str(RESOURCES_DIR))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("ai_kit.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            print("\n[OK] Stopped (Ctrl+C).")
            raise SystemExit(130)
    except KeyboardInterrupt:
        print("\n[OK] Stopped (Ctrl+C).")
        raise SystemExit(130)
