#!/usr/bin/env python3
"""backup.py — AI-KIT cross-platform external backup script (stored outside Git).

Creates timestamped project backups outside the Git repository
(default: ~/.ai-kit-backups/<project>-<hash>/<yyyyMMdd-HHmmss>/),
checks for backups older than --retention-days (default: 7), and prunes them on request.

Examples:
  python scripts/backup.py --reason "before refactor"
  python scripts/backup.py --check-old --retention-days 7
  python scripts/backup.py --prune --retention-days 7
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

EXCLUDED_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    "dist",
    "build",
    "coverage",
    ".ai-kit-backup",
    "tmp",
}

EXCLUDED_REL_PREFIXES = (
    "ltm/runtime",
    "ltm/reports",
    "ltm/snapshots",
    ".harnkit/backup",
    ".harnkit/tmp",
    ".harnkit/ltm/runtime",
    ".harnkit/ltm/reports",
    ".harnkit/ltm/snapshots",
)


def resolve_project_root(path_arg: str) -> Path:
    if path_arg.strip():
        return Path(path_arg).expanduser().resolve()
    script_dir = Path(__file__).resolve().parent
    if script_dir.name == "scripts":
        if script_dir.parent.name == ".harnkit" and script_dir.parent.parent.is_dir():
            return script_dir.parent.parent.resolve()
        if script_dir.parent.is_dir():
            return script_dir.parent.resolve()
    return Path.cwd().resolve()


def short_hash(text: str) -> str:
    return hashlib.sha256(text.lower().encode("utf-8")).hexdigest()[:8]


def _read_backup_location(project_root: Path) -> str:
    for rel in (".harnkit/config.json", ".ai-kit.json"):
        cfg_path = project_root / rel
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                loc = str(data.get("backup_location", "global")).strip().lower()
                if loc in ("global", "local"):
                    return loc
            except (OSError, json.JSONDecodeError):
                pass
    return "global"


def get_backup_container(project_root: Path, custom_root: str) -> Path:
    if custom_root.strip():
        base = Path(custom_root).expanduser().resolve()
        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", project_root.name)
        return base / f"{safe_name}-{short_hash(str(project_root))}"
    if _read_backup_location(project_root) == "local":
        if (project_root / ".harnkit").is_dir():
            return project_root / ".harnkit" / "backup"
        return project_root / ".ai-kit-backup"
    base = Path.home() / ".ai-kit-backups"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", project_root.name)
    return base / f"{safe_name}-{short_hash(str(project_root))}"


def parse_timestamp(dir_name: str, fallback_ts: float) -> dt.datetime:
    for fmt in ("%Y%m%d-%H%M%S", "%Y%m%d-%H%M%S-%f"):
        try:
            return dt.datetime.strptime(dir_name, fmt)
        except ValueError:
            continue
    return dt.datetime.fromtimestamp(fallback_ts)


def _read_custom_tmp_dir(project_root: Path) -> str:
    for rel in (".harnkit/config.json", ".ai-kit.json"):
        cfg_path = project_root / rel
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                raw = str(data.get("tmp_dir", "")).strip().replace("\\", "/").strip("/")
                if raw and ".." not in raw.split("/"):
                    return raw
            except (OSError, json.JSONDecodeError):
                pass
    return ""


def get_backup_entries(container: Path, retention_days: int) -> list[dict[str, Any]]:
    if not container.is_dir():
        return []
    now = dt.datetime.now()
    cutoff = now - dt.timedelta(days=retention_days)
    entries: list[dict[str, Any]] = []
    for d in sorted((p for p in container.iterdir() if p.is_dir()), key=lambda p: p.name):
        ts = parse_timestamp(d.name, d.stat().st_mtime)
        age_days = round((now - ts).total_seconds() / 86400.0, 2)
        entries.append(
            {
                "name": d.name,
                "path": str(d),
                "created_at": ts.strftime("%Y-%m-%dT%H:%M:%S"),
                "age_days": age_days,
                "older_than_7": ts < cutoff,
            }
        )
    return entries


def create_backup(
    project_root: Path,
    container: Path,
    reason: str,
    files: list[str],
) -> dict[str, Any]:
    container.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target_dir = container / stamp
    suffix = 2
    while target_dir.exists():
        target_dir = container / f"{stamp}-{suffix}"
        suffix += 1
    target_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    custom_tmp = _read_custom_tmp_dir(project_root)
    rel_excludes = EXCLUDED_REL_PREFIXES + ((custom_tmp,) if custom_tmp else ())
    if files:
        for raw in files:
            p = Path(raw)
            cand = p if p.is_absolute() else (project_root / p)
            if cand.is_symlink():
                continue
            full = cand.resolve()
            if full.is_file():
                try:
                    rel = full.relative_to(project_root)
                except ValueError:
                    continue
                dest = target_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(full, dest)
                copied += 1
    else:
        for item in project_root.rglob("*"):
            if item.is_symlink() or not item.is_file():
                continue
            try:
                resolved = item.resolve()
                resolved.relative_to(project_root)
            except (OSError, ValueError):
                continue
            rel = item.relative_to(project_root)
            rel_posix = rel.as_posix()
            if any(part in EXCLUDED_DIRS for part in rel.parts):
                continue
            if any(rel_posix == pref or rel_posix.startswith(f"{pref}/") for pref in rel_excludes):
                continue
            dest = target_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(resolved, dest)
            copied += 1

    meta = {
        "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "project": str(project_root),
        "reason": reason,
        "files_count": copied,
    }
    (target_dir / ".backup-meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "action": "backup",
        "project": str(project_root),
        "backup_path": str(target_dir),
        "reason": reason,
        "files_count": copied,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AI-KIT cross-platform external backup tool (stored outside Git)."
    )
    parser.add_argument("--project", default="", help="Project root path (default: auto-detected)")
    parser.add_argument("--backup-root", default="", help="Custom backup root (default: ~/.ai-kit-backups)")
    parser.add_argument("--reason", default="", help="Optional reason note saved in .backup-meta.json")
    parser.add_argument("--files", nargs="*", default=[], help="Optional specific files to back up")
    parser.add_argument("--retention-days", type=int, default=7, help="Retention threshold in days (default: 7)")
    parser.add_argument("--list", action="store_true", help="List existing backups")
    parser.add_argument("--check-old", action="store_true", help="Check backups older than --retention-days")
    parser.add_argument("--prune", action="store_true", help="Delete backups older than --retention-days")
    parser.add_argument("--dry-run", action="store_true", help="Preview --prune without deleting")
    args = parser.parse_args()

    if args.retention_days < 0:
        print(json.dumps({"error": "--retention-days must be >= 0"}))
        return 2
    project_root = resolve_project_root(args.project)
    container = get_backup_container(project_root, args.backup_root)

    if args.list:
        entries = get_backup_entries(container, args.retention_days)
        print(
            json.dumps(
                {
                    "action": "list",
                    "project": str(project_root),
                    "backup_root": str(container),
                    "retention_days": args.retention_days,
                    "count": len(entries),
                    "backups": entries,
                },
                indent=2,
            )
        )
        return 0

    if args.check_old:
        entries = get_backup_entries(container, args.retention_days)
        old = [e for e in entries if e["older_than_7"]]
        print(
            json.dumps(
                {
                    "action": "check_old",
                    "project": str(project_root),
                    "backup_root": str(container),
                    "retention_days": args.retention_days,
                    "total_backups": len(entries),
                    "old_count": len(old),
                    "old_backups": old,
                },
                indent=2,
            )
        )
        return 0

    if args.prune:
        entries = get_backup_entries(container, args.retention_days)
        old = [e for e in entries if e["older_than_7"]]
        removed: list[str] = []
        container_resolved = container.resolve()
        for item in old:
            raw_p = Path(item["path"])
            if raw_p.is_symlink():
                continue
            target = raw_p.resolve()
            if target.parent != container_resolved:
                continue
            if not args.dry_run:
                shutil.rmtree(target)
            removed.append(item["name"])
        print(
            json.dumps(
                {
                    "action": "prune",
                    "dry_run": args.dry_run,
                    "project": str(project_root),
                    "backup_root": str(container),
                    "retention_days": args.retention_days,
                    "removed_count": len(removed),
                    "removed": removed,
                },
                indent=2,
            )
        )
        return 0

    payload = create_backup(project_root, container, args.reason, args.files)
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    try:
        import sys as _sys
        _here = str(Path(__file__).resolve().parent)
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("backup.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
