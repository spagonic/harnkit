#!/usr/bin/env python3
"""Build dist/harnkit.zip and optionally sync skill to ~/.agents/skills/."""

import argparse
import shutil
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
    with zipfile.ZipFile(DIST_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for top_doc in ("README.md", "INSTALL.md", "LICENSE"):
            p = ROOT / top_doc
            if p.exists():
                zf.write(p, arcname=top_doc)
        for folder in (SKILL_DIR, CAVEMAN_DIR, MCP_DIR):
            if not folder.exists():
                continue
            for item in sorted(folder.rglob("*")):
                if item.is_file() and "__pycache__" not in item.parts:
                    zf.write(item, arcname=str(item.relative_to(ROOT)).replace("\\", "/"))
    return DIST_ZIP


def sync_global() -> list[Path]:
    synced: list[Path] = []
    for src in (SKILL_DIR, CAVEMAN_DIR, MCP_DIR):
        if not src.exists():
            continue
        dest = GLOBAL_SKILLS_ROOT / src.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(
            src,
            dest,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        synced.append(dest)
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
