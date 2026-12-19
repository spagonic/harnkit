#!/usr/bin/env python3
"""sync_mgr.py — Native AI-KIT artifact alignment & provenance sync across harnesses.

Verifies and optionally synchronizes global skills (`~/.agents/skills/`) and project
harness instruction files (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`)
with explicit provenance markers (`<!-- ai-kit:source="..." synced="..." -->`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROVENANCE_RE = re.compile(r'<!--\s*ai-kit:source="([^"]+)"\s+synced="([^"]+)"(?:\s+sha="([^"]+)")?\s*-->')
HARNESS_FILES = (
    ("agents_md", "AGENTS.md"),
    ("claude_md", "CLAUDE.md"),
    ("copilot_md", ".github/copilot-instructions.md"),
)


def _sha256_text(text: str) -> str:
    clean = PROVENANCE_RE.sub("", text).strip()
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:12]


def check_sync_status(
    project_dir: Path,
    skills_root: Path | None = None,
    source_root: Path | None = None,
) -> dict[str, Any]:
    """Check alignment & provenance of global skills and project harness files."""
    s_root = (skills_root or (Path.home() / ".agents" / "skills")).expanduser().resolve()
    src_root = (source_root or Path(__file__).resolve().parent.parent.parent).expanduser().resolve()

    skills_status: list[dict[str, Any]] = []
    entry_files = {"harnkit": "SKILL.md", "caveman": "SKILL.md", "team-memory-mcp": "server.py"}
    for name in ("harnkit", "caveman", "team-memory-mcp"):
        entry = entry_files[name]
        installed = s_root / name / entry
        repo_src = src_root / name / entry
        if not installed.is_file():
            state = "MISSING"
        elif repo_src.is_file() and _sha256_text(installed.read_text(encoding="utf-8", errors="replace")) != _sha256_text(repo_src.read_text(encoding="utf-8", errors="replace")):
            state = "DRIFT"
        else:
            state = "ALIGNED"
        skills_status.append({"skill": name, "status": state, "path": str(installed)})

    harnesses: list[dict[str, Any]] = []
    agents_file = project_dir / "AGENTS.md"
    agents_sha = _sha256_text(agents_file.read_text(encoding="utf-8", errors="replace")) if agents_file.is_file() else ""

    for key, rel in HARNESS_FILES:
        fp = project_dir / rel
        if not fp.is_file():
            harnesses.append({"harness": key, "file": rel, "status": "MISSING", "provenance": None})
            continue
        text = fp.read_text(encoding="utf-8", errors="replace")
        m = PROVENANCE_RE.search(text)
        prov = {"source": m.group(1), "synced": m.group(2), "sha": m.group(3)} if m else None
        if key == "agents_md":
            status = "ALIGNED"
        elif m and m.group(3) == agents_sha:
            status = "ALIGNED"
        elif m:
            status = "DRIFT"
        elif "AGENTS.md" in text:
            status = "UNTRACKED_LINK"
        else:
            status = "DRIFT"
        harnesses.append({"harness": key, "file": rel, "status": status, "provenance": prov})

    return {
        "ok": True,
        "project": str(project_dir),
        "skills_root": str(s_root),
        "skills": skills_status,
        "harnesses": harnesses,
    }


def apply_sync(
    project_dir: Path,
    skills_root: Path | None = None,
    source_root: Path | None = None,
    source_label: str = "ai-kit-local",
) -> dict[str, Any]:
    """Sync skills from source_root and stamp provenance on harness wrapper files."""
    s_root = (skills_root or (Path.home() / ".agents" / "skills")).expanduser().resolve()
    src_root = (source_root or Path(__file__).resolve().parent.parent.parent).expanduser().resolve()

    bk = project_dir / ".harnkit" / "scripts" / "backup.py"
    if not bk.is_file():
        bk = project_dir / "scripts" / "backup.py"
    if bk.is_file():
        try:
            bk_proc = subprocess.run(
                [sys.executable, str(bk), "--project", str(project_dir), "--reason", "harnkit sync"],
                capture_output=True,
                timeout=60,
                check=False,
            )
            if bk_proc.returncode != 0:
                return {"ok": False, "error": f"Pre-sync backup failed (exit={bk_proc.returncode})"}
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "error": f"Pre-sync backup failed: {exc}"}

    entry_files = {"harnkit": "SKILL.md", "caveman": "SKILL.md", "team-memory-mcp": "server.py"}
    synced_skills: list[str] = []
    if src_root != s_root:
        for name in ("harnkit", "caveman", "team-memory-mcp"):
            src_dir = src_root / name
            if src_dir.is_dir() and (src_dir / entry_files[name]).is_file():
                dest = s_root / name
                if dest.resolve() != src_dir.resolve():
                    shutil.copytree(
                        src_dir,
                        dest,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                        dirs_exist_ok=True,
                    )
                    synced_skills.append(name)

    agents_file = project_dir / "AGENTS.md"
    updated_harnesses: list[str] = []
    if agents_file.is_file():
        agents_sha = _sha256_text(agents_file.read_text(encoding="utf-8", errors="replace"))
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        marker = f'<!-- ai-kit:source="{source_label}" synced="{ts}" sha="{agents_sha}" -->'
        for key, rel in HARNESS_FILES:
            if key == "agents_md":
                continue
            fp = project_dir / rel
            if not fp.is_file():
                continue
            content = fp.read_text(encoding="utf-8", errors="replace")
            cleaned = PROVENANCE_RE.sub("", content).rstrip()
            new_content = f"{cleaned}\n\n{marker}\n"
            fd, tmp_name = tempfile.mkstemp(dir=str(fp.parent), prefix=f".{fp.name}.", suffix=".tmp")
            tmp = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(new_content)
                os.replace(tmp, fp)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            updated_harnesses.append(rel)

    return {
        "ok": True,
        "synced_skills": synced_skills,
        "updated_harnesses": updated_harnesses,
        "status": check_sync_status(project_dir, skills_root=s_root, source_root=src_root),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-KIT Harness Alignment & Provenance Sync")
    parser.add_argument("--project", default=".", help="Target project directory")
    parser.add_argument("--skills-root", default="", help="Override global skills dir")
    parser.add_argument("--source", default="", help="Source root containing ai-kit/, caveman/, team-memory-mcp/")
    parser.add_argument("--source-label", default="ai-kit-local", help="Provenance source label")
    parser.add_argument("--apply", action="store_true", help="Apply sync and update provenance markers")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    proj = Path(args.project).expanduser().resolve()
    s_root = Path(args.skills_root) if args.skills_root else None
    src_root = Path(args.source) if args.source else None

    if args.apply:
        res = apply_sync(proj, skills_root=s_root, source_root=src_root, source_label=args.source_label)
    else:
        res = check_sync_status(proj, skills_root=s_root, source_root=src_root)

    if not res.get("ok", True):
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"[ERR] {res.get('error', 'sync failed')}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    st = res["status"] if args.apply else res
    print(f"[SYNC] project={st['project']}")
    for sk in st["skills"]:
        print(f"  skill   {sk['skill']:<18} {sk['status']}")
    for hr in st["harnesses"]:
        prov = f" ({hr['provenance']['source']} @ {hr['provenance']['synced']})" if hr.get("provenance") else ""
        print(f"  harness {hr['file']:<32} {hr['status']}{prov}")
    if all(hr["status"] == "MISSING" for hr in st["harnesses"]):
        print(f"[INFO] Nessun progetto HARNKIT trovato in {st['project']} (esegui `harnkit setup <progetto>` dentro una repo).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
