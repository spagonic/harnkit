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
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

START_MARK = "# --- AI-KIT:HOOKS:START ---"
END_MARK = "# --- AI-KIT:HOOKS:END ---"
_BLOCK_RE = re.compile(
    r"\n?# --- AI-KIT:HOOKS:START ---.*?# --- AI-KIT:HOOKS:END ---\n?",
    re.DOTALL,
)

PRE_COMMIT_BODY = """# --- AI-KIT:HOOKS:START ---
AIKIT_PY=""
for _cand in python3 python; do
  if command -v "$_cand" >/dev/null 2>&1 && "$_cand" -c "import sys" >/dev/null 2>&1; then
    AIKIT_PY="$_cand"; break
  fi
done
AIKIT_SG=""
if [ -f ".harnkit/scripts/secret_guard.py" ]; then AIKIT_SG=".harnkit/scripts/secret_guard.py"; elif [ -f "scripts/secret_guard.py" ]; then AIKIT_SG="scripts/secret_guard.py"; fi
if [ -n "$AIKIT_PY" ] && [ -n "$AIKIT_SG" ]; then
  "$AIKIT_PY" "$AIKIT_SG" --staged || exit 1
elif [ "${HARNKIT_HOOKS_FAIL_CLOSED:-0}" = "1" ]; then
  echo "[HARNKIT] pre-commit blocked: Python or secret_guard.py missing (fail-closed)." >&2
  exit 1
fi
# --- AI-KIT:HOOKS:END ---"""

PRE_PUSH_BODY = """# --- AI-KIT:HOOKS:START ---
AIKIT_PY=""
for _cand in python3 python; do
  if command -v "$_cand" >/dev/null 2>&1 && "$_cand" -c "import sys" >/dev/null 2>&1; then
    AIKIT_PY="$_cand"; break
  fi
done
AIKIT_CHK="${HOME}/.agents/skills/harnkit/scripts/check_install.py"
if [ ! -f "$AIKIT_CHK" ]; then AIKIT_CHK="${HOME}/.agents/skills/ai-kit/scripts/check_install.py"; fi
if [ -n "$AIKIT_PY" ] && [ -f "$AIKIT_CHK" ]; then
  if [ -f ".harnkit/policy.json" ] || [ -f "ai-kit.policy.json" ]; then
    "$AIKIT_PY" "$AIKIT_CHK" --project . --strict --policy --scan-secrets || exit 1
  else
    "$AIKIT_PY" "$AIKIT_CHK" --project . --strict --scan-secrets || exit 1
  fi
elif [ "${HARNKIT_HOOKS_FAIL_CLOSED:-0}" = "1" ]; then
  echo "[HARNKIT] pre-push blocked: Python or check_install.py missing (fail-closed)." >&2
  exit 1
fi
# --- AI-KIT:HOOKS:END ---"""


