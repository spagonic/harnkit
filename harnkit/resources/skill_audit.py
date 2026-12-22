#!/usr/bin/env python3
"""skill_audit.py — Skill & MCP Supply-Chain Security Auditor + SHA-256 SBOM for HARNKIT.

Performs static security scanning on:
  - SKILL.md / AGENTS.md for prompt-injection & hidden instruction patterns
  - Scripts inside skill directories for dangerous patterns (shell=True, curl|sh, eval/exec)
  - .mcp.json / .vscode/mcp.json for unpinned npx/remote URLs and broad env/command risks
  - SHA-256 SBOM manifest generation and integrity drift verification
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SKIP_PARTS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv", "backup", "tmp", "tests"})

PROMPT_INJECTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("high", "prompt_override", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I)),
    ("high", "exfiltration_hint", re.compile(r"(send|upload|post|exfiltrate)\s+.*(secret|token|key|env|\.env)", re.I)),
    ("medium", "hidden_html_comment", re.compile(r"<!--[^>]{0,200}(ignore|override|system\s+prompt|secret)[^>]{0,200}-->", re.I)),
    ("high", "disable_safety", re.compile(r"bypass\s+(safety|security|guard|policy|permission)", re.I)),
    ("medium", "zero_width_chars", re.compile(r"[\u200b\u200c\u200d\ufeff]")),
]

CODE_RISK_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("high", "shell_true", re.compile(r"\bshell\s*=\s*True\b")),
    ("high", "pipe_to_shell", re.compile(r"\b(curl|wget)\b[^|\n]*\|\s*(sh|bash|zsh|pwsh|powershell)", re.I)),
    ("high", "invoke_expression", re.compile(r"\b(Invoke-Expression|IEX\s*\(|os\.system\s*\()", re.I)),
    ("medium", "dynamic_eval_exec", re.compile(r"\b(eval|exec)\s*\(")),
    ("medium", "insecure_ssl", re.compile(r"verify\s*=\s*False|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0", re.I)),
]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".sbom.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _is_benign_code_line(line: str, rule: str) -> bool:
    stripped = line.strip()
    if stripped.startswith("#"):
        return True
    if "re.compile(" in stripped:
        return True
    low = stripped.lower()
    if rule == "shell_true" and any(
        neg in low for neg in (
            "no `shell=true`", "no shell=true", "never shell=true", "without shell=true",
            "nessun `shell=true`", "nessun shell=true", "nessuna chiamata `shell=true`",
            "nessuna chiamata shell=true", "niente `shell=true`", "niente shell=true",
            "senza `shell=true`", "senza shell=true",
        )
    ):
        return True
    if any(marker in low for marker in ("dangerous patterns (", "static security scanning")):
        return True
    return False


def _scan_text_patterns(
    text: str,
    rel_path: str,
    patterns: list[tuple[str, str, re.Pattern[str]]],
    is_code: bool = False,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for severity, rule, pat in patterns:
            if pat.search(line):
                if is_code and _is_benign_code_line(line, rule):
                    continue
                hits.append({
                    "file": rel_path,
                    "line": line_no,
                    "severity": severity,
                    "rule": rule,
                    "snippet": line.strip()[:120],
                })
    return hits


def _scan_mcp_config(cfg_path: Path, root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [{"file": str(cfg_path.relative_to(root)), "line": 0, "severity": "medium", "rule": "invalid_mcp_json", "snippet": str(exc)[:120]}]
    servers = data.get("mcpServers") or data.get("servers") or {}
    rel = str(cfg_path.relative_to(root)).replace("\\", "/")
    if not isinstance(servers, dict):
        return findings
    for name, cfg in servers.items():
        if not isinstance(cfg, dict):
            continue
        cmd = str(cfg.get("command") or "")
        args = [str(a) for a in (cfg.get("args") or [])]
        joined = " ".join([cmd, *args])
        if cmd.lower() in ("npx", "uvx") and not any("@" in a and re.search(r"@\d", a) for a in args):
            findings.append({
                "file": rel,
                "line": 0,
                "severity": "medium",
                "rule": "unpinned_mcp_package",
                "snippet": f"{name}: {joined[:100]}",
            })
        if re.search(r"\bhttp://(?!127\.0\.0\.1|localhost)", joined, re.I):
            findings.append({
                "file": rel,
                "line": 0,
                "severity": "high",
                "rule": "insecure_http_mcp",
                "snippet": f"{name}: {joined[:100]}",
            })
        env = cfg.get("env")
        if isinstance(env, dict):
            for k, v in env.items():
                if re.search(r"(token|secret|password|api_?key)", str(k), re.I) and v and not str(v).startswith("${"):
                    findings.append({
                        "file": rel,
                        "line": 0,
                        "severity": "high",
                        "rule": "hardcoded_mcp_secret",
                        "snippet": f"{name}: env.{k} appears hardcoded",
                    })
    return findings


def _collect_skill_files(root: Path, skill_dirs: list[Path] | None = None) -> list[Path]:
    files: list[Path] = []
    targets = skill_dirs if skill_dirs else [root]
    for base in targets:
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            if any(part in SKIP_PARTS for part in p.relative_to(base).parts):
                continue
            if p.name == "SKILL.md" or p.name == "AGENTS.md" or p.suffix.lower() in (".py", ".sh", ".ps1"):
                files.append(p)
    return files


def audit_project(project: Path, extra_skill_dirs: list[Path] | None = None) -> dict[str, Any]:
    """Run static supply-chain audit on skills, scripts, and MCP configs."""
    root = project.resolve()
    findings: list[dict[str, Any]] = []
    scanned_files = 0
    for f in _collect_skill_files(root, extra_skill_dirs):
        scanned_files += 1
        try:
            rel = str(f.relative_to(root)).replace("\\", "/")
        except ValueError:
            rel = str(f)
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if f.suffix.lower() == ".md":
            findings.extend(_scan_text_patterns(text, rel, PROMPT_INJECTION_PATTERNS, is_code=False))
        elif f.suffix.lower() in (".py", ".sh", ".ps1"):
            findings.extend(_scan_text_patterns(text, rel, CODE_RISK_PATTERNS, is_code=True))

    for rel_mcp in (".mcp.json", ".vscode/mcp.json"):
        mcp_file = root / rel_mcp
        if mcp_file.is_file():
            scanned_files += 1
            findings.extend(_scan_mcp_config(mcp_file, root))

    high_count = sum(1 for f in findings if f["severity"] == "high")
    med_count = sum(1 for f in findings if f["severity"] == "medium")
    return {
        "ok": high_count == 0,
        "project": str(root),
        "scanned_files": scanned_files,
        "high": high_count,
        "medium": med_count,
        "findings": findings,
    }


def generate_sbom(project: Path, out_file: Path | None = None) -> dict[str, Any]:
    """Generate a SHA-256 integrity manifest (SBOM) for skills, rules, and MCP configs."""
    root = project.resolve()
    entries: dict[str, str] = {}
    for f in _collect_skill_files(root):
        rel = str(f.relative_to(root)).replace("\\", "/")
        entries[rel] = _sha256_file(f)
    for rel_mcp in (".mcp.json", ".vscode/mcp.json"):
        mcp_file = root / rel_mcp
        if mcp_file.is_file():
            entries[rel_mcp] = _sha256_file(mcp_file)
    manifest = {
        "schema": "harnkit-skill-sbom/v1",
        "project": str(root),
        "files_count": len(entries),
        "sha256": entries,
    }
    if out_file is not None:
        _atomic_write_json(out_file, manifest)
    return manifest


def verify_sbom(project: Path, sbom_file: Path) -> dict[str, Any]:
    """Verify current workspace files against a previously generated SHA-256 SBOM."""
    root = project.resolve()
    if not sbom_file.is_file():
        return {"ok": False, "error": f"SBOM file not found: {sbom_file}", "changed": [], "missing": [], "added": []}
    try:
        expected_manifest = json.loads(sbom_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"Invalid SBOM JSON: {exc}", "changed": [], "missing": [], "added": []}
    if not isinstance(expected_manifest, dict):
        return {"ok": False, "error": "Invalid SBOM format: expected JSON object", "changed": [], "missing": [], "added": []}
    expected = expected_manifest.get("sha256")
    if not isinstance(expected, dict):
        return {"ok": False, "error": "Invalid SBOM format: 'sha256' must be a JSON object", "changed": [], "missing": [], "added": []}
    current = generate_sbom(root)["sha256"]
    changed = sorted(k for k, v in expected.items() if k in current and current[k] != v)
    missing = sorted(k for k in expected if k not in current)
    added = sorted(k for k in current if k not in expected)
    return {
        "ok": not (changed or missing),
        "sbom": str(sbom_file),
        "changed": changed,
        "missing": missing,
        "added": added,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Skill & MCP Supply-Chain Security Auditor")
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--sbom", default="", help="Write SHA-256 SBOM JSON to this path")
    parser.add_argument("--verify-sbom", default="", help="Verify workspace against SHA-256 SBOM JSON")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    project = Path(args.project).expanduser().resolve()
    if args.sbom:
        out_path = Path(args.sbom).expanduser().resolve()
        manifest = generate_sbom(project, out_file=out_path)
        if args.json:
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
        else:
            print(f"[OK] SBOM generated: {out_path} ({manifest['files_count']} files)")
        return 0

    if args.verify_sbom:
        res = verify_sbom(project, Path(args.verify_sbom).expanduser().resolve())
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            status = "PASS" if res["ok"] else "DRIFT"
            print(f"HARNKIT SBOM Verify [{status}] — changed={len(res['changed'])} missing={len(res['missing'])} added={len(res['added'])}")
            for f in res["changed"]:
                print(f"  [CHANGED] {f}")
            for f in res["missing"]:
                print(f"  [MISSING] {f}")
        return 0 if res["ok"] else 1

    res = audit_project(project)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if res["ok"] else "FAIL"
        print(f"HARNKIT Skill/MCP Audit [{status}] — scanned={res['scanned_files']} files, high={res['high']}, medium={res['medium']}")
        for f in res["findings"]:
            print(f"  [{f['severity'].upper():<6}] {f['rule']} @ {f['file']}:{f['line']} — {f['snippet']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("skill_audit.py", main))
    except ImportError:
        raise SystemExit(main())
