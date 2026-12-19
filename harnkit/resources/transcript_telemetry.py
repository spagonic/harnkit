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
    hits: list[str] = []
    if "team-memory-mcp" in low:
        hits.append("team-memory-mcp")
        low = low.replace("team-memory-mcp", " ")
    for sk in KNOWN_SKILLS:
        if sk != "team-memory-mcp" and sk in low:
            hits.append(sk)
    return hits


def _scan_claude(home: Path, cutoff_ts: float) -> dict[str, Any]:
    root = home / ".claude" / "projects"
    stats = {"provider": "claude", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    if not root.is_dir():
        return stats
    for jf in root.rglob("*.jsonl"):
        try:
            if jf.stat().st_mtime < cutoff_ts:
                continue
        except OSError:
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
        try:
            if jf.stat().st_mtime < cutoff_ts:
                continue
        except OSError:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            raw_p = rec.get("payload")
            payload: dict[str, Any] = raw_p if isinstance(raw_p, dict) else {}
            if rec.get("type") == "response_item" and payload.get("type") in (
                "function_call", "local_shell_call", "custom_tool_call", "mcp_tool_call"
            ):
                stats["tool_calls"] += 1
                blob = json.dumps(payload, ensure_ascii=False)
                for sk in _detect_skill_hits(blob):
                    stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
            elif payload.get("type") == "token_count" and isinstance(payload.get("info"), dict):
                info_obj = payload["info"]
                tu = info_obj.get("last_token_usage") or {}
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
        try:
            if jf.stat().st_mtime < cutoff_ts:
                continue
        except OSError:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            raw_p = rec.get("payload")
            payload_k: dict[str, Any] = raw_p if isinstance(raw_p, dict) else {}
            if payload_k.get("type") == "tool_call" or "kind" in rec:
                stats["tool_calls"] += 1
                blob = json.dumps(payload_k or rec.get("kind"), ensure_ascii=False)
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
        try:
            if jf.stat().st_mtime < cutoff_ts:
                continue
        except OSError:
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            if rec.get("type") == "tool.execution_start":
                stats["tool_calls"] += 1
                data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
                for sk in _detect_skill_hits(json.dumps(data, ensure_ascii=False)):
                    stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
            elif rec.get("type") == "session.usage_record":
                raw_d = rec.get("data")
                data_c: dict[str, Any] = raw_d if isinstance(raw_d, dict) else {}
                raw_u = data_c.get("usage")
                usage: dict[str, Any] = raw_u if isinstance(raw_u, dict) else {}
                if usage:
                    in_t = _safe_int(usage.get("inputTokens"))
                    cr_t = _safe_int(usage.get("cacheReadTokens"))
                    stats["input_tokens"] += (in_t + cr_t) if cr_t > in_t else in_t
                    stats["output_tokens"] += _safe_int(usage.get("outputTokens"))
                    stats["cache_read_tokens"] += cr_t
                    stats["cache_creation_tokens"] += _safe_int(usage.get("cacheWriteTokens"))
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
            try:
                if not tf.is_file() or tf.stat().st_mtime < cutoff_ts:
                    continue
            except OSError:
                continue
            stats["sessions"] += 1
            for rec in _iter_jsonl(tf, cutoff_ts):
                if rec.get("type") != "PLANNER_RESPONSE":
                    continue
                fresh_in = _safe_int(rec.get("input_tokens"))
                cached_in = _safe_int(rec.get("cache_read_tokens"))
                stats["input_tokens"] += fresh_in + cached_in
                stats["output_tokens"] += _safe_int(rec.get("output_tokens"))
                stats["cache_read_tokens"] += cached_in
                tcs = rec.get("tool_calls")
                if isinstance(tcs, list):
                    stats["tool_calls"] += len(tcs)
                    for tc in tcs:
                        if isinstance(tc, dict):
                            for sk in _detect_skill_hits(json.dumps(tc.get("args") or {}, ensure_ascii=False)):
                                stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
    return stats


def _scan_axet(home: Path, cutoff_ts: float) -> dict[str, Any]:
    stats = {"provider": "axet", "sessions": 0, "tool_calls": 0, "errors": 0,
             "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0,
             "skills": {}}
    candidates = [
        home / "AppData" / "Roaming" / "Code" / "User" / "globalStorage" / "ntt-data.axet-plugin" / "tasks",
        home / "AppData" / "Roaming" / "Code - Insiders" / "User" / "globalStorage" / "ntt-data.axet-plugin" / "tasks",
        home / "Library" / "Application Support" / "Code" / "User" / "globalStorage" / "ntt-data.axet-plugin" / "tasks",
        home / ".config" / "Code" / "User" / "globalStorage" / "ntt-data.axet-plugin" / "tasks",
    ]
    tasks_dirs = [d for d in candidates if d.is_dir()]
    if not tasks_dirs:
        return stats
    seen_tasks: set[Path] = set()
    for tasks_root in tasks_dirs:
        for task_dir in tasks_root.iterdir():
            if not task_dir.is_dir():
                continue
            ui_file = task_dir / "ui_messages.json"
            if not ui_file.is_file() or ui_file in seen_tasks:
                continue
            seen_tasks.add(ui_file)
            try:
                if ui_file.stat().st_mtime < cutoff_ts:
                    continue
                msgs = json.loads(ui_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(msgs, list):
                continue
            stats["sessions"] += 1
            for rec in msgs:
                if not isinstance(rec, dict):
                    continue
                say = rec.get("say")
                ask = rec.get("ask")
                if say == "api_req_started" and isinstance(rec.get("text"), str):
                    try:
                        info = json.loads(rec["text"])
                    except Exception:
                        info = None
                    if isinstance(info, dict):
                        in_t = _safe_int(info.get("tokensIn"))
                        cr_t = _safe_int(info.get("cacheReads"))
                        cw_t = _safe_int(info.get("cacheWrites"))
                        stats["input_tokens"] += (in_t + cr_t) if cr_t > in_t else in_t
                        stats["output_tokens"] += _safe_int(info.get("tokensOut"))
                        stats["cache_read_tokens"] += cr_t
                        stats["cache_creation_tokens"] += cw_t
                elif say in ("tool", "command", "use_mcp_server") or ask in ("tool", "command", "use_mcp_server"):
                    stats["tool_calls"] += 1
                    txt = rec.get("text")
                    if isinstance(txt, str):
                        for sk in _detect_skill_hits(txt):
                            stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
            hist_file = task_dir / "api_conversation_history.json"
            if hist_file.is_file():
                try:
                    hist = json.loads(hist_file.read_text(encoding="utf-8"))
                except Exception:
                    hist = []
                if isinstance(hist, list):
                    for turn in hist:
                        content = turn.get("content") if isinstance(turn, dict) else None
                        if isinstance(content, list):
                            for blk in content:
                                if isinstance(blk, dict) and blk.get("type") == "tool_use":
                                    stats["tool_calls"] += 1
                                    blob = f"{blk.get('name', '')} {json.dumps(blk.get('input') or {}, ensure_ascii=False)}"
                                    for sk in _detect_skill_hits(blob):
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
        _scan_axet(home, cutoff_ts),
    ]
    for p in providers:
        in_tok = p["input_tokens"]
        c_tok = p["cache_read_tokens"]
        p["tokens_reported"] = bool(
            p["provider"] in ("claude", "codex", "copilot", "antigravity", "axet")
            or in_tok > 0
            or p["output_tokens"] > 0
        )
        p["cache_hit_pct"] = round((c_tok / in_tok) * 100, 1) if in_tok > 0 else None

    total_in = sum(p["input_tokens"] for p in providers)
    total_cache = sum(p["cache_read_tokens"] for p in providers)
    cache_hit_pct = round((total_cache / total_in) * 100, 1) if total_in > 0 else 0.0
    token_providers = [p["provider"] for p in providers if p["input_tokens"] > 0 or p["output_tokens"] > 0]
    totals = {
        "sessions": sum(p["sessions"] for p in providers),
        "tool_calls": sum(p["tool_calls"] for p in providers),
        "errors": sum(p["errors"] for p in providers),
        "input_tokens": total_in,
        "fresh_input_tokens": max(0, total_in - total_cache),
        "output_tokens": sum(p["output_tokens"] for p in providers),
        "cache_read_tokens": total_cache,
        "cache_hit_pct": cache_hit_pct,
        "cache_creation_tokens": sum(p["cache_creation_tokens"] for p in providers),
        "token_providers": token_providers,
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


def _fmt_tok(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _ansi_colors() -> dict[str, str]:
    use_color = sys.stdout.isatty() and not os.environ.get("NO_COLOR", "").strip()
    if use_color and os.name == "nt":
        try:
            import ctypes  # noqa: WPS433

            h = ctypes.windll.kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if ctypes.windll.kernel32.GetConsoleMode(h, ctypes.byref(mode)):
                ctypes.windll.kernel32.SetConsoleMode(h, mode.value | 0x0004)
        except Exception:
            pass
    if not use_color:
        return {"bold": "", "dim": "", "cyan": "", "green": "", "yellow": "", "red": "", "magenta": "", "reset": ""}
    return {
        "bold": "\033[1m",
        "dim": "\033[2m",
        "cyan": "\033[36m",
        "green": "\033[32m",
        "yellow": "\033[33m",
        "red": "\033[31m",
        "magenta": "\033[35m",
        "reset": "\033[0m",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-KIT Real Transcript Telemetry (read-only)")
    parser.add_argument("--home", default="", help="Override user home directory")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Rolling window in days (default: 30)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    home = Path(args.home) if args.home else None
    data = collect_telemetry(home_dir=home, days=args.days)
    for _s in (sys.stdout, sys.stderr):
        _reconf = getattr(_s, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8", errors="replace")
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    c = _ansi_colors()
    t = data["totals"]
    err_col = c["red"] if t["errors"] else c["green"]
    hit = t.get("cache_hit_pct")
    hit_col = c["green"] if (hit is not None and hit >= 80) else (c["yellow"] if hit else c["dim"])

    print(
        f"{c['bold']}{c['cyan']}HARNKIT Telemetry{c['reset']} {c['dim']}({data['window_days']}d window){c['reset']}\n"
        f"  Sessions: {c['bold']}{t['sessions']}{c['reset']}  |  "
        f"Tool calls: {c['bold']}{t['tool_calls']}{c['reset']}  |  "
        f"Errors: {err_col}{t['errors']}{c['reset']}\n"
        f"  Tokens  : in={c['bold']}{_fmt_tok(t['input_tokens'])}{c['reset']}  "
        f"out={c['bold']}{_fmt_tok(t['output_tokens'])}{c['reset']}  "
        f"cache={hit_col}{_fmt_tok(t['cache_read_tokens'])} ({hit}% hit){c['reset']}\n"
    )
    print(f"  {c['dim']}{'Harness':<13} {'Sess':>4} {'Calls':>6} {'In':>8} {'Out':>8} {'Cache':>8} {'Hit':>7}  Top Skills{c['reset']}")
    print(f"  {c['dim']}{'-' * 76}{c['reset']}")
    for p in data["providers"]:
        if p["sessions"] > 0 or p["tool_calls"] > 0:
            sk_items = sorted(p["skills"].items(), key=lambda kv: -kv[1])[:4]
            sk_str = ", ".join(f"{k}:{v}" for k, v in sk_items) if sk_items else "-"
            if p.get("tokens_reported"):
                p_hit = p.get("cache_hit_pct")
                hit_s = f"{p_hit:.1f}%" if p_hit is not None else "-"
                p_col = c["green"] if (p_hit is not None and p_hit >= 80) else (c["yellow"] if p_hit else c["dim"])
                print(
                    f"  {c['cyan']}{p['provider']:<13}{c['reset']} "
                    f"{p['sessions']:>4} {p['tool_calls']:>6} "
                    f"{_fmt_tok(p['input_tokens']):>8} {_fmt_tok(p['output_tokens']):>8} "
                    f"{_fmt_tok(p['cache_read_tokens']):>8} {p_col}{hit_s:>7}{c['reset']}  {c['dim']}{sk_str}{c['reset']}"
                )
            else:
                print(
                    f"  {c['cyan']}{p['provider']:<13}{c['reset']} "
                    f"{p['sessions']:>4} {p['tool_calls']:>6} "
                    f"{'n/a':>8} {'n/a':>8} {'n/a':>8} {'-':>7}  {c['dim']}{sk_str}{c['reset']}"
                )
    if data["skills"]:
        top_sk = sorted(data["skills"].items(), key=lambda kv: -kv[1])
        sk_line = ", ".join(f"{c['magenta']}{k}{c['reset']}={v}" for k, v in top_sk)
        print(f"\n  {c['bold']}Skills:{c['reset']} {sk_line}")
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
