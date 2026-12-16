#!/usr/bin/env python3
"""release.py — End-to-end HARNKIT release automation (bump, build, verify, commit/push, single-latest GitHub release).

Enforces the mandatory release checklist:
  1. Optional version bump in harnkit/scripts/ai_kit_setup.py (--version X.Y.Z or --bump patch|minor|major)
  2. python scripts/build_dist.py --sync-global
  3. python scripts/verify_ai_kit.py
  4. python scripts/test_report.py
  5. git add -A && git commit && git push (when working tree has changes, unless --no-commit)
  6. gh release create v<version> dist/harnkit.zip --latest (replaces if tag exists)
  7. Delete all older GitHub releases + tags so ONLY the latest release remains.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_PY = REPO_ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
VERSION_LINE_RE = re.compile(r'^(AI_KIT_VERSION\s*=\s*")(\d+\.\d+\.\d+)(")', re.MULTILINE)


def _read_current_version() -> str:
    text = SETUP_PY.read_text(encoding="utf-8")
    m = VERSION_LINE_RE.search(text)
    if not m:
        raise RuntimeError(f"AI_KIT_VERSION not found in {SETUP_PY}")
    return m.group(2)


def _bump_semver(ver: str, kind: str) -> str:
    major, minor, patch = (int(x) for x in ver.split("."))
    if kind == "major":
        return f"{major + 1}.0.0"
    if kind == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _write_version(new_ver: str) -> None:
    if not SEMVER_RE.match(new_ver):
        raise ValueError(f"Invalid semver: {new_ver}")
    text = SETUP_PY.read_text(encoding="utf-8")
    updated, count = VERSION_LINE_RE.subn(rf"\g<1>{new_ver}\g<3>", text, count=1)
    if count != 1:
        raise RuntimeError(f"Failed to update AI_KIT_VERSION in {SETUP_PY}")
    SETUP_PY.write_text(updated, encoding="utf-8")


def _run(cmd: list[str], dry_run: bool = False, check: bool = True) -> subprocess.CompletedProcess[str]:
    if dry_run:
        print(f"[DRY-RUN] {' '.join(cmd)}")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}")
    return proc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Automate HARNKIT bump, verify, push, and single-latest GitHub release.")
    parser.add_argument("--version", default="", help="Explicit target version X.Y.Z (default: current AI_KIT_VERSION)")
    parser.add_argument("--bump", choices=["patch", "minor", "major"], default="", help="Increment current version")
    parser.add_argument("--message", default="", help="Git commit message (default: release: HARNKIT v<version>)")
    parser.add_argument("--notes", default="", help="GitHub release notes")
    parser.add_argument("--no-commit", action="store_true", help="Skip git commit/push (use when already committed)")
    parser.add_argument("--skip-tests", action="store_true", help="Skip test_report.py (still runs verify_ai_kit.py)")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without modifying anything")
    args = parser.parse_args(argv)

    cur_ver = _read_current_version()
    if args.version and args.bump:
        parser.error("Use either --version or --bump, not both.")
    target_ver = args.version.strip() or (_bump_semver(cur_ver, args.bump) if args.bump else cur_ver)
    if not SEMVER_RE.match(target_ver):
        parser.error(f"Invalid semver: {target_ver}")

    tag = f"v{target_ver}"
    if target_ver != cur_ver:
        print(f"[STEP] Bump AI_KIT_VERSION: {cur_ver} -> {target_ver}")
        if not args.dry_run:
            _write_version(target_ver)
    else:
        print(f"[STEP] Using current AI_KIT_VERSION: {target_ver}")

    print("[STEP] Build dist/harnkit.zip & sync global skills")
    _run([sys.executable, "scripts/build_dist.py", "--sync-global"], dry_run=args.dry_run)

    print("[STEP] Run verify_ai_kit.py")
    _run([sys.executable, "scripts/verify_ai_kit.py"], dry_run=args.dry_run)

    if not args.skip_tests:
        print("[STEP] Run test_report.py")
        _run([sys.executable, "scripts/test_report.py"], dry_run=args.dry_run)

    if not args.no_commit:
        st = subprocess.run(["git", "status", "--porcelain"], cwd=str(REPO_ROOT), capture_output=True, text=True, check=True)
        if st.stdout.strip():
            msg = args.message.strip() or f"release: HARNKIT {tag}"
            print(f"[STEP] Git commit & push: {msg}")
            _run(["git", "add", "-A"], dry_run=args.dry_run)
            _run(["git", "commit", "-m", msg], dry_run=args.dry_run)
            _run(["git", "push"], dry_run=args.dry_run)
        else:
            print("[STEP] Working tree clean; pushing any unpushed commits")
            _run(["git", "push"], dry_run=args.dry_run)

    # Create/replace GitHub release for `tag`
    zip_path = REPO_ROOT / "dist" / "harnkit.zip"
    notes = args.notes.strip() or f"HARNKIT {tag} — see git log for details."
    rel_list_proc = _run(["gh", "release", "list", "--limit", "100", "--json", "tagName"], dry_run=False, check=True)
    existing_tags = [item["tagName"] for item in json.loads(rel_list_proc.stdout or "[]") if isinstance(item, dict) and item.get("tagName")]

    if tag in existing_tags:
        print(f"[STEP] Recreating existing release {tag}")
        _run(["gh", "release", "delete", tag, "--yes", "--cleanup-tag"], dry_run=args.dry_run)

    print(f"[STEP] Creating GitHub release {tag} (latest)")
    _run(
        ["gh", "release", "create", tag, str(zip_path), "--title", f"HARNKIT {tag}", "--notes", notes, "--latest"],
        dry_run=args.dry_run,
    )

    # Prune all older releases + tags so ONLY `tag` remains
    pruned: list[str] = []
    for old_tag in existing_tags:
        if old_tag == tag:
            continue
        print(f"[STEP] Deleting old release {old_tag}")
        _run(["gh", "release", "delete", old_tag, "--yes", "--cleanup-tag"], dry_run=args.dry_run)
        pruned.append(old_tag)

    print(json.dumps({"status": "ok", "version": target_ver, "tag": tag, "pruned_releases": pruned, "dry_run": args.dry_run}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("release.py", main))
    except ImportError:
        raise SystemExit(main())
