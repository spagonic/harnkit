#!/usr/bin/env python3
"""prereq_check.py — AI-KIT Pre-Installation Prerequisites Checker & Guide.

Stdlib-only pre-flight check that inspects the current OS (Windows/macOS/Linux),
reports what is present vs missing (Python >= 3.10, Git, Git identity, gh CLI,
global AI-KIT skills), and prints exact OS-specific commands to install missing items.

Examples:
  python ai-kit/scripts/prereq_check.py
  python ai-kit/scripts/prereq_check.py --strict --json
"""

from __future__ import annotations

import argparse
import ctypes
import json
import locale
import os
import platform
import shutil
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
        val = os.environ.get(var, "").lower()
        if val.startswith("it"):
            return "it"
    if os.name == "nt":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if (lang_id & 0x3FF) == 0x10:  # Primary language ID 0x10 = Italian
                return "it"
        except Exception:
            pass
    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("it"):
            return "it"
    except Exception:
        pass
    return "en"


def detect_os() -> str:
    sys_name = platform.system().lower()
    if sys_name == "windows" or os.name == "nt":
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _run(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def install_hint(tool: str, os_name: str) -> str:
    hints: dict[str, dict[str, str]] = {
        "python": {
            "windows": "winget install Python.Python.3.12  (oppure https://www.python.org/downloads/)",
            "macos": "brew install python@3.12  (oppure https://www.python.org/downloads/)",
            "linux": "sudo apt update && sudo apt install -y python3  (oppure dnf/pacman)",
        },
        "git": {
            "windows": "winget install Git.Git  (oppure https://git-scm.com/download/win)",
            "macos": "xcode-select --install  (oppure brew install git)",
            "linux": "sudo apt update && sudo apt install -y git  (oppure dnf/pacman)",
        },
        "git_identity": {
            "windows": 'git config --global user.name "Tuo Nome"; git config --global user.email "tuo@email.com"',
            "macos": 'git config --global user.name "Tuo Nome" && git config --global user.email "tuo@email.com"',
            "linux": 'git config --global user.name "Tuo Nome" && git config --global user.email "tuo@email.com"',
        },
        "gh": {
            "windows": "winget install GitHub.cli; gh auth login",
            "macos": "brew install gh && gh auth login",
            "linux": "sudo apt install -y gh && gh auth login  (vedi https://cli.github.com/)",
        },
        "global_skills": {
            "windows": 'New-Item -ItemType Directory -Force "$env:USERPROFILE\\.agents\\skills" | Out-Null; Copy-Item -Recurse -Force .\\harnkit,.\\caveman,.\\team-memory-mcp "$env:USERPROFILE\\.agents\\skills\\"',
            "macos": 'mkdir -p "$HOME/.agents/skills" && cp -R ./harnkit ./caveman ./team-memory-mcp "$HOME/.agents/skills/"',
            "linux": 'mkdir -p "$HOME/.agents/skills" && cp -r ./harnkit ./caveman ./team-memory-mcp "$HOME/.agents/skills/"',
        },
    }
    return hints.get(tool, {}).get(os_name, "")


def run_prereq_checks(skills_root: Path | None = None) -> dict[str, Any]:
    os_name = detect_os()
    root = (skills_root or (Path.home() / ".agents" / "skills")).expanduser().resolve()
    items: list[dict[str, Any]] = []

    def add(name: str, ok: bool, required: bool, detail: str, tool_key: str) -> None:
        items.append({
            "name": name,
            "ok": ok,
            "required": required,
            "detail": detail,
            "install_hint": "" if ok else install_hint(tool_key, os_name),
        })

    # 1. Python >= 3.10
    py_ok = sys.version_info >= (3, 10)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    add("python_3_10+", py_ok, True, f"Python {py_ver} ({sys.executable})", "python")

    # 2. Git
    git_bin = shutil.which("git")
    if git_bin:
        rc, out, err = _run([git_bin, "--version"])
        add("git", rc == 0, True, out or err or git_bin, "git")
    else:
        add("git", False, True, "git non trovato nel PATH", "git")

    # 3. Git identity (recommended)
    if git_bin:
        _, g_name, _ = _run([git_bin, "config", "user.name"])
        _, g_email, _ = _run([git_bin, "config", "user.email"])
        id_ok = bool(g_name and g_email)
        id_detail = f"{g_name} <{g_email}>" if id_ok else "git user.name / user.email non configurati"
        add("git_identity", id_ok, False, id_detail, "git_identity")
    else:
        add("git_identity", False, False, "richiede git", "git_identity")

    # 4. GitHub CLI (optional, for multi-account team-memory-mcp)
    gh_bin = shutil.which("gh")
    if gh_bin:
        rc, out, err = _run([gh_bin, "--version"])
        first_line = (out or err).splitlines()[0] if (out or err) else gh_bin
        add("gh_cli", rc == 0, False, first_line, "gh")
    else:
        add("gh_cli", False, False, "non installato (opzionale, serve per --team-gh-user)", "gh")

    # 5. Global HARNKIT skills
    has_main = (root / "harnkit").is_dir() or (root / "ai-kit").is_dir()
    missing_skills = ([] if has_main else ["harnkit"]) + [s for s in ("caveman", "team-memory-mcp") if not (root / s).is_dir()]
    skills_ok = len(missing_skills) == 0
    add(
        "global_skills",
        skills_ok,
        False,
        f"presenti in {root}" if skills_ok else f"mancanti in {root}: {missing_skills}",
        "global_skills",
    )

    missing_required = [i for i in items if i["required"] and not i["ok"]]
    missing_optional = [i for i in items if not i["required"] and not i["ok"]]
    return {
        "os": os_name,
        "skills_root": str(root),
        "ready": len(missing_required) == 0,
        "missing_required_count": len(missing_required),
        "missing_optional_count": len(missing_optional),
        "checks": items,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-KIT pre-installation prerequisites checker & install guide.")
    parser.add_argument("--skills-root", type=Path, default=None, help="Global skills directory (default: ~/.agents/skills)")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default="auto", help="Output language (default: auto-detect OS locale)")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if required prerequisites are missing")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    lang = detect_lang(args.lang)
    report = run_prereq_checks(args.skills_root)
    report["lang"] = lang
    _reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(_reconf):
        _reconf(encoding="utf-8", errors="replace")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        hdr = "HARNKIT Pre-Check Prerequisiti" if lang == "it" else "HARNKIT Prerequisites Pre-Check"
        print(f"{hdr} (OS: {report['os']}, lang: {lang})\n")
        for c in report["checks"]:
            tag = "OK" if c["ok"] else ("MISS" if c["required"] else "OPT")
            print(f"[{tag:4s}] {c['name']}: {c['detail']}")
        missing_with_hints = [c for c in report["checks"] if not c["ok"] and c["install_hint"]]
        if missing_with_hints:
            print("\nGuida installazione elementi mancanti:" if lang == "it" else "\nInstall guide for missing items:")
            for c in missing_with_hints:
                req_lbl = ("obbligatorio" if c["required"] else "opzionale") if lang == "it" else ("required" if c["required"] else "optional")
                print(f"  - {c['name']} ({req_lbl}): {c['install_hint']}")
        ready_txt = ("PRONTO" if report["ready"] else "PREREQUISITI OBBLIGATORI MANCANTI") if lang == "it" else ("READY" if report["ready"] else "MISSING REQUIRED PREREQUISITES")
        lbl = "Stato" if lang == "it" else "Status"
        print(f"\n{lbl}: {ready_txt}")

    if args.strict and not report["ready"]:
        return 1
    return 0


if __name__ == "__main__":
    try:
        res_dir = Path(__file__).resolve().parent.parent / "resources"
        if str(res_dir) not in sys.path:
            sys.path.insert(0, str(res_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("prereq_check.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
