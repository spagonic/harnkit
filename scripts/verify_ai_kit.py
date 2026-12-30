#!/usr/bin/env python3
"""verify_ai_kit.py — End-to-end verification suite for AI-KIT.

Validates Python syntax, dist/ai-kit.zip parity with repository files,
and non-interactive ai_kit_setup.py execution on a temporary project.
"""

from __future__ import annotations

import argparse
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def check_syntax(root: Path) -> None:
    skip_parts = {".git", "__pycache__", "tmp", ".venv", "venv", "node_modules", "dist", "build", "backup"}
    for path in sorted(root.rglob("*.py")):
        if path.is_symlink() or any(part in skip_parts for part in path.parts):
            continue
        py_compile.compile(str(path), doraise=True)


def check_resource_parity(root: Path) -> None:
    pairs = [
        (root / ".harnkit" / "scripts" / "harnkit_ui.py", root / "harnkit" / "resources" / "harnkit_ui.py"),
        (root / ".harnkit" / "scripts" / "ai_kit_log.py", root / "harnkit" / "resources" / "ai_kit_log.py"),
        (root / ".harnkit" / "scripts" / "backup.py", root / "harnkit" / "resources" / "backup.py"),
        (root / ".harnkit" / "scripts" / "backup_web.py", root / "harnkit" / "resources" / "backup_web.py"),
        (root / ".harnkit" / "scripts" / "observability_web.py", root / "harnkit" / "resources" / "observability_web.py"),
        (root / ".harnkit" / "scripts" / "secret_guard.py", root / "harnkit" / "resources" / "secret_guard.py"),
        (root / ".harnkit" / "ltm" / "bin" / "ltm.py", root / "harnkit" / "resources" / "ltm.py"),
        (root / ".harnkit" / "ltm" / "bin" / "ltm_web.py", root / "harnkit" / "resources" / "ltm_web.py"),
    ]
    drifted = [
        f"{a.relative_to(root)} != {b.relative_to(root)}"
        for a, b in pairs
        if a.is_file() and b.is_file()
        and a.read_bytes().replace(b"\r\n", b"\n") != b.read_bytes().replace(b"\r\n", b"\n")
    ]
    if drifted:
        raise AssertionError(f"Duplicate resource drift detected: {drifted}")


