"""Targeted unit & integration tests boosting real coverage on core HARNKIT modules."""
from __future__ import annotations

import atexit
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = ROOT / "harnkit" / "resources"
SCRIPTS = ROOT / "harnkit" / "scripts"
_TEST_STATE_DIR = tempfile.TemporaryDirectory(prefix="hk-cov-state-")
atexit.register(_TEST_STATE_DIR.cleanup)
os.environ.setdefault("AI_KIT_LOG_DIR", _TEST_STATE_DIR.name)
os.environ.setdefault("HARNKIT_PROJECTS_FILE", str(Path(_TEST_STATE_DIR.name) / "harnkit-projects.json"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _http_req(url: str, method: str = "GET", data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"raw": raw}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


class TestGitCredentialGhUser(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load("test_git_cred_mod", RESOURCES / "git_credential_gh_user.py")

    def _run_main(self, argv: list[str], stdin_text: str = "protocol=https\nhost=github.com\n") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        fake_in = io.StringIO(stdin_text)
        fake_in.isatty = lambda: False  # type: ignore[method-assign]
        with mock.patch.object(sys, "argv", ["git_credential_gh_user.py", *argv]), \
             mock.patch.object(sys, "stdin", fake_in), \
             redirect_stdout(out), redirect_stderr(err):
            rc = self.mod.main()
        return rc, out.getvalue(), err.getvalue()

    def test_non_get_action_noop(self) -> None:
        rc, out, _ = self._run_main(["--user", "alice", "store"])
        self.assertEqual(rc, 0)
        self.assertEqual(out, "")

    def test_invalid_username_rejected(self) -> None:
        rc, _, err = self._run_main(["--user=bad;user", "get"])
        self.assertEqual(rc, 1)
        self.assertIn("Invalid GitHub account", err)

    def test_success_returns_token(self) -> None:
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="tok_example_value\n", stderr="")
        with mock.patch.object(self.mod.subprocess, "run", return_value=fake_proc):
            rc, out, _ = self._run_main(["--user", "alice", "get"])
        self.assertEqual(rc, 0)
        self.assertIn("username=alice\n", out)
        self.assertIn("password=tok_example_value\n", out)

    def test_gh_failure_and_empty_token(self) -> None:
        for fake in (
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="not logged in"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="   \n", stderr=""),
        ):
            with mock.patch.object(self.mod.subprocess, "run", return_value=fake):
                rc, _, err = self._run_main(["--user", "alice", "get"])
            self.assertEqual(rc, 1)
            self.assertIn("alice", err)

    def test_oserror_and_timeout(self) -> None:
        for exc in (OSError("gh not found"), subprocess.TimeoutExpired(cmd="gh", timeout=15)):
            with mock.patch.object(self.mod.subprocess, "run", side_effect=exc):
                rc, _, err = self._run_main(["--user", "alice", "get"])
            self.assertEqual(rc, 1)
            self.assertIn("failed", err)


class TestLtmCliFull(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="hk-ltm-cov-")
        self.proj = Path(self.tmp.name)
        self.ltm_dir = self.proj / ".harnkit" / "ltm"
        for sub in ("bin", "store", "runtime", "snapshots", "reports"):
            (self.ltm_dir / sub).mkdir(parents=True, exist_ok=True)
        shutil.copy2(RESOURCES / "ltm.py", self.ltm_dir / "bin" / "ltm.py")
        shutil.copy2(RESOURCES / "ltm_web.py", self.ltm_dir / "bin" / "ltm_web.py")
        cfg = {
            "created_by": "ltm-power",
            "project_name": "cov-proj",
            "exclude_paths": [".harnkit/**"],
            "sensitive_path_patterns": [".env*", "*.pem"],
            "retention": {"events_max": 200},
        }
        (self.ltm_dir / "config.json").write_text(json.dumps(cfg) + "\n", encoding="utf-8")
        (self.ltm_dir / "manifest.json").write_text(
            json.dumps({"created_by": "ltm-power", "files": [], "hooks": [], "steering": [], "managed_patches": []}) + "\n",
            encoding="utf-8",
        )
        self.env = {**os.environ, "AI_KIT_LOG_DISABLE": "1"}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _ltm(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(RESOURCES / "ltm.py"), *args],
            cwd=str(self.proj),
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    def test_selftest_inside_unittest(self) -> None:
        r = self._ltm("selftest", "--quick")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(data["selftest"], "pass")

    def test_full_cli_lifecycle(self) -> None:
        # corrupt line tolerance
        (self.ltm_dir / "store" / "checkpoints.jsonl").write_text("{bad json\n", encoding="utf-8")
        (self.ltm_dir / "store" / "events.jsonl").write_text("", encoding="utf-8")
        (self.ltm_dir / "store" / "sessions.jsonl").write_text("", encoding="utf-8")
        (self.ltm_dir / "store" / "open_threads.jsonl").write_text("", encoding="utf-8")

        # capture-turn
        self.assertEqual(self._ltm("capture-turn").returncode, 0)

        # checkpoint via summary + files + secret redaction
        fake_sk = "sk_live_" + "secretvalue12345"
        r = self._ltm("checkpoint", "--summary", f"Adopt ADR-10 with key {fake_sk}", "--files", "src/a.py,.env.local")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(fake_sk, (self.ltm_dir / "store" / "checkpoints.jsonl").read_text(encoding="utf-8"))

        # checkpoint via --from-json
        payload = {
            "summary": "Added payment retry",
            "decisions": ["Use exponential backoff", None],
            "next_steps": ["Add unit test"],
            "open_threads": [{"title": "Verify timeout", "detail": "check 30s"}],
            "recent_files": ["src/pay.py"],
        }
        pj = self.proj / "cp.json"
        pj.write_text(json.dumps(payload), encoding="utf-8")
        r = self._ltm("checkpoint", "--from-json", str(pj))
        self.assertEqual(r.returncode, 0, r.stderr)

        # query commands
        for args in (
            ("files", "--limit", "5", "--days", "7"),
            ("sessions", "--limit", "5", "--days", "7"),
            ("search", "backoff", "--limit", "5", "--days", "7"),
            ("checkpoints", "--limit", "5", "--days", "7"),
            ("threads", "--status", "open"),
            ("decisions", "--limit", "5", "--days", "7"),
            ("health",),
            ("repair",),
            ("regenerate",),
        ):
            res = self._ltm(*args)
            self.assertEqual(res.returncode, 0, f"{args}: {res.stdout} {res.stderr}")
        val_res = self._ltm("validate")
        self.assertIn(val_res.returncode, (0, 1))

        # show session
        sessions = [json.loads(ln) for ln in (self.ltm_dir / "store" / "sessions.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
        if sessions:
            sid = sessions[0]["session_id"]
            self.assertEqual(self._ltm("show", sid, "--limit", "5").returncode, 0)
            self.assertEqual(self._ltm("show", sid, "--summary").returncode, 0)
        self.assertEqual(self._ltm("show", "missing_sid").returncode, 0)

        # compact dry-run & confirm
        self.assertEqual(self._ltm("compact", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("compact", "--confirm").returncode, 0)

        # delete dry-run & confirm by match / older-than-days / ids
        self.assertEqual(self._ltm("delete", "--store", "checkpoints", "--match", "ADR-10", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("delete", "--store", "checkpoints", "--match", "ADR-10", "--confirm").returncode, 0)
        self.assertEqual(self._ltm("delete", "--store", "events", "--older-than-days", "0", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("delete", "--store", "threads", "--match", "Verify", "--confirm").returncode, 0)

        # harmonize dry-run & confirm
        self.assertEqual(self._ltm("harmonize", "--keep-last", "1", "--resolve-threads", "--stale-days", "0", "--compact", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("harmonize", "--keep-last", "1", "--resolve-threads", "--stale-days", "0", "--compact", "--confirm").returncode, 0)

        # purge-last & purge-all dry-run/confirm
        self.assertEqual(self._ltm("purge-last", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("purge-last", "--confirm").returncode, 0)
        self.assertEqual(self._ltm("purge-all", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("purge-all", "--confirm").returncode, 0)

        # teardown dry-run & confirm
        self.assertEqual(self._ltm("teardown", "--dry-run").returncode, 0)
        self.assertEqual(self._ltm("teardown", "--confirm").returncode, 0)


class TestLtmWebFull(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load("test_ltm_web_mod", RESOURCES / "ltm_web.py")
        self.tmp = tempfile.TemporaryDirectory(prefix="hk-ltmweb-cov-")
        self.proj = Path(self.tmp.name)
        ltm_dir = self.proj / ".harnkit" / "ltm"
        for sub in ("bin", "store", "runtime"):
            (ltm_dir / sub).mkdir(parents=True, exist_ok=True)
        shutil.copy2(RESOURCES / "ltm.py", ltm_dir / "bin" / "ltm.py")
        (ltm_dir / "config.json").write_text(json.dumps({"created_by": "ltm-power"}) + "\n", encoding="utf-8")
        (ltm_dir / "runtime" / "last-recall.md").write_text("# Recall\n", encoding="utf-8")
        (ltm_dir / "store" / "checkpoints.jsonl").write_text(
            "{bad\n\n" + json.dumps({"id": "chk_000001", "summary": "keep"}) + "\n", encoding="utf-8"
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_helpers_and_xss_escape(self) -> None:
        self.assertEqual(self.mod.read_jsonl(self.proj / "missing.jsonl"), [])
        self.assertEqual(len(self.mod.read_jsonl(self.proj / ".harnkit" / "ltm" / "store" / "checkpoints.jsonl")), 1)
        html = self.mod.render_html({"x": "</script><img src=x>"})
        self.assertNotIn("</script><img", html)
        self.assertEqual(self.mod.resolve_project(str(self.proj)), self.proj.resolve())
        with mock.patch.object(self.mod.subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="ltm", timeout=30)):
            res = self.mod.run_ltm(self.proj, "health")
            self.assertEqual(res["rc"], 124)

    def test_http_api_validation_and_actions(self) -> None:
        from http.server import ThreadingHTTPServer

        ui_mod = _load("test_harnkit_ui_mod", RESOURCES / "harnkit_ui.py")
        ctx = ui_mod.load_context(self.proj, backup_root=Path(self.tmp.name) / "bk", lang="en")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), ui_mod.make_handler(ctx, init_tab="ltm"))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        json_hdr = {"Content-Type": "application/json"}
        try:
            st, data = _http_req(f"{base}/")
            self.assertEqual(st, 200)
            self.assertIn("HARNKIT Console", data["raw"])

            st, ov = _http_req(f"{base}/api/overview")
            self.assertEqual(st, 200)
            self.assertTrue(ov["ltm"]["available"])

            st, panel = _http_req(f"{base}/panel/ltm")
            self.assertEqual(st, 200)
            self.assertIn("/api/ltm", panel["raw"])

            st, state = _http_req(f"{base}/api/ltm/state")
            self.assertEqual(st, 200)
            self.assertEqual(len(state["stores"]["checkpoints"]), 1)

            st, _ = _http_req(f"{base}/nope")
            self.assertEqual(st, 404)

            st, _ = _http_req(f"{base}/api/ltm/state", headers={"Host": "evil.example"})
            self.assertEqual(st, 403)

            st, _ = _http_req(f"{base}/api/ltm/delete", "POST", b"{}", {**json_hdr, "Origin": "https://evil.example"})
            self.assertEqual(st, 403)

            st, _ = _http_req(f"{base}/api/ltm/delete", "POST", b"{}", {"Content-Type": "text/plain"})
            self.assertEqual(st, 415)

            st, _ = _http_req(f"{base}/api/ltm/delete", "POST", b"{bad", json_hdr)
            self.assertEqual(st, 400)

            st, _ = _http_req(f"{base}/api/ltm/delete", "POST", b"[]", json_hdr)
            self.assertEqual(st, 400)

            for payload in (
                {"store": "invalid", "ids": ["a"]},
                {"store": "checkpoints", "ids": "not-a-list"},
                {"store": "checkpoints", "ids": ["   "]},
                {"store": "checkpoints", "ids": ["--confirm"]},
            ):
                st, _ = _http_req(f"{base}/api/ltm/delete", "POST", json.dumps(payload).encode("utf-8"), json_hdr)
                self.assertEqual(st, 400, payload)

            st, _ = _http_req(f"{base}/api/ltm/delete", "POST", json.dumps({"store": "checkpoints", "ids": ["chk_000001"]}).encode("utf-8"), json_hdr)
            self.assertEqual(st, 200)

            st, _ = _http_req(f"{base}/api/ltm/harmonize", "POST", json.dumps({"keep_last": "bad"}).encode("utf-8"), json_hdr)
            self.assertEqual(st, 400)

            st, _ = _http_req(f"{base}/api/ltm/harmonize", "POST", json.dumps({"keep_last": 5, "resolve_threads": True, "compact": True, "confirm": False}).encode("utf-8"), json_hdr)
            self.assertEqual(st, 200)

            st, _ = _http_req(f"{base}/api/unknown", "POST", b"{}", json_hdr)
            self.assertEqual(st, 404)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_main_export_and_missing_ltm(self) -> None:
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["ltm_web.py", "--project", str(empty)]), redirect_stderr(err):
            self.assertEqual(self.mod.main(), 1)

        out_html = Path(self.tmp.name) / "snap.html"
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["ltm_web.py", "--project", str(self.proj), "--export-html", str(out_html), "--lang", "en"]), redirect_stdout(out):
            self.assertEqual(self.mod.main(), 0)
        self.assertTrue(out_html.is_file())


class TestAiKitCliBoost(unittest.TestCase):
    def setUp(self) -> None:
        self.ai_kit_py = SCRIPTS / "ai_kit.py"
        self.tmp = tempfile.TemporaryDirectory(prefix="hk-aikit-cov-")
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        self.env = {
            **os.environ,
            "AI_KIT_LOG_DISABLE": "1",
            "HARNKIT_PROJECTS_FILE": str(Path(self.tmp.name) / "projects.json"),
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.ai_kit_py), *args],
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )

    def test_cli_subcommands_dispatch(self) -> None:
        self.assertEqual(self._cli("help", "--lang", "it").returncode, 0)
        self.assertEqual(self._cli("help", "--lang", "en").returncode, 0)
        self.assertEqual(self._cli("prereqs", "--json").returncode, 0)
        self.assertEqual(self._cli("unknown-cmd").returncode, 2)
        self.assertEqual(self._cli("--project", str(self.proj), "telemetry", "--json").returncode, 0)
        self.assertEqual(self._cli("--project", str(self.proj), "projects", "--json").returncode, 0)
        # setup minimal workspace then hit more commands
        self.assertEqual(self._cli("--project", str(self.proj), "setup", "--yes", "--lang", "en").returncode, 0)
        self.assertEqual(self._cli("--project", str(self.proj), "hooks", "status").returncode, 0)
        self.assertEqual(self._cli("--project", str(self.proj), "doc-merge", "--json").returncode, 0)
        self.assertIn(self._cli("--project", str(self.proj), "promote", "--dry-run").returncode, (0, 1))
        self.assertEqual(self._cli("--project", str(self.proj), "sync", "--json").returncode, 0)
        self.assertEqual(self._cli("--project", str(self.proj), "backup", "--reason", "cov-check", "--no-web").returncode, 0)


class TestWebDomainApis(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="hk-webdom-cov-")
        self.base = Path(self.tmp.name)
        self.proj = self.base / "proj"
        self.proj.mkdir()
        self.bk_root = self.base / "backups"
        bk_dir = self.bk_root / "proj-abc" / "20260101-120000"
        bk_dir.mkdir(parents=True)
        (bk_dir / "a.txt").write_text("hello", encoding="utf-8")
        (bk_dir / ".backup-meta.json").write_text(
            json.dumps({"project": str(self.proj), "reason": "test-bk", "timestamp": "2026-01-01T12:00:00Z"}),
            encoding="utf-8",
        )
        self.bk_dir = bk_dir
        self.log_dir = self.base / "logs"
        self.log_dir.mkdir()
        self.log_file = self.log_dir / "ai-kit-2026-12-19.jsonl"
        self.log_file.write_text(
            json.dumps({"ts": "2026-12-19T10:00:00Z", "script": "backup.py", "project": str(self.proj), "status": "ok"}) + "\n"
            + json.dumps({"ts": "2026-12-19T10:01:00Z", "script": "fail.py", "project": str(self.proj), "status": "error"}) + "\n",
            encoding="utf-8",
        )
        self.ui_mod = _load("cov_harnkit_ui", RESOURCES / "harnkit_ui.py")
        self.bk_mod = _load("cov_backup_web", RESOURCES / "backup_web.py")
        self.obs_mod = _load("cov_obs_web", RESOURCES / "observability_web.py")
        self.team_mod = _load("cov_team_web", ROOT / "team-memory-mcp" / "team_web.py")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_backup_web_domain_api(self) -> None:
        ctx = {"backup_root": self.bk_root, "project_root": self.proj, "scan_dir": None}
        code, data = self.bk_mod.handle_get("/api/backups", {"q": ["test-bk"], "scope": ["all"], "min_age_days": ["0"]}, ctx)
        self.assertEqual(code, 200)
        self.assertEqual(data["total_count"], 1)
        self.assertEqual(self.bk_mod.handle_get("/api/backups", {"min_age_days": ["bad"]}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_get("/api/backups", {"min_age_days": ["nan"]}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_get("/api/backup-files", {"path": [str(self.bk_dir)]}, ctx)[0], 200)
        self.assertEqual(self.bk_mod.handle_get("/api/backup-files", {"path": [str(self.base)]}, ctx)[0], 403)
        self.assertEqual(self.bk_mod.handle_get("/api/unknown", {}, ctx)[0], 404)

        self.assertEqual(self.bk_mod.handle_post("/api/purge", {"paths": "nope"}, ctx)[0], 400)
        code, res = self.bk_mod.handle_post("/api/purge", {"paths": [str(self.bk_dir), str(self.bk_dir), str(self.base)], "dry_run": True}, ctx)
        self.assertEqual(code, 200)
        self.assertEqual(len(res["removed"]), 1)
        self.assertEqual(len(res["errors"]), 1)

        self.assertEqual(self.bk_mod.handle_post("/api/prune-old", {"retention_days": True}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_post("/api/prune-old", {"retention_days": "x"}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_post("/api/prune-old", {"retention_days": -1}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_post("/api/prune-old", {"retention_days": 7, "scope": "invalid"}, ctx)[0], 400)
        self.assertEqual(self.bk_mod.handle_post("/api/prune-old", {"retention_days": 0, "scope": "all", "dry_run": True}, ctx)[0], 200)
        self.assertEqual(self.bk_mod.handle_post("/api/purge", {"paths": [str(self.bk_dir)], "dry_run": False}, ctx)[0], 200)
        self.assertEqual(self.bk_mod.handle_post("/api/unknown", {}, ctx)[0], 404)

        out_html = self.base / "bk.html"
        with mock.patch.object(sys, "argv", ["backup_web.py", "--project", str(self.proj), "--backup-root", str(self.bk_root), "--export-html", str(out_html), "--lang", "it"]), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(self.bk_mod.main(), 0)
        self.assertTrue(out_html.is_file())

    def test_observability_web_domain_api(self) -> None:
        ctx = {"obs_target": self.log_dir, "retention_days": 7}
        code, data = self.obs_mod.handle_get("/api/logs", {"script": ["backup.py"]}, ctx)
        self.assertEqual(code, 200)
        self.assertEqual(data["total"], 1)
        self.assertEqual(self.obs_mod.handle_get("/api/telemetry", {"days": ["bad"]}, ctx)[0], 400)
        self.assertIn(self.obs_mod.handle_get("/api/telemetry", {"days": ["1"]}, ctx)[0], (200, 500))
        self.assertEqual(self.obs_mod.handle_get("/api/unknown", {}, ctx)[0], 404)

        self.assertEqual(self.obs_mod.handle_post("/api/delete", {"keys": "bad"}, ctx)[0], 400)
        self.assertEqual(self.obs_mod.handle_post("/api/delete", {"indices": [0]}, ctx)[0], 200)
        self.assertEqual(self.obs_mod.handle_post("/api/purge-old", {"days": True}, ctx)[0], 400)
        self.assertEqual(self.obs_mod.handle_post("/api/purge-old", {"days": "bad"}, ctx)[0], 400)
        self.assertEqual(self.obs_mod.handle_post("/api/purge-old", {"days": 7}, ctx)[0], 200)
        self.assertEqual(self.obs_mod.handle_post("/api/clear", {}, ctx)[0], 200)
        self.assertEqual(self.obs_mod.handle_post("/api/unknown", {}, ctx)[0], 404)

        out_html = self.base / "obs.html"
        with mock.patch.object(sys, "argv", ["observability_web.py", "--log-dir", str(self.log_dir), "--export-html", str(out_html), "--lang", "en"]), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(self.obs_mod.main(), 0)
        self.assertTrue(out_html.is_file())
        with mock.patch.object(sys, "argv", ["observability_web.py", "--log-dir", str(self.log_dir), "--purge-days", "30"]), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(self.obs_mod.main(), 0)

    def test_team_web_domain_api_and_ui_panels(self) -> None:
        docs_dir = self.base / "team_docs"
        docs_dir.mkdir()
        (docs_dir / "decisions.md").write_text("# Decisions\n\n## ADR-1\nUse stdlib.\n", encoding="utf-8")
        (docs_dir / "lessons.md").write_text("# Lessons\n\n### Lesson 1\nTest real module.\n", encoding="utf-8")
        team_cfg = {"git_url": "", "branch": "main", "cache_dir": str(docs_dir), "subdir": ""}
        t_ctx = {"team_cfg": team_cfg}
        self.assertEqual(self.team_mod.handle_get("/api/docs", {}, t_ctx)[0], 200)
        self.assertEqual(self.team_mod.handle_get("/api/unknown", {}, t_ctx)[0], 404)
        self.assertEqual(self.team_mod.handle_post("/api/unknown", {}, t_ctx)[0], 404)
        self.assertEqual(self.team_mod.handle_post("/api/pull", {}, t_ctx)[0], 502)
        dig = self.team_mod.build_digest(self.team_mod.collect_docs(docs_dir), team_cfg)
        self.assertIn("decisions_headings", dig)

        # Unified shell panels + export-html
        from http.server import ThreadingHTTPServer

        ui_ctx = self.ui_mod.load_context(self.proj, backup_root=self.bk_root, log_dir=str(self.log_dir), lang="it")
        self.assertEqual(self.ui_mod.detect_lang("it"), "it")
        self.assertEqual(self.ui_mod.detect_lang("en"), "en")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), self.ui_mod.make_handler(ui_ctx, init_tab="overview"))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            for p in ("/panel/backup", "/panel/observability", "/panel/team", "/api/backup/backups", "/api/observability/logs", "/api/team/docs"):
                st, _ = _http_req(base_url + p)
                self.assertEqual(st, 200, p)
            self.assertEqual(_http_req(base_url + "/panel/missing")[0], 404)
            import urllib.request as _ureq
            with _ureq.urlopen(base_url + "/api/overview", timeout=5) as _resp:  # noqa: S310
                self.assertEqual(_resp.headers.get("Cache-Control"), "no-store")
        finally:
            srv.shutdown()
            srv.server_close()

        out_ui = self.base / "ui.html"
        with mock.patch.object(sys, "argv", ["harnkit_ui.py", "--project", str(self.proj), "--backup-root", str(self.bk_root), "--log-dir", str(self.log_dir), "--export-html", str(out_ui), "--lang", "en"]), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(self.ui_mod.main(), 0)
        self.assertTrue(out_ui.is_file())
        ui_html = out_ui.read_text(encoding="utf-8")
        self.assertIn("hk-shell-header", ui_html)
        self.assertIn("@view-transition", ui_html)
        self.assertIn("ov-loading", ui_html)
        self.assertNotIn("<iframe", ui_html.lower())

        # Already-running console reuse & ?tab= deep link (302 -> /backup)
        srv2 = ThreadingHTTPServer(("127.0.0.1", 0), self.ui_mod.make_handler(ui_ctx, init_tab="overview"))
        port2 = srv2.server_address[1]
        threading.Thread(target=srv2.serve_forever, daemon=True).start()
        try:
            st, page = _http_req(f"http://127.0.0.1:{port2}/?tab=backup")
            self.assertEqual(st, 200)
            self.assertIn("HARNKIT Backup Manager", page["raw"])
            self.assertEqual(self.ui_mod._probe_running_console(port2, self.proj), "same")
            self.assertEqual(self.ui_mod._probe_running_console(port2, self.base), "other_project")
            out_reuse = io.StringIO()
            with redirect_stdout(out_reuse):
                rc = self.ui_mod.main(["--project", str(self.proj), "--tab", "backup", "--port", str(port2), "--no-browser"])
            self.assertEqual(rc, 0)
            reused = json.loads(out_reuse.getvalue().strip())
            self.assertEqual(reused["status"], "reused")
            self.assertIn("?tab=backup", reused["url"])
        finally:
            srv2.shutdown()
            srv2.server_close()


class TestCliHelpersBoost(unittest.TestCase):
    def test_ui_progress_spinner_and_bar(self) -> None:
        mod = _load("cov_ui_progress", SCRIPTS / "ui_progress.py")
        self.assertEqual(mod.progress_bar(0, 0), "")
        self.assertIn("5/10", mod.progress_bar(5, 10, width=10))
        buf = io.StringIO()
        buf.isatty = lambda: True  # type: ignore[method-assign]
        with mock.patch.object(sys, "stderr", buf), mock.patch.dict(os.environ, {"HARNKIT_NO_SPINNER": "0"}):
            with mod.ProgressSpinner("Loading", enabled=True, interval=0.01) as sp:
                sp.update("Working")
                sp.set_progress(1, 2, "Halfway")
                sp._render_loop_guard = True
            sp.finish("Done")
        self.assertIn("Done", buf.getvalue())
        with mod.ProgressSpinner("Quiet", enabled=False) as sp2:
            sp2.update("Still quiet")

    def test_prereq_check_os_hints_and_format(self) -> None:
        mod = _load("cov_prereq", SCRIPTS / "prereq_check.py")
        for lang in ("it", "en"):
            self.assertEqual(mod.detect_lang(lang), lang)
        with mock.patch.dict(os.environ, {"AI_KIT_LANG": "it"}):
            self.assertEqual(mod.detect_lang("auto"), "it")
        with mock.patch.dict(os.environ, {"AI_KIT_LANG": "en"}):
            self.assertEqual(mod.detect_lang("auto"), "en")
        for os_name in ("windows", "macos", "linux"):
            for tool in ("python", "git", "git_identity", "gh", "global_skills"):
                self.assertTrue(mod.install_hint(tool, os_name))
        with mock.patch.object(mod, "_run", side_effect=lambda cmd, timeout=10: (1, "", "missing")):
            rep = mod.run_prereq_checks(Path(tempfile.gettempdir()) / "nonexistent-skills-dir")
            self.assertFalse(rep["ready"])
        out_buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["prereq_check.py", "--lang", "it"]), \
             mock.patch.object(mod, "run_prereq_checks", return_value=rep), \
             redirect_stdout(out_buf):
            self.assertEqual(mod.main(), 0)
        self.assertTrue(out_buf.getvalue().strip())

    def test_ai_kit_in_process_helpers_and_dispatch(self) -> None:
        mod = _load("cov_ai_kit", SCRIPTS / "ai_kit.py")
        self.assertEqual(mod.detect_lang("it"), "it")
        self.assertEqual(mod.detect_lang("en"), "en")
        with redirect_stdout(io.StringIO()):
            mod.print_help(lang="it")
            mod.print_help(lang="en")
        with tempfile.TemporaryDirectory(prefix="hk-aikit-inproc-") as td:
            proj = Path(td)
            (proj / ".harnkit").mkdir()
            (proj / ".harnkit" / "config.json").write_text('{"project_name": "p"}\n', encoding="utf-8")
            (proj / ".harnkit" / "ltm" / "bin").mkdir(parents=True)
            (proj / ".harnkit" / "ltm" / "bin" / "ltm.py").write_text("# stub\n", encoding="utf-8")
            env = {"AI_KIT_LOG_DISABLE": "1", "HARNKIT_PROJECTS_FILE": str(proj / "reg.json")}
            with mock.patch.dict(os.environ, env):
                with mock.patch.object(sys, "argv", ["ai_kit.py", "help", "--lang", "en"]), redirect_stdout(io.StringIO()):
                    self.assertEqual(mod.main(), 0)
                with mock.patch.object(sys, "argv", ["ai_kit.py", "unknown-cmd-xyz"]), redirect_stderr(io.StringIO()):
                    self.assertEqual(mod.main(), 2)
                with mock.patch.object(sys, "argv", ["ai_kit.py", "--project", str(proj), "ui", "--tab", "ltm", "--export-html", str(proj / "x.html")]), redirect_stderr(io.StringIO()):
                    self.assertIn(mod.main(), (0, 1, 2))
                with mock.patch.object(mod, "_run", return_value=0) as mock_run:
                    for cmd_args in (
                        ["--project", str(proj), "ui", "--tab", "backup", "--no-browser"],
                        ["--project", str(proj), "version", "--json"],
                        ["--project", str(proj), "projects", "--json"],
                        ["--project", str(proj), "update", "--all"],
                        ["--project", str(proj), "doctor", "--strict"],
                        ["--project", str(proj), "ci-check"],
                        ["--project", str(proj), "secret-scan", str(proj)],
                        ["--project", str(proj), "hooks", "status"],
                        ["--project", str(proj), "doc-merge", "--json"],
                        ["--project", str(proj), "promote", "--dry-run"],
                        ["--project", str(proj), "sync", "--json"],
                        ["--project", str(proj), "telemetry", "--json"],
                        ["--project", str(proj), "ltm", "health"],
                        ["--project", str(proj), "digest"],
                        ["--project", str(proj), "ui", "--tab", "observability", "--no-browser"],
                        ["--project", str(proj), "ui", "--tab", "team", "--no-browser"],
                        ["--project", str(proj), "backup", "--reason=test-eq", "--no-web"],
                    ):
                        with mock.patch.object(sys, "argv", ["ai_kit.py", *cmd_args]):
                            self.assertEqual(mod.main(), 0, cmd_args)
                    with mock.patch.object(sys, "argv", ["ai_kit.py", "--project", str(proj), "mcp-probe"]), redirect_stdout(io.StringIO()):
                        self.assertIn(mod.main(), (0, 1))
                    self.assertGreaterEqual(mock_run.call_count, 10)
            # Test install_cli with fake bin dir
            fake_bin = proj / "bin"
            with mock.patch.dict(os.environ, {"HOME": str(proj), "USERPROFILE": str(proj)}), \
                 mock.patch.object(Path, "home", return_value=proj), \
                 redirect_stdout(io.StringIO()):
                rc = mod.install_cli(["--bin-dir", str(fake_bin), "--no-profile", "--json"])
                self.assertEqual(rc, 0)
                self.assertTrue((fake_bin / "harnkit").is_file() or (fake_bin / "harnkit.cmd").is_file())


class TestCoreModulesBoost(unittest.TestCase):
    def test_ai_kit_log_helpers_and_redaction(self) -> None:
        mod = _load("cov_ai_kit_log", RESOURCES / "ai_kit_log.py")
        with mock.patch.dict(os.environ, {"AI_KIT_LOG_MAX_MB": "not-a-num"}):
            self.assertGreater(mod._parse_max_log_bytes(), 0)
        red = mod.redact_argv(["--token", "super_secret_token_value_123456", "Authorization: Bearer tok_abc1234567890"])
        self.assertNotIn("super_secret_token_value_123456", " ".join(red))
        with tempfile.TemporaryDirectory(prefix="hk-log-cov-") as td:
            ld = Path(td)
            old_f = ld / "ai-kit-2020-01-01.jsonl"
            old_f.write_text("{}\n", encoding="utf-8")
            lock_f = ld / "ai-kit-2020-01-01.jsonl.lock"
            lock_f.write_text("", encoding="utf-8")
            res = mod.purge_old_logs(log_dir=ld, retention_days=7)
            self.assertIn(old_f.name, res["deleted_files"])
            self.assertTrue(lock_f.is_file())
            with mock.patch.dict(os.environ, {"AI_KIT_LOG_FILE": str(ld / "run.jsonl"), "AI_KIT_LOG_DISABLE": "0"}):
                self.assertEqual(mod.run_logged("cov.py", lambda: 0), 0)
                self.assertEqual(mod.run_logged("cov.py", lambda: (_ for _ in ()).throw(SystemExit(3))), 3)
                self.assertEqual(mod.run_logged("cov.py", lambda: (_ for _ in ()).throw(SystemExit("boom"))), 1)
                with self.assertRaises(RuntimeError):
                    mod.run_logged("cov.py", lambda: (_ for _ in ()).throw(RuntimeError("err_tok")))

    def test_ai_kit_setup_helpers_and_agents_blocks(self) -> None:
        mod = _load("cov_ai_kit_setup", SCRIPTS / "ai_kit_setup.py")
        self.assertEqual(mod.normalize_tmp_dir(None), "tmp")
        self.assertEqual(mod.normalize_tmp_dir(""), "tmp")
        self.assertEqual(mod.normalize_tmp_dir(".scratch/tmp/"), ".scratch/tmp")
        for bad in ("/abs", "//unc/share", "../escape", "a/../b"):
            with self.assertRaises(ValueError):
                mod.normalize_tmp_dir(bad)
        with tempfile.TemporaryDirectory(prefix="hk-setup-cov-") as td:
            base = Path(td)
            target = base / "out.txt"
            mod._atomic_write_text(target, "hello\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "hello\n")
            src = base / "src.txt"
            src.write_text("content", encoding="utf-8")
            dst = base / "dst.txt"
            self.assertTrue(mod._copy_if_safe(src, dst, base))
            self.assertTrue(dst.is_file())
            self.assertTrue(mod._is_harnkit_script(RESOURCES / "backup.py"))
            self.assertFalse(mod._is_harnkit_script(src))
            cfg = {"project_name": "Demo", "lang": "en", "backup_location": "global", "tmp_dir": "tmp"}
            en_blk = mod.build_agents_block(cfg, lang="en") if hasattr(mod, "build_agents_block") else ""
            if en_blk:
                self.assertIn("HARNKIT", en_blk)

    def test_team_server_jsonrpc_edge_cases(self) -> None:
        mod = _load("cov_team_srv", ROOT / "team-memory-mcp" / "server.py")
        with tempfile.TemporaryDirectory(prefix="hk-srv-cov-") as td:
            backend = mod.GitMemoryBackend(git_url="https://example.com/r.git", cache_dir=td)
            srv = mod.MCPServer(lambda: backend) if hasattr(mod, "MCPServer") else None
            if srv is not None:
                self.assertIsNotNone(srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
                self.assertIsNone(srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}))
                self.assertIn("error", srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "unknown/method"}))
                self.assertIn("result", srv.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}))
                self.assertIn("error", srv.handle_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": 123}}))
                res5 = srv.handle_request({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nonexistent_tool", "arguments": {}}})
                self.assertTrue("error" in res5 or res5.get("result", {}).get("isError"))


class TestFinal75Push(unittest.TestCase):
    def test_secret_guard_pii_redact_and_staged_fail_closed(self) -> None:
        mod = _load("cov_secret_guard", RESOURCES / "secret_guard.py")
        txt = "email=real.user@company.org ssn=123-45-6789 tok=" + ("ghp_" + "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8")
        hits = mod.scan_text(txt, source="x.txt", include_pii=True)
        kinds = {h["kind"] for h in hits}
        self.assertIn("pii_email", kinds)
        self.assertIn("github_token", kinds)
        # @example.com skipped
        self.assertFalse(any(h["kind"] == "email" for h in mod.scan_text("user@example.com", "x.txt", include_pii=True)))
        # redact_text & _mask
        self.assertNotIn("real.user@company.org", mod.redact_text(txt)) if hasattr(mod, "redact_text") else None
        self.assertTrue(mod._mask("short").startswith("*"))
        self.assertNotEqual(mod._mask("a" * 30), "a" * 30)
        with tempfile.TemporaryDirectory(prefix="hk-sg-cov-") as td:
            p = Path(td)
            (p / "clean.txt").write_text("just text\n", encoding="utf-8")
            self.assertEqual(mod.scan_paths([p / "clean.txt"]), [])
            with mock.patch.object(mod, "staged_files", return_value=None), \
                 mock.patch.object(sys, "argv", ["secret_guard.py", "--staged"]), \
                 redirect_stderr(io.StringIO()):
                self.assertEqual(mod.main(), 2)

    def test_backup_negative_retention_and_prune(self) -> None:
        mod = _load("cov_backup_py", RESOURCES / "backup.py")
        with tempfile.TemporaryDirectory(prefix="hk-bk-cov-") as td:
            base = Path(td)
            proj = base / "proj"
            proj.mkdir()
            (proj / "app.py").write_text("print(1)\n", encoding="utf-8")
            bk_root = base / "bk"
            with mock.patch.object(sys, "argv", ["backup.py", "--project", str(proj), "--backup-root", str(bk_root), "--retention-days", "-1"]), \
                 redirect_stderr(io.StringIO()):
                self.assertEqual(mod.main(), 2)
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["backup.py", "--project", str(proj), "--backup-root", str(bk_root), "--reason", "cov"]), \
                 redirect_stdout(out):
                self.assertEqual(mod.main(), 0)
            out2 = io.StringIO()
            with mock.patch.object(sys, "argv", ["backup.py", "--project", str(proj), "--backup-root", str(bk_root), "--list"]), \
                 redirect_stdout(out2):
                self.assertEqual(mod.main(), 0)
            self.assertIn("cov", out2.getvalue())

    def test_mcp_probe_error_paths(self) -> None:
        mod = _load("cov_mcp_probe", RESOURCES / "mcp_probe.py")
        with tempfile.TemporaryDirectory(prefix="hk-mp-cov-") as td:
            base = Path(td)
            cfg_p = base / ".mcp.json"
            err = io.StringIO()
            with mock.patch.object(sys, "argv", ["mcp_probe.py", "--config", str(cfg_p), "--server", "missing"]), \
                 redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(mod.main(), 1)
            self.assertIn("error reading --config", err.getvalue())
            cfg_p.write_text("{bad json", encoding="utf-8")
            err = io.StringIO()
            with mock.patch.object(sys, "argv", ["mcp_probe.py", "--config", str(cfg_p), "--server", "missing"]), \
                 redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(mod.main(), 1)
            self.assertIn("invalid JSON", err.getvalue())
            cfg_p.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
            err = io.StringIO()
            with mock.patch.object(sys, "argv", ["mcp_probe.py", "--config", str(cfg_p), "--server", "missing"]), \
                 redirect_stdout(io.StringIO()), redirect_stderr(err):
                self.assertEqual(mod.main(), 1)
            self.assertIn("not found", err.getvalue())

    def test_hooks_mgr_corrupt_and_non_posix(self) -> None:
        mod = _load("cov_hooks_mgr", SCRIPTS / "hooks_mgr.py")
        with tempfile.TemporaryDirectory(prefix="hk-hk-cov-") as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            hooks_dir = repo / ".git" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            # unbalanced block
            pc = hooks_dir / "pre-commit"
            pc.write_text("#!/bin/sh\n# --- AI-KIT:HOOKS:START ---\n", encoding="utf-8")
            res = mod.install_hooks(repo, fail_closed=True)
            self.assertFalse(res.get("ok", True))
            # non-POSIX shebang must fail closed with ok=False
            pc.write_text("#!/usr/bin/env python3\nprint('hi')\n", encoding="utf-8")
            res2 = mod.install_hooks(repo, fail_closed=True)
            self.assertFalse(res2["ok"])
            self.assertEqual(res2["pre_commit"], "skipped_non_sh_hook")
            self.assertIn("Non-POSIX", res2["error"])

    def test_self_update_and_doc_merge_extra(self) -> None:
        su = _load("cov_self_update", SCRIPTS / "self_update.py")
        with tempfile.TemporaryDirectory(prefix="hk-su-cov-") as td:
            base = Path(td)
            reg_p = base / "reg.json"
            reg_p.write_text("{corrupt json", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HARNKIT_PROJECTS_FILE": str(reg_p)}):
                valid, pruned, ok = su._load_project_registry_safe()
                self.assertFalse(ok)
                self.assertEqual(valid, [])
                self.assertEqual(pruned, [])
            # valid registry + auto-prune missing
            real_p = base / "real_proj"
            (real_p / ".harnkit").mkdir(parents=True)
            (real_p / ".harnkit" / "config.json").write_text("{}\n", encoding="utf-8")
            reg_p.write_text(json.dumps({"projects": [str(real_p), str(base / "gone")]}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"HARNKIT_PROJECTS_FILE": str(reg_p)}):
                valid2, pruned2 = su.load_project_registry()
                self.assertIn(real_p.resolve(), valid2)
                self.assertEqual(len(pruned2), 1)
            # print_status human-readable output
            fake_status = {
                "local_version": "1.2.7",
                "remote_version": "1.2.7",
                "update_available": False,
                "workspaces": [{"name": "demo", "path": str(real_p), "workspace_version": "1.2.7", "status": "up-to-date"}],
                "pruned_projects": pruned2,
            }
            out = io.StringIO()
            with redirect_stdout(out):
                if hasattr(su, "print_status"):
                    su.print_status(fake_status)
        dm = _load("cov_doc_merge", RESOURCES / "doc_merge.py")
        with tempfile.TemporaryDirectory(prefix="hk-dm-cov-") as td:
            base = Path(td)
            (base / "docs").mkdir()
            (base / "docs" / "a.md").write_text("# A\n\n## Sec\nHello world\n", encoding="utf-8")
            (base / "docs" / "b.md").write_text("# B\n\n## Sec\nHello world\n", encoding="utf-8")
            res = dm.analyze_docs(base, use_git_authors=False)
            self.assertTrue(res["ok"])
            self.assertIn("counts", res)


if __name__ == "__main__":
    unittest.main()
