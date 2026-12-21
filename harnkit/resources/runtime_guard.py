#!/usr/bin/env python3
"""runtime_guard.py — Runtime Command Guardrails & Hash-Chained Audit Log for HARNKIT.

Provides:
  - Pre-execution safety checks for shell commands / tool calls (destructive ops,
    suspicious egress pipes, path traversal outside workspace, inline secret leaks)
  - Append-only SHA-256 hash-chained audit trail (`.harnkit/audit/agent-audit.jsonl`)
  - Tamper-evident chain verification (`verify`)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64

BLOCK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("destructive_rm", re.compile(r"\brm\s+-[a-z]*r[a-z]*f\s+(/|~|\.\.|C:\\|/)", re.I)),
    ("destructive_ps_rm", re.compile(r"Remove-Item\b.*-Recurse.*-Force\s+([A-Za-z]:\\$|/|~)", re.I)),
    ("disk_format", re.compile(r"\b(mkfs|fdisk|format\s+[a-z]:)\b", re.I)),
    ("pipe_to_shell", re.compile(r"\b(curl|wget|irm)\b[^|\n]*\|\s*(sh|bash|zsh|iex|powershell|pwsh)", re.I)),
    ("git_force_push", re.compile(r"\bgit\s+push\b.*(--force|-f\b)", re.I)),
    ("git_reset_hard", re.compile(r"\bgit\s+reset\s+--hard\b", re.I)),
    ("disable_hooks", re.compile(r"\bgit\s+(commit|push)\b.*--no-verify\b", re.I)),
]

WARN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("path_traversal", re.compile(r"(\.\./|\.\.\\){2,}")),
    ("inline_secret_token", re.compile(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")),
    ("chmod_777", re.compile(r"\bchmod\s+(-R\s+)?777\b")),
]


def _audit_path(project: Path) -> Path:
    return project.resolve() / ".harnkit" / "audit" / "agent-audit.jsonl"


def _entry_digest(entry: dict[str, Any]) -> str:
    payload = {k: v for k, v in entry.items() if k != "hash"}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def evaluate_command(command: str, project: Path | None = None) -> dict[str, Any]:
    """Evaluate a proposed command string against runtime safety rules."""
    cmd = (command or "").strip()
    blocks: list[str] = []
    warnings: list[str] = []
    for rule, pat in BLOCK_PATTERNS:
        if pat.search(cmd):
            blocks.append(rule)
    for rule, pat in WARN_PATTERNS:
        if pat.search(cmd):
            warnings.append(rule)
    if blocks:
        decision = "block"
    elif warnings:
        decision = "warn"
    else:
        decision = "allow"
    return {
        "ok": decision != "block",
        "decision": decision,
        "blocks": blocks,
        "warnings": warnings,
        "command_sha256": hashlib.sha256(cmd.encode("utf-8")).hexdigest(),
    }


def append_audit(
    project: Path,
    action: str,
    harness: str = "unknown",
    decision: str = "allow",
    detail: str = "",
) -> dict[str, Any]:
    """Append a tamper-evident hash-chained entry to `.harnkit/audit/agent-audit.jsonl`."""
    audit_file = _audit_path(project)
    audit_file.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = GENESIS_HASH
    if audit_file.is_file():
        try:
            lines = [ln.strip() for ln in audit_file.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            if lines:
                last = json.loads(lines[-1])
                if isinstance(last, dict) and isinstance(last.get("hash"), str):
                    prev_hash = last["hash"]
        except (OSError, json.JSONDecodeError):
            prev_hash = GENESIS_HASH
    entry: dict[str, Any] = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "harness": harness.strip() or "unknown",
        "action": action.strip(),
        "decision": decision.strip() or "allow",
        "detail": detail[:240],
        "prev_hash": prev_hash,
    }
    entry["hash"] = _entry_digest(entry)
    with audit_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def verify_audit(project: Path) -> dict[str, Any]:
    """Verify hash-chain integrity of `.harnkit/audit/agent-audit.jsonl`."""
    audit_file = _audit_path(project)
    if not audit_file.is_file():
        return {"ok": True, "entries": 0, "broken_at": None, "path": str(audit_file)}
    expected_prev = GENESIS_HASH
    count = 0
    for idx, raw in enumerate(audit_file.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        count += 1
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            return {"ok": False, "entries": count, "broken_at": idx, "reason": "invalid_json", "path": str(audit_file)}
        if not isinstance(entry, dict):
            return {"ok": False, "entries": count, "broken_at": idx, "reason": "not_object", "path": str(audit_file)}
        if entry.get("prev_hash") != expected_prev:
            return {"ok": False, "entries": count, "broken_at": idx, "reason": "prev_hash_mismatch", "path": str(audit_file)}
        actual = entry.get("hash")
        computed = _entry_digest(entry)
        if actual != computed:
            return {"ok": False, "entries": count, "broken_at": idx, "reason": "digest_mismatch", "path": str(audit_file)}
        expected_prev = str(actual)
    return {"ok": True, "entries": count, "broken_at": None, "path": str(audit_file)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Runtime Guardrails & Hash-Chained Audit Log")
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    sub = parser.add_subparsers(dest="action", required=True)

    p_check = sub.add_parser("check", help="Evaluate a command against safety guardrails")
    p_check.add_argument("--cmd", required=True, help="Command text to evaluate")
    p_check.add_argument("--harness", default="unknown", help="Harness name for optional audit log")
    p_check.add_argument("--record", action="store_true", help="Also append decision to audit log")

    p_log = sub.add_parser("record", help="Append an event to the hash-chained audit log")
    p_log.add_argument("--event", required=True, help="Event/action label")
    p_log.add_argument("--harness", default="unknown", help="Harness name")
    p_log.add_argument("--decision", default="allow", help="allow|warn|block")
    p_log.add_argument("--detail", default="", help="Short non-secret detail")

    sub.add_parser("verify", help="Verify tamper-evident audit hash chain")

    args = parser.parse_args(argv)
    project = Path(args.project).expanduser().resolve()

    if args.action == "check":
        res = evaluate_command(args.cmd, project=project)
        if args.record:
            append_audit(
                project,
                action="command_check",
                harness=args.harness,
                decision=res["decision"],
                detail=f"sha256={res['command_sha256'][:16]} rules={res['blocks'] + res['warnings']}",
            )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"HARNKIT Guard [{res['decision'].upper()}] — blocks={res['blocks']} warnings={res['warnings']}")
        return 0 if res["ok"] else 1

    if args.action == "record":
        entry = append_audit(project, action=args.event, harness=args.harness, decision=args.decision, detail=args.detail)
        if args.json:
            print(json.dumps({"ok": True, "entry": entry}, indent=2, ensure_ascii=False))
        else:
            print(f"[OK] Audit recorded: {entry['action']} ({entry['hash'][:12]}...)")
        return 0

    if args.action == "verify":
        res = verify_audit(project)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            status = "PASS" if res["ok"] else "TAMPERED"
            print(f"HARNKIT Audit Verify [{status}] — entries={res['entries']} broken_at={res['broken_at']}")
        return 0 if res["ok"] else 1

    return 2


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("runtime_guard.py", main))
    except ImportError:
        raise SystemExit(main())
