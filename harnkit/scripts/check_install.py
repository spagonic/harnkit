#!/usr/bin/env python3
"""check_install.py — Post-installation & project health check for AI-KIT.

Verifies prerequisites (Python 3.10+, Git), installed AI-KIT skills
(ai-kit, caveman), optional team-memory-mcp selftest, and (if --project is given)
target project setup (AGENTS.md, docs/, scripts/backup.py, .gitignore, LTM).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def parse_last_json(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            data = json.loads(stripped)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                data = json.loads(line)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass
    return {}


FIX_HINTS: dict[str, str] = {
    "python_version": "Install Python >= 3.10 (run `harnkit prereqs` for OS instructions).",
    "git": "Install Git and ensure it is in PATH (run `harnkit prereqs`).",
    "skill_ai_kit": "Reinstall global skills (`harnkit update` or copy harnkit/ to ~/.agents/skills/).",
    "skill_caveman": "Copy caveman/ into ~/.agents/skills/caveman (or run `harnkit update`).",
    "team_memory_mcp": "Check `team-memory-mcp/server.py --selftest` and Git credentials.",
    "project_AGENTS_md": "Run `harnkit setup --yes` inside the project to regenerate AGENTS.md.",
    "project_backup_py": "Run `harnkit setup --yes` inside the project to install .harnkit/scripts/backup.py.",
    "project_gitignore": "Run `harnkit setup --yes` to patch .gitignore.",
    "project_docs": "Run `harnkit setup --yes` to scaffold missing docs/ templates.",
    "project_ltm_health": "Run `harnkit ltm repair` or `harnkit ltm regenerate` inside the project.",
    "project_ltm_validate": "Run `harnkit ltm validate` / `harnkit ltm repair` inside the project.",
    "project_ltm_selftest": "Run `harnkit setup --yes` to refresh .harnkit/ltm/bin/ltm.py.",
    "project_drift": "Run `harnkit setup --yes` (or `harnkit update`) inside the project to sync files with global harnkit.",
    "project_mcp_json": "Run `harnkit setup --yes` to regenerate .mcp.json.",
    "project_vscode_mcp_json": "Run `harnkit setup --yes` to regenerate .vscode/mcp.json.",
    "project_git_credential_helper": "Run `harnkit setup --yes` to install .harnkit/scripts/git_credential_gh_user.py.",
    "policy_team_mcp": "Configure team-memory-mcp (`harnkit setup -i`) as required by policy.json.",
    "policy_backup_script": "Run `harnkit setup --yes` to install .harnkit/scripts/backup.py.",
    "policy_required_docs": "Run `harnkit setup --yes` or create the missing docs/ files listed above.",
    "secret_guard_scan": "Remove or redact the detected secrets/PII (run `harnkit secret-scan` for details).",
}


def check_item(name: str, ok: bool, detail: str, required: bool = True, fix: str = "") -> dict[str, Any]:
    item: dict[str, Any] = {"name": name, "ok": ok, "required": required, "detail": detail}
    if not ok:
        hint = fix or FIX_HINTS.get(name, "")
        if hint:
            item["fix"] = hint
    return item


def run_cmd(cmd: list[str], cwd: Path | None = None, timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 124 if isinstance(exc, subprocess.TimeoutExpired) else 127, "", str(exc)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def find_skills_root(explicit: Path | None) -> Path:
    if explicit:
        return explicit.expanduser().resolve()
    return (Path.home() / ".agents" / "skills").resolve()


def find_mcp_server(script_path: Path, skills_root: Path) -> Path | None:
    candidates = [
        script_path.parent.parent.parent / "team-memory-mcp" / "server.py",
        skills_root.parent / "team-memory-mcp" / "server.py",
        Path.cwd() / "team-memory-mcp" / "server.py",
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def check_prerequisites() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    py_ok = sys.version_info >= (3, 10)
    results.append(
        check_item(
            "python_version",
            py_ok,
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} (need >= 3.10)",
        )
    )

    git_bin = shutil.which("git")
    if git_bin:
        rc, out, err = run_cmd([git_bin, "--version"])
        results.append(check_item("git", rc == 0, out or err or git_bin))
    else:
        results.append(check_item("git", False, "git not found in PATH"))
    return results


def check_skills(skills_root: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    ai_kit_dir = skills_root / "harnkit"
    if not ai_kit_dir.is_dir() and (skills_root / "ai-kit").is_dir():
        ai_kit_dir = skills_root / "ai-kit"
    expected_ai_kit = [
        ai_kit_dir / "SKILL.md",
        ai_kit_dir / "scripts" / "ai_kit_setup.py",
        ai_kit_dir / "scripts" / "check_install.py",
        ai_kit_dir / "resources" / "ltm.py",
        ai_kit_dir / "resources" / "backup.py",
        ai_kit_dir / "resources" / "ltm-operations.md",
        ai_kit_dir / "resources" / "docs_templates" / "README.md",
    ]
    missing = [str(p.relative_to(ai_kit_dir)) for p in expected_ai_kit if not p.is_file()]
    results.append(
        check_item(
            "skill_ai_kit",
            len(missing) == 0,
            str(ai_kit_dir) if not missing else f"missing in {ai_kit_dir}: {missing}",
        )
    )

    caveman_skill = skills_root / "caveman" / "SKILL.md"
    results.append(
        check_item(
            "skill_caveman",
            caveman_skill.is_file(),
            str(caveman_skill) if caveman_skill.is_file() else f"missing {caveman_skill}",
        )
    )
    return results


def check_mcp(mcp_server: Path | None) -> list[dict[str, Any]]:
    if not mcp_server:
        return [check_item("team_memory_mcp", False, "team-memory-mcp/server.py not found", required=False)]
    # Selftest does many git clone/commit/push ops: ~55s on Windows (Defender), so allow headroom.
    rc, out, err = run_cmd([sys.executable, str(mcp_server), "--selftest"], timeout=180)
    passed = rc == 0 and '"selftest": "passed"' in out
    detail = "selftest passed (6 tools)" if passed else (err or out or f"exit={rc}")
    return [check_item("team_memory_mcp", passed, detail)]


def _hk_path(project: Path, new_rel: str, legacy_rel: str) -> Path:
    """Return .harnkit/... path if present, else legacy root path if present, else .harnkit/... target."""
    new_p = project / new_rel
    if new_p.exists():
        return new_p
    leg_p = project / legacy_rel
    if leg_p.exists():
        return leg_p
    return new_p


def check_project(project: Path, skills_root: Path | None = None, strict: bool = False) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if not project.is_dir():
        return [check_item("project_dir", False, f"directory not found: {project}")]

    cfg_data: dict[str, Any] = {}
    cfg_path = project / ".harnkit" / "config.json"
    if cfg_path.is_file():
        try:
            loaded_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded_cfg, dict):
                cfg_data = loaded_cfg
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    known_directive_ids = {
        "always_fix",
        "backup",
        "inline_scripts",
        "no_commit",
        "observability",
        "secure_by_design",
        "enterprise_gates",
        "update_check",
        "unified_command",
        "session_workflows",
        "caveman",
    }
    security_critical_ids = {"secure_by_design", "no_commit"}
    raw_disabled = cfg_data.get("disabled_directives")
    disabled_directives: set[str] = set()
    if isinstance(raw_disabled, list):
        disabled_directives = {s.strip().lower() for s in raw_disabled if isinstance(s, str) and s.strip()}

    agents = project / "AGENTS.md"
    if agents.is_file():
        text = agents.read_text(encoding="utf-8", errors="replace")
        marker_groups: list[tuple[str, tuple[str, ...]]] = [
            ("always_fix", ("Always fix verified issues", "Correggi sempre i problemi rilevati")),
            ("backup", (".harnkit/scripts/backup.py", "scripts/backup.py")),
            ("inline_scripts", ("Never use inline", "Mai scripting inline")),
            ("session_workflows", ("SESSION START", "INIZIO SESSIONE")),
            ("session_workflows", ("SESSION END", "FINE SESSIONE")),
        ]
        missing = [
            grp[0]
            for did, grp in marker_groups
            if did not in disabled_directives and not any(m in text for m in grp)
        ]
        results.append(
            check_item(
                "project_AGENTS_md",
                len(missing) == 0,
                "all active directives & keywords present" if not missing else f"missing: {missing}",
            )
        )
    else:
        results.append(check_item("project_AGENTS_md", False, f"missing {agents}"))

    overrides_path = project / ".harnkit" / "overrides.md"
    override_warnings: list[str] = []
    override_notes: list[str] = []
    if overrides_path.is_symlink():
        override_warnings.append("overrides.md is a symlink (rejected by Secure by Design)")
    elif overrides_path.exists():
        try:
            resolved_ov = overrides_path.resolve()
            if not resolved_ov.is_relative_to(project.resolve()):
                override_warnings.append("overrides.md resolves outside project root (rejected)")
            elif resolved_ov.is_file():
                ov_text = resolved_ov.read_text(encoding="utf-8", errors="replace")
                if "<!-- AI-KIT:START -->" in ov_text or "<!-- AI-KIT:END -->" in ov_text:
                    override_warnings.append("overrides.md contains AI-KIT block markers (sanitized on setup)")
                override_notes.append(".harnkit/overrides.md active")
        except OSError as exc:
            override_warnings.append(f"overrides.md unreadable ({exc})")
    if disabled_directives:
        override_notes.append(f"disabled={sorted(disabled_directives)}")
        unknown_ids = sorted(disabled_directives - known_directive_ids)
        if unknown_ids:
            override_warnings.append(f"unknown disabled_directives: {unknown_ids}")
        crit_disabled = sorted(disabled_directives & security_critical_ids)
        if crit_disabled:
            override_warnings.append(f"security-critical directives disabled: {crit_disabled}")
    if override_notes or override_warnings:
        detail = "; ".join(override_notes + [f"WARNING: {w}" for w in override_warnings])
        results.append(
            check_item(
                "project_overrides",
                len(override_warnings) == 0,
                detail,
                required=False,
                fix="Review .harnkit/overrides.md and disabled_directives in .harnkit/config.json.",
            )
        )

    backup_py = _hk_path(project, ".harnkit/scripts/backup.py", "scripts/backup.py")
    results.append(
        check_item(
            "project_backup_py",
            backup_py.is_file(),
            str(backup_py) if backup_py.is_file() else f"missing {backup_py}",
        )
    )

    if backup_py.is_file():
        rc, out, err = run_cmd(
            [sys.executable, str(backup_py), "--check-old", "--retention-days", "7"],
            cwd=project,
            timeout=15,
        )
        data = parse_last_json(out)
        ok = rc == 0 and data.get("action") == "check_old"
        results.append(check_item("project_backup_checkold", ok, "check_old OK" if ok else (err or out)))

    tmp_dir = "tmp"
    if isinstance(cfg_data.get("tmp_dir"), str) and cfg_data["tmp_dir"].strip():
        cand_tmp = cfg_data["tmp_dir"].strip().replace("\\", "/").strip("/")
        if cand_tmp and ".." not in cand_tmp.split("/"):
            tmp_dir = cand_tmp
    tmp_rule = f"{tmp_dir}/"

    gitignore = project / ".gitignore"
    if gitignore.is_file():
        gi_text = gitignore.read_text(encoding="utf-8", errors="replace")
        has_new = ".harnkit/ltm/store/*.jsonl" in gi_text and tmp_rule in gi_text
        has_leg = "ltm/store/*.jsonl" in gi_text and "tmp/" in gi_text
        has_ltm = has_new or (has_leg and not (project / ".harnkit").is_dir())
        results.append(
            check_item(
                "project_gitignore",
                has_ltm,
                f".harnkit/ltm/ and {tmp_rule} ignored" if has_new else ("ltm/ and tmp/ ignored" if has_ltm else f"missing .harnkit/ltm/ or {tmp_rule} ignore rules"),
            )
        )
    else:
        results.append(check_item("project_gitignore", False, "missing .gitignore"))

    ltm_ops_ok = _hk_path(project, ".harnkit/docs/ltm-operations.md", "docs/ltm-operations.md").is_file()
    readme_ok = (project / "docs" / "README.md").is_file()
    docs_ok = ltm_ops_ok and readme_ok
    results.append(
        check_item(
            "project_docs",
            docs_ok,
            "docs/README.md + .harnkit/docs/ltm-operations.md present" if docs_ok else "missing docs/README.md or .harnkit/docs/ltm-operations.md",
        )
    )

    ltm_dir = _hk_path(project, ".harnkit/ltm", "ltm")
    ltm_py = ltm_dir / "bin" / "ltm.py"
    if ltm_py.is_file():
        if not (ltm_dir / "store").is_dir() or not (ltm_dir / "runtime").is_dir():
            run_cmd([sys.executable, str(ltm_py), "repair"], cwd=project)
            run_cmd([sys.executable, str(ltm_py), "regenerate"], cwd=project)
        rc_h, out_h, err_h = run_cmd([sys.executable, str(ltm_py), "health"], cwd=project)
        rc_v, out_v, err_v = run_cmd([sys.executable, str(ltm_py), "validate"], cwd=project)
        rc_s, out_s, err_s = run_cmd([sys.executable, str(ltm_py), "selftest"], cwd=project)
        h_data = parse_last_json(out_h)
        v_data = parse_last_json(out_v)
        s_data = parse_last_json(out_s)
        h_ok = rc_h == 0 and h_data.get("overall") == "healthy"
        v_ok = rc_v == 0 and v_data.get("valid") is True
        s_ok = rc_s == 0 and s_data.get("selftest") == "pass"
        results.append(check_item("project_ltm_health", h_ok, "healthy" if h_ok else (err_h or out_h)))
        results.append(check_item("project_ltm_validate", v_ok, "valid" if v_ok else (err_v or out_v)))
        results.append(check_item("project_ltm_selftest", s_ok, "11 tests pass" if s_ok else (err_s or out_s)))
    else:
        results.append(check_item("project_ltm_py", False, f"missing {ltm_py}"))

    if skills_root:
        res_dir = skills_root / "harnkit" / "resources"
        if not res_dir.is_dir():
            res_dir = skills_root / "ai-kit" / "resources"
        prefix = ".harnkit/" if (project / ".harnkit").is_dir() else ""
        pairs = {
            f"{prefix}ltm/bin/ltm.py": res_dir / "ltm.py",
            f"{prefix}ltm/bin/ltm_web.py": res_dir / "ltm_web.py",
            f"{prefix}scripts/harnkit_ui.py": res_dir / "harnkit_ui.py",
            f"{prefix}scripts/backup.py": res_dir / "backup.py",
            f"{prefix}scripts/backup_web.py": res_dir / "backup_web.py",
            f"{prefix}scripts/secret_guard.py": res_dir / "secret_guard.py",
            f"{prefix}docs/ltm-operations.md": res_dir / "ltm-operations.md",
        }
        drifted = []
        for rel, src in pairs.items():
            dest = project / rel
            if src.is_file() and dest.is_file():
                src_norm = src.read_bytes().replace(b"\r\n", b"\n")
                dest_norm = dest.read_bytes().replace(b"\r\n", b"\n")
                if hashlib.sha256(src_norm).hexdigest() != hashlib.sha256(dest_norm).hexdigest():
                    drifted.append(rel)
            elif src.is_file() and not dest.is_file():
                drifted.append(f"{rel} (missing)")
        results.append(
            check_item(
                "project_drift",
                len(drifted) == 0,
                "in sync with ai-kit skill" if not drifted else f"outdated/missing vs ai-kit: {drifted}",
                required=strict,
            )
        )

    ai_cfg_path = _hk_path(project, ".harnkit/config.json", ".ai-kit.json")
    if ai_cfg_path.is_file():
        try:
            ai_cfg = json.loads(ai_cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            ai_cfg = {}
        if ai_cfg.get("enable_team_mcp"):
            mcp_json = project / ".mcp.json"
            mcp_ok = False
            if mcp_json.is_file():
                try:
                    mcp_data = json.loads(mcp_json.read_text(encoding="utf-8"))
                    mcp_ok = "team-memory" in (mcp_data.get("mcpServers") or {})
                except json.JSONDecodeError:
                    mcp_ok = False
            results.append(
                check_item(
                    "project_mcp_json",
                    mcp_ok,
                    ".mcp.json has team-memory" if mcp_ok else ".mcp.json missing or lacks team-memory",
                )
            )
            if "copilot" in [str(h).lower() for h in ai_cfg.get("harnesses", [])] and ai_cfg.get("write_mcp_json", True):
                vs_json = project / ".vscode" / "mcp.json"
                vs_ok = False
                if vs_json.is_file():
                    try:
                        vs_ok = "team-memory" in (json.loads(vs_json.read_text(encoding="utf-8")).get("servers") or {})
                    except json.JSONDecodeError:
                        vs_ok = False
                results.append(
                    check_item(
                        "project_vscode_mcp_json",
                        vs_ok,
                        ".vscode/mcp.json has team-memory" if vs_ok else ".vscode/mcp.json missing or lacks team-memory (Copilot)",
                    )
                )
            if ai_cfg.get("team_memory_gh_user"):
                helper_p = _hk_path(project, ".harnkit/scripts/git_credential_gh_user.py", "scripts/git_credential_gh_user.py")
                helper_ok = helper_p.is_file()
                results.append(
                    check_item(
                        "project_git_credential_helper",
                        helper_ok,
                        f"{helper_p.relative_to(project).as_posix()} present" if helper_ok else ".harnkit/scripts/git_credential_gh_user.py missing (team_memory_gh_user set)",
                    )
                )

    return results


def check_policy_and_secrets(
    project: Path,
    skills_root: Path,
    use_policy: bool = False,
    scan_secrets: bool = False,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    policy_path = _hk_path(project, ".harnkit/policy.json", "ai-kit.policy.json")
    policy: dict[str, Any] = {}
    if use_policy and policy_path.is_file():
        try:
            loaded = json.loads(policy_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return [check_item("org_policy_parse", False, f"invalid {policy_path.name}: expected JSON object")]
            policy = loaded
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return [check_item("org_policy_parse", False, f"invalid {policy_path.name}: {exc}")]

    if policy:
        ai_cfg_path = _hk_path(project, ".harnkit/config.json", ".ai-kit.json")
        ai_cfg: dict[str, Any] = {}
        if ai_cfg_path.is_file():
            try:
                loaded_cfg = json.loads(ai_cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded_cfg, dict):
                    ai_cfg = loaded_cfg
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                ai_cfg = {}
        if policy.get("require_team_mcp"):
            results.append(check_item("policy_team_mcp", bool(ai_cfg.get("enable_team_mcp")), "team-memory-mcp required by policy"))
        if policy.get("require_backup"):
            bk_ok = _hk_path(project, ".harnkit/scripts/backup.py", "scripts/backup.py").is_file()
            results.append(check_item("policy_backup_script", bk_ok, ".harnkit/scripts/backup.py required by policy"))
        req_docs = policy.get("required_docs") or []
        if req_docs:
            if not isinstance(req_docs, list):
                results.append(check_item("policy_required_docs", False, "required_docs in policy must be a list"))
            else:
                docs_root = (project / "docs").resolve()
                missing_docs: list[str] = []
                for d in req_docs:
                    if not isinstance(d, str) or not d.strip():
                        missing_docs.append(str(d))
                        continue
                    dp = Path(d)
                    if dp.is_absolute() or ".." in dp.parts:
                        missing_docs.append(f"{d} (invalid path)")
                        continue
                    resolved = (docs_root / dp).resolve()
                    try:
                        resolved.relative_to(docs_root)
                    except ValueError:
                        missing_docs.append(f"{d} (outside docs/)")
                        continue
                    if not resolved.is_file():
                        missing_docs.append(d)
                results.append(check_item("policy_required_docs", len(missing_docs) == 0, "all policy docs present" if not missing_docs else f"missing docs: {missing_docs}"))

    if scan_secrets or policy.get("block_secrets"):
        sg_path = skills_root / "harnkit" / "resources" / "secret_guard.py"
        if not sg_path.is_file():
            sg_path = skills_root / "ai-kit" / "resources" / "secret_guard.py"
        if not sg_path.is_file():
            sg_path = _hk_path(project, ".harnkit/scripts/secret_guard.py", "scripts/secret_guard.py")
        if sg_path.is_file():
            targets = [str(project / t) for t in ("AGENTS.md", ".harnkit/docs", "docs", ".mcp.json", ".vscode/mcp.json") if (project / t).exists()]
            if targets:
                rc, out, err = run_cmd([sys.executable, str(sg_path), "--json", *targets], cwd=project)
                try:
                    rep = json.loads(out) if out else {"clean": False, "count": 0}
                    if not isinstance(rep, dict):
                        rep = {"clean": False, "count": 0}
                except json.JSONDecodeError:
                    rep = {"clean": False, "count": 0}
                if rc not in (0, 1):
                    detail = err or out or f"secret_guard exit={rc}"
                    results.append(check_item("secret_guard_scan", False, detail))
                else:
                    clean_ok = rc == 0 and bool(rep.get("clean"))
                    results.append(
                        check_item(
                            "secret_guard_scan",
                            clean_ok,
                            "0 secrets/PII detected" if clean_ok else f"{rep.get('count', 'unknown')} potential secret(s) detected",
                        )
                    )
        else:
            results.append(check_item("secret_guard_scan", False, "secret_guard.py not found (fail-closed)"))
    return results


def _dir_bytes(path: Path) -> int:
    if not path.exists() or path.is_symlink():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        items = list(path.rglob("*"))
    except OSError:
        return 0
    for f in items:
        if not f.is_symlink() and f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def _fmt_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024
    return f"{n} B"


def check_storage_telemetry(project: Path | None) -> dict[str, Any]:
    global_bk = Path.home() / ".ai-kit-backups"
    local_bk_dirs = [d for d in ((project / ".harnkit" / "backup"), (project / ".ai-kit-backup")) if d.is_dir()] if project else []
    bk_bytes = _dir_bytes(global_bk) + sum(_dir_bytes(d) for d in local_bk_dirs)
    bk_snapshots = 0
    if global_bk.is_dir():
        for d in global_bk.iterdir():
            if d.is_dir():
                bk_snapshots += 1 if d.name.startswith("skills-") else sum(1 for s in d.iterdir() if s.is_dir())
    for d in local_bk_dirs:
        bk_snapshots += sum(1 for s in d.iterdir() if s.is_dir())

    env_log = os.environ.get("AI_KIT_LOG_FILE", "").strip()
    log_root = Path(env_log).expanduser().resolve() if env_log else (Path.home() / ".ai-kit-logs")
    logs_bytes = _dir_bytes(log_root)

    ltm_dir = _hk_path(project, ".harnkit/ltm", "ltm") if project else None
    ltm_bytes = _dir_bytes(ltm_dir) if (ltm_dir and ltm_dir.is_dir()) else 0

    total = bk_bytes + logs_bytes + ltm_bytes
    detail = f"backup={_fmt_bytes(bk_bytes)} ({bk_snapshots} snapshots), logs={_fmt_bytes(logs_bytes)}, ltm={_fmt_bytes(ltm_bytes)} | total={_fmt_bytes(total)}"
    item = check_item("storage_telemetry", True, detail, required=False)
    item["metrics"] = {
        "backup_bytes": bk_bytes,
        "backup_snapshots": bk_snapshots,
        "logs_bytes": logs_bytes,
        "ltm_bytes": ltm_bytes,
        "total_bytes": total,
    }
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify AI-KIT installation and optional target project.")
    parser.add_argument("--skills-root", type=Path, help="Global skills directory (default: ~/.agents/skills)")
    parser.add_argument("--project", type=Path, help="Optional target project path to verify")
    parser.add_argument("--with-mcp", action="store_true", help="Also run team-memory-mcp --selftest")
    parser.add_argument("--strict", action="store_true", help="Fail if project files drifted from installed ai-kit skill")
    parser.add_argument("--policy", action="store_true", help="Enforce ai-kit.policy.json if present in project")
    parser.add_argument("--scan-secrets", action="store_true", help="Run secret_guard scan on project docs/configs")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    if args.project:
        args.project = args.project.expanduser().resolve()
    _reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(_reconf):
        _reconf(encoding="utf-8", errors="replace")
    script_path = Path(__file__).resolve()
    skills_root = find_skills_root(args.skills_root)

    checks: list[dict[str, Any]] = []
    total_steps = 3 + (1 if args.with_mcp else 0) + (1 if args.project else 0) + (1 if (args.project and (args.policy or args.scan_secrets)) else 0)
    try:
        from ui_progress import ProgressSpinner  # noqa: WPS433

        sp = ProgressSpinner("Checking prerequisites...", enabled=(not args.json and sys.stderr.isatty()))
    except Exception:
        class _Noop:
            def update(self, _lbl: str) -> None:
                pass

            def set_progress(self, _cur: int, _tot: int, _lbl: str | None = None) -> None:
                pass

            def __enter__(self) -> "_Noop":
                return self

            def __exit__(self, *_: Any) -> None:
                pass

        sp = _Noop()

    step = 0
    with sp:
        step += 1
        sp.set_progress(step, total_steps, "Checking prerequisites...")
        checks.extend(check_prerequisites())
        step += 1
        sp.set_progress(step, total_steps, "Checking global skills...")
        checks.extend(check_skills(skills_root))
        if args.with_mcp:
            step += 1
            sp.set_progress(step, total_steps, "Running team-memory-mcp --selftest...")
            checks.extend(check_mcp(find_mcp_server(script_path, skills_root)))
        if args.project:
            proj_res = args.project.resolve()
            step += 1
            sp.set_progress(step, total_steps, f"Checking project {proj_res.name}...")
            checks.extend(check_project(proj_res, skills_root=skills_root, strict=args.strict))
            if args.policy or args.scan_secrets:
                step += 1
                sp.set_progress(step, total_steps, f"Checking policy & secrets on {proj_res.name}...")
                checks.extend(check_policy_and_secrets(proj_res, skills_root, use_policy=args.policy, scan_secrets=args.scan_secrets))
        step += 1
        sp.set_progress(step, total_steps, "Collecting storage telemetry...")
        checks.append(check_storage_telemetry(args.project.resolve() if args.project else None))

    failed_required = [c for c in checks if c["required"] and not c["ok"]]
    overall_ok = len(failed_required) == 0

    if args.json:
        print(json.dumps({"overall": "pass" if overall_ok else "fail", "checks": checks}, indent=2))
    else:
        for c in checks:
            tag = "OK" if c["ok"] else ("FAIL" if c["required"] else "WARN")
            print(f"[{tag:4s}] {c['name']}: {c['detail']}")
            if not c["ok"] and c.get("fix"):
                print(f"       Fix: {c['fix']}")
        print(f"\nResult: {'PASS' if overall_ok else 'FAIL'} ({len(checks) - len(failed_required)}/{len(checks)} checks OK)")

    return 0 if overall_ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
