#!/usr/bin/env python3
"""handoff.py — Multi-Harness Handoff Packet Protocol for HARNKIT.

Creates, lists, displays, and validates structured JSON handoff packets under
`.harnkit/handoffs/` so work can move cleanly between AI harnesses
(e.g., Antigravity -> Claude Code -> Codex -> Copilot -> Kiro).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_ID = "harnkit-handoff/v1"
REQUIRED_KEYS = (
    "schema",
    "id",
    "created_at",
    "from_harness",
    "to_harness",
    "objective",
    "status",
    "touched_files",
    "decisions",
    "failed_tests",
    "next_steps",
)


def _handoffs_dir(project: Path) -> Path:
    return project.resolve() / ".harnkit" / "handoffs"


def _slug(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (clean[:36] or "handoff")


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".handoff.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _git_touched_files(project: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return []
        files: list[str] = []
        for line in proc.stdout.splitlines():
            if len(line) >= 4:
                files.append(line[3:].strip())
        return sorted(set(files))
    except (OSError, subprocess.TimeoutExpired):
        return []


def create_handoff(
    project: Path,
    objective: str,
    from_harness: str = "unknown",
    to_harness: str = "any",
    status: str = "in_progress",
    decisions: list[str] | None = None,
    failed_tests: list[str] | None = None,
    next_steps: list[str] | None = None,
    include_git: bool = True,
) -> tuple[Path, dict[str, Any]]:
    now = dt.datetime.now(dt.timezone.utc)
    hid = f"{now.strftime('%Y%m%d-%H%M%S')}-{_slug(objective)}"
    packet: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "id": hid,
        "created_at": now.isoformat(),
        "from_harness": from_harness.strip() or "unknown",
        "to_harness": to_harness.strip() or "any",
        "objective": objective.strip(),
        "status": status.strip() or "in_progress",
        "touched_files": _git_touched_files(project) if include_git else [],
        "decisions": list(decisions or []),
        "failed_tests": list(failed_tests or []),
        "next_steps": list(next_steps or []),
    }
    out = _handoffs_dir(project) / f"{hid}.json"
    _atomic_write_json(out, packet)
    return out, packet


def validate_packet(data: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {"ok": False, "errors": ["packet must be a JSON object"]}
    for key in REQUIRED_KEYS:
        if key not in data:
            errors.append(f"missing required key: {key}")
    if data.get("schema") != SCHEMA_ID:
        errors.append(f"invalid schema: expected {SCHEMA_ID!r}, got {data.get('schema')!r}")
    for str_key in ("id", "created_at", "from_harness", "to_harness", "objective", "status"):
        if str_key in data and not isinstance(data[str_key], str):
            errors.append(f"{str_key} must be a string")
    for list_key in ("touched_files", "decisions", "failed_tests", "next_steps"):
        if list_key in data and not isinstance(data[list_key], list):
            errors.append(f"{list_key} must be a list")
    return {"ok": len(errors) == 0, "errors": errors}


def list_handoffs(project: Path) -> list[dict[str, Any]]:
    hdir = _handoffs_dir(project)
    if not hdir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(hdir.glob("*.json"), reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            items.append({
                "id": str(data.get("id") or p.stem),
                "created_at": str(data.get("created_at") or ""),
                "from_harness": str(data.get("from_harness") or ""),
                "to_harness": str(data.get("to_harness") or ""),
                "status": str(data.get("status") or ""),
                "objective": str(data.get("objective") or ""),
                "path": str(p),
            })
    return items


def load_handoff(project: Path, handoff_id: str) -> tuple[Path | None, dict[str, Any] | None]:
    hdir = _handoffs_dir(project)
    if not hdir.is_dir():
        return None, None
    cand = hdir / (handoff_id if handoff_id.endswith(".json") else f"{handoff_id}.json")
    try:
        resolved = cand.resolve()
        resolved.relative_to(hdir.resolve())
    except ValueError:
        return None, None
    if not resolved.is_file():
        return None, None
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return resolved, None
    return resolved, data if isinstance(data, dict) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Multi-Harness Handoff Protocol")
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    sub = parser.add_subparsers(dest="action", required=True)

    p_create = sub.add_parser("create", help="Create a new handoff packet")
    p_create.add_argument("--objective", required=True, help="Short objective description")
    p_create.add_argument("--from", dest="from_harness", default="unknown", help="Source harness")
    p_create.add_argument("--to", dest="to_harness", default="any", help="Target harness")
    p_create.add_argument("--status", default="in_progress", help="Status (in_progress|blocked|ready)")
    p_create.add_argument("--decision", action="append", default=[], help="Key decision (repeatable)")
    p_create.add_argument("--failed-test", action="append", default=[], help="Failed test (repeatable)")
    p_create.add_argument("--next", dest="next_steps", action="append", default=[], help="Next step (repeatable)")
    p_create.add_argument("--no-git", action="store_true", help="Skip git status file collection")

    sub.add_parser("list", help="List handoff packets")

    p_show = sub.add_parser("show", help="Show a handoff packet")
    p_show.add_argument("id", help="Handoff packet ID")

    p_val = sub.add_parser("validate", help="Validate a handoff packet JSON file")
    p_val.add_argument("file", help="Path to handoff JSON file")

    args = parser.parse_args(argv)
    project = Path(args.project).expanduser().resolve()

    if args.action == "create":
        out, pkt = create_handoff(
            project,
            objective=args.objective,
            from_harness=args.from_harness,
            to_harness=args.to_harness,
            status=args.status,
            decisions=args.decision,
            failed_tests=args.failed_test,
            next_steps=args.next_steps,
            include_git=not args.no_git,
        )
        if args.json:
            print(json.dumps({"ok": True, "path": str(out), "packet": pkt}, indent=2, ensure_ascii=False))
        else:
            print(f"[OK] Handoff created: {pkt['id']} ({pkt['from_harness']} -> {pkt['to_harness']})")
            print(f"     File: {out} ({len(pkt['touched_files'])} touched files)")
        return 0

    if args.action == "list":
        items = list_handoffs(project)
        if args.json:
            print(json.dumps({"ok": True, "handoffs": items}, indent=2, ensure_ascii=False))
        else:
            print(f"HARNKIT Handoffs ({len(items)})")
            for it in items:
                print(f"  - {it['id']} [{it['status']}] {it['from_harness']}->{it['to_harness']}: {it['objective']}")
        return 0

    if args.action == "show":
        p, data = load_handoff(project, args.id)
        if p is None or data is None:
            print(f"[ERR] Handoff not found: {args.id}", file=sys.stderr)
            return 1
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    if args.action == "validate":
        target = Path(args.file).expanduser().resolve()
        if not target.is_file():
            print(f"[ERR] File not found: {target}", file=sys.stderr)
            return 2
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            res = {"ok": False, "errors": [f"invalid JSON: {exc}"]}
        else:
            res = validate_packet(data)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            status = "PASS" if res["ok"] else "FAIL"
            print(f"HARNKIT Handoff Validate [{status}]")
            for e in res["errors"]:
                print(f"  - {e}")
        return 0 if res["ok"] else 1

    return 2


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("handoff.py", main))
    except ImportError:
        raise SystemExit(main())
