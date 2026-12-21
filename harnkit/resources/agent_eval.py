#!/usr/bin/env python3
"""agent_eval.py — Zero-dependency Agent Eval & Prompt Regression Runner for HARNKIT.

Validates AGENTS.md, SKILL.md, and policy/rule files against a JSON eval suite:
  - Approximate token budgets per file (chars / 4)
  - Required and forbidden directive assertions (plain substring or regex)
  - Cross-harness comparison matrix from run metric JSON files
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_MAX_TOKENS = 4000


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (chars / 4)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _safe_resolve(root: Path, rel_path: str) -> Path | None:
    if not rel_path or rel_path.startswith(("/", "\\")):
        return None
    target = (root / rel_path).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def default_suite(project: Path) -> dict[str, Any]:
    """Generate a sensible default eval suite based on files present in project."""
    checks: list[dict[str, Any]] = []
    if (project / "AGENTS.md").is_file():
        checks.append({
            "id": "agents-md-budget",
            "file": "AGENTS.md",
            "max_tokens": DEFAULT_MAX_TOKENS,
            "must_contain": ["HARNKIT", "backup.py"],
            "must_not_contain": ["sk-proj-", "ghp_"],
        })
    for rel in ("harnkit/SKILL.md", "caveman/SKILL.md"):
        if (project / rel).is_file():
            checks.append({
                "id": f"skill-{Path(rel).parent.name}",
                "file": rel,
                "max_tokens": 3500,
                "must_contain": ["name:"],
                "must_not_contain": [],
            })
    return {"name": "harnkit-default-eval", "checks": checks}


def run_eval_suite(project: Path, suite: dict[str, Any]) -> dict[str, Any]:
    """Evaluate all checks in a suite against files in `project`."""
    root = project.resolve()
    raw_checks = suite.get("checks") or []
    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    total_tokens = 0

    for idx, chk in enumerate(raw_checks):
        if not isinstance(chk, dict):
            continue
        cid = str(chk.get("id") or f"check-{idx + 1}")
        rel = str(chk.get("file") or "")
        target = _safe_resolve(root, rel)
        issues: list[str] = []
        tok_est = 0

        if target is None:
            issues.append(f"invalid or out-of-workspace path: {rel}")
        elif not target.is_file():
            issues.append(f"missing file: {rel}")
        else:
            try:
                content = target.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                content = ""
                issues.append(f"read error: {exc}")
            tok_est = estimate_tokens(content)
            total_tokens += tok_est
            max_tok = chk.get("max_tokens")
            if isinstance(max_tok, (int, float)) and max_tok > 0 and tok_est > int(max_tok):
                issues.append(f"token budget exceeded: ~{tok_est} > {int(max_tok)}")
            for needle in chk.get("must_contain") or []:
                s = str(needle)
                if s and s.lower() not in content.lower():
                    issues.append(f"missing required directive: {s}")
            for bad in chk.get("must_not_contain") or []:
                s = str(bad)
                if s and s.lower() in content.lower():
                    issues.append(f"forbidden pattern found: {s}")
            for pat in chk.get("regex_must_match") or []:
                try:
                    if not re.search(str(pat), content, flags=re.IGNORECASE | re.MULTILINE):
                        issues.append(f"regex not matched: {pat}")
                except re.error as exc:
                    issues.append(f"invalid regex {pat!r}: {exc}")

        ok = len(issues) == 0
        if ok:
            passed += 1
        else:
            failed += 1
        results.append({
            "id": cid,
            "file": rel,
            "ok": ok,
            "estimated_tokens": tok_est,
            "issues": issues,
        })

    return {
        "ok": failed == 0,
        "suite": str(suite.get("name") or "unnamed"),
        "project": str(root),
        "summary": {
            "total": passed + failed,
            "passed": passed,
            "failed": failed,
            "total_estimated_tokens": total_tokens,
        },
        "results": results,
    }


def compare_runs(paths: list[Path]) -> dict[str, Any]:
    """Build a cross-harness comparison matrix from run/telemetry JSON files."""
    rows: list[dict[str, Any]] = []
    for p in paths:
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if "providers" in data and isinstance(data["providers"], list):
            for prov in data["providers"]:
                if isinstance(prov, dict) and (prov.get("sessions", 0) > 0 or prov.get("tool_calls", 0) > 0):
                    rows.append({
                        "harness": str(prov.get("provider", "unknown")),
                        "source": p.name,
                        "sessions": int(prov.get("sessions", 0)),
                        "tool_calls": int(prov.get("tool_calls", 0)),
                        "errors": int(prov.get("errors", 0)),
                        "input_tokens": int(prov.get("input_tokens", 0)),
                        "output_tokens": int(prov.get("output_tokens", 0)),
                        "estimated_cost_usd": float(prov.get("estimated_cost_usd", 0.0)),
                    })
        else:
            rows.append({
                "harness": str(data.get("harness") or p.stem),
                "source": p.name,
                "sessions": int(data.get("sessions", 1)),
                "tool_calls": int(data.get("tool_calls", 0)),
                "errors": int(data.get("errors", 0)),
                "input_tokens": int(data.get("input_tokens", 0)),
                "output_tokens": int(data.get("output_tokens", 0)),
                "estimated_cost_usd": float(data.get("estimated_cost_usd", 0.0)),
            })
    rows.sort(key=lambda r: (r["errors"], r["estimated_cost_usd"], r["input_tokens"]))
    return {"ok": True, "comparisons": rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT Agent Eval & Prompt Regression Runner")
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--suite", default="", help="Path to JSON eval suite (defaults to built-in checks)")
    parser.add_argument("--compare", nargs="*", default=None, help="Compare run/telemetry JSON files cross-harness")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args(argv)

    project = Path(args.project).expanduser().resolve()
    if args.compare is not None:
        report = compare_runs([Path(x).expanduser().resolve() for x in args.compare])
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(f"HARNKIT Cross-Harness Matrix ({len(report['comparisons'])} rows)")
            print(f"  {'Harness':<14} {'Sess':>4} {'Calls':>6} {'Err':>4} {'InTok':>10} {'OutTok':>10} {'EstUSD':>8}")
            print("  " + "-" * 64)
            for r in report["comparisons"]:
                print(
                    f"  {r['harness']:<14} {r['sessions']:>4} {r['tool_calls']:>6} {r['errors']:>4} "
                    f"{r['input_tokens']:>10} {r['output_tokens']:>10} ${r['estimated_cost_usd']:>7.2f}"
                )
        return 0

    if args.suite:
        suite_path = Path(args.suite).expanduser().resolve()
        if not suite_path.is_file():
            print(f"[ERR] Eval suite not found: {suite_path}", file=sys.stderr)
            return 2
        try:
            suite = json.loads(suite_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[ERR] Invalid eval suite JSON: {exc}", file=sys.stderr)
            return 2
    else:
        suite = default_suite(project)

    result = run_eval_suite(project, suite)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        status = "PASS" if result["ok"] else "FAIL"
        print(f"HARNKIT Eval [{status}] — suite={result['suite']} ({s['passed']}/{s['total']} passed, ~{s['total_estimated_tokens']} tokens)")
        for r in result["results"]:
            mark = "OK  " if r["ok"] else "FAIL"
            print(f"  [{mark}] {r['id']} ({r['file']}, ~{r['estimated_tokens']} tok)")
            for iss in r["issues"]:
                print(f"         - {iss}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("agent_eval.py", main))
    except ImportError:
        raise SystemExit(main())
