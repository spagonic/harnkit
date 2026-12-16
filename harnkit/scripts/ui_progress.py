#!/usr/bin/env python3
"""ui_progress.py — Zero-dependency TTY-safe spinner & progress bar for HARNKIT CLI.

Writes strictly to sys.stderr so stdout (including --json payloads) is never polluted.
Automatically degrades to quiet no-op when stderr is not a TTY or HARNKIT_NO_SPINNER=1.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any


def _supports_unicode_tty() -> bool:
    if not sys.stderr.isatty():
        return False
    enc = (getattr(sys.stderr, "encoding", "") or "").lower()
    return "utf" in enc


def progress_bar(current: int, total: int, width: int = 16) -> str:
    if total <= 0:
        return ""
    ratio = min(max(current / total, 0.0), 1.0)
    filled = int(round(ratio * width))
    return f"[{'#' * filled}{'-' * (width - filled)}] {current}/{total}"


class ProgressSpinner:
    """Thread-safe stderr spinner for long-running HARNKIT CLI operations."""

    def __init__(self, label: str = "", enabled: bool | None = None, interval: float = 0.1) -> None:
        env_off = os.environ.get("HARNKIT_NO_SPINNER", "").strip() in ("1", "true", "yes")
        self.enabled = (sys.stderr.isatty() and not env_off) if enabled is None else (enabled and not env_off)
        self._label = label
        self._current = 0
        self._total = 0
        self._interval = interval
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._start = 0.0
        self._last_len = 0
        self._frames = (
            ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
            if _supports_unicode_tty()
            else ("|", "/", "-", "\\")
        )

    def update(self, label: str) -> None:
        with self._lock:
            self._label = label

    def set_progress(self, current: int, total: int, label: str | None = None) -> None:
        with self._lock:
            self._current = current
            self._total = total
            if label is not None:
                self._label = label

    def _clear_line(self) -> None:
        if not self.enabled or self._last_len <= 0:
            return
        sys.stderr.write("\r" + (" " * self._last_len) + "\r")
        sys.stderr.flush()
        self._last_len = 0

    def _render_loop(self) -> None:
        idx = 0
        while not self._stop.is_set():
            with self._lock:
                lbl = self._label
                cur = self._current
                tot = self._total
            elapsed = time.monotonic() - self._start
            frame = self._frames[idx % len(self._frames)]
            if tot > 0:
                pct = int(round(min(max(cur / tot, 0.0), 1.0) * 100))
                bar = progress_bar(cur, tot, width=14)
                line = f"{frame} {bar} {pct:3d}% {lbl} ({elapsed:.1f}s)"
            else:
                line = f"{frame} {lbl} ({elapsed:.1f}s)"
            pad = max(0, self._last_len - len(line))
            sys.stderr.write(f"\r{line}{' ' * pad}")
            sys.stderr.flush()
            self._last_len = len(line)
            idx += 1
            self._stop.wait(self._interval)

    def finish(self, summary: str = "") -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        self._clear_line()
        if summary and self.enabled:
            sys.stderr.write(summary.rstrip() + "\n")
            sys.stderr.flush()

    def __enter__(self) -> "ProgressSpinner":
        self._start = time.monotonic()
        if self.enabled:
            self._thread = threading.Thread(target=self._render_loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.finish()
