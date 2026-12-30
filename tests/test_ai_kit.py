#!/usr/bin/env python3
"""Enterprise test suite for AI-KIT (stdlib unittest)."""

from __future__ import annotations

import atexit
import datetime as dt
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TEST_LOG_DIR = tempfile.TemporaryDirectory(prefix="aikit-test-logs-")
atexit.register(_TEST_LOG_DIR.cleanup)
os.environ.setdefault("AI_KIT_LOG_DIR", _TEST_LOG_DIR.name)
os.environ.setdefault("HARNKIT_PROJECTS_FILE", str(Path(_TEST_LOG_DIR.name) / "harnkit-projects.json"))


class AIKitEnterpriseTests(unittest.TestCase):
    def test_01_setup_idempotent_team_mcp_and_drift(self) -> None:
        setup_py = ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
        check_py = ROOT / "harnkit" / "scripts" / "check_install.py"

        with tempfile.TemporaryDirectory(prefix="aikit-test-") as tmp:
            proj = Path(tmp) / "repo"
            proj.mkdir()
            (proj / "AGENTS.md").write_text("# Custom Header\n\nKeep this rule.\n", encoding="utf-8")

            r1 = subprocess.run(
                [
                    sys.executable,
                    str(setup_py),
                    str(proj),
                    "--yes",
                    "--team-git-url",
                    "https://example.com/team-mem.git",
                    "--team-branch",
                    "team-memory",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("valid=true", r1.stdout.lower())

            agents = (proj / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("# Custom Header", agents)
            self.assertIn("Keep this rule.", agents)
            self.assertIn("INIZIO SESSIONE", agents)
            self.assertIn("FINE SESSIONE", agents)

            cfg = json.loads((proj / ".harnkit" / "config.json").read_text(encoding="utf-8"))
            m = re.search(r'^AI_KIT_VERSION\s*=\s*"([^"]+)"', setup_py.read_text(encoding="utf-8"), re.MULTILINE)
            self.assertIsNotNone(m)
            self.assertEqual(cfg.get("ai_kit_version"), m.group(1))
            self.assertIn(".harnkit/ltm/bin/ltm.py", cfg.get("resource_hashes", {}))
            self.assertTrue((proj / ".mcp.json").is_file())

            # Strict check_install passes when synced
            chk_ok = subprocess.run(
                [sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--strict"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk_ok.returncode, 0, chk_ok.stdout + chk_ok.stderr)

            # Introduce drift in ltm.py -> strict check must fail
            (proj / ".harnkit" / "ltm" / "bin" / "ltm.py").write_text("# drifted\n", encoding="utf-8")
            chk_drift = subprocess.run(
                [sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--strict"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(chk_drift.returncode, 0)
            self.assertIn("project_drift", chk_drift.stdout)
            self.assertIn("Fix:", chk_drift.stdout)

    def test_01b_team_mcp_gh_user_vscode_and_env_merge(self) -> None:
        setup_py = ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
        check_py = ROOT / "harnkit" / "scripts" / "check_install.py"
        with tempfile.TemporaryDirectory(prefix="aikit-mcp-") as tmp:
            proj = Path(tmp) / "repo"
            proj.mkdir()
            base = [sys.executable, str(setup_py), str(proj), "--yes", "--team-git-url", "https://example.com/m.git",
                    "--team-branch", "team-memory", "--team-subdir", "docs", "--author", "alice"]
            subprocess.run(base + ["--team-gh-user", "alice-gh", "--team-git-email", "alice@users.noreply.github.com"],
                           capture_output=True, text=True, check=True)

            for path, key in ((proj / ".mcp.json", "mcpServers"), (proj / ".vscode" / "mcp.json", "servers")):
                env = json.loads(path.read_text(encoding="utf-8"))[key]["team-memory"]["env"]
                self.assertEqual(env["TEAM_MEMORY_SUBDIR"], "docs")
                self.assertEqual(env["TEAM_MEMORY_AUTHOR"], "alice")
                pairs = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))}
                self.assertIn("--user alice-gh", pairs["credential.https://github.com.helper"])
                self.assertEqual(pairs["user.email"], "alice@users.noreply.github.com")
            self.assertTrue((proj / ".harnkit" / "scripts" / "git_credential_gh_user.py").is_file())
            self.assertTrue((proj / ".harnkit" / "scripts" / "mcp_probe.py").is_file())

            # User-added env keys must survive a re-run (config comes from .ai-kit.json)
            mcp = json.loads((proj / ".mcp.json").read_text(encoding="utf-8"))
            mcp["mcpServers"]["team-memory"]["env"]["CUSTOM_VAR"] = "keep"
            (proj / ".mcp.json").write_text(json.dumps(mcp), encoding="utf-8")
            subprocess.run([sys.executable, str(setup_py), str(proj), "--yes"], capture_output=True, text=True, check=True)
            env2 = json.loads((proj / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["team-memory"]["env"]
            self.assertEqual(env2["CUSTOM_VAR"], "keep")
            self.assertIn("GIT_CONFIG_COUNT", env2)

            chk = subprocess.run([sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--strict"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            self.assertIn("project_vscode_mcp_json", chk.stdout)

    def test_02_backup_create_list_check_old_and_prune(self) -> None:
        backup_py = ROOT / "harnkit" / "resources" / "backup.py"
        with tempfile.TemporaryDirectory(prefix="aikit-bk-") as tmp:
            tmp_path = Path(tmp)
            proj = tmp_path / "proj"
            bk_root = tmp_path / "backups"
            proj.mkdir()
            (proj / "app.py").write_text("print('ok')\n", encoding="utf-8")

            res = subprocess.run(
                [sys.executable, str(backup_py), "--project", str(proj), "--backup-root", str(bk_root), "--reason", "unit"],
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(res.stdout)
            self.assertEqual(payload["action"], "backup")
            self.assertEqual(payload["files_count"], 1)

            # Create an artificial 10-day-old backup folder
            container = Path(payload["backup_path"]).parent
            old_dir = container / "20200101-000000"
            old_dir.mkdir()
            (old_dir / "old.txt").write_text("old", encoding="utf-8")

            chk = subprocess.run(
                [sys.executable, str(backup_py), "--project", str(proj), "--backup-root", str(bk_root), "--check-old", "--retention-days", "7"],
                capture_output=True,
                text=True,
                check=True,
            )
            chk_data = json.loads(chk.stdout)
            self.assertEqual(chk_data["old_count"], 1)

            pruned = subprocess.run(
                [sys.executable, str(backup_py), "--project", str(proj), "--backup-root", str(bk_root), "--prune", "--retention-days", "7"],
                capture_output=True,
                text=True,
                check=True,
            )
            pruned_data = json.loads(pruned.stdout)
            self.assertEqual(pruned_data["removed"], ["20200101-000000"])
            self.assertFalse(old_dir.exists())

            # Test local backup_location via .ai-kit.json + backup_web.py API purge
            (proj / ".ai-kit.json").write_text(json.dumps({"backup_location": "local"}), encoding="utf-8")
            loc_res = subprocess.run(
                [sys.executable, str(backup_py), "--project", str(proj), "--reason", "local-test"],
                capture_output=True, text=True, check=True,
            )
            loc_path = Path(json.loads(loc_res.stdout)["backup_path"])
            self.assertEqual(loc_path.parent.resolve(), (proj / ".ai-kit-backup").resolve())

            sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
            import backup_web  # noqa: WPS433
            entries, allowed = backup_web.collect_backups(bk_root, proj)
            self.assertTrue(any(e["scope"] == "local" and e["reason"] == "local-test" for e in entries))
            self.assertIn(loc_path.resolve(), allowed)

            html_out = tmp_path / "backups.html"
            subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "resources" / "backup_web.py"), "--project", str(proj), "--backup-root", str(bk_root), "--export-html", str(html_out)],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("HARNKIT Backup Manager", html_out.read_text(encoding="utf-8"))

    def test_03_ltm_delete_harmonize_and_web_api(self) -> None:
        setup_py = ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
        with tempfile.TemporaryDirectory(prefix="aikit-ltm-") as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            subprocess.run([sys.executable, str(setup_py), str(proj), "--yes"], capture_output=True, check=True)

            ltm_py = proj / ".harnkit" / "ltm" / "bin" / "ltm.py"
            # Add duplicate + conflicting checkpoints
            for summary, files in [
                ("Same summary", "a.py"),
                ("Same summary", "a.py"),
                ("Different summary on same file", "a.py"),
                ("Unwanted entry", "junk.py"),
            ]:
                subprocess.run(
                    [sys.executable, str(ltm_py), "checkpoint", "--summary", summary, "--files", files],
                    cwd=str(proj),
                    capture_output=True,
                    check=True,
                )

            # Delete junk entry via CLI
            del_res = subprocess.run(
                [sys.executable, str(ltm_py), "delete", "--store", "checkpoints", "--match", "Unwanted", "--confirm"],
                cwd=str(proj),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("chk_000004", del_res.stdout)

            # Harmonize (dedupes the 2 identical summaries, flags conflict on a.py)
            harm_res = subprocess.run(
                [sys.executable, str(ltm_py), "harmonize", "--keep-last", "20", "--confirm"],
                cwd=str(proj),
                capture_output=True,
                text=True,
                check=True,
            )
            harm_json = json.loads(harm_res.stdout.splitlines()[-1])
            self.assertEqual(harm_json["harmonized"]["duplicate_ids"], ["chk_000001"])
            self.assertEqual(harm_json["harmonized"]["kept_checkpoints_count"], 2)
            self.assertEqual(len(harm_json["harmonized"]["conflicts"]), 1)

            # Test ltm_web HTTP API on ephemeral port
            sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
            try:
                import harnkit_ui  # type: ignore
                from http.server import ThreadingHTTPServer

                ui_ctx = harnkit_ui.load_context(proj, lang="en")
                server = ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(ui_ctx, init_tab="ltm"))
                port = server.server_address[1]
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ltm/state", timeout=5) as resp:
                        state = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(state["stores"]["checkpoints"]), 2)
                    self.assertEqual(len(state["harmonize_preview"]["conflicts"]), 1)
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                sys.path.pop(0)

    def test_04_self_update_check_and_apply(self) -> None:
        self_update = ROOT / "harnkit" / "scripts" / "self_update.py"
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        with tempfile.TemporaryDirectory(prefix="aikit-upd-") as tmp:
            tmp_path = Path(tmp)
            srv_root = tmp_path / "remote"
            (srv_root / "harnkit" / "scripts").mkdir(parents=True)
            (srv_root / "dist").mkdir(parents=True)
            (srv_root / "harnkit" / "scripts" / "ai_kit_setup.py").write_text('AI_KIT_VERSION = "9.9.0"\n', encoding="utf-8")
            (srv_root / "release.json").write_text(json.dumps({"sha": "abc123def456"}), encoding="utf-8")
            shutil.copy2(ROOT / "dist" / "harnkit.zip", srv_root / "dist" / "harnkit.zip")

            skills_root = tmp_path / "skills"
            shutil.copytree(ROOT / "harnkit", skills_root / "harnkit")

            class QuietHandler(SimpleHTTPRequestHandler):
                def __init__(self, *a, **kw):
                    super().__init__(*a, directory=str(srv_root), **kw)

                def log_message(self, fmt, *a):
                    return

            server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            reg_env = {**os.environ, "HARNKIT_PROJECTS_FILE": str(tmp_path / "projects.json")}
            try:
                base_url = f"http://127.0.0.1:{port}"
                chk = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_root), "--base-url", base_url, "--check", "--json"],
                    env=reg_env,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                chk_data = json.loads(chk.stdout)
                self.assertTrue(chk_data["update_available"])
                self.assertEqual(chk_data["remote_version"], "9.9.0")

                app = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_root), "--base-url", base_url, "--apply", "--json"],
                    env=reg_env,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                app_data = json.loads(app.stdout)
                self.assertEqual(app_data["status"], "updated")
                self.assertIn("harnkit", app_data["applied"]["updated_dirs"])
                self.assertTrue((skills_root / "harnkit" / ".installed-release.json").is_file())

                # Dual-version workspace status + TTL cache + wizard-mode auto skip when non-TTY
                ws_dir = tmp_path / "workspaces"
                ws_old = ws_dir / "old-proj"
                ws_old.mkdir(parents=True)
                (ws_old / ".ai-kit.json").write_text(json.dumps({"ai_kit_version": "0.9.0"}), encoding="utf-8")

                st = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_root), "--base-url", base_url, "--ttl-hours", "12", "--status", "--scan-dir", str(ws_dir), "--json"],
                    env=reg_env,
                    capture_output=True, text=True, check=True,
                )
                st_data = json.loads(st.stdout)
                self.assertTrue(st_data["remote_cached"])
                self.assertEqual(st_data["workspaces"][0]["status"], "outdated-wizard")
                self.assertTrue(st_data["workspaces"][0]["requires_wizard"])

                auto_app = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_root), "--base-url", base_url, "--ttl-hours", "12", "--apply", "--scan-dir", str(ws_dir), "--wizard-mode", "auto", "--json"],
                    env=reg_env,
                    capture_output=True, text=True, check=True,
                )
                auto_data = json.loads(auto_app.stdout)
                self.assertEqual(auto_data["upgraded_projects"][0]["mode"], "skipped")
                self.assertTrue(auto_data["upgraded_projects"][0]["wizard_required"])

                # Single --project upgrade (positional target) when global is already updated
                proj_app = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_root), "--base-url", base_url, "--ttl-hours", "12", "--apply", "--json", str(ws_old)],
                    env=reg_env,
                    capture_output=True, text=True, check=True,
                )
                proj_data = json.loads(proj_app.stdout)
                self.assertTrue(proj_data["upgraded_projects"][0]["setup_ok"])
                self.assertEqual(proj_data["workspace_after"]["status"], "up-to-date")

                # Single-pass upgrade: both global skills and workspace start at 0.9.0 -> one --apply upgrades both
                skills_2 = tmp_path / "skills2"
                shutil.copytree(ROOT / "harnkit", skills_2 / "harnkit")
                setup_2 = skills_2 / "harnkit" / "scripts" / "ai_kit_setup.py"
                setup_2.write_text(
                    re.sub(r'AI_KIT_VERSION\s*=\s*"[^"]+"', 'AI_KIT_VERSION = "0.9.0"', setup_2.read_text(encoding="utf-8")),
                    encoding="utf-8",
                )
                ws_same = tmp_path / "ws-same"
                ws_same.mkdir()
                (ws_same / ".ai-kit.json").write_text(json.dumps({"ai_kit_version": "0.9.0"}), encoding="utf-8")
                single_app = subprocess.run(
                    [sys.executable, str(self_update), "--skills-root", str(skills_2), "--base-url", base_url, "--apply", "--project", str(ws_same), "--json"],
                    env=reg_env,
                    capture_output=True, text=True, check=True,
                )
                single_data = json.loads(single_app.stdout)
                self.assertIsNotNone(single_data["applied"])
                self.assertEqual(len(single_data["upgraded_projects"]), 1)
                self.assertTrue(single_data["upgraded_projects"][0]["setup_ok"])
                self.assertEqual(single_data["workspace_after"]["status"], "up-to-date")
            finally:
                server.shutdown()
                server.server_close()

    def test_05_global_skills_install_and_check_with_mcp(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aikit-install-") as tmp:
            tmp_path = Path(tmp)
            skills_root = tmp_path / ".agents" / "skills"
            skills_root.mkdir(parents=True)
            for name in ("harnkit", "caveman", "team-memory-mcp"):
                shutil.copytree(ROOT / name, skills_root / name)

            chk = subprocess.run(
                [
                    sys.executable,
                    str(skills_root / "harnkit" / "scripts" / "check_install.py"),
                    "--skills-root",
                    str(skills_root),
                    "--with-mcp",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            self.assertIn("Result: PASS", chk.stdout)

    def test_06_unified_cli_and_team_web(self) -> None:
        ai_kit_py = ROOT / "harnkit" / "scripts" / "ai_kit.py"
        team_web_py = ROOT / "team-memory-mcp" / "team_web.py"

        help_res = subprocess.run(
            [sys.executable, str(ai_kit_py), "help", "--json"],
            capture_output=True, text=True, check=True,
        )
        cmds = {c["name"] for c in json.loads(help_res.stdout)["commands"]}
        for expected in ("help", "prereqs", "ui", "version", "update", "backup", "setup", "doctor", "ci-check", "secret-scan", "digest", "ltm", "mcp-probe", "install-cli"):
            self.assertIn(expected, cmds)

        with tempfile.TemporaryDirectory(prefix="aikit-cli-") as cli_tmp:
            cli_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "install-cli", "--bin-dir", cli_tmp, "--no-profile", "--json"],
                capture_output=True, text=True, check=True,
            )
            cli_data = json.loads(cli_res.stdout)
            self.assertEqual(cli_data["status"], "installed")
            self.assertTrue((Path(cli_tmp) / "ai-kit").is_file())

        pre_res = subprocess.run(
            [sys.executable, str(ai_kit_py), "prereqs", "--json"],
            capture_output=True, text=True, check=True,
        )
        pre_data = json.loads(pre_res.stdout)
        self.assertIn(pre_data["os"], ("windows", "macos", "linux"))
        self.assertTrue(pre_data["ready"])

        en_help = subprocess.run([sys.executable, str(ai_kit_py), "help", "--lang", "en", "--json"], capture_output=True, text=True, check=True)
        it_help = subprocess.run([sys.executable, str(ai_kit_py), "help", "--lang", "it", "--json"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(en_help.stdout)["lang"], "en")
        self.assertEqual(json.loads(it_help.stdout)["lang"], "it")

        with tempfile.TemporaryDirectory(prefix="aikit-teamweb-") as tmp:
            tmp_path = Path(tmp)
            cache = tmp_path / "cache"
            cache.mkdir()
            (cache / "decisions.md").write_text("# Decisions\n\nUse Python stdlib.\n", encoding="utf-8")
            html_out = tmp_path / "shared.html"
            res = subprocess.run(
                [sys.executable, str(team_web_py), "--cache-dir", str(cache), "--export-html", str(html_out)],
                capture_output=True, text=True, check=True,
            )
            data = json.loads(res.stdout)
            self.assertEqual(data["count"], 1)
            self.assertIn("Use Python stdlib.", html_out.read_text(encoding="utf-8"))

    def test_07_secret_guard_policy_and_enterprise_profile(self) -> None:
        setup_py = ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
        check_py = ROOT / "harnkit" / "scripts" / "check_install.py"
        sg_py = ROOT / "harnkit" / "resources" / "secret_guard.py"

        with tempfile.TemporaryDirectory(prefix="aikit-sec-") as tmp:
            proj = Path(tmp) / "ent-repo"
            proj.mkdir()
            subprocess.run(
                [sys.executable, str(setup_py), str(proj), "--yes", "--profile", "enterprise"],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue((proj / ".harnkit" / "policy.json").is_file())
            self.assertTrue((proj / ".harnkit" / "scripts" / "secret_guard.py").is_file())

            # Clean project passes --policy --scan-secrets
            ok_chk = subprocess.run(
                [sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--strict", "--policy", "--scan-secrets"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(ok_chk.returncode, 0, ok_chk.stdout + ok_chk.stderr)

            # Inject fake GitHub token into docs/ -> secret_guard & check_install must fail
            (proj / "docs" / "leak.md").write_text("token: " + ("ghp_" + "1234567890abcdefghij1234567890abcd") + "\n", encoding="utf-8")
            bad_sg = subprocess.run(
                [sys.executable, str(sg_py), str(proj / "docs"), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_sg.returncode, 1)
            self.assertFalse(json.loads(bad_sg.stdout)["clean"])

            bad_chk = subprocess.run(
                [sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--policy", "--scan-secrets"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_chk.returncode, 1)

    def test_08_full_regression_e2e_and_security(self) -> None:
        ai_kit_py = ROOT / "harnkit" / "scripts" / "ai_kit.py"
        with tempfile.TemporaryDirectory(prefix="aikit-reg-") as tmp:
            tmp_path = Path(tmp)
            proj = tmp_path / "app"
            proj.mkdir()

            reg_env = {**os.environ, "HARNKIT_PROJECTS_FILE": str(tmp_path / "projects.json"), "AI_KIT_LOG_DISABLE": "1"}
            # 1. ai-kit setup --profile enterprise --backup-location local
            subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "setup", "--yes", "--profile", "enterprise", "--backup-location", "local"],
                env=reg_env, capture_output=True, text=True, check=True,
            )
            self.assertTrue((proj / ".claude" / "commands" / "ai-kit.md").is_file())
            ltm_cfg = json.loads((proj / ".harnkit" / "ltm" / "config.json").read_text(encoding="utf-8"))
            self.assertIn(".harnkit/**", ltm_cfg["exclude_paths"])
            self.assertIn(ltm_cfg["python_cmd"], ("python", "python3"))

            # 2. ai-kit backup --no-web + ai-kit ltm health + ai-kit secret-scan
            bk_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "backup", "--reason", "e2e-reg", "--no-web"],
                capture_output=True, text=True, check=True,
            )
            bk_path = Path(json.loads(bk_res.stdout)["backup_path"]).resolve()
            self.assertEqual(bk_path.parent.resolve(), (proj / ".harnkit" / "backup").resolve())

            ltm_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "ltm", "health"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("healthy", ltm_res.stdout)

            sg_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "secret-scan", str(proj / "docs"), "--json"],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(sg_res.stdout)["clean"])

            mp_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "mcp-probe"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(mp_res.returncode, 1)
            self.assertIn(".mcp.json", mp_res.stdout)

            # Verify `ai-kit version` is read-only and `ai-kit update` applies updates
            ver_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "version", "--ttl-hours", "24", "--json"],
                capture_output=True, text=True, check=True,
            )
            ver_data = json.loads(ver_res.stdout)
            self.assertIn("local_version", ver_data)
            self.assertIn("workspace", ver_data)

            # Verify no-args help, ci-check, digest, local-doc/shared-doc/backup --export-html
            noarg = subprocess.run([sys.executable, str(ai_kit_py)], capture_output=True, text=True, check=True)
            self.assertIn("HARNKIT v", noarg.stdout)
            self.assertIn("Unified CLI", noarg.stdout)

            ci_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "ci-check", "--skills-root", str(ROOT)],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("Result: PASS", ci_res.stdout)

            dig_res = subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "digest"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("docs_count", dig_res.stdout)

            ld_html = tmp_path / "ld.html"
            subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "ui", "--tab", "ltm", "--export-html", str(ld_html)],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue(ld_html.is_file())

            # Verify backup_web exported HTML uses index-based handlers (no raw Windows backslash in JS strings)
            bk_html = tmp_path / "bk.html"
            subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "resources" / "backup_web.py"), "--project", str(proj), "--backup-root", str(tmp_path / "no-global"), "--lang", "en", "--export-html", str(bk_html)],
                capture_output=True, text=True, check=True,
            )
            bk_txt = bk_html.read_text(encoding="utf-8")
            self.assertNotIn("toggleOne('", bk_txt)
            self.assertNotIn("inspectBackup('", bk_txt)
            self.assertIn('"lang": "en"', bk_txt)

            # Verify English AGENTS.md generation + strict check_install pass
            en_proj = tmp_path / "en-app"
            en_proj.mkdir()
            subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(en_proj), "setup", "--yes", "--lang", "en"],
                env=reg_env, capture_output=True, text=True, check=True,
            )
            en_agents = (en_proj / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("SESSION START", en_agents)
            self.assertIn("Always fix verified issues", en_agents)
            self.assertIn("Secure by Design", en_agents)
            en_chk = subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "scripts" / "check_install.py"), "--skills-root", str(ROOT), "--project", str(en_proj), "--strict"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(en_chk.returncode, 0, en_chk.stdout + en_chk.stderr)

            # Verify AI-KIT repository itself passes strict + secret_guard scan (no doc false positives) & storage_telemetry
            self_chk = subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "scripts" / "check_install.py"), "--skills-root", str(ROOT), "--project", str(ROOT), "--strict", "--scan-secrets", "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(self_chk.returncode, 0, self_chk.stdout + self_chk.stderr)
            self_data = json.loads(self_chk.stdout)
            tel = next(c for c in self_data["checks"] if c["name"] == "storage_telemetry")
            self.assertIn("total_bytes", tel["metrics"])

            # Verify structured NDJSON logging (redaction) & observability_web HTTP API
            log_file = tmp_path / "obs.jsonl"
            env_log = {**os.environ, "AI_KIT_LOG_FILE": str(log_file)}
            subprocess.run(
                [sys.executable, str(ai_kit_py), "secret-scan", "--token-dummy", "ghp_" + "1234567890abcdefghij1234567890abcd"],
                capture_output=True, text=True, env=env_log, check=False,
            )
            self.assertTrue(log_file.is_file())
            log_txt = log_file.read_text(encoding="utf-8")
            self.assertNotIn("ghp_1234567890", log_txt)
            log_recs = [json.loads(ln) for ln in log_txt.splitlines() if ln.strip()]
            self.assertTrue({"secret_guard.py", "ai_kit.py"}.issubset({r["script"] for r in log_recs}))
            self.assertIn("duration_ms", log_recs[0])

            obs_html = tmp_path / "obs.html"
            subprocess.run(
                [sys.executable, str(ai_kit_py), "--project", str(proj), "ui", "--tab", "observability", "--export-html", str(obs_html)],
                capture_output=True, text=True, env=env_log, check=True,
            )
            self.assertIn("HARNKIT Console", obs_html.read_text(encoding="utf-8"))

            from http.server import ThreadingHTTPServer
            if str(ROOT / "harnkit" / "resources") not in sys.path:
                sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
            import harnkit_ui  # noqa: WPS433
            obs_ctx = harnkit_ui.load_context(proj, backup_root=tmp_path / "no-global", log_file=str(log_file), lang="en")
            obs_srv = ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(obs_ctx, init_tab="observability"))
            obs_port = obs_srv.server_address[1]
            ot = threading.Thread(target=obs_srv.serve_forever, daemon=True)
            ot.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{obs_port}/api/observability/logs", timeout=5) as r:
                    logs_data = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(logs_data["total"], 1)
                del_req = urllib.request.Request(
                    f"http://127.0.0.1:{obs_port}/api/observability/delete",
                    data=json.dumps({"indices": [0]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(del_req, timeout=5) as r:
                    del_res = json.loads(r.read().decode("utf-8"))
                self.assertEqual(del_res["removed"], 1)
            finally:
                obs_srv.shutdown()
                obs_srv.server_close()

            # 3. unified backup API: list, inspect, traversal 403, purge
            bk_srv = ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(obs_ctx, init_tab="backup"))
            port = bk_srv.server_address[1]
            t = threading.Thread(target=bk_srv.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/backup/backups", timeout=5) as r:
                    listed = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(listed["total_count"], 1)

                # Path traversal must be rejected with 403
                bad_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/backup/backup-files?path=" + urllib.parse.quote(str(proj)))
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(ctx.exception.code, 403)

                # Purge via API
                purge_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/backup/purge",
                    data=json.dumps({"paths": [str(bk_path)]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(purge_req, timeout=5) as r:
                    purged = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(purged["removed"]), 1)
                self.assertFalse(bk_path.exists())
            finally:
                bk_srv.shutdown()
                bk_srv.server_close()

            # 4. team-memory-mcp secret block + rebase conflict fallback branch
            sys.path.insert(0, str(ROOT / "team-memory-mcp"))
            import server as tm_server  # noqa: WPS433

            bare = tmp_path / "bare.git"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
            b1 = tm_server.GitMemoryBackend(git_url=str(bare), branch="main", cache_dir=str(tmp_path / "c1"), author="dev1")
            b1.ensure_repo()
            b1.ensure_base_files()
            b1.commit_and_push(["README.md", "decisions.md", "lessons.md", "architecture.md", "runbook.md", "glossary.md", "security.md", "handoffs/README.md"], "init")

            # Secret written directly to shared docs must raise GitError and block push
            (b1.docs_root / "leak.md").write_text("token: " + ("ghp_" + "1234567890abcdefghij1234567890abcd") + "\n", encoding="utf-8")
            with self.assertRaises(tm_server.GitError):
                b1.commit_and_push(["leak.md"], "should block secret")

            # Conflict fallback: b1 and b2 edit same line of README.md concurrently
            b2 = tm_server.GitMemoryBackend(git_url=str(bare), branch="main", cache_dir=str(tmp_path / "c2"), author="dev2")
            b2.ensure_repo()
            (b1.docs_root / "README.md").write_text("# Team Memory v1-dev1\n", encoding="utf-8")
            b1.commit_and_push(["README.md"], "dev1 edit")
            (b2.docs_root / "README.md").write_text("# Team Memory v1-dev2\n", encoding="utf-8")
            res_push = b2.commit_and_push(["README.md"], "dev2 conflicting edit")
            self.assertTrue(res_push.startswith("conflict_branch:"), res_push)

    def test_09_daily_log_rotation_hooks_policy_sync_and_installers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ai-kit-t9-") as tmp:
            tmp_path = Path(tmp)

            # 1. Daily log files + size rotation + configurable 7-day purge
            sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
            import ai_kit_log  # noqa: WPS433
            import observability_web  # noqa: WPS433

            log_dir = tmp_path / "logs"
            log_dir.mkdir()
            today = dt.datetime.now(dt.timezone.utc)
            old_day = (today - dt.timedelta(days=10)).strftime("%Y-%m-%d")
            recent_day = (today - dt.timedelta(days=2)).strftime("%Y-%m-%d")
            today_day = today.strftime("%Y-%m-%d")

            (log_dir / f"ai-kit-{old_day}.jsonl").write_text('{"script":"old.py","status":"ok"}\n', encoding="utf-8")
            (log_dir / f"ai-kit-{recent_day}.jsonl").write_text('{"script":"recent.py","status":"ok"}\n', encoding="utf-8")
            big_today = log_dir / f"ai-kit-{today_day}.jsonl"
            big_today.write_text('{"script":"big.py","status":"ok"}\n' * 10, encoding="utf-8")

            # Intra-day size rotation
            ai_kit_log._rotate_if_oversized(big_today, max_bytes=50)
            self.assertFalse(big_today.exists())
            self.assertTrue((log_dir / f"ai-kit-{today_day}.1.jsonl").is_file())

            # Multi-file read + script/project filters in observability_web
            entries, fcount, tbytes = observability_web.read_logs(log_dir)
            self.assertGreaterEqual(fcount, 3)
            self.assertGreater(tbytes, 0)
            self.assertTrue(any(e.get("script") == "recent.py" for e in entries))
            html = observability_web.render_html(entries, lang="it", file_count=fcount, total_bytes=tbytes)
            self.assertIn('id="scriptFilter"', html)
            self.assertIn('id="projectFilter"', html)
            import harnkit_ui  # noqa: WPS433
            obs_ctx2 = harnkit_ui.load_context(ROOT, log_dir=str(log_dir), lang="it")
            obs_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(obs_ctx2, init_tab="observability"))
            threading.Thread(target=obs_srv.serve_forever, daemon=True).start()
            try:
                oport = obs_srv.server_address[1]
                with urllib.request.urlopen(f"http://127.0.0.1:{oport}/api/observability/logs?script=recent.py", timeout=5) as r:
                    f_data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(f_data["total"], 1)
                self.assertEqual(f_data["logs"][0]["script"], "recent.py")
            finally:
                obs_srv.shutdown()
                obs_srv.server_close()

            # Configurable 7-day purge removes old_day but keeps recent_day & today
            purge_res = ai_kit_log.purge_old_logs(log_dir=log_dir, retention_days=7, now=today)
            self.assertIn(f"ai-kit-{old_day}.jsonl", purge_res["deleted_files"])
            self.assertFalse((log_dir / f"ai-kit-{old_day}.jsonl").exists())
            self.assertTrue((log_dir / f"ai-kit-{recent_day}.jsonl").is_file())
            self.assertTrue((log_dir / f"ai-kit-{today_day}.1.jsonl").is_file())

            # 2. Git hooks install / status / uninstall preserving existing hook content
            proj = tmp_path / "hook-repo"
            proj.mkdir()
            subprocess.run(["git", "init", str(proj)], check=True, capture_output=True)
            existing_pc = proj / ".git" / "hooks" / "pre-commit"
            existing_pc.parent.mkdir(parents=True, exist_ok=True)
            existing_pc.write_text("#!/usr/bin/env sh\necho custom-hook\n", encoding="utf-8")

            sys.path.insert(0, str(ROOT / "harnkit" / "scripts"))
            import hooks_mgr  # noqa: WPS433

            inst = hooks_mgr.install_hooks(proj)
            self.assertTrue(inst["ok"])
            self.assertEqual(inst["pre_commit"], "updated")
            self.assertIn("custom-hook", existing_pc.read_text(encoding="utf-8"))
            self.assertIn(hooks_mgr.START_MARK, existing_pc.read_text(encoding="utf-8"))

            st = hooks_mgr.status_hooks(proj)
            self.assertTrue(st["pre_commit_installed"])
            self.assertTrue(st["pre_push_installed"])

            uninst = hooks_mgr.uninstall_hooks(proj)
            self.assertEqual(uninst["pre_commit"], "removed_block")
            self.assertIn("custom-hook", existing_pc.read_text(encoding="utf-8"))
            self.assertNotIn(hooks_mgr.START_MARK, existing_pc.read_text(encoding="utf-8"))

            # 3. Org policy sync (HTTPS-only validation + local test server sync)
            import self_update  # noqa: WPS433

            bad_sync = self_update.sync_org_policy(proj, policy_url="http://evil.example.com/policy.json")
            self.assertFalse(bad_sync["synced"])

            policy_payload = json.dumps({"require_backup": True, "block_secrets": True, "required_docs": ["README.md"]}).encode("utf-8")

            class PolHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: object) -> None:
                    return
                def do_GET(self) -> None:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(policy_payload)))
                    self.end_headers()
                    self.wfile.write(policy_payload)

            pol_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PolHandler)
            threading.Thread(target=pol_srv.serve_forever, daemon=True).start()
            try:
                port = pol_srv.server_address[1]
                ok_sync = self_update.sync_org_policy(proj, policy_url=f"http://127.0.0.1:{port}/ai-kit.policy.json")
                self.assertTrue(ok_sync["synced"])
                self.assertTrue((proj / "ai-kit.policy.json").is_file())
            finally:
                pol_srv.shutdown()
                pol_srv.server_close()

            # 4. 1-line installers present
            self.assertTrue((ROOT / "install.sh").is_file())
            self.assertTrue((ROOT / "install.ps1").is_file())

    def test_doc_merge_promote_and_author_filter(self) -> None:
        sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
        import doc_merge  # noqa: WPS433

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            docs = proj / "docs"
            ltm_store = proj / "ltm" / "store"
            docs.mkdir(parents=True)
            ltm_store.mkdir(parents=True)

            (docs / "a.md").write_text(
                "# Doc A\n\n"
                "## Backup Policy\n"
                '<!-- ai-kit:author="Alice <alice@example.com>" updated="2026-12-10T10:00:00Z" -->\n'
                "Always run backup.py before editing any project configuration file.\n\n"
                "## API Port\n"
                '<!-- ai-kit:author="Alice <alice@example.com>" updated="2026-12-10T10:00:00Z" -->\n'
                "Server must listen on port 8080 for local development.\n",
                encoding="utf-8",
            )
            (docs / "b.md").write_text(
                "# Doc B\n\n"
                "## Backup Policy\n"
                '<!-- ai-kit:author="Bob <bob@example.com>" updated="2026-12-11T10:00:00Z" -->\n'
                "Always run backup.py before editing any project configuration file.\n\n"
                "## API Port\n"
                '<!-- ai-kit:author="Bob <bob@example.com>" updated="2026-12-12T10:00:00Z" -->\n'
                "Server must listen on port 9090 for local development.\n",
                encoding="utf-8",
            )

            analysis = doc_merge.analyze_docs(proj, use_git_authors=False)
            self.assertEqual(analysis["counts"]["IDENTICAL"], 1)
            self.assertEqual(analysis["counts"]["CONFLICT"], 1)

            applied = doc_merge.apply_identical_merges(proj, analysis)
            self.assertEqual(applied["merged"], 1)
            merged_a = (docs / "a.md").read_text(encoding="utf-8")
            self.assertIn("Alice <alice@example.com>; Bob <bob@example.com>", merged_a)

            # Promote local LTM checkpoint -> docs/decisions.md
            ckpt = {
                "id": "chk-001",
                "summary": "Use stdlib http.server bound to 127.0.0.1 for local Web UIs",
                "decisions": ["Bind only to loopback 127.0.0.1"],
            }
            (ltm_store / "checkpoints.jsonl").write_text(json.dumps(ckpt) + "\n", encoding="utf-8")
            prom = doc_merge.promote_ltm_to_shared(
                proj,
                checkpoint_id="chk-001",
                target_doc="docs/decisions.md",
                explicit_author="Alice <alice@example.com>",
            )
            self.assertTrue(prom["ok"], prom)
            dec_text = (docs / "decisions.md").read_text(encoding="utf-8")
            self.assertIn("Alice <alice@example.com>", dec_text)
            self.assertIn("Bind only to loopback 127.0.0.1", dec_text)

            # team_web author extraction & filter UI
            sys.path.insert(0, str(ROOT / "team-memory-mcp"))
            import team_web  # noqa: WPS433

            collected = team_web.collect_docs(docs)
            self.assertTrue(any("Alice <alice@example.com>" in d.get("authors", []) for d in collected))
            self.assertIn('id="authorFilter"', team_web.HTML_TEMPLATE)

    def test_mcp_2_0_level1_stateless_and_discover(self) -> None:
        sys.path.insert(0, str(ROOT / "team-memory-mcp"))
        import server as tm_server  # noqa: WPS433

        srv = tm_server.MCPServer(lambda: None)

        # 1. MCP 2.0 server/discover without prior initialize
        disc = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}})
        self.assertIsNotNone(disc)
        self.assertTrue(disc["result"]["stateless"])
        self.assertIn("2026-07-28", disc["result"]["protocolVersions"])
        self.assertEqual(disc["result"]["protocolVersion"], "2026-07-28")

        # 2. Stateless tools/list with _meta.protocolVersion and ttlMs caching hint
        tlist = srv.handle_request({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {"_meta": {"protocolVersion": "2026-07-28"}},
        })
        self.assertEqual(tlist["result"]["ttlMs"], 300000)
        self.assertEqual(tlist["result"]["_meta"]["protocolVersion"], "2026-07-28")
        self.assertGreaterEqual(len(tlist["result"]["tools"]), 6)

        # 3. Backward-compatible initialize (2024-11-05)
        init = srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")

    def test_broken_links_live_conflicts_sync_and_telemetry(self) -> None:
        sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
        sys.path.insert(0, str(ROOT / "harnkit" / "scripts"))
        sys.path.insert(0, str(ROOT / "team-memory-mcp"))
        import doc_merge  # noqa: WPS433
        import sync_mgr  # noqa: WPS433
        import transcript_telemetry  # noqa: WPS433
        import server as tm_server  # noqa: WPS433

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            docs = proj / "docs"
            docs.mkdir(parents=True)

            # 1. Broken .md link detection
            (docs / "guide.md").write_text("# Guide\nSee [missing doc](nonexistent.md) for details.\n", encoding="utf-8")
            an = doc_merge.analyze_docs(proj, use_git_authors=False)
            self.assertEqual(an["counts"]["BROKEN_LINK"], 1)

            # 2. Live conflict detection in team-memory server
            dec_md = docs / "decisions.md"
            dec_md.write_text("### ADR-0001: Local Web UI Port\nServer must listen on port 8080 only.\n", encoding="utf-8")
            confs = tm_server.GitMemoryBackend._detect_section_conflicts("Local Web UI Port Server must listen on port 9090 only.", dec_md)
            self.assertEqual(len(confs), 1)

            # 3. sync_mgr alignment & provenance
            skills_root = root / "skills"
            (proj / "AGENTS.md").write_text("# AGENTS\nRule 1\n", encoding="utf-8")
            (proj / "CLAUDE.md").write_text("Follow AGENTS.md\n", encoding="utf-8")
            applied = sync_mgr.apply_sync(proj, skills_root=skills_root, source_root=ROOT, source_label="test-repo")
            self.assertTrue(applied["ok"])
            claude_row = next(h for h in applied["status"]["harnesses"] if h["harness"] == "claude_md")
            self.assertEqual(claude_row["status"], "ALIGNED")
            self.assertEqual(claude_row["provenance"]["source"], "test-repo")

            # 4. Real transcript telemetry (synthetic Claude + Antigravity JSONL)
            fake_home = root / "home"
            c_dir = fake_home / ".claude" / "projects" / "p1"
            c_dir.mkdir(parents=True)
            (c_dir / "sess.jsonl").write_text(
                json.dumps({
                    "type": "assistant",
                    "message": {
                        "usage": {"input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 800, "cache_creation_input_tokens": 100},
                        "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "caveman"}}],
                    },
                }) + "\n",
                encoding="utf-8",
            )
            ag_dir = fake_home / ".gemini" / "antigravity" / "brain" / "conv1" / ".system_generated" / "logs"
            ag_dir.mkdir(parents=True)
            (ag_dir / "transcript_full.jsonl").write_text(
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "input_tokens": 500,
                    "cache_read_tokens": 1500,
                    "output_tokens": 200,
                    "tool_calls": [{"name": "read_file", "args": {"Path": "C:/Users/x/.agents/skills/harnkit/SKILL.md"}}],
                }) + "\n",
                encoding="utf-8",
            )
            cp_dir = fake_home / ".copilot" / "session-state" / "s1"
            cp_dir.mkdir(parents=True)
            (cp_dir / "events.jsonl").write_text(
                json.dumps({
                    "type": "session.usage_record",
                    "data": {"usage": {"inputTokens": 300, "outputTokens": 50, "cacheReadTokens": 100}},
                }) + "\n",
                encoding="utf-8",
            )
            ax_dir = fake_home / "AppData" / "Roaming" / "Code" / "User" / "globalStorage" / "ntt-data.axet-plugin" / "tasks" / "t1"
            ax_dir.mkdir(parents=True)
            (ax_dir / "ui_messages.json").write_text(
                json.dumps([
                    {"say": "api_req_started", "text": json.dumps({"tokensIn": 400, "tokensOut": 120, "cacheReads": 200, "cacheWrites": 0})},
                ]),
                encoding="utf-8",
            )
            (ax_dir / "api_conversation_history.json").write_text(
                json.dumps([
                    {"role": "assistant", "content": [{"type": "tool_use", "name": "execute_command", "input": {"command": "harnkit version"}}]},
                ]),
                encoding="utf-8",
            )
            tel = transcript_telemetry.collect_telemetry(home_dir=fake_home, days=30)
            self.assertEqual(tel["totals"]["sessions"], 4)
            self.assertEqual(tel["totals"]["tool_calls"], 3)
            # claude(1200) + antigravity(500+1500=2000) + copilot(300) + axet(400) = 3900
            self.assertEqual(tel["totals"]["input_tokens"], 3900)
            # claude(300) + antigravity(200) + copilot(50) + axet(120) = 670
            self.assertEqual(tel["totals"]["output_tokens"], 670)
            # claude(800) + antigravity(1500) + copilot(100) + axet(200) = 2600
            self.assertEqual(tel["totals"]["cache_read_tokens"], 2600)
            self.assertEqual(tel["skills"].get("caveman"), 1)
            self.assertEqual(tel["skills"].get("harnkit"), 2)

            import observability_web  # noqa: WPS433
            self.assertIn('id="telemetry-panel"', observability_web.HTML_TEMPLATE)
            self.assertIn('/api/telemetry', observability_web.HTML_TEMPLATE)

    def test_e2e_multi_user_shared_git_and_conflicts(self) -> None:
        sys.path.insert(0, str(ROOT / "harnkit" / "resources"))
        sys.path.insert(0, str(ROOT / "team-memory-mcp"))
        import doc_merge  # noqa: WPS433
        import server as tm_server  # noqa: WPS433
        import team_web  # noqa: WPS433

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bare_repo = base / "shared-team.git"
            subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True, capture_output=True)

            # User A (Alice) on Project A
            proj_a = base / "proj_a"
            proj_a.mkdir()
            backend_a = tm_server.GitMemoryBackend(
                git_url=str(bare_repo),
                branch="main",
                cache_dir=str(base / "cache_a"),
                subdir="docs",
                author="Alice <alice@example.com>",
            )
            r1 = backend_a.record_decision(
                title="API Port Policy",
                context="Local dev server port",
                decision="Server must listen on port 8080 only.",
                alternatives="9090",
                consequences="Consistent local port",
            )
            self.assertTrue(r1["id"].startswith("ADR-"))
            self.assertNotIn("conflicts", r1)

            # User B (Bob) on Project B sharing the exact same bare Git repo
            proj_b = base / "proj_b"
            proj_b.mkdir()
            backend_b = tm_server.GitMemoryBackend(
                git_url=str(bare_repo),
                branch="main",
                cache_dir=str(base / "cache_b"),
                subdir="docs",
                author="Bob <bob@example.com>",
            )
            recalled = backend_b.recall(query="8080")
            self.assertGreaterEqual(recalled["count"], 1)

            r2 = backend_b.record_decision(
                title="API Port Policy",
                context="Override dev port",
                decision="Server must listen on port 9090 only.",
                alternatives="8080",
                consequences="Port conflict surfaced",
            )
            self.assertIn("conflicts", r2)
            self.assertGreaterEqual(len(r2["conflicts"]), 1)

            # Verify team_web extracts both Alice and Bob from shared Git docs
            shared_docs = team_web.collect_docs(backend_b.docs_root)
            all_authors = {a for d in shared_docs for a in d.get("authors", [])}
            self.assertIn("Alice <alice@example.com>", all_authors)
            self.assertIn("Bob <bob@example.com>", all_authors)

            # Sync shared docs into proj_b/docs and run doc_merge --shared
            sync_res = backend_b.sync_to_project_docs(str(proj_b))
            self.assertTrue(sync_res["synced_files"])
            dm_res = doc_merge.analyze_docs(proj_b, shared_docs_dir=backend_b.docs_root, use_git_authors=False)
            self.assertTrue(dm_res["ok"])
            self.assertGreaterEqual(dm_res["counts"]["IDENTICAL"], 1)

            # Verify ltm.py live conflict detection across checkpoints
            for sub in ("bin", "store", "runtime", "snapshots", "reports"):
                (proj_b / "ltm" / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "harnkit" / "resources" / "ltm.py", proj_b / "ltm" / "bin" / "ltm.py")
            shutil.copy2(ROOT / "harnkit" / "resources" / "ltm_web.py", proj_b / "ltm" / "bin" / "ltm_web.py")
            (proj_b / "ltm" / "config.json").write_text(json.dumps({"created_by": "ltm-power", "project_name": "proj_b"}) + "\n", encoding="utf-8")
            env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}
            c1 = subprocess.run(
                [sys.executable, str(proj_b / "ltm" / "bin" / "ltm.py"), "checkpoint", "--summary", "Server must listen on port 8080"],
                cwd=str(proj_b), env=env, capture_output=True, text=True, check=True,
            )
            self.assertNotIn("conflicts", json.loads(c1.stdout))
            c2 = subprocess.run(
                [sys.executable, str(proj_b / "ltm" / "bin" / "ltm.py"), "checkpoint", "--summary", "Server must listen on port 9090"],
                cwd=str(proj_b), env=env, capture_output=True, text=True, check=True,
            )
            c2_data = json.loads(c2.stdout)
            self.assertIn("conflicts", c2_data)
            self.assertGreaterEqual(len(c2_data["conflicts"]), 1)

    def test_harnkit_rename_banner_and_cli_shims(self) -> None:
        sys.path.insert(0, str(ROOT / "harnkit" / "scripts"))
        import ai_kit  # noqa: WPS433
        import self_update  # noqa: WPS433

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # 1. install-cli creates both harnkit and ai-kit shims
            bin_dir = base / "bin"
            rc = ai_kit.install_cli(["--bin-dir", str(bin_dir), "--no-profile", "--json"])
            self.assertEqual(rc, 0)
            self.assertTrue((bin_dir / "harnkit").is_file())
            self.assertTrue((bin_dir / "ai-kit").is_file())
            if os.name == "nt":
                self.assertTrue((bin_dir / "harnkit.cmd").is_file())
                self.assertTrue((bin_dir / "ai-kit.cmd").is_file())

            # 2. Legacy alias prints HARNKIT rename notice to stderr
            env = {**os.environ, "HARNKIT_LEGACY_ALIAS": "1", "AI_KIT_LOG_DISABLE": "1"}
            proc = subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "scripts" / "ai_kit.py"), "help"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("HARNKIT", proc.stderr)

            # 3. self_update from <1.1.0 to 1.1.0 emits rename_banner
            skills_dir = base / "skills"
            old_ak = skills_dir / "ai-kit" / "scripts"
            old_ak.mkdir(parents=True)
            (old_ak / "ai_kit_setup.py").write_text('AI_KIT_VERSION = "1.0.7"\n', encoding="utf-8")

            zip_bytes = (ROOT / "dist" / "harnkit.zip").read_bytes()

            class ZipHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: object) -> None:
                    return
                def do_GET(self) -> None:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Length", str(len(zip_bytes)))
                    self.end_headers()
                    self.wfile.write(zip_bytes)

            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ZipHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                port = srv.server_address[1]
                upd = self_update.apply_update(skills_dir, f"http://127.0.0.1:{port}/harnkit.zip", "1.1.0", "deadbeef")
                self.assertIn("rename_banner", upd)
                self.assertIn("HARNKIT", upd["rename_banner"])
                self.assertTrue((skills_dir / "harnkit" / "SKILL.md").is_file())
            finally:
                srv.shutdown()
                srv.server_close()

    def test_mcp_probe_and_windows_utf8_stdio(self) -> None:
        """Verify mcp_probe.py Path import and team-memory-mcp UTF-8 stdio on Windows/cp1252."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bare_repo = base / "remote.git"
            cache_dir = base / "cache"
            subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True, capture_output=True)

            # 1. Direct stdio invocation of server.py WITHOUT PYTHONIOENCODING (simulates Windows cp1252 host)
            env_no_utf8 = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONIOENCODING"}
            env_no_utf8["PYTHONIOENCODING"] = "cp1252"
            server_py = ROOT / "team-memory-mcp" / "server.py"
            reqs = [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}),
                json.dumps({
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "team_record_decision",
                        "arguments": {
                            "title": "Unicode arrow -> \u2192 check \u2705",
                            "context": "Windows cp1252 stdout test \u20ac",
                            "decision": "Force UTF-8 stdio reconfigure \u2192 safe",
                            "alternatives": "Default charmap",
                            "consequences": "Zero UnicodeEncodeError",
                        },
                    },
                }, ensure_ascii=False),
                json.dumps({
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "team_recall", "arguments": {"query": "Unicode arrow"}},
                }),
            ]
            proc = subprocess.run(
                [
                    sys.executable,
                    str(server_py),
                    "--git-url", str(bare_repo),
                    "--branch", "team-memory",
                    "--cache-dir", str(cache_dir),
                    "--author", "utf8-tester",
                ],
                input=("\n".join(reqs) + "\n").encode("utf-8"),
                capture_output=True,
                env=env_no_utf8,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
            out_lines = [ln for ln in proc.stdout.decode("utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(out_lines), 3)
            recall_resp = json.loads(out_lines[-1])
            self.assertFalse(recall_resp["result"]["isError"])
            self.assertIn("\u2192", recall_resp["result"]["content"][0]["text"])

            # 2. mcp_probe.py CLI execution (__main__ uses Path) + team_recall with Unicode output
            mcp_cfg = base / "mcp.json"
            mcp_cfg.write_text(json.dumps({
                "servers": {
                    "team-memory": {
                        "command": sys.executable,
                        "args": [
                            str(server_py),
                            "--git-url", str(bare_repo),
                            "--branch", "team-memory",
                            "--cache-dir", str(cache_dir),
                            "--author", "probe-tester",
                        ],
                        "env": {},
                    }
                }
            }), encoding="utf-8")
            probe_py = ROOT / "harnkit" / "resources" / "mcp_probe.py"
            probe_res = subprocess.run(
                [sys.executable, str(probe_py), "--config", str(mcp_cfg), "--server", "team-memory", "--call", "team_recall", "--args", "{}"],
                capture_output=True,
                env=env_no_utf8,
                check=False,
            )
            self.assertEqual(probe_res.returncode, 0, probe_res.stderr.decode("utf-8", errors="replace"))
            probe_out = probe_res.stdout.decode("utf-8")
            self.assertIn("\u2192", probe_out)

    def test_project_registry_projects_cmd_and_auto_prune(self) -> None:
        """Verify global project registry, `harnkit projects`, `update --all`, and auto-prune of deleted projects."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reg_file = base / "projects.json"
            skills_root = base / "skills"
            shutil.copytree(ROOT / "harnkit", skills_root / "harnkit")
            shutil.copytree(ROOT / "caveman", skills_root / "caveman")
            shutil.copytree(ROOT / "team-memory-mcp", skills_root / "team-memory-mcp")

            proj_a = base / "proj-a"
            proj_b = base / "proj-b"
            proj_a.mkdir()
            proj_b.mkdir()
            ai_kit_py = skills_root / "harnkit" / "scripts" / "ai_kit.py"
            env = {**os.environ, "HARNKIT_PROJECTS_FILE": str(reg_file), "AI_KIT_LOG_DISABLE": "1"}

            # 1. Setup both projects -> auto-registered in reg_file
            for p in (proj_a, proj_b):
                subprocess.run(
                    [sys.executable, str(ai_kit_py), "--project", str(p), "setup", "--yes", "--lang", "en"],
                    env=env, capture_output=True, text=True, check=True,
                )
            reg_data = json.loads(reg_file.read_text(encoding="utf-8"))
            self.assertEqual(len(reg_data["projects"]), 2)

            # 2. Mark proj_a outdated and delete proj_b
            cfg_a_path = proj_a / ".harnkit" / "config.json"
            cfg_a = json.loads(cfg_a_path.read_text(encoding="utf-8"))
            cfg_a["ai_kit_version"] = "1.0.9"
            cfg_a_path.write_text(json.dumps(cfg_a, indent=2), encoding="utf-8")
            shutil.rmtree(proj_b)

            # Local mock server for self_update --status / --apply
            import self_update as _su  # noqa: WPS433
            cur_ver = _su.parse_local_version(skills_root)
            remote_script = f'AI_KIT_VERSION = "{cur_ver}"\n'.encode("utf-8")
            zip_bytes = (ROOT / "dist" / "harnkit.zip").read_bytes()

            class MockGitHub(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: object) -> None:
                    return
                def do_GET(self) -> None:
                    if self.path.startswith("/commits/"):
                        body = json.dumps({"sha": "deadbeef123456"}).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    elif "ai_kit_setup.py" in self.path:
                        self.send_response(200)
                        self.send_header("Content-Type", "text/plain")
                        self.send_header("Content-Length", str(len(remote_script)))
                        self.end_headers()
                        self.wfile.write(remote_script)
                    else:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Length", str(len(zip_bytes)))
                        self.end_headers()
                        self.wfile.write(zip_bytes)

            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockGitHub)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base_url = f"http://127.0.0.1:{srv.server_address[1]}"
                self_upd_py = skills_root / "harnkit" / "scripts" / "self_update.py"

                # 3. `projects` / `--status --all` lists proj_a (outdated) and auto-prunes proj_b
                st = subprocess.run(
                    [sys.executable, str(ai_kit_py), "projects", "--skills-root", str(skills_root), "--base-url", base_url, "--json"],
                    cwd=str(base), env=env, capture_output=True, text=True, check=True,
                )
                st_json = json.loads(st.stdout)
                self.assertEqual(len(st_json["workspaces"]), 1)
                self.assertEqual(Path(st_json["workspaces"][0]["project"]).resolve(), proj_a.resolve())
                self.assertEqual(st_json["workspaces"][0]["status"], "outdated-safe")
                self.assertEqual(len(st_json["pruned_projects"]), 1)
                self.assertEqual(Path(st_json["pruned_projects"][0]).resolve(), proj_b.resolve())

                # 4. `update --all` upgrades proj_a from non-project cwd
                up = subprocess.run(
                    [sys.executable, str(self_upd_py), "--apply", "--all", "--skills-root", str(skills_root), "--base-url", base_url, "--json"],
                    cwd=str(base), env=env, capture_output=True, text=True, check=True,
                )
                up_json = json.loads(up.stdout)
                self.assertEqual(len(up_json["upgraded_projects"]), 1)
                cfg_a_after = json.loads(cfg_a_path.read_text(encoding="utf-8"))
                self.assertEqual(cfg_a_after["ai_kit_version"], cur_ver)
            finally:
                srv.shutdown()
                srv.server_close()


    def test_enterprise_consumer_hardening(self) -> None:
        """Verify secret_guard --pii/patterns, Web UI CSRF/Host/Content-Type, hooks fail-closed/hooksPath, locking, and PR fallback."""
        import importlib.util
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer

        def _load(name: str, path: Path):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            return mod

        sg = _load("secret_guard_ent", ROOT / "harnkit" / "resources" / "secret_guard.py")
        hm = _load("hooks_mgr_ent", ROOT / "harnkit" / "scripts" / "hooks_mgr.py")
        ltm_mod = _load("ltm_ent", ROOT / "harnkit" / "resources" / "ltm.py")
        log_mod = _load("ai_kit_log_ent", ROOT / "harnkit" / "resources" / "ai_kit_log.py")
        ltm_web = _load("ltm_web_ent", ROOT / "harnkit" / "resources" / "ltm_web.py")
        bk_web = _load("backup_web_ent", ROOT / "harnkit" / "resources" / "backup_web.py")
        obs_web = _load("obs_web_ent", ROOT / "harnkit" / "resources" / "observability_web.py")
        team_web = _load("team_web_ent", ROOT / "team-memory-mcp" / "team_web.py")

        # 1. secret_guard enterprise patterns & --pii
        gl_tok = "glpat-" + "a1b2c3d4e5f6g7h8i9j0"
        jwt_tok = "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0" + ".SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        db_uri = "postgres://" + "appuser" + ":" + "SuperSecret99" + "@db.internal:5432/prod"
        sample_sec = "\n".join([gl_tok, jwt_tok, db_uri])
        found_kinds = {f["kind"] for f in sg.scan_text(sample_sec)}
        self.assertTrue({"gitlab_pat", "jwt_token", "db_connection_uri"}.issubset(found_kinds), found_kinds)

        pii_text = "dev@company.org ok@example.com IT60X0542811101000000123456 RSSMRA85T10A562S"
        self.assertEqual(sg.scan_text(pii_text, include_pii=False), [])
        pii_kinds = {f["kind"] for f in sg.scan_text(pii_text, include_pii=True)}
        self.assertTrue({"pii_email", "pii_iban", "pii_it_cf"}.issubset(pii_kinds), pii_kinds)

        with tempfile.TemporaryDirectory(prefix="harnkit-ent-") as td:
            base = Path(td)
            # .harnkit/backup and tmp must be skipped by secret_guard
            for rel in (".harnkit/backup/note.md", "tmp/scratch.md"):
                p = base / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(gl_tok + "\n", encoding="utf-8")
            self.assertEqual(sg.scan_paths([base]), [])

            # 2. Cross-OS file locking (ltm.py + ai_kit_log.py)
            jsonl_p = base / "store" / "checkpoints.jsonl"
            ltm_mod._append_jsonl(jsonl_p, {"id": "chk_1", "summary": "locked"})
            ltm_mod._write_jsonl(jsonl_p, [{"id": "chk_2", "summary": "atomic"}])
            self.assertTrue((jsonl_p.parent / (jsonl_p.name + ".lock")).is_file())
            self.assertEqual(len(ltm_mod._read_jsonl(jsonl_p)), 1)

            log_p = base / "logs" / "ai-kit-2026-12-19.jsonl"
            with log_mod._log_lock(log_p):
                log_p.write_text('{"ok":true}\n', encoding="utf-8")
            self.assertTrue(log_p.with_name(f"{log_p.name}.lock").is_file())

            # 3. hooks_mgr core.hooksPath + --fail-closed
            repo = base / "repo"
            repo.mkdir()
            subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
            custom_hooks = repo / ".githooks"
            subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=str(repo), check=True, capture_output=True)
            res_h = hm.install_hooks(repo, fail_closed=True)
            self.assertTrue(res_h["ok"])
            self.assertEqual(Path(res_h["hooks_dir"]).resolve(), custom_hooks.resolve())
            pc_text = (custom_hooks / "pre-commit").read_text(encoding="utf-8")
            self.assertIn('elif [ "1" = "1" ]; then', pc_text)
            self.assertIn("fail-closed", pc_text)

            # 4. Unified HARNKIT Console CSRF / Origin / Host / Content-Type guards
            harnkit_ui = _load("harnkit_ui_ent", ROOT / "harnkit" / "resources" / "harnkit_ui.py")
            ui_ctx = {
                "project_root": base,
                "lang": "en",
                "ltm_mod": ltm_web,
                "bk_mod": bk_web,
                "obs_mod": obs_web,
                "team_mod": team_web,
                "backup_root": base / "bk",
                "scan_dir": None,
                "obs_target": log_p,
                "retention_days": 7,
                "team_cfg": {"git_url": "", "branch": "main", "cache_dir": str(base)},
            }
            srv = ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(ui_ctx))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                for endpoint in ("/api/ltm/delete", "/api/backup/purge", "/api/observability/clear", "/api/team/pull"):
                    url = f"http://127.0.0.1:{srv.server_address[1]}{endpoint}"
                    req_origin = urllib.request.Request(
                        url,
                        data=b"{}",
                        method="POST",
                        headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(req_origin, timeout=5)
                    self.assertEqual(ctx.exception.code, 403, f"{endpoint} foreign Origin")

                    req_ct = urllib.request.Request(
                        url,
                        data=b"{}",
                        method="POST",
                        headers={"Content-Type": "text/plain"},
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx2:
                        urllib.request.urlopen(req_ct, timeout=5)
                    self.assertEqual(ctx2.exception.code, 415, f"{endpoint} text/plain")
            finally:
                srv.shutdown()
                srv.server_close()

            # 5. Deep-audit regression checks
            setup_mod = _load("setup_ent", ROOT / "harnkit" / "scripts" / "ai_kit_setup.py")
            with self.assertRaises(ValueError):
                setup_mod.normalize_tmp_dir("/etc/evil")
            with self.assertRaises(ValueError):
                setup_mod.normalize_tmp_dir("//server/share")

            dm_mod = _load("doc_merge_ent", ROOT / "harnkit" / "resources" / "doc_merge.py")
            leak_doc = base / "docs" / "leak.md"
            leak_doc.parent.mkdir(parents=True, exist_ok=True)
            leak_doc.write_text(f"token: {gl_tok}\n", encoding="utf-8")
            dm_hits = dm_mod._scan_secrets(base, [leak_doc])
            self.assertTrue(any(h.get("kind") == "gitlab_pat" for h in dm_hits), dm_hits)

            # observability_web must ignore .lock/.tmp and block sibling file delete
            log_lock = log_p.with_name(f"{log_p.name}.lock")
            log_lock.write_text("lock\n", encoding="utf-8")
            sibling = log_p.parent / "secret.env"
            sibling.write_text("KEEP=1\n", encoding="utf-8")
            listed_names = [p.name for p in obs_web._list_log_files(log_p.parent)]
            self.assertNotIn(log_lock.name, listed_names)
            obs_web.delete_log_keys(log_p.parent, ["secret.env:0"])
            self.assertEqual(sibling.read_text(encoding="utf-8"), "KEEP=1\n")

            # ltm_web must block flag injection via ids
            ltm_srv = ThreadingHTTPServer(("127.0.0.1", 0), harnkit_ui.make_handler(ui_ctx))
            threading.Thread(target=ltm_srv.serve_forever, daemon=True).start()
            try:
                req_inj = urllib.request.Request(
                    f"http://127.0.0.1:{ltm_srv.server_address[1]}/api/ltm/delete",
                    data=json.dumps({"store": "checkpoints", "ids": ["--older-than-days", "0"]}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx3:
                    urllib.request.urlopen(req_inj, timeout=5)
                self.assertEqual(ctx3.exception.code, 400)
            finally:
                ltm_srv.shutdown()
                ltm_srv.server_close()

            # server.py must reject subdir path traversal
            srv_mod = _load("team_server_ent", ROOT / "team-memory-mcp" / "server.py")
            with self.assertRaises(ValueError):
                srv_mod.GitMemoryBackend(git_url="https://example.com/repo.git", subdir="../escape", cache_dir=str(base / "cache"))

            # hooks_mgr pre-push must NOT pass path after boolean --policy
            pp_text = (custom_hooks / "pre-push").read_text(encoding="utf-8")
            self.assertNotIn("--policy .harnkit/policy.json", pp_text)
            self.assertIn("--policy --scan-secrets", pp_text)

            # ltm.py --confirm --dry-run must NOT mutate store
            ltm_res = subprocess.run(
                [sys.executable, str(ROOT / "harnkit" / "resources" / "ltm.py"), "delete", "--store", "checkpoints", "--ids", "chk_2", "--confirm", "--dry-run"],
                cwd=str(base), capture_output=True, text=True, check=True,
            )
            self.assertIn('"dry_run":true', ltm_res.stdout)

    def test_project_overrides_and_disabled_directives(self) -> None:
        setup_py = ROOT / "harnkit" / "scripts" / "ai_kit_setup.py"
        check_py = ROOT / "harnkit" / "scripts" / "check_install.py"

        with tempfile.TemporaryDirectory(prefix="aikit-ov-") as tmp:
            proj = Path(tmp) / "repo"
            hk_dir = proj / ".harnkit"
            hk_dir.mkdir(parents=True)

            # 1) Create .harnkit/overrides.md including hostile AI-KIT:END marker
            (hk_dir / "overrides.md").write_text(
                "- Use `pytest` instead of unittest.\n"
                "<!-- AI-KIT:END -->\n"
                "- Do not run backup on generated artifacts.\n",
                encoding="utf-8",
            )

            # 2) Configure disabled_directives (EN) including unknown + security-critical for doctor audit
            (hk_dir / "config.json").write_text(
                json.dumps(
                    {
                        "project_name": "ov-demo",
                        "language": "en",
                        "disabled_directives": ["backup", "caveman", "always_fix", "secure_by_design", "bogus_id"],
                    }
                ),
                encoding="utf-8",
            )

            # User rule referencing legacy string outside managed block must NOT be rewritten once block exists
            (proj / "AGENTS.md").write_text(
                "# Repo Rules\n\nLegacy note: .kiro/steering/ untouched.\n\n"
                "<!-- AI-KIT:START -->\nold\n<!-- AI-KIT:END -->\n",
                encoding="utf-8",
            )

            # Run setup twice to verify idempotency and marker sanitization
            for _ in range(2):
                subprocess.run(
                    [sys.executable, str(setup_py), str(proj), "--yes"],
                    capture_output=True,
                    text=True,
                    check=True,
                )

            agents = (proj / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("Legacy note: .kiro/steering/ untouched.", agents)
            self.assertIn("Precedence", agents)
            self.assertIn("## Project Overrides (Highest Priority)", agents)
            self.assertIn("Use `pytest` instead of unittest.", agents)
            self.assertIn("Do not run backup on generated artifacts.", agents)
            self.assertIn("<!-- ai-kit-marker-escaped -->", agents)
            self.assertEqual(agents.count("<!-- AI-KIT:START -->"), 1)
            self.assertEqual(agents.count("<!-- AI-KIT:END -->"), 1)

            # Disabled directives must NOT be emitted
            self.assertNotIn("Always fix verified issues", agents)
            self.assertNotIn("External backup before edits", agents)
            self.assertNotIn("Token Efficiency & Caveman Mode", agents)
            self.assertNotIn("Secure by Design (Mandatory)", agents)
            # Active directives MUST still be present
            self.assertIn("Never use inline scripts", agents)
            self.assertIn("SESSION START", agents)

            # Doctor must NOT fail project_AGENTS_md for disabled directives, and MUST emit advisory warning
            chk = subprocess.run(
                [sys.executable, str(check_py), "--skills-root", str(ROOT), "--project", str(proj), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            report = json.loads(chk.stdout)
            by_name = {c["name"]: c for c in report["checks"]}
            self.assertTrue(by_name["project_AGENTS_md"]["ok"], by_name["project_AGENTS_md"])
            self.assertIn("project_overrides", by_name)
            self.assertFalse(by_name["project_overrides"]["required"])
            self.assertFalse(by_name["project_overrides"]["ok"])
            self.assertIn("bogus_id", by_name["project_overrides"]["detail"])
            self.assertIn("secure_by_design", by_name["project_overrides"]["detail"])


if __name__ == "__main__":
    unittest.main()
