#!/usr/bin/env python3
"""hooks_mgr.py — Cross-OS Git hooks manager for AI-KIT (pre-commit + pre-push).

Installs non-destructive AI-KIT hook blocks into .git/hooks/ using markers:
  # --- AI-KIT:HOOKS:START ---
  ...
  # --- AI-KIT:HOOKS:END ---

- pre-commit: runs scripts/secret_guard.py --staged (blocks leaked secrets/PII)
- pre-push:   runs ~/.agents/skills/ai-kit/scripts/check_install.py --project . --strict --scan-secrets
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

START_MARK = "# --- AI-KIT:HOOKS:START ---"
END_MARK = "# --- AI-KIT:HOOKS:END ---"
_BLOCK_RE = re.compile(
    r"\n?# --- AI-KIT:HOOKS:START ---.*?# --- AI-KIT:HOOKS:END ---\n?",
    re.DOTALL,
)

PRE_COMMIT_BODY = """# --- AI-KIT:HOOKS:START ---
AIKIT_PY=$(command -v python3 || command -v python || true)
AIKIT_SG=""
if [ -f ".harnkit/scripts/secret_guard.py" ]; then AIKIT_SG=".harnkit/scripts/secret_guard.py"; elif [ -f "scripts/secret_guard.py" ]; then AIKIT_SG="scripts/secret_guard.py"; fi
if [ -n "$AIKIT_PY" ] && [ -n "$AIKIT_SG" ]; then
  "$AIKIT_PY" "$AIKIT_SG" --staged || exit 1
fi
# --- AI-KIT:HOOKS:END ---"""

PRE_PUSH_BODY = """# --- AI-KIT:HOOKS:START ---
AIKIT_PY=$(command -v python3 || command -v python || true)
AIKIT_CHK="${HOME}/.agents/skills/harnkit/scripts/check_install.py"
if [ ! -f "$AIKIT_CHK" ]; then AIKIT_CHK="${HOME}/.agents/skills/ai-kit/scripts/check_install.py"; fi
if [ -n "$AIKIT_PY" ] && [ -f "$AIKIT_CHK" ]; then
  if [ -f ".harnkit/policy.json" ]; then
    "$AIKIT_PY" "$AIKIT_CHK" --project . --strict --policy .harnkit/policy.json --scan-secrets || exit 1
  elif [ -f "ai-kit.policy.json" ]; then
    "$AIKIT_PY" "$AIKIT_CHK" --project . --strict --policy ai-kit.policy.json --scan-secrets || exit 1
  else
    "$AIKIT_PY" "$AIKIT_CHK" --project . --strict --scan-secrets || exit 1
  fi
fi
# --- AI-KIT:HOOKS:END ---"""


def _hooks_dir(project: Path) -> Path:
    git_dir = project / ".git"
    if git_dir.is_file():
        # Worktree / submodule: "gitdir: <path>"
        raw = git_dir.read_text(encoding="utf-8", errors="replace").strip()
        if raw.lower().startswith("gitdir:"):
            target = Path(raw.split(":", 1)[1].strip())
            if not target.is_absolute():
                target = (project / target).resolve()
            return target / "hooks"
    return git_dir / "hooks"


def _upsert_hook(hook_path: Path, body: str) -> str:
    existing = hook_path.read_text(encoding="utf-8", errors="replace") if hook_path.is_file() else ""
    cleaned = _BLOCK_RE.sub("\n", existing).strip()
    if not cleaned:
        new_text = "#!/usr/bin/env sh\n" + body + "\n"
        state = "created"
    else:
        if not cleaned.startswith("#!"):
            cleaned = "#!/usr/bin/env sh\n" + cleaned
        new_text = cleaned.rstrip() + "\n\n" + body + "\n"
        state = "updated"
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    hook_path.write_text(new_text, encoding="utf-8", newline="\n")
    if os.name != "nt":
        mode = hook_path.stat().st_mode
        hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return state


def _remove_hook(hook_path: Path) -> str:
    if not hook_path.is_file():
        return "absent"
    existing = hook_path.read_text(encoding="utf-8", errors="replace")
    if START_MARK not in existing:
        return "not_managed"
    cleaned = _BLOCK_RE.sub("\n", existing).strip()
    if not cleaned or cleaned in ("#!/usr/bin/env sh", "#!/bin/sh", "#!/usr/bin/env bash", "#!/bin/bash"):
        hook_path.unlink()
        return "removed_file"
    hook_path.write_text(cleaned + "\n", encoding="utf-8", newline="\n")
    return "removed_block"


def install_hooks(project: Path) -> dict[str, Any]:
    hdir = _hooks_dir(project)
    if not hdir.parent.is_dir():
        return {"ok": False, "error": f"Not a git repository: {project}"}
    res_pc = _upsert_hook(hdir / "pre-commit", PRE_COMMIT_BODY)
    res_pp = _upsert_hook(hdir / "pre-push", PRE_PUSH_BODY)
    return {
        "ok": True,
        "action": "install",
        "project": str(project),
        "hooks_dir": str(hdir),
        "pre_commit": res_pc,
        "pre_push": res_pp,
    }


def uninstall_hooks(project: Path) -> dict[str, Any]:
    hdir = _hooks_dir(project)
    if not hdir.is_dir():
        return {"ok": True, "action": "uninstall", "project": str(project), "pre_commit": "absent", "pre_push": "absent"}
    return {
        "ok": True,
        "action": "uninstall",
        "project": str(project),
        "pre_commit": _remove_hook(hdir / "pre-commit"),
        "pre_push": _remove_hook(hdir / "pre-push"),
    }


def status_hooks(project: Path) -> dict[str, Any]:
    hdir = _hooks_dir(project)
    pc = hdir / "pre-commit"
    pp = hdir / "pre-push"
    return {
        "ok": True,
        "action": "status",
        "project": str(project),
        "git_repo": hdir.parent.is_dir(),
        "pre_commit_installed": pc.is_file() and START_MARK in pc.read_text(encoding="utf-8", errors="replace"),
        "pre_push_installed": pp.is_file() and START_MARK in pp.read_text(encoding="utf-8", errors="replace"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage AI-KIT Git hooks (pre-commit, pre-push).")
    parser.add_argument("action", choices=["install", "uninstall", "status"], help="Hooks action")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Target Git repository")
    args = parser.parse_args(argv)
    proj = args.project.expanduser().resolve()

    if args.action == "install":
        res = install_hooks(proj)
    elif args.action == "uninstall":
        res = uninstall_hooks(proj)
    else:
        res = status_hooks(proj)

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    try:
        res_dir = Path(__file__).resolve().parent.parent / "resources"
        if str(res_dir) not in sys.path:
            sys.path.insert(0, str(res_dir))
        from ai_kit_log import run_logged
        raise SystemExit(run_logged("hooks_mgr.py", main))
    except ImportError:
        raise SystemExit(main())