def _hooks_dir(project: Path) -> Path:
    try:
        proc = subprocess.run(
            ["git", "-C", str(project), "rev-parse", "--git-path", "hooks"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        hp_raw = proc.stdout.strip() if proc.returncode == 0 else ""
        if hp_raw:
            hp = Path(hp_raw).expanduser()
            return hp.resolve() if hp.is_absolute() else (project / hp).resolve()
    except (OSError, subprocess.TimeoutExpired):
        pass
    git_dir = project / ".git"
    if git_dir.is_file():
        # Worktree / submodule fallback: resolve gitdir and commondir
        raw = git_dir.read_text(encoding="utf-8", errors="replace").strip()
        if raw.lower().startswith("gitdir:"):
            target = Path(raw.split(":", 1)[1].strip())
            if not target.is_absolute():
                target = (project / target).resolve()
            commondir = target / "commondir"
            if commondir.is_file():
                rel_common = commondir.read_text(encoding="utf-8", errors="replace").strip()
                cpath = Path(rel_common)
                base = cpath.resolve() if cpath.is_absolute() else (target / cpath).resolve()
                return base / "hooks"
            return target / "hooks"
    return git_dir / "hooks"


def _upsert_hook(hook_path: Path, body: str) -> str:
    existing = hook_path.read_text(encoding="utf-8", errors="replace") if hook_path.is_file() else ""
    if START_MARK in existing and END_MARK not in existing:
        return "corrupt_block"
    if existing.count(START_MARK) != existing.count(END_MARK):
        return "corrupt_block"
    cleaned = _BLOCK_RE.sub("\n", existing).strip()
    if not cleaned:
        new_text = "#!/usr/bin/env sh\n" + body + "\n"
        state = "created"
    else:
        first_line = cleaned.splitlines()[0].strip().lower()
        if first_line.startswith("#!") and not any(tok in first_line for tok in ("/sh", " sh", "bash", "dash", "ash")):
            return "skipped_non_sh_hook"
        if not cleaned.startswith("#!"):
            cleaned = "#!/usr/bin/env sh\n" + cleaned
        new_text = cleaned.rstrip() + "\n\n" + body + "\n"
        state = "updated"
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(hook_path.parent), prefix=f".{hook_path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new_text)
        if os.name != "nt":
            if hook_path.exists():
                orig_mode = hook_path.stat().st_mode & 0o777
                tmp.chmod(orig_mode | 0o111)
            else:
                tmp.chmod(0o755)
        os.replace(tmp, hook_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return state


def _remove_hook(hook_path: Path) -> str:
    if not hook_path.is_file():
        return "absent"
    existing = hook_path.read_text(encoding="utf-8", errors="replace")
    if START_MARK not in existing:
        return "not_managed"
    if END_MARK not in existing:
        return "corrupt_block"
    cleaned = _BLOCK_RE.sub("\n", existing).strip()
    if not cleaned or cleaned in ("#!/usr/bin/env sh", "#!/bin/sh", "#!/usr/bin/env bash", "#!/bin/bash"):
        hook_path.unlink()
        return "removed_file"
    fd, tmp_name = tempfile.mkstemp(dir=str(hook_path.parent), prefix=f".{hook_path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(cleaned + "\n")
        if os.name != "nt":
            orig_mode = hook_path.stat().st_mode & 0o777
            tmp.chmod(orig_mode | 0o111)
        os.replace(tmp, hook_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return "removed_block"


def install_hooks(project: Path, fail_closed: bool = False) -> dict[str, Any]:
    if not (project / ".git").exists():
        return {"ok": False, "error": f"Not a git repository: {project}"}
    hdir = _hooks_dir(project)
    pc_body = PRE_COMMIT_BODY.replace("${HARNKIT_HOOKS_FAIL_CLOSED:-0}", "1") if fail_closed else PRE_COMMIT_BODY
    pp_body = PRE_PUSH_BODY.replace("${HARNKIT_HOOKS_FAIL_CLOSED:-0}", "1") if fail_closed else PRE_PUSH_BODY
    res_pc = _upsert_hook(hdir / "pre-commit", pc_body)
    res_pp = _upsert_hook(hdir / "pre-push", pp_body)
    bad_states = {"corrupt_block", "skipped_non_sh_hook"}
    ok_all = res_pc not in bad_states and res_pp not in bad_states
    out_res: dict[str, Any] = {
        "ok": ok_all,
        "action": "install",
        "project": str(project),
        "hooks_dir": str(hdir),
        "fail_closed": fail_closed,
        "pre_commit": res_pc,
        "pre_push": res_pp,
    }
    if not ok_all:
        if "corrupt_block" in (res_pc, res_pp):
            out_res["error"] = "Corrupt managed hook block detected (missing END marker); refusing to overwrite."
        else:
            out_res["error"] = "Non-POSIX hook shebang detected; refusing to inject shell block."
    return out_res


def uninstall_hooks(project: Path) -> dict[str, Any]:
    if not (project / ".git").exists():
        return {"ok": False, "error": f"Not a git repository: {project}"}
    hdir = _hooks_dir(project)
    if not hdir.is_dir():
        return {"ok": True, "action": "uninstall", "project": str(project), "pre_commit": "absent", "pre_push": "absent"}
    res_pc = _remove_hook(hdir / "pre-commit")
    res_pp = _remove_hook(hdir / "pre-push")
    ok_all = res_pc != "corrupt_block" and res_pp != "corrupt_block"
    out_res: dict[str, Any] = {
        "ok": ok_all,
        "action": "uninstall",
        "project": str(project),
        "pre_commit": res_pc,
        "pre_push": res_pp,
    }
    if not ok_all:
        out_res["error"] = "Corrupt managed hook block detected (missing END marker); refusing to overwrite."
    return out_res


def status_hooks(project: Path) -> dict[str, Any]:
    is_repo = (project / ".git").exists()
    if not is_repo:
        return {
            "ok": True,
            "action": "status",
            "project": str(project),
            "git_repo": False,
            "pre_commit_installed": False,
            "pre_push_installed": False,
        }
    hdir = _hooks_dir(project)
    pc = hdir / "pre-commit"
    pp = hdir / "pre-push"
    return {
        "ok": True,
        "action": "status",
        "project": str(project),
        "git_repo": True,
        "pre_commit_installed": pc.is_file() and START_MARK in pc.read_text(encoding="utf-8", errors="replace"),
        "pre_push_installed": pp.is_file() and START_MARK in pp.read_text(encoding="utf-8", errors="replace"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage AI-KIT Git hooks (pre-commit, pre-push).")
    parser.add_argument("action", choices=["install", "uninstall", "status"], help="Hooks action")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Target Git repository")
    parser.add_argument("--fail-closed", action="store_true", help="Block commit/push if Python or HARNKIT scripts are missing")
    args = parser.parse_args(argv)
    proj = args.project.expanduser().resolve()

    if args.action == "install":
        res = install_hooks(proj, fail_closed=args.fail_closed)
    elif args.action == "uninstall":
        res = uninstall_hooks(proj)
    else:
        res = status_hooks(proj)

    _reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(_reconf):
        _reconf(encoding="utf-8", errors="replace")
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
