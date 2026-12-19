#!/usr/bin/env python3
"""ai_kit_log.py — Unified NDJSON observability logger for all AI-KIT scripts.

Writes one structured JSON line per script execution to daily rotated files:
  ~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl
(or AI_KIT_LOG_FILE / AI_KIT_LOG_DIR), ready for Datadog / Vector / FluentBit / ELK
or `ai-kit observability`.

Features:
- Daily log files (UTC date) + intra-day size rotation (AI_KIT_LOG_MAX_MB, default 10 MB)
- Configurable retention purge (default 7 days via AI_KIT_LOG_RETENTION_DAYS or .ai-kit.json)
- Secret/PII redaction on CLI argv

Usage in any script:
  from ai_kit_log import run_logged
  if __name__ == "__main__":
      raise SystemExit(run_logged("my_script.py", main))
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import platform
import re
import sys
import time
from pathlib import Path
from typing import Callable

DEFAULT_RETENTION_DAYS = 7
def _parse_max_log_bytes() -> int:
    try:
        return max(0, int(os.environ.get("AI_KIT_LOG_MAX_MB", "10") or "10")) * 1024 * 1024
    except ValueError:
        return 10 * 1024 * 1024


MAX_LOG_BYTES = _parse_max_log_bytes()
_SECRET_RE = re.compile(
    r"(?:-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
    r"|gh[pousr]_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}|glpat-[A-Za-z0-9\-_]{16,}"
    r"|AKIA[0-9A-Z]{16}|sk_(?:live|test)_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9\-_]{16,}"
    r"|AIza[0-9A-Za-z\-_]{20,}|xox[baprs]-[0-9A-Za-z\-]{10,}"
    r"|SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{20,}|npm_[A-Za-z0-9]{24,}|pypi-[A-Za-z0-9_\-]{30,}"
    r"|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
    r"|(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss)://[^/\s:@]+:[^/\s@]+@[^\s]+"
    r"|(?i:Bearer\s+[A-Za-z0-9\-_\.=]{20,}))"
)
_SENSITIVE_FLAGS = ("--token", "--password", "--passwd", "--pwd", "--secret", "--api-key", "--api_key", "--apikey", "--auth-token", "--access-token")
_DAILY_FILE_RE = re.compile(r"^ai-kit-(\d{4}-\d{2}-\d{2})(?:\.\d+)?\.jsonl$")
_PURGED_DATE: str = ""


def default_log_dir() -> Path:
    env_dir = os.environ.get("AI_KIT_LOG_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    env_path = os.environ.get("AI_KIT_LOG_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser().resolve().parent
    return Path.home() / ".ai-kit-logs"


def default_log_file(now: dt.datetime | None = None) -> Path:
    env_path = os.environ.get("AI_KIT_LOG_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser().resolve()
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")
    return default_log_dir() / f"ai-kit-{stamp}.jsonl"


def get_retention_days(project: Path | None = None) -> int:
    env_val = os.environ.get("AI_KIT_LOG_RETENTION_DAYS", "").strip()
    if env_val:
        try:
            days = int(env_val)
            return max(0, days)
        except ValueError:
            pass
    base = project or Path.cwd()
    for rel in (".harnkit/config.json", ".ai-kit.json"):
        cfg_path = base / rel
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "log_retention_days" in data:
                    return max(0, int(data["log_retention_days"]))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
    return DEFAULT_RETENTION_DAYS


def _rotate_if_oversized(log_path: Path, max_bytes: int = MAX_LOG_BYTES) -> None:
    if max_bytes <= 0 or not log_path.is_file() or log_path.stat().st_size <= max_bytes:
        return
    stem = log_path.stem  # e.g. ai-kit-2026-12-13 or ai-kit
    idx = 1
    while True:
        candidate = log_path.with_name(f"{stem}.{idx}.jsonl")
        if not candidate.exists():
            log_path.replace(candidate)
            break
        idx += 1


def purge_old_logs(
    log_dir: Path | None = None,
    retention_days: int | None = None,
    now: dt.datetime | None = None,
) -> dict[str, object]:
    """Delete rotated/daily AI-KIT log files older than `retention_days` (0 = disabled)."""
    target_dir = log_dir or default_log_dir()
    days = get_retention_days() if retention_days is None else max(0, int(retention_days))
    if days <= 0 or not target_dir.is_dir():
        return {"deleted_files": [], "freed_bytes": 0, "retention_days": days}

    ref_now = now or dt.datetime.now(dt.timezone.utc)
    cutoff_date = (ref_now - dt.timedelta(days=days)).date()
    cutoff_ts = (ref_now - dt.timedelta(days=days)).timestamp()

    deleted: list[str] = []
    freed = 0
    for item in sorted(target_dir.iterdir()):
        if not item.is_file():
            continue
        if not (item.name.startswith("ai-kit") and not item.name.endswith(".lock") and (item.name.endswith(".jsonl") or ".jsonl." in item.name)):
            continue
        m = _DAILY_FILE_RE.match(item.name)
        is_expired = False
        if m:
            try:
                file_date = dt.date.fromisoformat(m.group(1))
                is_expired = file_date < cutoff_date
            except ValueError:
                is_expired = False
        else:
            try:
                is_expired = item.stat().st_mtime < cutoff_ts
            except OSError:
                is_expired = False
        if is_expired:
            try:
                sz = item.stat().st_size
                item.unlink()
                deleted.append(item.name)
                freed += sz
            except OSError:
                continue
    return {"deleted_files": deleted, "freed_bytes": freed, "retention_days": days}


def redact_argv(argv: list[str]) -> list[str]:
    out: list[str] = []
    mask_next = False
    for arg in argv:
        if mask_next:
            out.append("[REDACTED]")
            mask_next = False
            continue
        if any(arg == flg for flg in _SENSITIVE_FLAGS):
            out.append(arg)
            mask_next = True
            continue
        if any(arg.startswith(f"{flg}=") for flg in _SENSITIVE_FLAGS):
            k = arg.split("=", 1)[0]
            out.append(f"{k}=[REDACTED]")
            continue
        out.append(_SECRET_RE.sub("[REDACTED]", arg))
    return out


@contextlib.contextmanager
def _log_lock(log_path: Path, timeout: float = 3.0):
    """Best-effort cross-OS advisory lock for concurrent NDJSON log writes/rotation."""
    lock_path = log_path.with_name(f"{log_path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+", encoding="utf-8")
    locked = False
    deadline = time.monotonic() + timeout
    try:
        while not locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.03)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def emit_event(record: dict) -> None:
    global _PURGED_DATE
    if os.environ.get("AI_KIT_LOG_DISABLE", "").strip() == "1":
        return
    now = dt.datetime.now(dt.timezone.utc)
    log_path = default_log_file(now=now)
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with _log_lock(log_path):
            _rotate_if_oversized(log_path)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        today_str = now.strftime("%Y-%m-%d")
        if _PURGED_DATE != today_str and not os.environ.get("AI_KIT_LOG_FILE", "").strip():
            _PURGED_DATE = today_str
            purge_old_logs(log_dir=log_path.parent, now=now)
    except OSError:
        pass
    if os.environ.get("AI_KIT_LOG_STDERR", "").strip() == "1":
        try:
            sys.stderr.write(line + "\n")
        except (OSError, UnicodeEncodeError):
            pass


def run_logged(script_name: str, main_fn: Callable[[], int | None], project: str = "") -> int:
    start = time.perf_counter()
    exit_code = 0
    status = "ok"
    err_msg = ""
    try:
        rc = main_fn()
        exit_code = int(rc) if rc is not None else 0
        if exit_code != 0:
            status = "error"
    except KeyboardInterrupt:
        exit_code = 130
        status = "interrupted"
    except SystemExit as exc:
        code = exc.code
        exit_code = code if isinstance(code, int) else (0 if code is None else 1)
        if exit_code == 130:
            status = "interrupted"
        elif exit_code != 0:
            status = "error"
            if code is not None and not isinstance(code, int):
                try:
                    sys.stderr.write(f"{code}\n")
                except (OSError, UnicodeEncodeError):
                    pass
    except Exception as exc:
        exit_code = 1
        status = "error"
        err_msg = str(exc)
        raise
    finally:
        dur_ms = round((time.perf_counter() - start) * 1000, 2)
        rec = {
            "timestamp": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "service": "ai-kit",
            "script": script_name,
            "project": project or str(Path.cwd()),
            "os": platform.system().lower(),
            "python": platform.python_version(),
            "argv": redact_argv(sys.argv[1:]),
            "duration_ms": dur_ms,
            "exit_code": exit_code,
            "status": status,
        }
        if err_msg:
            rec["error"] = _SECRET_RE.sub("[REDACTED]", err_msg)
        emit_event(rec)
    return exit_code
