#!/usr/bin/env python3
"""verify_ai_kit.py — End-to-end verification suite for AI-KIT.

Validates Python syntax, dist/ai-kit.zip parity with repository files,
and non-interactive ai_kit_setup.py execution on a temporary project.
"""

from __future__ import annotations

import argparse
import os
import py_compile
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def check_syntax(root: Path) -> None:
    targets = [
        root / "harnkit" / "scripts" / "ai_kit.py",
        root / "harnkit" / "scripts" / "ai_kit_setup.py",
        root / "harnkit" / "scripts" / "check_install.py",
        root / "harnkit" / "scripts" / "hooks_mgr.py",
        root / "harnkit" / "scripts" / "self_update.py",
        root / "harnkit" / "resources" / "ai_kit_log.py",
        root / "harnkit" / "resources" / "observability_web.py",
        root / "harnkit" / "resources" / "backup.py",
        root / "harnkit" / "resources" / "ltm.py",
        root / "harnkit" / "resources" / "ltm_web.py",
        root / "ltm" / "bin" / "ltm.py",
        root / "ltm" / "bin" / "ltm_web.py",
        root / "team-memory-mcp" / "server.py",
        root / "scripts" / "backup.py",
        root / "scripts" / "build_dist.py",
    ]
    for path in targets:
        py_compile.compile(str(path), doraise=True)


def check_zip_parity(root: Path) -> int:
    zip_path = root / "dist" / "harnkit.zip"
    if not zip_path.exists():
        raise FileNotFoundError(f"Missing distribution archive: {zip_path}")
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        diffs = [
            name
            for name in names
            if not (root / name).exists()
            or zf.read(name).replace(b"\r\n", b"\n") != (root / name).read_bytes().replace(b"\r\n", b"\n")
        ]
    if diffs:
        raise AssertionError(f"dist/harnkit.zip out of sync: {diffs}")
    return len(names)


def check_setup_e2e(root: Path) -> None:
    setup_script = root / "harnkit" / "scripts" / "ai_kit_setup.py"
    with tempfile.TemporaryDirectory(prefix="ai-kit-e2e-") as tmp:
        proj = Path(tmp) / "sample-project"
        proj.mkdir()
        no_log_env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}
        subprocess.run(
            [sys.executable, str(setup_script), str(proj), "--yes"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        agents = (proj / "AGENTS.md").read_text(encoding="utf-8")
        gitignore = (proj / ".gitignore").read_text(encoding="utf-8")
        required_checks = [
            ((proj / "scripts" / "backup.py").exists(), "missing scripts/backup.py"),
            (any(m in agents for m in ("Always fix verified issues", "Correggi sempre i problemi rilevati")), "missing always-fix rule"),
            ("scripts/backup.py" in agents, "missing backup rule"),
            (any(m in agents for m in ("Never use inline scripts", "Mai scripting inline")), "missing no-inline-scripting rule"),
            (any(m in agents for m in ("SESSION START", "INIZIO SESSIONE")), "missing SESSION START / INIZIO SESSIONE keyword"),
            (any(m in agents for m in ("SESSION END", "FINE SESSIONE")), "missing SESSION END / FINE SESSIONE keyword"),
            ("--retention-days 7" in agents, "missing 7-day retention check"),
            ("tmp/" in gitignore, "missing tmp/ in .gitignore"),
        ]
        for ok, msg in required_checks:
            if not ok:
                raise AssertionError(msg)
        check_script = root / "harnkit" / "scripts" / "check_install.py"
        subprocess.run(
            [sys.executable, str(check_script), "--skills-root", str(root), "--project", str(proj)],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        subprocess.run(
            [sys.executable, str(proj / "ltm" / "bin" / "ltm.py"), "harmonize", "--dry-run"],
            capture_output=True,
            text=True,
            cwd=str(proj),
            env=no_log_env,
            check=True,
        )
        export_html = Path(tmp) / "snapshot.html"
        subprocess.run(
            [sys.executable, str(proj / "ltm" / "bin" / "ltm_web.py"), "--export-html", str(export_html)],
            capture_output=True,
            text=True,
            cwd=str(proj),
            env=no_log_env,
            check=True,
        )
        if not export_html.is_file() or "AI-KIT LTM Explorer" not in export_html.read_text(encoding="utf-8"):
            raise AssertionError("ltm_web.py --export-html failed")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify AI-KIT build, setup E2E, and ZIP parity.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Path to AI-KIT repository root",
    )
    args = parser.parse_args()
    root = args.root.resolve()

    check_syntax(root)
    zip_count = check_zip_parity(root)
    check_setup_e2e(root)
    print(f"[OK] syntax=pass zip_files={zip_count} zip_parity=pass setup_e2e=pass")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
