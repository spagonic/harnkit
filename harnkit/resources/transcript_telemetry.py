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
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

MAX_LINE_BYTES = 8 * 1024 * 1024
MAX_PRICING_BYTES = 24 * 1024 * 1024
DEFAULT_DAYS = 30
KNOWN_SKILLS = ("harnkit", "ai-kit", "caveman", "team-memory-mcp", "team-memory")
DEFAULT_EUR_RATE = 0.92
LITELLM_PRICING_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"

# Estimated blended USD rates per 1M tokens (override with --pricing-file or .harnkit/pricing.json)
DEFAULT_PRICING_USD: dict[str, dict[str, float]] = {
    "claude": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "codex": {"input": 2.50, "output": 10.00, "cache_read": 1.25, "cache_write": 0.00},
    "copilot": {"input": 2.50, "output": 10.00, "cache_read": 0.625, "cache_write": 0.00},
    "antigravity": {"input": 1.25, "output": 5.00, "cache_read": 0.3125, "cache_write": 0.00},
    "axet": {"input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_write": 3.75},
    "kiro": {"input": 0.00, "output": 0.00, "cache_read": 0.00, "cache_write": 0.00},
}


def _safe_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _norm_path_token(raw: str) -> str:
    return raw.replace("\\", "/").strip().rstrip("/").lower()


def _claude_slug(path_str: str) -> str:
    out = []
    for ch in path_str.replace("\\", "/").lower():
        if ch.isalnum():
            out.append(ch)
        else:
            out.append("-")
    return "".join(out).strip("-")


def _build_project_matchers(project: Path | str | None) -> list[str]:
    if not project:
        return []
    raw = str(project).strip()
    if not raw:
        return []
    p = Path(raw)
    try:
        resolved = str(p.resolve())
    except OSError:
        resolved = raw
    tokens = {
        _norm_path_token(resolved),
        _norm_path_token(raw),
        _claude_slug(resolved),
        _claude_slug(raw),
    }
    return sorted(t for t in tokens if len(t) >= 2)


def _file_matches_project(path: Path, matchers: list[str], extra_text: str = "") -> bool:
    if not matchers:
        return True
    haystacks = [_norm_path_token(str(path)), _claude_slug(str(path))]
    if extra_text:
        haystacks.append(_norm_path_token(extra_text))
    for h in haystacks:
        for m in matchers:
            if m in h:
                return True
    # Peek at head of file (bounded read) for cwd/workspace metadata
    try:
        with path.open("rb") as fh:
            head = fh.read(256 * 1024).decode("utf-8", errors="replace").lower()
    except OSError:
        return False
    head_norm = head.replace("\\\\", "/").replace("\\", "/")
    for m in matchers:
        if m in head_norm or m in head:
            return True
    return False


def default_pricing_cache_path(home: Path | None = None) -> Path:
    base = (home or Path.home()).expanduser().resolve()
    return base / ".harnkit" / "pricing-cache.json"


def _add_model_usage(
    stats: dict[str, Any],
    model: Any,
    in_tok: int,
    out_tok: int,
    cache_read: int = 0,
    cache_write: int = 0,
) -> None:
    if not (in_tok or out_tok or cache_read or cache_write):
        return
    name = str(model or "").strip().lower()
    if not name or len(name) > 120:
        name = "_unknown"
    by_m = stats.setdefault("by_model", {})
    bucket = by_m.get(name)
    if bucket is None:
        bucket = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_creation_tokens": 0}
        by_m[name] = bucket
    bucket["input_tokens"] += in_tok
    bucket["output_tokens"] += out_tok
    bucket["cache_read_tokens"] += cache_read
    bucket["cache_creation_tokens"] += cache_write