def check_zip_parity(root: Path) -> int:
    zip_path = root / "dist" / "harnkit.zip"
    if not zip_path.exists():
        raise FileNotFoundError(f"Missing distribution archive: {zip_path}")
    expected: set[str] = set()
    for top_doc in ("README.md", "INSTALL.md", "LICENSE"):
        p = root / top_doc
        if p.exists() and not p.is_symlink():
            expected.add(top_doc)
    for folder_name in ("harnkit", "caveman", "team-memory-mcp"):
        folder = root / folder_name
        if not folder.exists():
            continue
        for item in folder.rglob("*"):
            if (
                item.is_file()
                and not item.is_symlink()
                and "__pycache__" not in item.parts
                and item.suffix not in (".pyc", ".pyo")
                and item.name != ".DS_Store"
            ):
                expected.add(str(item.relative_to(root)).replace("\\", "/"))
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        name_set = set(names)
        missing = sorted(expected - name_set)
        extra = sorted(name_set - expected)
        diffs = [
            name
            for name in names
            if not (root / name).exists()
            or zf.read(name).replace(b"\r\n", b"\n") != (root / name).read_bytes().replace(b"\r\n", b"\n")
        ]
    if missing or extra or diffs:
        raise AssertionError(f"dist/harnkit.zip out of sync: missing={missing} extra={extra} diffs={diffs}")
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
            ((proj / ".harnkit" / "config.json").is_file(), "missing .harnkit/config.json"),
            ((proj / ".harnkit" / "scripts" / "backup.py").exists(), "missing .harnkit/scripts/backup.py"),
            (not (proj / "scripts" / "backup.py").exists(), "unexpected root scripts/backup.py"),
            (any(m in agents for m in ("Always fix verified issues", "Correggi sempre i problemi rilevati")), "missing always-fix rule"),
            (".harnkit/scripts/backup.py" in agents, "missing backup rule"),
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
            [sys.executable, str(check_script), "--skills-root", str(root), "--project", str(proj), "--strict"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        subprocess.run(
            [sys.executable, str(proj / ".harnkit" / "ltm" / "bin" / "ltm.py"), "harmonize", "--dry-run"],
            capture_output=True,
            text=True,
            cwd=str(proj),
            env=no_log_env,
            check=True,
        )
        export_html = Path(tmp) / "snapshot.html"
        subprocess.run(
            [sys.executable, str(proj / ".harnkit" / "ltm" / "bin" / "ltm_web.py"), "--export-html", str(export_html)],
            capture_output=True,
            text=True,
            cwd=str(proj),
            env=no_log_env,
            check=True,
        )
        if not export_html.is_file() or "HARNKIT LTM Explorer" not in export_html.read_text(encoding="utf-8"):
            raise AssertionError("ltm_web.py --export-html failed")


def check_legacy_migration_e2e(root: Path) -> None:
    setup_script = root / "harnkit" / "scripts" / "ai_kit_setup.py"
    check_script = root / "harnkit" / "scripts" / "check_install.py"
    with tempfile.TemporaryDirectory(prefix="harnkit-mig-") as tmp:
        proj = Path(tmp) / "legacy-project"
        proj.mkdir()
        (proj / ".ai-kit.json").write_text('{"project_name": "legacy-project", "ai_kit_version": "1.1.5"}\n', encoding="utf-8")
        (proj / "ai-kit.policy.json").write_text('{"require_backup": true, "required_docs": ["README.md"]}\n', encoding="utf-8")
        (proj / "ltm" / "store").mkdir(parents=True)
        (proj / "ltm" / "config.json").write_text('{"created_by": "ltm-power"}\n', encoding="utf-8")
        (proj / "ltm" / "store" / "checkpoints.jsonl").write_text('{"id": "chk_000001", "summary": "keep me"}\n', encoding="utf-8")
        (proj / "scripts").mkdir()
        (proj / "scripts" / "backup.py").write_text("# AI-KIT backup\n", encoding="utf-8")
        (proj / "scripts" / "secret_guard.py").write_text("# custom user script with same name\n", encoding="utf-8")
        (proj / "scripts" / "user_custom.py").write_text("# user script\n", encoding="utf-8")
        (proj / "docs").mkdir()
        (proj / "docs" / "ltm-operations.md").write_text("# LTM Operations & Memory Format\n", encoding="utf-8")
        (proj / "docs" / "README.md").write_text("# Project README\n", encoding="utf-8")
        (proj / "docs" / "user_doc.md").write_text("# custom project doc\n", encoding="utf-8")
        (proj / ".ai-kit-backup" / "20260101-000000").mkdir(parents=True)
        (proj / ".ai-kit-backup" / "20260101-000000" / "note.txt").write_text("old-bk\n", encoding="utf-8")
        (proj / ".gitignore").write_text("# --- ltm-power ---\nltm/store/*.jsonl\ntmp/\n# --- /ltm-power ---\n", encoding="utf-8")

        no_log_env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}
        mig_proc = subprocess.run(
            [sys.executable, str(setup_script), str(proj), "--yes", "--json"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        mig_json = json.loads(mig_proc.stdout)[0]
        checks = [
            ((proj / ".harnkit" / "config.json").is_file(), "migration: missing .harnkit/config.json"),
            ((proj / ".harnkit" / "policy.json").is_file(), "migration: missing .harnkit/policy.json"),
            ("keep me" in (proj / ".harnkit" / "ltm" / "store" / "checkpoints.jsonl").read_text(encoding="utf-8"), "migration: lost checkpoint"),
            ((proj / ".harnkit" / "scripts" / "backup.py").is_file(), "migration: missing .harnkit/scripts/backup.py"),
            ((proj / ".harnkit" / "docs" / "ltm-operations.md").is_file(), "migration: missing .harnkit/docs/ltm-operations.md"),
            ((proj / "docs" / "README.md").is_file(), "migration: moved project docs/README.md"),
            ("# Project README" in (proj / "docs" / "README.md").read_text(encoding="utf-8"), "migration: overwrote project docs/README.md"),
            ((proj / "docs" / "user_doc.md").is_file(), "migration: clobbered user docs/user_doc.md"),
            (not (proj / "docs" / "ltm-operations.md").exists(), "migration: legacy docs/ltm-operations.md still present"),
            ((proj / "scripts" / "secret_guard.py").is_file(), "migration: clobbered custom scripts/secret_guard.py"),
            (any("scripts/secret_guard.py" in m for m in mig_json.get("manual_actions", [])), "migration: missing manual_actions hint for custom script"),
            ((proj / ".harnkit" / "backup" / "20260101-000000" / "note.txt").is_file(), "migration: lost old backup"),
            ((proj / "scripts" / "user_custom.py").is_file(), "migration: clobbered user scripts/user_custom.py"),
            (not (proj / ".ai-kit.json").exists(), "migration: legacy .ai-kit.json still present"),
            (not (proj / "ai-kit.policy.json").exists(), "migration: legacy ai-kit.policy.json still present"),
            (not (proj / "ltm").exists(), "migration: legacy ltm/ still present"),
            (not (proj / ".ai-kit-backup").exists(), "migration: legacy .ai-kit-backup/ still present"),
            (not (proj / "scripts" / "backup.py").exists(), "migration: legacy scripts/backup.py still present"),
        ]
        for ok, msg in checks:
            if not ok:
                raise AssertionError(msg)
        subprocess.run(
            [sys.executable, str(check_script), "--skills-root", str(root), "--project", str(proj), "--strict", "--policy"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )


def check_custom_tmp_dir_e2e(root: Path) -> None:
    setup_script = root / "harnkit" / "scripts" / "ai_kit_setup.py"
    check_script = root / "harnkit" / "scripts" / "check_install.py"
    no_log_env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}
    with tempfile.TemporaryDirectory(prefix="harnkit-tmp-") as tmp:
        proj = Path(tmp) / "custom-tmp-project"
        proj.mkdir()
        (proj / "tmp").mkdir()
        (proj / "AGENTS.md").write_text(
            "# Project Rules\n\n4. Keep one-shot scripts in `tmp/`.\n",
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, str(setup_script), str(proj), "--yes", "--json"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        agents_text = (proj / "AGENTS.md").read_text(encoding="utf-8")
        gi_text = (proj / ".gitignore").read_text(encoding="utf-8")
        cfg_data = json.loads((proj / ".harnkit" / "config.json").read_text(encoding="utf-8"))
        checks = [
            ((proj / "tmp").is_dir(), "default_tmp: deleted empty project tmp/ directory"),
            ("4. Keep one-shot scripts in `tmp/`." in agents_text, "default_tmp: rewrote AGENTS.md outside AI-KIT block"),
            ("in `tmp/`" in agents_text, "default_tmp: AI-KIT block did not use tmp/"),
            (".harnkit/tmp/" not in agents_text, "default_tmp: AI-KIT block still referenced .harnkit/tmp/"),
            ("tmp/" in gi_text, "default_tmp: missing tmp/ in .gitignore"),
            (cfg_data.get("tmp_dir") == "tmp", "default_tmp: config.json missing tmp_dir=tmp"),
        ]
        for ok, msg in checks:
            if not ok:
                raise AssertionError(msg)
        subprocess.run(
            [sys.executable, str(check_script), "--skills-root", str(root), "--project", str(proj), "--strict"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )

    with tempfile.TemporaryDirectory(prefix="harnkit-v126-heal-") as tmp:
        proj = Path(tmp) / "v126-project"
        proj.mkdir()
        (proj / ".harnkit" / "tmp").mkdir(parents=True)
        (proj / ".harnkit" / "config.json").write_text(
            '{"project_name": "v126-project", "tmp_dir": ".harnkit/tmp"}\n',
            encoding="utf-8",
        )
        (proj / "AGENTS.md").write_text(
            "# Project Rules\n\n4. Keep one-shot scripts in `.harnkit/tmp/`.\n",
            encoding="utf-8",
        )
        (proj / ".gitignore").write_text(
            "# --- ltm-power ---\n.harnkit/ltm/store/*.jsonl\n.harnkit/tmp/\n# --- /ltm-power ---\n",
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, str(setup_script), str(proj), "--yes", "--json"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )
        agents_text = (proj / "AGENTS.md").read_text(encoding="utf-8")
        gi_text = (proj / ".gitignore").read_text(encoding="utf-8")
        cfg_data = json.loads((proj / ".harnkit" / "config.json").read_text(encoding="utf-8"))
        checks = [
            (not (proj / ".harnkit" / "tmp").exists(), "v126_heal: empty .harnkit/tmp/ was not removed"),
            ((proj / "tmp").is_dir(), "v126_heal: project tmp/ was not created"),
            ("4. Keep one-shot scripts in `tmp/`." in agents_text, "v126_heal: AGENTS.md Rule 4 was not healed to tmp/"),
            (".harnkit/tmp/" not in agents_text, "v126_heal: .harnkit/tmp/ still present in AGENTS.md"),
            (".harnkit/tmp/" not in gi_text and "tmp/" in gi_text, "v126_heal: .gitignore not updated to tmp/"),
            (cfg_data.get("tmp_dir") == "tmp", "v126_heal: config.json tmp_dir not migrated to tmp"),
        ]
        for ok, msg in checks:
            if not ok:
                raise AssertionError(msg)
        subprocess.run(
            [sys.executable, str(check_script), "--skills-root", str(root), "--project", str(proj), "--strict"],
            capture_output=True,
            text=True,
            env=no_log_env,
            check=True,
        )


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
    check_resource_parity(root)
    zip_count = check_zip_parity(root)
    check_setup_e2e(root)
    check_legacy_migration_e2e(root)
    check_custom_tmp_dir_e2e(root)
    print(f"[OK] syntax=pass resource_parity=pass zip_files={zip_count} zip_parity=pass setup_e2e=pass legacy_migration_e2e=pass custom_tmp_dir_e2e=pass")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
