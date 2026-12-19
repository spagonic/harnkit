#!/usr/bin/env python3
"""Build dist/harnkit.zip and optionally sync skill to ~/.agents/skills/."""

import argparse
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "harnkit"
CAVEMAN_DIR = ROOT / "caveman"
MCP_DIR = ROOT / "team-memory-mcp"
DIST_ZIP = ROOT / "dist" / "harnkit.zip"
GLOBAL_SKILLS_ROOT = Path.home() / ".agents" / "skills"


def build_zip() -> Path:
    DIST_ZIP.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(DIST_ZIP.parent), prefix=".harnkit.", suffix=".zip.tmp")
    os.close(fd)
    tmp_zip = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for top_doc in ("README.md", "INSTALL.md", "LICENSE"):
                p = ROOT / top_doc
                if p.exists() and not p.is_symlink():
                    zf.write(p, arcname=top_doc)
            for folder in (SKILL_DIR, CAVEMAN_DIR, MCP_DIR):
                if not folder.exists():
                    continue
                for item in sorted(folder.rglob("*")):
                    if (
                        item.is_file()
                        and not item.is_symlink()
                        and "__pycache__" not in item.parts
                        and item.suffix not in (".pyc", ".pyo")
                        and item.name != ".DS_Store"
                    ):
                        zf.write(item, arcname=str(item.relative_to(ROOT)).replace("\\", "/"))
        os.replace(tmp_zip, DIST_ZIP)
    except Exception:
        tmp_zip.unlink(missing_ok=True)
        raise
    return DIST_ZIP


def sync_global() -> list[Path]:
    synced: list[Path] = []
    GLOBAL_SKILLS_ROOT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".harnkit-sync-", dir=str(GLOBAL_SKILLS_ROOT)))
    swapped: list[tuple[Path, Path | None, bool]] = []
    try:
        for src in (SKILL_DIR, CAVEMAN_DIR, MCP_DIR):
            if not src.exists():
                continue
            st_dest = staging / src.name
            shutil.copytree(src, st_dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"), symlinks=False)
            dest = GLOBAL_SKILLS_ROOT / src.name
            old_dest: Path | None = None
            if dest.exists() or dest.is_symlink():
                old_dest = GLOBAL_SKILLS_ROOT / f".{src.name}.old-{os.getpid()}"
                if old_dest.exists():
                    shutil.rmtree(old_dest)
                os.replace(dest, old_dest)
            swapped.append((dest, old_dest, False))
            os.replace(st_dest, dest)
            swapped[-1] = (dest, old_dest, True)
            synced.append(dest)
        for _, old_dest, _ in swapped:
            if old_dest and old_dest.exists():
                shutil.rmtree(old_dest, ignore_errors=True)
    except Exception:
        for dest, old_dest, moved in reversed(swapped):
            if moved and dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            if old_dest and old_dest.exists():
                try:
                    os.replace(old_dest, dest)
                except OSError:
                    pass
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return synced


def main() -> int:
    parser = argparse.ArgumentParser(description="Build distributable ZIP for AI-KIT.")
    parser.add_argument("--sync-global", action="store_true", help="Also sync skills to ~/.agents/skills/")
    args = parser.parse_args()

    out_zip = build_zip()
    print(f"[OK] Built: {out_zip}")
    if args.sync_global:
        for s in sync_global():
            print(f"[OK] Synced global skill: {s}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