def _lookup_model_rates(
    model_name: str,
    model_prices: dict[str, dict[str, float]],
    provider_rates: dict[str, float],
) -> dict[str, float]:
    key = (model_name or "").strip().lower()
    if not key or key == "_unknown" or not model_prices:
        return provider_rates
    if key in model_prices:
        return model_prices[key]
    bare = key.rsplit("/", 1)[-1]
    if bare in model_prices:
        return model_prices[bare]
    for cand, rates in model_prices.items():
        if cand.endswith("/" + bare) or bare.startswith(cand):
            return rates
    return provider_rates


def refresh_pricing_cache(
    cache_path: Path | None = None,
    url: str = LITELLM_PRICING_URL,
    timeout: int = 15,
) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("pricing URL must use https")
    req = urllib.request.Request(url, headers={"User-Agent": "HARNKIT-Telemetry/1.0"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:  # noqa: S310
        raw = resp.read(MAX_PRICING_BYTES + 1)
    if len(raw) > MAX_PRICING_BYTES:
        raise ValueError("pricing catalog exceeds size limit")
    catalog = json.loads(raw.decode("utf-8"))
    if not isinstance(catalog, dict):
        raise ValueError("invalid pricing catalog format")
    models: dict[str, dict[str, float]] = {}
    for m_name, entry in catalog.items():
        if not isinstance(m_name, str) or not isinstance(entry, dict):
            continue
        if m_name.startswith("_") or m_name == "sample_spec":
            continue
        in_pt = entry.get("input_cost_per_token")
        out_pt = entry.get("output_cost_per_token")
        if in_pt is None and out_pt is None:
            continue
        try:
            in_m = max(0.0, float(in_pt or 0.0) * 1_000_000.0)
            out_m = max(0.0, float(out_pt or 0.0) * 1_000_000.0)
            cr_raw = entry.get("cache_read_input_token_cost")
            cw_raw = entry.get("cache_creation_input_token_cost")
            cr_m = max(0.0, float(cr_raw) * 1_000_000.0) if cr_raw is not None else round(in_m * 0.25, 4)
            cw_m = max(0.0, float(cw_raw) * 1_000_000.0) if cw_raw is not None else 0.0
        except (TypeError, ValueError):
            continue
        models[m_name.strip().lower()] = {
            "input": round(in_m, 4),
            "output": round(out_m, 4),
            "cache_read": round(cr_m, 4),
            "cache_write": round(cw_m, 4),
        }
    if not models:
        raise ValueError("no valid model prices found in catalog")
    updated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dest = (cache_path or default_pricing_cache_path()).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_meta": {
            "source_url": url,
            "updated_at": updated_at,
            "models_count": len(models),
        },
        "models": models,
    }
    fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".pricing-cache.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "ok": True,
        "cache_path": str(dest),
        "updated_at": updated_at,
        "models_count": len(models),
        "source_url": url,
    }


