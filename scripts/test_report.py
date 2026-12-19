#!/usr/bin/env python3
"""test_report.py — Automatic detailed test & verification report generator for AI-KIT.

Runs:
1. scripts/verify_ai_kit.py (Python syntax, dist/ai-kit.zip parity, E2E setup)
2. ltm/bin/ltm.py selftest
3. team-memory-mcp/server.py --selftest
4. Full unittest suite (tests/)

Automatically writes detailed Markdown + JSON reports to `ltm/reports/`
(gitignored) and appends to `$GITHUB_STEP_SUMMARY` when running in CI.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
import traceback
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = ROOT / ".harnkit" / "ltm" / "reports"

TEST_DESCRIPTIONS: dict[str, str] = {
    "test_01_setup_idempotent_team_mcp_and_drift": "Setup idempotente su progetto, generazione .mcp.json e rilevamento drift",
    "test_01b_team_mcp_gh_user_vscode_and_env_merge": "Configurazione team-memory-mcp per account GitHub/VSCode e merge env",
    "test_02_backup_create_list_check_old_and_prune": "Creazione backup esterni, lista, check retention (>7g) e prune",
    "test_03_ltm_delete_harmonize_and_web_api": "LTM delete, harmonize/dedup e API Web UI locale (ltm_web.py)",
    "test_04_self_update_check_and_apply": "Self-update check (TTL) e aggiornamento multi-workspace",
    "test_05_global_skills_install_and_check_with_mcp": "Installazione skill globali e diagnostica doctor con MCP",
    "test_06_unified_cli_and_team_web": "CLI unificata ai_kit.py e Web UI team condivisa (team_web.py)",
    "test_07_secret_guard_policy_and_enterprise_profile": "Secret/PII guard, org policy e profilo enterprise",
    "test_08_full_regression_e2e_and_security": "Regressione completa E2E (LTM, backup, MCP, sicurezza path traversal)",
    "test_09_daily_log_rotation_hooks_policy_sync_and_installers": "Rotazione log giornalieri NDJSON, Git hooks, sync policy e installer",
    "test_doc_merge_promote_and_author_filter": "doc_merge (IDENTICAL/CONFLICT), promote LTM->docs e filtro account team_web",
    "test_mcp_2_0_level1_stateless_and_discover": "MCP 2.0 (2026-07-28) Livello 1 stateless, server/discover, ttlMs e retrocompatibilità",
    "test_broken_links_live_conflicts_sync_and_telemetry": "Check link .md rotti, conflict check live, sync_mgr provenienza e telemetria transcript",
    "test_e2e_multi_user_shared_git_and_conflicts": "E2E multi-utente (Alice & Bob) su repo Git bare condiviso, conflitti live ADR/LTM e doc-merge",
    "test_harnkit_rename_banner_and_cli_shims": "Rename HARNKIT: shim CLI harnkit/ai-kit, notice legacy alias e rename_banner in self_update",
    "test_mcp_probe_and_windows_utf8_stdio": "Probe MCP (Path import) e encoding UTF-8 stdio su Windows/cp1252 per team_recall",
    "test_project_registry_projects_cmd_and_auto_prune": "Registro globale progetti (~/.harnkit-projects.json), comando projects, update --all e auto-prune",
    "test_enterprise_consumer_hardening": "Hardening consumer enterprise: secret_guard --pii/patterns, CSRF/Origin/CT su 4 Web UI, hooks fail-closed/hooksPath e file locking",
}


class RecordingTestResult(unittest.TestResult):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict[str, Any]] = []
        self._starts: dict[str, float] = {}

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self._starts[test.id()] = time.perf_counter()

    def _record(self, test: unittest.TestCase, status: str, detail: str = "") -> None:
        elapsed_ms = round((time.perf_counter() - self._starts.get(test.id(), time.perf_counter())) * 1000, 1)
        method = test.id().split(".")[-1]
        doc = (test.shortDescription() or "").strip() or TEST_DESCRIPTIONS.get(method, method)
        self.records.append({
            "id": test.id(),
            "name": method,
            "description": doc,
            "status": status,
            "duration_ms": elapsed_ms,
            "detail": detail,
        })

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self._record(test, "PASS")

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        self._record(test, "FAIL", "".join(traceback.format_exception(*err)))

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        super().addError(test, err)
        self._record(test, "ERROR", "".join(traceback.format_exception(*err)))

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        self._record(test, "SKIP", reason)


def _run_step(name: str, cmd: list[str], timeout: int = 120) -> dict[str, Any]:
    t0 = time.perf_counter()
    env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        rc = proc.returncode
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        rc = 124 if isinstance(exc, subprocess.TimeoutExpired) else 127
        out, err = "", str(exc)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    combined = f"{out}\n{err}".strip() if (rc != 0 and out and err) else (out or err)
    return {
        "name": name,
        "command": " ".join(cmd),
        "status": "PASS" if rc == 0 else "FAIL",
        "exit_code": rc,
        "duration_ms": ms,
        "output": combined,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# AI-KIT Automated Test Report",
        "",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **OS / Python:** `{report['os']}` / `Python {report['python']}`",
        f"- **Overall Verdict:** **{report['overall']}**",
        "",
        "## 1. Verification & Selftest Gates",
        "",
        "| Check | Status | Duration | Output |",
        "|---|---|---:|---|",
    ]
    for g in report["gates"]:
        short_out = g["output"].replace("\n", " ").strip()[:120]
        lines.append(f"| `{g['name']}` | **{g['status']}** | {g['duration_ms']} ms | `{short_out}` |")

    u = report["unittest"]
    lines.extend([
        "",
        f"## 2. Unit & E2E Test Suite ({u['passed']}/{u['total']} PASS, {u['duration_s']} s)",
        "",
        "| # | Test | Cosa verifica | Esito | Durata |",
        "|---:|---|---|---|---:|",
    ])
    for idx, rec in enumerate(u["cases"], start=1):
        lines.append(f"| {idx} | `{rec['name']}` | {rec['description']} | **{rec['status']}** | {rec['duration_ms']} ms |")

    failed = [r for r in u["cases"] if r["status"] in ("FAIL", "ERROR")]
    if failed:
        lines.extend(["", "## 3. Failures / Errors", ""])
        for rec in failed:
            lines.extend([f"### `{rec['name']}` ({rec['status']})", "```text", rec["detail"].strip(), "```", ""])

    return "\n".join(lines) + "\n"


def run_full_report(write_files: bool = True) -> dict[str, Any]:
    gates = [
        _run_step("verify_ai_kit.py", [sys.executable, str(ROOT / "scripts" / "verify_ai_kit.py")]),
        _run_step("ltm.py selftest", [sys.executable, str(ROOT / "harnkit" / "resources" / "ltm.py"), "selftest"]),
        _run_step("team-memory server.py --selftest", [sys.executable, str(ROOT / "team-memory-mcp" / "server.py"), "--selftest"]),
    ]

    t0 = time.perf_counter()
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(ROOT / "tests"))
    result = RecordingTestResult()
    suite.run(result)
    total_s = round(time.perf_counter() - t0, 3)

    passed = sum(1 for r in result.records if r["status"] == "PASS")
    failed = sum(1 for r in result.records if r["status"] in ("FAIL", "ERROR"))
    skipped = sum(1 for r in result.records if r["status"] == "SKIP")
    overall = (
        "PASS"
        if (
            failed == 0
            and result.wasSuccessful()
            and not loader.errors
            and len(result.records) > 0
            and all(g["status"] == "PASS" for g in gates)
        )
        else "FAIL"
    )

    now = dt.datetime.now(dt.timezone.utc)
    report: dict[str, Any] = {
        "timestamp_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "overall": overall,
        "gates": gates,
        "unittest": {
            "total": len(result.records),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "duration_s": total_s,
            "cases": result.records,
        },
    }

    md_text = _render_markdown(report)
    if write_files:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%Y%m%d-%H%M%S")
        (REPORTS_DIR / "test-report-latest.md").write_text(md_text, encoding="utf-8", newline="\n")
        (REPORTS_DIR / f"test-report-{stamp}.md").write_text(md_text, encoding="utf-8", newline="\n")
        (REPORTS_DIR / "test-report-latest.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
        )
        gh_sum = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
        if gh_sum:
            with open(gh_sum, "a", encoding="utf-8") as fh:
                fh.write("\n" + md_text)

    report["markdown"] = md_text
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run full AI-KIT tests and generate automatic Markdown/JSON report.")
    parser.add_argument("--json", action="store_true", help="Print JSON report to stdout")
    parser.add_argument("--no-write", action="store_true", help="Do not write files to .harnkit/ltm/reports/")
    args = parser.parse_args(argv)

    rep = run_full_report(write_files=not args.no_write)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(rep["markdown"])
        if not args.no_write:
            print(f"[REPORT] Saved: {REPORTS_DIR / 'test-report-latest.md'}")
    return 0 if rep["overall"] == "PASS" else 1


if __name__ == "__main__":
    try:
        log_dir = ROOT / "harnkit" / "resources"
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("test_report.py", main))
    except ImportError:
        raise SystemExit(main())
