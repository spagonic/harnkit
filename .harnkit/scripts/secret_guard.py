#!/usr/bin/env python3
"""secret_guard.py — AI-KIT stdlib-only Secret & PII scanner/redactor.

Scans text or files for credentials, API tokens, private keys, and sensitive
assignments before they are persisted in LTM or pushed to team-memory-mcp.

Examples:
  python scripts/secret_guard.py docs/ AGENTS.md
  python scripts/secret_guard.py --staged --json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("gitlab_pat", re.compile(r"\bglpat-[A-Za-z0-9\-_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b")),
    ("stripe_live_key", re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b")),
    ("sendgrid_key", re.compile(r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{20,}\b")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b")),
    ("pypi_token", re.compile(r"\bpypi-[A-Za-z0-9_\-]{40,}\b")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{24,}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    (
        "db_connection_uri",
        re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss)://[^/\s:@]+:[^/\s@]+@[^\s]+"),
    ),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-_\.=]{20,}\b")),
    (
        "secret_assignment",
        re.compile(
            r"""(?i)\b(?:password|passwd|pwd|secret|api_key|apikey|access_token|auth_token|private_key)\s*[:=]\s*['"]?([^\s'"`]{8,})['"]?"""
        ),
    ),
]

PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("pii_email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("pii_ssn_us", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")),
    ("pii_iban", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("pii_it_cf", re.compile(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b")),
]

PLACEHOLDER_HINTS = ("example", "placeholder", "changeme", "your_", "<token>", "<key>", "<password>", "xxxxxx", "dummy", "test_")

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".ai-kit-backup", "dist", "build", "tmp"}
TEXT_EXTS = {
    ".md", ".txt", ".json", ".jsonl", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf",
    ".properties", ".env", ".xml", ".sql", ".tf", ".tfvars", ".hcl", ".py", ".js", ".ts",
    ".java", ".cs", ".go", ".rb", ".php", ".sh", ".ps1",
}


def _is_placeholder(val: str) -> bool:
    low = val.lower()
    if any(h in low for h in PLACEHOLDER_HINTS):
        return True
    # Ignore doc/prose examples such as `password=/secret=/api_key=`
    if low.startswith("/") and ("=" in low or ":" in low):
        return True
    return False


def _mask(raw: str) -> str:
    if len(raw) < 20:
        return "***REDACTED***"
    return f"{raw[:2]}...{raw[-2:]}"


def _is_skipped_path(rel_item: Path) -> bool:
    parts = rel_item.parts
    if any(part in SKIP_DIRS for part in parts):
        return True
    for i in range(len(parts) - 1):
        if parts[i] == ".harnkit" and parts[i + 1] == "backup":
            return True
    return False


def scan_text(text: str, source: str = "<text>", include_pii: bool = False) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if not text:
        return findings
    active_patterns = PATTERNS + (PII_PATTERNS if include_pii else [])
    for lineno, line in enumerate(text.splitlines(), start=1):
        for kind, pat in active_patterns:
            for m in pat.finditer(line):
                matched = m.group(1) if (kind == "secret_assignment" and m.lastindex) else m.group(0)
                if _is_placeholder(matched):
                    continue
                if kind == "pii_email" and matched.lower().endswith(("@example.com", "@example.org", "@example.net")):
                    continue
                findings.append(
                    {
                        "source": source,
                        "line": lineno,
                        "kind": kind,
                        "preview": _mask(matched),
                    }
                )
    return findings


def redact_text(text: str) -> tuple[str, list[dict[str, Any]]]:
    findings = scan_text(text)
    if not findings:
        return text, []
    redacted = text
    for kind, pat in PATTERNS:
        def _repl(m: re.Match[str], _kind: str = kind) -> str:
            val = m.group(1) if (_kind == "secret_assignment" and m.lastindex) else m.group(0)
            if _is_placeholder(val):
                return m.group(0)
            if _kind == "secret_assignment" and m.lastindex:
                s, e = m.start(1) - m.start(0), m.end(1) - m.start(0)
                whole = m.group(0)
                return whole[:s] + "[REDACTED]" + whole[e:]
            return f"[REDACTED:{_kind}]"

        redacted = pat.sub(_repl, redacted)
    return redacted, findings


def scan_paths(paths: list[Path], include_pii: bool = False) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for p in paths:
        if p.is_file():
            if p.suffix.lower() in TEXT_EXTS or p.name.startswith(".env"):
                try:
                    findings.extend(
                        scan_text(p.read_text(encoding="utf-8", errors="replace"), str(p), include_pii=include_pii)
                    )
                except OSError:
                    pass
        elif p.is_dir():
            for item in sorted(p.rglob("*")):
                if item.is_symlink() or not item.is_file():
                    continue
                if _is_skipped_path(item.relative_to(p)):
                    continue
                if item.suffix.lower() in TEXT_EXTS or item.name.startswith(".env"):
                    try:
                        findings.extend(
                            scan_text(item.read_text(encoding="utf-8", errors="replace"), str(item), include_pii=include_pii)
                        )
                    except OSError:
                        pass
    return findings


def staged_files() -> list[Path] | None:
    try:
        proc = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return [Path(line.strip()) for line in proc.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-KIT stdlib-only Secret & PII scanner.")
    parser.add_argument("paths", nargs="*", type=Path, help="Files or directories to scan (default: .)")
    parser.add_argument("--staged", action="store_true", help="Scan only git staged files (for pre-commit)")
    parser.add_argument("--pii", action="store_true", help="Also scan for PII (email, SSN, IBAN, Italian CF)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if args.staged:
        targets = staged_files()
        if targets is None:
            msg = "git diff --cached failed; refusing to skip staged secret scan (fail-closed)."
            if args.json:
                print(json.dumps({"clean": False, "count": 0, "error": msg, "findings": []}, indent=2))
            else:
                print(f"[FAIL] secret_guard: {msg}")
            return 2
    else:
        targets = args.paths or [Path(".")]
    findings = scan_paths(targets, include_pii=args.pii)
    if args.json:
        print(json.dumps({"clean": len(findings) == 0, "count": len(findings), "findings": findings}, indent=2))
    else:
        if not findings:
            print("[OK] secret_guard: 0 secrets/PII detected.")
        else:
            print(f"[FAIL] secret_guard: {len(findings)} potential secret(s) detected:")
            for f in findings:
                print(f"  - {f['source']}:{f['line']} [{f['kind']}] {f['preview']}")
    return 0 if not findings else 1


if __name__ == "__main__":
    try:
        _here = str(Path(__file__).resolve().parent)
        if _here not in sys.path:
            sys.path.insert(0, _here)
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("secret_guard.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