def load_pricing(
    pricing_file: Path | None = None,
    project: Path | None = None,
    cache_path: Path | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    table = {k: dict(v) for k, v in DEFAULT_PRICING_USD.items()}
    meta: dict[str, Any] = {
        "billing_mode": "api",
        "monthly_fee_usd": None,
        "monthly_token_quota": None,
        "pricing_source": "default",
        "pricing_updated_at": None,
        "models": {},
    }
    # Load cached per-model catalog first (lowest override precedence above built-in default)
    eff_cache = (cache_path or default_pricing_cache_path()).expanduser()
    if eff_cache.is_file():
        try:
            c_raw = json.loads(eff_cache.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            c_raw = None
        if isinstance(c_raw, dict) and isinstance(c_raw.get("models"), dict):
            meta["models"] = c_raw["models"]
            raw_c_meta = c_raw.get("_meta")
            c_meta: dict[str, Any] = raw_c_meta if isinstance(raw_c_meta, dict) else {}
            meta["pricing_source"] = "cache"
            meta["pricing_updated_at"] = c_meta.get("updated_at")
    candidates: list[Path] = []
    if pricing_file is not None:
        candidates.append(pricing_file)
    elif project is not None:
        candidates.append(project / ".harnkit" / "pricing.json")
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            raw = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(raw, dict):
            meta["pricing_source"] = "custom"
            maybe_meta = raw.get("_meta")
            raw_meta: dict[str, Any] = maybe_meta if isinstance(maybe_meta, dict) else {}
            bm = str(raw_meta.get("billing_mode") or raw.get("billing_mode") or "").strip().lower()
            if bm in ("api", "subscription", "hybrid"):
                meta["billing_mode"] = bm
            for mkey in ("monthly_fee_usd", "monthly_token_quota"):
                mval = raw_meta.get(mkey, raw.get(mkey))
                if mval is not None:
                    try:
                        meta[mkey] = max(0.0, float(mval))
                    except (TypeError, ValueError):
                        pass
            if isinstance(raw.get("models"), dict):
                merged = dict(meta["models"])
                for mk, mv in raw["models"].items():
                    if isinstance(mk, str) and isinstance(mv, dict):
                        merged[mk.strip().lower()] = {
                            k: max(0.0, float(mv.get(k, 0.0))) for k in ("input", "output", "cache_read", "cache_write")
                        }
                meta["models"] = merged
            for prov, rates in raw.items():
                if prov.startswith("_") or prov in ("billing_mode", "monthly_fee_usd", "monthly_token_quota", "models"):
                    continue
                if not isinstance(rates, dict):
                    continue
                base = table.get(prov.lower(), {"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0})
                for key in ("input", "output", "cache_read", "cache_write"):
                    if key in rates:
                        try:
                            base[key] = max(0.0, float(rates[key]))
                        except (TypeError, ValueError):
                            pass
                table[prov.lower()] = base
        break
    return table, meta


def _load_budget_from_policy(project: Path | None) -> tuple[float | None, int | None]:
    if project is None:
        return None, None
    pol = project / ".harnkit" / "policy.json"
    if not pol.is_file():
        return None, None
    try:
        data = json.loads(pol.read_text(encoding="utf-8"))
        tel = data.get("telemetry", {}) if isinstance(data, dict) else {}
        if not isinstance(tel, dict):
            return None, None
        b_usd = max(0.0, float(tel["budget_usd"])) if tel.get("budget_usd") is not None else None
        b_tok = max(0, int(tel["budget_tokens"])) if tel.get("budget_tokens") is not None else None
        return b_usd, b_tok
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None, None


def _compute_provider_cost(
    stats: dict[str, Any],
    rates: dict[str, float],
    model_prices: dict[str, dict[str, float]] | None = None,
) -> dict[str, float]:
    by_model = stats.get("by_model")
    if isinstance(by_model, dict) and by_model and model_prices:
        total_usd = 0.0
        savings_usd = 0.0
        for m_name, bucket in by_model.items():
            if not isinstance(bucket, dict):
                continue
            m_rates = _lookup_model_rates(m_name, model_prices, rates)
            in_tok = _safe_int(bucket.get("input_tokens"))
            cache_read = _safe_int(bucket.get("cache_read_tokens"))
            cache_write = _safe_int(bucket.get("cache_creation_tokens"))
            out_tok = _safe_int(bucket.get("output_tokens"))
            fresh_in = max(0, in_tok - cache_read)
            total_usd += (fresh_in / 1_000_000.0) * m_rates.get("input", 0.0)
            total_usd += (cache_read / 1_000_000.0) * m_rates.get("cache_read", 0.0)
            total_usd += (cache_write / 1_000_000.0) * m_rates.get("cache_write", 0.0)
            total_usd += (out_tok / 1_000_000.0) * m_rates.get("output", 0.0)
            savings_usd += (cache_read / 1_000_000.0) * max(0.0, m_rates.get("input", 0.0) - m_rates.get("cache_read", 0.0))
        return {
            "estimated_cost_usd": round(total_usd, 4),
            "cache_savings_usd": round(savings_usd, 4),
        }
    in_tok = _safe_int(stats.get("input_tokens"))
    cache_read = _safe_int(stats.get("cache_read_tokens"))
    cache_write = _safe_int(stats.get("cache_creation_tokens"))
    out_tok = _safe_int(stats.get("output_tokens"))
    fresh_in = max(0, in_tok - cache_read)

    cost_in = (fresh_in / 1_000_000.0) * rates.get("input", 0.0)
    cost_cr = (cache_read / 1_000_000.0) * rates.get("cache_read", 0.0)
    cost_cw = (cache_write / 1_000_000.0) * rates.get("cache_write", 0.0)
    cost_out = (out_tok / 1_000_000.0) * rates.get("output", 0.0)
    total_usd = cost_in + cost_cr + cost_cw + cost_out
    savings_usd = (cache_read / 1_000_000.0) * max(0.0, rates.get("input", 0.0) - rates.get("cache_read", 0.0))
    return {
        "estimated_cost_usd": round(total_usd, 4),
        "cache_savings_usd": round(savings_usd, 4),
    }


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


def _scan_claude(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
        if matchers and not _file_matches_project(jf, matchers):
            continue
        stats["sessions"] += 1
        for rec in _iter_jsonl(jf, cutoff_ts):
            usage = rec.get("usage")
            if not isinstance(usage, dict) and isinstance(rec.get("message"), dict):
                usage = rec["message"].get("usage")
            if isinstance(usage, dict):
                in_t = _safe_int(usage.get("input_tokens"))
                out_t = _safe_int(usage.get("output_tokens"))
                cr_t = _safe_int(usage.get("cache_read_input_tokens"))
                cw_t = _safe_int(usage.get("cache_creation_input_tokens"))
                stats["input_tokens"] += in_t
                stats["output_tokens"] += out_t
                stats["cache_read_tokens"] += cr_t
                stats["cache_creation_tokens"] += cw_t
                m_name = (rec.get("message") or {}).get("model") if isinstance(rec.get("message"), dict) else rec.get("model")
                _add_model_usage(stats, m_name, in_t, out_t, cr_t, cw_t)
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


def _scan_codex(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
        if matchers and not _file_matches_project(jf, matchers):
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
                    in_t = _safe_int(tu.get("input_tokens"))
                    out_t = _safe_int(tu.get("output_tokens"))
                    cr_t = _safe_int(tu.get("cached_input_tokens"))
                    stats["input_tokens"] += in_t
                    stats["output_tokens"] += out_t
                    stats["cache_read_tokens"] += cr_t
                    _add_model_usage(stats, payload.get("model") or info_obj.get("model"), in_t, out_t, cr_t)
    return stats


def _scan_kiro(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
        if matchers and not _file_matches_project(jf, matchers):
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


def _scan_copilot(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
        extra = ""
        ws_file = jf.parent / "workspace.yaml"
        if matchers and ws_file.is_file():
            try:
                extra = ws_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                extra = ""
        if matchers and not _file_matches_project(jf, matchers, extra_text=extra):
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
                    eff_in = (in_t + cr_t) if cr_t > in_t else in_t
                    out_t = _safe_int(usage.get("outputTokens"))
                    cw_t = _safe_int(usage.get("cacheWriteTokens"))
                    stats["input_tokens"] += eff_in
                    stats["output_tokens"] += out_t
                    stats["cache_read_tokens"] += cr_t
                    stats["cache_creation_tokens"] += cw_t
                    _add_model_usage(stats, data_c.get("model") or usage.get("model"), eff_in, out_t, cr_t, cw_t)
    return stats


def _scan_antigravity(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
            if matchers and not _file_matches_project(tf, matchers):
                continue
            stats["sessions"] += 1
            for rec in _iter_jsonl(tf, cutoff_ts):
                if rec.get("type") != "PLANNER_RESPONSE":
                    continue
                fresh_in = _safe_int(rec.get("input_tokens"))
                cached_in = _safe_int(rec.get("cache_read_tokens"))
                out_t = _safe_int(rec.get("output_tokens"))
                stats["input_tokens"] += fresh_in + cached_in
                stats["output_tokens"] += out_t
                stats["cache_read_tokens"] += cached_in
                _add_model_usage(stats, rec.get("model"), fresh_in + cached_in, out_t, cached_in)
                tcs = rec.get("tool_calls")
                if isinstance(tcs, list):
                    stats["tool_calls"] += len(tcs)
                    for tc in tcs:
                        if isinstance(tc, dict):
                            for sk in _detect_skill_hits(json.dumps(tc.get("args") or {}, ensure_ascii=False)):
                                stats["skills"][sk] = stats["skills"].get(sk, 0) + 1
    return stats


def _scan_axet(home: Path, cutoff_ts: float, matchers: list[str] | None = None) -> dict[str, Any]:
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
                if matchers and not _file_matches_project(ui_file, matchers):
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


def collect_telemetry(
    home_dir: Path | None = None,
    days: int = DEFAULT_DAYS,
    project: Path | str | None = None,
    pricing_file: Path | None = None,
    pricing_cache: Path | None = None,
    eur_rate: float = DEFAULT_EUR_RATE,
    budget_usd: float | None = None,
    budget_tokens: int | None = None,
    billing_mode: str | None = None,
) -> dict[str, Any]:
    """Collect real aggregate metrics and FinOps/subscription telemetry from local AI transcripts."""
    home = (home_dir or Path.home()).expanduser().resolve()
    proj_path = Path(project).expanduser().resolve() if project else None
    matchers = _build_project_matchers(project) if project else []
    pricing, meta = load_pricing(pricing_file=pricing_file, project=proj_path, cache_path=pricing_cache)
    raw_models = meta.get("models")
    model_prices: dict[str, dict[str, float]] = raw_models if isinstance(raw_models, dict) else {}
    effective_mode = (billing_mode or meta.get("billing_mode") or "api").lower()
    if effective_mode not in ("api", "subscription", "hybrid"):
        effective_mode = "api"
    pol_usd, pol_tok = _load_budget_from_policy(proj_path)
    effective_budget = budget_usd if budget_usd is not None else pol_usd
    effective_budget_tokens = budget_tokens if budget_tokens is not None else (
        pol_tok if pol_tok is not None else (int(meta["monthly_token_quota"]) if meta.get("monthly_token_quota") else None)
    )
    monthly_fee_usd = meta.get("monthly_fee_usd")
    eff_days = max(1, int(days))
    eff_eur_rate = float(eur_rate) if (eur_rate is not None and float(eur_rate) > 0) else DEFAULT_EUR_RATE
    cutoff_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=eff_days)).timestamp()
    providers = [
        _scan_claude(home, cutoff_ts, matchers),
        _scan_codex(home, cutoff_ts, matchers),
        _scan_kiro(home, cutoff_ts, matchers),
        _scan_copilot(home, cutoff_ts, matchers),
        _scan_antigravity(home, cutoff_ts, matchers),
        _scan_axet(home, cutoff_ts, matchers),
    ]
    total_cost_usd = 0.0
    total_savings_usd = 0.0
    for p in providers:
        in_tok = p["input_tokens"]
        c_tok = p["cache_read_tokens"]
        p["tokens_reported"] = bool(
            p["provider"] in ("claude", "codex", "copilot", "antigravity", "axet")
            or in_tok > 0
            or p["output_tokens"] > 0
        )
        p["cache_hit_pct"] = round((c_tok / in_tok) * 100, 1) if in_tok > 0 else None
        cost_info = _compute_provider_cost(p, pricing.get(p["provider"], {}), model_prices=model_prices)
        p["estimated_cost_usd"] = cost_info["estimated_cost_usd"]
        p["estimated_cost_eur"] = round(cost_info["estimated_cost_usd"] * eff_eur_rate, 4)
        p["cache_savings_usd"] = cost_info["cache_savings_usd"]
        total_cost_usd += cost_info["estimated_cost_usd"]
        total_savings_usd += cost_info["cache_savings_usd"]

    total_cost_usd = round(total_cost_usd, 4)
    total_cost_eur = round(total_cost_usd * eff_eur_rate, 4)
    total_savings_usd = round(total_savings_usd, 4)

    budget_status: str | None = None
    budget_pct: float | None = None
    if effective_budget is not None and effective_budget > 0:
        budget_pct = round((total_cost_usd / effective_budget) * 100.0, 1)
        if total_cost_usd >= effective_budget:
            budget_status = "exceeded"
        elif total_cost_usd >= effective_budget * 0.8:
            budget_status = "warning"
        else:
            budget_status = "ok"

    total_in = sum(p["input_tokens"] for p in providers)
    total_out = sum(p["output_tokens"] for p in providers)
    total_cache = sum(p["cache_read_tokens"] for p in providers)
    total_fresh = max(0, total_in - total_cache)
    total_sessions = sum(p["sessions"] for p in providers)
    total_calls = sum(p["tool_calls"] for p in providers)
    total_billable_tokens = total_fresh + total_out
    cache_hit_pct = round((total_cache / total_in) * 100, 1) if total_in > 0 else 0.0
    token_providers = [p["provider"] for p in providers if p["input_tokens"] > 0 or p["output_tokens"] > 0]

    tok_budget_status: str | None = None
    token_budget_pct: float | None = None
    if effective_budget_tokens is not None and effective_budget_tokens > 0:
        token_budget_pct = round((total_billable_tokens / effective_budget_tokens) * 100.0, 1)
        if total_billable_tokens >= effective_budget_tokens:
            tok_budget_status = "exceeded"
        elif total_billable_tokens >= effective_budget_tokens * 0.8:
            tok_budget_status = "warning"
        else:
            tok_budget_status = "ok"

    roi_multiple: float | None = None
    if monthly_fee_usd and monthly_fee_usd > 0:
        roi_multiple = round(total_cost_usd / monthly_fee_usd, 2)

    totals = {
        "sessions": total_sessions,
        "tool_calls": total_calls,
        "errors": sum(p["errors"] for p in providers),
        "input_tokens": total_in,
        "fresh_input_tokens": total_fresh,
        "output_tokens": total_out,
        "billable_tokens": total_billable_tokens,
        "tokens_per_session": int(round(total_in / total_sessions)) if total_sessions > 0 else 0,
        "tokens_per_call": int(round(total_in / total_calls)) if total_calls > 0 else 0,
        "cache_read_tokens": total_cache,
        "cache_hit_pct": cache_hit_pct,
        "cache_creation_tokens": sum(p["cache_creation_tokens"] for p in providers),
        "token_providers": token_providers,
        "estimated_cost_usd": total_cost_usd,
        "api_equiv_usd": total_cost_usd,
        "estimated_cost_eur": total_cost_eur,
        "cache_savings_usd": total_savings_usd,
        "budget_usd": effective_budget,
        "budget_pct": budget_pct,
        "budget_status": budget_status,
        "budget_tokens": effective_budget_tokens,
        "token_budget_pct": token_budget_pct,
        "token_budget_status": tok_budget_status,
        "monthly_fee_usd": monthly_fee_usd,
        "roi_multiple": roi_multiple,
    }
    skill_totals: dict[str, int] = {}
    for p in providers:
        for sk, cnt in p["skills"].items():
            skill_totals[sk] = skill_totals.get(sk, 0) + cnt
    return {
        "ok": True,
        "window_days": eff_days,
        "home": str(home),
        "project_filter": str(proj_path) if proj_path else None,
        "billing_mode": effective_mode,
        "eur_rate": eff_eur_rate,
        "pricing_source": meta.get("pricing_source", "default"),
        "pricing_updated_at": meta.get("pricing_updated_at"),
        "models_count": len(model_prices),
        "pricing_note": "Per-model rates from cache/custom override when available; fallback blended USD/1M via DEFAULT_PRICING_USD",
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
    parser = argparse.ArgumentParser(description="AI-KIT Real Transcript Telemetry & FinOps (read-only)")
    parser.add_argument("--home", default="", help="Override user home directory")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Rolling window in days (default: 30)")
    parser.add_argument("--project", default="", help="Filter transcripts matching this project path")
    parser.add_argument("--pricing-file", default="", help="JSON file overriding per-provider USD/1M token rates")
    parser.add_argument("--pricing-cache", default="", help="Override cached model pricing JSON path (~/.harnkit/pricing-cache.json)")
    parser.add_argument("--update-pricing", action="store_true", help="Fetch latest public model prices into local cache and exit")
    parser.add_argument("--eur-rate", type=float, default=DEFAULT_EUR_RATE, help="USD to EUR conversion rate")
    parser.add_argument("--budget-usd", type=float, default=None, help="Optional budget threshold in USD")
    parser.add_argument("--budget-tokens", type=int, default=None, help="Optional fresh+output token quota threshold")
    parser.add_argument("--billing-mode", choices=("api", "subscription", "hybrid"), default=None, help="Display mode (api|subscription|hybrid)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    pricing_cache = Path(args.pricing_cache) if args.pricing_cache else None
    if args.update_pricing:
        res = refresh_pricing_cache(cache_path=pricing_cache)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    home = Path(args.home) if args.home else None
    project = Path(args.project) if args.project else None
    pricing_file = Path(args.pricing_file) if args.pricing_file else None
    data = collect_telemetry(
        home_dir=home,
        days=args.days,
        project=project,
        pricing_file=pricing_file,
        pricing_cache=pricing_cache,
        eur_rate=args.eur_rate,
        budget_usd=args.budget_usd,
        budget_tokens=args.budget_tokens,
        billing_mode=args.billing_mode,
    )
    for _s in (sys.stdout, sys.stderr):
        _reconf = getattr(_s, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8", errors="replace")
    over_budget = (
        data["totals"].get("budget_status") == "exceeded"
        or data["totals"].get("token_budget_status") == "exceeded"
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 1 if over_budget else 0

    c = _ansi_colors()
    t = data["totals"]
    err_col = c["red"] if t["errors"] else c["green"]
    hit = t.get("cache_hit_pct")
    hit_col = c["green"] if (hit is not None and hit >= 80) else (c["yellow"] if hit else c["dim"])
    scope = f" | project={data['project_filter']}" if data.get("project_filter") else ""
    mode = data.get("billing_mode") or "api"
    cost_label = "API-equiv" if mode in ("subscription", "hybrid") else "Est Cost "
    roi_s = f"  |  Sub ROI: {t['roi_multiple']}x" if t.get("roi_multiple") is not None else ""
    budget_line = ""
    if t.get("budget_usd") is not None:
        b_st = t.get("budget_status") or "ok"
        b_col = c["red"] if b_st == "exceeded" else (c["yellow"] if b_st == "warning" else c["green"])
        budget_line += f"  Budget$ : {b_col}{b_st.upper()}{c['reset']} (${t['estimated_cost_usd']:.2f} / ${t['budget_usd']:.2f}, {t.get('budget_pct')}%)\n"
    if t.get("budget_tokens") is not None:
        tb_st = t.get("token_budget_status") or "ok"
        tb_col = c["red"] if tb_st == "exceeded" else (c["yellow"] if tb_st == "warning" else c["green"])
        budget_line += f"  QuotaTok: {tb_col}{tb_st.upper()}{c['reset']} ({_fmt_tok(t['billable_tokens'])} / {_fmt_tok(t['budget_tokens'])}, {t.get('token_budget_pct')}%)\n"

    print(
        f"{c['bold']}{c['cyan']}HARNKIT Telemetry{c['reset']} {c['dim']}({data['window_days']}d window | mode={mode}{scope}){c['reset']}\n"
        f"  Sessions: {c['bold']}{t['sessions']}{c['reset']}  |  "
        f"Tool calls: {c['bold']}{t['tool_calls']}{c['reset']}  |  "
        f"Errors: {err_col}{t['errors']}{c['reset']}\n"
        f"  Tokens  : in={c['bold']}{_fmt_tok(t['input_tokens'])}{c['reset']}  "
        f"fresh={_fmt_tok(t['fresh_input_tokens'])}  "
        f"out={c['bold']}{_fmt_tok(t['output_tokens'])}{c['reset']}  "
        f"cache={hit_col}{_fmt_tok(t['cache_read_tokens'])} ({hit}% hit){c['reset']}\n"
        f"  Efficiency: {_fmt_tok(t['tokens_per_session'])} tok/sess  |  {_fmt_tok(t['tokens_per_call'])} tok/call  |  "
        f"billable={_fmt_tok(t['billable_tokens'])}\n"
        f"  {cost_label}: ${t['estimated_cost_usd']:.2f} (€{t['estimated_cost_eur']:.2f})  |  "
        f"Cache savings: {c['green']}${t['cache_savings_usd']:.2f}{c['reset']}{roi_s}\n"
        f"{budget_line}"
    )
    print(f"  {c['dim']}{'Harness':<13} {'Sess':>4} {'Calls':>6} {'In':>8} {'Out':>8} {'Cache':>8} {'Hit':>7} {'EstUSD':>8}  Top Skills{c['reset']}")
    print(f"  {c['dim']}{'-' * 85}{c['reset']}")
    for p in data["providers"]:
        if p["sessions"] > 0 or p["tool_calls"] > 0:
            sk_items = sorted(p["skills"].items(), key=lambda kv: -kv[1])[:4]
            sk_str = ", ".join(f"{k}:{v}" for k, v in sk_items) if sk_items else "-"
            if p.get("tokens_reported"):
                p_hit = p.get("cache_hit_pct")
                hit_s = f"{p_hit:.1f}%" if p_hit is not None else "-"
                p_col = c["green"] if (p_hit is not None and p_hit >= 80) else (c["yellow"] if p_hit else c["dim"])
                cost_s = f"${p['estimated_cost_usd']:.2f}"
                print(
                    f"  {c['cyan']}{p['provider']:<13}{c['reset']} "
                    f"{p['sessions']:>4} {p['tool_calls']:>6} "
                    f"{_fmt_tok(p['input_tokens']):>8} {_fmt_tok(p['output_tokens']):>8} "
                    f"{_fmt_tok(p['cache_read_tokens']):>8} {p_col}{hit_s:>7}{c['reset']} {cost_s:>8}  {c['dim']}{sk_str}{c['reset']}"
                )
            else:
                print(
                    f"  {c['cyan']}{p['provider']:<13}{c['reset']} "
                    f"{p['sessions']:>4} {p['tool_calls']:>6} "
                    f"{'n/a':>8} {'n/a':>8} {'n/a':>8} {'-':>7} {'n/a':>8}  {c['dim']}{sk_str}{c['reset']}"
                )
    if data["skills"]:
        top_sk = sorted(data["skills"].items(), key=lambda kv: -kv[1])
        sk_line = ", ".join(f"{c['magenta']}{k}{c['reset']}={v}" for k, v in top_sk)
        print(f"\n  {c['bold']}Skills:{c['reset']} {sk_line}")
    return 1 if over_budget else 0


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("transcript_telemetry.py", main))
    except ImportError:
        raise SystemExit(main())
