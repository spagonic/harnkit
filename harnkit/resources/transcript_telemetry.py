#!/usr/bin/env python3
"""transcript_telemetry.py — Read-only local harness transcript telemetry for AI-KIT.

Scans local session JSONL logs (Claude Code, Codex, Kiro, Copilot, Antigravity)
within a rolling window, extracting ONLY aggregate metrics (real API token counters
where logged, tool call counts, errors, and skill activations). Never retains
message text or prompts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

MAX_LINE_BYTES = 8 * 1024 * 1024
DEFAULT_DAYS = 30
KNOWN_SKILLS = ("harnkit", "ai-kit", "caveman", "team-memory-mcp", "team-memory")


def _safe_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _iter_jsonl(path: Path, cutoff_ts: float):
    try:
        if path.stat().st_mtime < cutoff_ts:
            return
        with path.open("rb") as fh:
            for raw in fh:
                if len(raw) > MAX_LINE_BYTES:
                    continue
                line = raw.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                    if isinstance(obj, dict):
                        yield obj
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def _detect_skill_hits(blob: str) -> list[str]:
    low = blob.lower()
    return [sk for sk in KNOWN_SKILLS if sk in low]


def _scan_claude(home: Path, cutoff_ts: float) -> dict[str, Any]:
    root = home / ".claude" / "projects"
    stats = {"provider": "claude", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    if not root.is_dir():
        return stats
    for jf in root.rglob("*.jsonl"):
        if jf.stat().st_mtime < cutoff_ts:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            usage = rec.get("usage")
            if not isinstance(usage, dict) and isinstance(rec.get("message"), dict):
                usage = rec["message"].get("usage")
            if isinstance(usage, dict):
                stats["input_tokens"] += _safe_int(usage.get("input_tokens"))
                stats["output_tokens"] += _safe_int(usage.get("output_tokens"))
                stats["cache_read_tokens"] += _safe_int(usage.get("cache_read_input_tokens"))
                stats["cache_creation_tokens"] += _safe_int(usage.get("cache_creation_input_tokens"))
            msg = rec.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            if isinstance(content, list):
                for blk in content:
                    if not isinstance(blk, dict):
                        continue
                    if blk.get("type") == "tool_use":
                        stats["tool_calls"] += 1
                        inp_str = json.dumps(blk.get("input") or {}, ensure_ascii=False)
                        for sk in _detect_skill_hits(f"{blk.get('name', '')} {inp_str}"):
                            stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
                    elif blk.get("type") == "tool_result" and blk.get("is_error") is True:
                        stats["errors"] += 1
    return stats


def _scan_codex(home: Path, cutoff_ts: float) -> dict[str, Any]:
    root = home / ".codex" / "sessions"
    stats = {"provider": "codex", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    if not root.is_dir():
        return stats
    for jf in root.rglob("rollout-*.jsonl"):
        if jf.stat().st_mtime < cutoff_ts:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            if rec.get("type") == "response_item" and payload.get("type") in (
                "function_call", "local_shell_call", "custom_tool_call", "mcp_tool_call"
            ):
                stats["tool_calls"] += 1
                blob = json.dumps(payload, ensure_ascii=False)
                for sk in _detect_skill_hits(blob):
                    stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
            elif payload.get("type") == "token_count" and isinstance(payload.get("info"), dict):
                tu = payload["info"].get("last_token_usage") or {}
                if isinstance(tu, dict):
                    stats["input_tokens"] += _safe_int(tu.get("input_tokens"))
                    stats["output_tokens"] += _safe_int(tu.get("output_tokens"))
                    stats["cache_read_tokens"] += _safe_int(tu.get("cached_input_tokens"))
    return stats


def _scan_kiro(home: Path, cutoff_ts: float) -> dict[str, Any]:
    root = home / ".kiro" / "sessions"
    stats = {"provider": "kiro", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    if not root.is_dir():
        return stats
    for jf in root.rglob("*.jsonl"):
        if jf.stat().st_mtime < cutoff_ts:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            if payload.get("type") == "tool_call" or "kind" in rec:
                stats["tool_calls"] += 1
                blob = json.dumps(payload or rec.get("kind"), ensure_ascii=False)
                for sk in _detect_skill_hits(blob):
                    stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
    return stats


def _scan_copilot(home: Path, cutoff_ts: float) -> dict[str, Any]:
    root = home / ".copilot" / "session-state"
    stats = {"provider": "copilot", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    if not root.is_dir():
        return stats
    for jf in root.rglob("events.jsonl"):
        if jf.stat().st_mtime < cutoff_ts:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            if rec.get("type") == "tool.execution_start":
                stats["tool_calls"] += 1
                data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
                for sk in _detect_skill_hits(json.dumps(data, ensure_ascii=False)):
                    stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
    return stats


def _scan_antigravity(home: Path, cutoff_ts: float) -> dict[str, Any]:
    stats = {"provider": "antigravity", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    for sub in ("antigravity", "antigravity-cli", "antigravity-ide"):
        brain = home / ".gemini" / sub / "brain"
        if not brain.is_dir():
            continue
        for conv in brain.iterdir():
            if not conv.is_dir():
                continue
            logs_dir = conv / ".system_generated" / "logs"
            tf = logs_dir / "transcript_full.jsonl"
            if not tf.is_file():
                tf = logs_dir / "transcript.jsonl"
            if not tf.is_file() or tf.stat().st_mtime < cutoff_ts:
                continue
            stats["sessions"] += 1
            for rec in _iter_jsonl(tf, cutoff_ts):
                if rec.get("type") != "PLANNER_RESPONSE":
                    continue
                tcs = rec.get("tool_calls")
                if isinstance(tcs, list):
                    stats["tool_calls"] += len(tcs)
                    for tc in tcs:
                        if isinstance(tc, dict):
                            for sk in _detect_skill_hits(json.dumps(tc.get("args") or {}, ensure_ascii=False)):
                                stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
    return stats


def collect_telemetry(home_dir: Path | None = None, days: int = DEFAULT_DAYS) -> dict[str, Any]:
    """Collect real aggregate metrics from local AI harness transcripts."""
    home = (home_dir or Path.home()).expanduser().resolve()
    cutoff_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(1, days))).timestamp()
    providers = [
        _scan_claude(home, cutoff_ts),
        _scan_codex(home, cutoff_ts),
        _scan_kiro(home, cutoff_ts),
        _scan_copilot(home, cutoff_ts),
        _scan_antigravity(home, cutoff_ts),
    ]
    totals = {
        "sessions": sum(p["sessions"] for p in providers),
        "tool_calls": sum(p["tool_calls"] for p in providers),
        "errors": sum(p["errors"] for p in providers),
        "input_tokens": sum(p["input_tokens"] for p in providers),
        "output_tokens": sum(p["output_tokens"] for p in providers),
        "cache_read_tokens": sum(p["cache_read_tokens"] for p in providers),
        "cache_creation_tokens": sum(p["cache_creation_tokens"] for p in providers),
    }
    skill_totals: dict[str, int] = {}
    for p in providers:
        for sk, cnt in p["skills"].items():
            skill_totals[sk] = skill_totals.get(sk, 0) + cnt
    return {
        "ok": True,
        "window_days": days,
        "home": str(home),
        "totals": totals,
        "skills": skill_totals,
        "providers": providers,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-KIT Real Transcript Telemetry (read-only)")
    parser.add_argument("--home", default="", help="Override user home directory")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Rolling window in days (default: 30)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    home = Path(args.home) if args.home else None
    data = collect_telemetry(home_dir=home, days=args.days)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    t = data["totals"]
    print(
        f"[TELEMETRY] window={data['window_days']}d | sessions={t['sessions']} "
        f"tool_calls={t['tool_calls']} errors={t['errors']} | "
        f"in={t['input_tokens']} out={t['output_tokens']} cache_read={t['cache_read_tokens']}"
    )
    for p in data["providers"]:
        if p["sessions"] > 0 or p["tool_calls"] > 0:
            print(
                f"  - {p['provider']:<12} sessions={p['sessions']} calls={p['tool_calls']} "
                f"in={p['input_tokens']} out={p['output_tokens']} skills={p['skills']}"
            )
    if data["skills"]:
        print(f"  [SKILLS] {data['skills']}")
    return 0


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("transcript_telemetry.py", main))
    except ImportError:
        raise SystemExit(main())
