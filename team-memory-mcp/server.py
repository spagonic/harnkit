#!/usr/bin/env python3
"""AI-KIT Team Memory MCP Server (stdlib-only, Git-backed).

Exposes structured team knowledge tools over MCP stdio (JSON-RPC 2.0)
using any separate Git repository (or dedicated branch) as a live shared backend.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOLS = ("2026-07-28", "2025-11-25", "2024-11-05")
SERVER_INFO = {"name": "ai-kit-team-memory", "version": "1.1.0"}

SECRET_PATTERNS = [
    re.compile(r"sk_(?:live|test)_[A-Za-z0-9]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[po]_[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]+-----[\s\S]*?-----END [A-Z ]+-----"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"),
]


def redact_secrets(text: str) -> str:
    """Redact common secret patterns before persisting or pushing to Git."""
    out = text
    for pat in SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def slugify(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:max_len].strip("-") or "entry")


def today_str() -> str:
    return dt.date.today().isoformat()


def log_err(msg: str) -> None:
    print(f"[team-memory-mcp] {msg}", file=sys.stderr, flush=True)


class GitError(RuntimeError):
    """Raised when a Git operation fails."""


class GitMemoryBackend:
    """Manages a local cache clone of the shared team memory Git repository."""

    def __init__(
        self,
        git_url: str,
        branch: str = "main",
        cache_dir: str | None = None,
        author: str | None = None,
        subdir: str = "",
        extra_env: dict[str, str] | None = None,
    ) -> None:
        if not git_url:
            raise ValueError(
                "TEAM_MEMORY_GIT_URL is not configured. Set it to a Git repo URL or local path."
            )
        self.git_url = git_url
        self.branch = branch or "main"
        if self.branch.startswith("-") or ".." in self.branch or any(c.isspace() for c in self.branch):
            raise ValueError(f"Invalid branch name: {self.branch!r}")
        self.subdir = subdir.strip("/\\")
        if cache_dir:
            self.cache_dir = Path(cache_dir).expanduser().resolve()
        else:
            key = hashlib.sha256(f"{git_url}::{self.branch}".encode("utf-8")).hexdigest()[:12]
            self.cache_dir = Path.home() / ".cache" / "ai-kit-team-memory" / key
        if self.subdir:
            candidate_docs = (self.cache_dir / self.subdir).resolve()
            if not candidate_docs.is_relative_to(self.cache_dir.resolve()):
                raise ValueError(f"TEAM_MEMORY_SUBDIR escapes cache_dir: {subdir!r}")
        self._explicit_author = author
        self._extra_env = dict(extra_env or {})

    @property
    def docs_root(self) -> Path:
        if not self.subdir:
            return self.cache_dir
        resolved = (self.cache_dir / self.subdir).resolve()
        if not resolved.is_relative_to(self.cache_dir.resolve()):
            raise ValueError(f"TEAM_MEMORY_SUBDIR escapes cache_dir: {self.subdir!r}")
        return resolved

    def _run_git(self, *args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        git_env = {**os.environ, **self._extra_env, "GIT_TERMINAL_PROMPT": "0"}
        try:
            proc = subprocess.run(
                ["git", *args],
                cwd=str(cwd or self.cache_dir),
                env=git_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {' '.join(args)} timed out after 60s") from exc
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
        return proc

    def resolve_author(self) -> str:
        if self._explicit_author:
            return self._explicit_author
        if self.cache_dir.exists():
            res = self._run_git("config", "user.name", check=False)
            email_res = self._run_git("config", "user.email", check=False)
            name = res.stdout.strip() if res.returncode == 0 else ""
            email = email_res.stdout.strip() if email_res.returncode == 0 else ""
            if name and email:
                return f"{name} <{email}>"
            if name:
                return name
        return os.environ.get("USERNAME") or os.environ.get("USER") or "team-member"

    def _ensure_git_identity(self) -> None:
        name = self._run_git("config", "user.name", check=False).stdout.strip()
        email = self._run_git("config", "user.email", check=False).stdout.strip()
        if not name:
            self._run_git("config", "--", "user.name", self.resolve_author())
        if not email:
            safe_user = slugify(self.resolve_author(), 20)
            self._run_git("config", "user.email", f"{safe_user}@ai-kit.local")

    def _remote_has_branch(self) -> bool:
        res = self._run_git("ls-remote", "--heads", "origin", self.branch, check=False)
        return res.returncode == 0 and bool(res.stdout.strip())

    def ensure_repo(self) -> None:
        """Clone or initialize the local cache repository on the configured branch."""
        if not (self.cache_dir / ".git").exists():
            self.cache_dir.parent.mkdir(parents=True, exist_ok=True)
            if self.cache_dir.exists() and any(self.cache_dir.iterdir()):
                raise GitError(f"Refusing to delete non-empty non-Git cache_dir: {self.cache_dir}")
            if self.cache_dir.exists():
                shutil.rmtree(self.cache_dir)
            git_env = {**os.environ, **self._extra_env, "GIT_TERMINAL_PROMPT": "0"}
            try:
                clone = subprocess.run(
                    ["git", "clone", "--", self.git_url, str(self.cache_dir)],
                    env=git_env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise GitError("git clone timed out after 60s") from exc
            if clone.returncode != 0:
                raise GitError(f"git clone failed: {clone.stderr.strip() or clone.stdout.strip()}")

        self._ensure_git_identity()

        current = self._run_git("rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()
        if self._remote_has_branch():
            self._run_git("fetch", "origin", self.branch)
            if current != self.branch:
                has_local = self._run_git("show-ref", "--verify", f"refs/heads/{self.branch}", check=False).returncode == 0
                if has_local:
                    self._run_git("checkout", self.branch)
                else:
                    self._run_git("checkout", "-b", self.branch, f"origin/{self.branch}")
            reb = self._run_git("pull", "--rebase", "origin", self.branch, check=False)
            if reb.returncode != 0:
                self._run_git("rebase", "--abort", check=False)
                raise GitError(f"git pull --rebase origin {self.branch} failed: {reb.stderr.strip() or reb.stdout.strip()}")
        else:
            # Empty repo or new branch not yet pushed
            if current != self.branch:
                has_commits = self._run_git("rev-parse", "--verify", "HEAD", check=False).returncode == 0
                if has_commits:
                    has_local = self._run_git("show-ref", "--verify", f"refs/heads/{self.branch}", check=False).returncode == 0
                    self._run_git("checkout", self.branch if has_local else "-b", *([] if has_local else [self.branch]))
                else:
                    self._run_git("checkout", "-B", self.branch)

    def sync_pull(self) -> None:
        with self._cache_lock():
            self._sync_pull_locked()

    def _sync_pull_locked(self) -> None:
        self.ensure_repo()
        if self._remote_has_branch():
            self._run_git("clean", "-fd", check=False)
            reb = self._run_git("pull", "--rebase", "origin", self.branch, check=False)
            if reb.returncode != 0:
                self._run_git("rebase", "--abort", check=False)
                raise GitError(f"git pull --rebase origin {self.branch} failed: {reb.stderr.strip() or reb.stdout.strip()}")

    def ensure_base_files(self) -> list[str]:
        root = self.docs_root
        root.mkdir(parents=True, exist_ok=True)
        (root / "handoffs").mkdir(exist_ok=True)

        defaults = {
            "README.md": "# Team Shared Memory\n\nManaged by **AI-KIT** (`team-memory-mcp`).\n",
            "decisions.md": (
                "# Architecture Decision Log (ADR)\n\n"
                "## Indice\n\n"
                "| ID | Data | Autore | Stato | Titolo |\n"
                "|---|---|---|---|---|\n\n"
                "---\n"
            ),
            "lessons.md": "# Lessons Learned & Known Workarounds\n\n## Voci registrate\n",
            "architecture.md": "# Architecture Overview\n\n## 1. Contesto e Obiettivo\n\n## 2. Componenti Principali\n",
            "runbook.md": "# Operations Runbook\n\n## 1. Build & Test\n",
            "glossary.md": "# Domain Glossary\n\n| Termine | Definizione | Alias / Note |\n|---|---|---|\n",
            "security.md": "# Security & Compliance Guidelines\n\n## 1. Gestione Segreti\n",
            "handoffs/README.md": "# Team Handoffs\n\nPer-author/per-task handoff records (`YYYY-MM-DD-<author>-<topic>.md`).\n",
        }
        created: list[str] = []
        for rel, content in defaults.items():
            p = root / rel
            if not p.exists():
                p.write_text(content, encoding="utf-8")
                created.append(str(p.relative_to(self.cache_dir)).replace("\\", "/"))
        return created

    def _scan_paths_for_secrets(self, rel_paths: list[str]) -> list[dict[str, Any]]:
        for cand in (
            Path(__file__).resolve().parent.parent / "harnkit" / "resources",
            Path.home() / ".agents" / "skills" / "harnkit" / "resources",
            Path(__file__).resolve().parent.parent / "ai-kit" / "resources",
            Path.home() / ".agents" / "skills" / "ai-kit" / "resources",
        ):
            if (cand / "secret_guard.py").is_file():
                if str(cand) not in sys.path:
                    sys.path.insert(0, str(cand))
                import secret_guard  # noqa: WPS433

                return secret_guard.scan_paths([self.cache_dir / p for p in rel_paths])
        # Minimal fallback if secret_guard.py is not installed alongside server.py
        pats = [
            ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
            ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}\b")),
            ("gitlab_pat", re.compile(r"\bglpat-[A-Za-z0-9\-_]{20,}\b")),
            ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
            ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
            ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b")),
            ("stripe_live_key", re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b")),
            ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{24,}\b")),
            ("db_connection_uri", re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss)://[^/\s:@]+:[^/\s@]+@[^\s]+")),
            ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-_\.=]{20,}\b")),
        ]
        findings: list[dict[str, Any]] = []
        for rp in rel_paths:
            f = self.cache_dir / rp
            if f.is_file():
                txt = f.read_text(encoding="utf-8", errors="replace")
                for kind, pat in pats:
                    if pat.search(txt):
                        findings.append({"source": rp, "kind": kind})
        return findings

    @contextlib.contextmanager
    def _cache_lock(self, timeout: float = 15.0):
        """Best-effort cross-OS advisory lock on the shared MCP Git cache."""
        lock_path = self.cache_dir.parent / f".{self.cache_dir.name}.lock"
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
                    time.sleep(0.05)
            if not locked:
                raise GitError("Timed out acquiring MCP cache lock")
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

    def commit_and_push(self, rel_paths: list[str], message: str) -> str:
        """Stage paths, block secrets, commit, and push with lock, rebase, and PR/conflict fallback."""
        with self._cache_lock():
            return self._commit_and_push_locked(rel_paths, message)

    def _commit_and_push_locked(self, rel_paths: list[str], message: str) -> str:
        findings = self._scan_paths_for_secrets(rel_paths)
        if findings:
            for rp in rel_paths:
                tracked = self._run_git("ls-files", "--error-unmatch", "--", rp, check=False).returncode == 0
                if tracked:
                    self._run_git("checkout", "--", rp, check=False)
                else:
                    fp = self.cache_dir / rp
                    if fp.is_file() or fp.is_symlink():
                        fp.unlink(missing_ok=True)
            kinds = ", ".join(sorted({str(f.get("kind", "secret")) for f in findings}))
            raise GitError(f"Secret/PII detected ({kinds}) in team-memory payload; commit/push blocked.")

        add_res = self._run_git("add", "--", *rel_paths, check=False)
        if add_res.returncode != 0:
            err_detail = add_res.stderr.strip() or add_res.stdout.strip()
            if "ignored by one of your .gitignore" in err_detail:
                if self.branch not in ("main", "master"):
                    # Dedicated team-memory branch may inherit .gitignore (e.g. docs/) from main
                    self._run_git("add", "-f", "--", *rel_paths)
                else:
                    raise GitError(
                        f"git add failed: path(s) ignored by .gitignore on branch '{self.branch}'. "
                        f"Use a dedicated branch (e.g. --team-branch team-memory), another --team-subdir, "
                        f"or unignore the path in .gitignore. Details: {err_detail}"
                    )
            else:
                raise GitError(f"git add failed ({add_res.returncode}): {err_detail}")
        status = self._run_git("diff", "--cached", "--name-only").stdout.strip()
        if not status:
            return "no_changes"

        self._run_git("commit", "-m", message)

        for attempt in range(3):
            push = self._run_git("push", "-u", "origin", self.branch, check=False)
            if push.returncode == 0:
                sha = self._run_git("rev-parse", "--short", "HEAD").stdout.strip()
                return sha
            err_low = (push.stderr + "\n" + push.stdout).lower()
            if any(tok in err_low for tok in ("protected branch", "gh006", "repository rule violations", "push declined")):
                pr_branch = f"{self.branch}-pr-{slugify(self.resolve_author(), 12)}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
                self._run_git("checkout", "-b", pr_branch)
                self._run_git("push", "-u", "origin", pr_branch)
                self._run_git("checkout", self.branch)
                self._run_git("reset", "--hard", f"origin/{self.branch}")
                return f"pr_branch:{pr_branch}"
            if attempt < 2 and self._remote_has_branch():
                time.sleep(0.5 * (2 ** attempt))
                reb = self._run_git("pull", "--rebase", "origin", self.branch, check=False)
                if reb.returncode != 0:
                    self._run_git("rebase", "--abort", check=False)
                    fallback = f"{self.branch}-conflict-{slugify(self.resolve_author(), 12)}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
                    self._run_git("checkout", "-b", fallback)
                    self._run_git("push", "-u", "origin", fallback)
                    self._run_git("checkout", self.branch)
                    self._run_git("reset", "--hard", f"origin/{self.branch}")
                    return f"conflict_branch:{fallback}"
            else:
                raise GitError(f"git push failed: {push.stderr.strip() or push.stdout.strip()}")
        raise GitError("git push failed after retries")

    # --- High-level structured operations ---

    def status(self) -> dict[str, Any]:
        self.sync_pull()
        self.ensure_base_files()
        root = self.docs_root
        decisions_text = (root / "decisions.md").read_text(encoding="utf-8", errors="replace")
        lessons_text = (root / "lessons.md").read_text(encoding="utf-8", errors="replace")
        handoffs = [p.name for p in sorted((root / "handoffs").glob("*.md")) if p.name != "README.md"]
        log_res = self._run_git("log", "--oneline", "-5", check=False)
        commits = log_res.stdout.strip().splitlines() if log_res.returncode == 0 else []
        return {
            "git_url": self.git_url,
            "branch": self.branch,
            "cache_dir": str(self.cache_dir),
            "author": self.resolve_author(),
            "decisions_count": len(re.findall(r"^### ADR-\d+:", decisions_text, flags=re.MULTILINE)),
            "lessons_count": len(re.findall(r"^### \[\d{4}-\d{2}-\d{2}\]", lessons_text, flags=re.MULTILINE)),
            "handoffs_count": len(handoffs),
            "recent_handoffs": handoffs[-5:],
            "recent_commits": commits,
        }

    def recall(self, query: str = "", scope: str = "all", limit: int = 10) -> dict[str, Any]:
        self.sync_pull()
        self.ensure_base_files()
        root = self.docs_root
        q = query.strip().lower()

        target_files: list[Path] = []
        if scope in ("all", "decisions"):
            target_files.append(root / "decisions.md")
        if scope in ("all", "lessons"):
            target_files.append(root / "lessons.md")
        if scope in ("all", "handoffs"):
            handoffs = sorted((root / "handoffs").glob("*.md"), reverse=True)
            target_files.extend(p for p in handoffs if p.name != "README.md")
        if scope in ("all", "docs"):
            for name in ("architecture.md", "runbook.md", "glossary.md", "security.md"):
                p = root / name
                if p.exists():
                    target_files.append(p)

        limit = max(1, min(30, int(limit or 10)))
        matches: list[dict[str, str]] = []
        for path in target_files:
            if not path.exists():
                continue
            rel = str(path.relative_to(root)).replace("\\", "/")
            text = path.read_text(encoding="utf-8", errors="replace")
            if not q:
                snippet = text.strip()[:1200]
                if snippet:
                    matches.append({"file": rel, "snippet": snippet})
            else:
                # Split by level-3 or level-2 sections when possible for clean snippets
                sections = re.split(r"(?=^#{2,3} )", text, flags=re.MULTILINE)
                for sec in sections:
                    if q in sec.lower():
                        matches.append({"file": rel, "snippet": sec.strip()[:1200]})
                        if len(matches) >= limit:
                            break
            if len(matches) >= limit:
                break

        return {
            "query": query,
            "scope": scope,
            "count": len(matches),
            "results": matches[:limit],
        }

    def record_decision(
        self,
        title: str,
        context: str,
        decision: str,
        alternatives: str,
        consequences: str,
        status: str = "Accepted",
        author: str | None = None,
    ) -> dict[str, Any]:
        self.sync_pull()
        created = self.ensure_base_files()
        root = self.docs_root
        dec_file = root / "decisions.md"
        text = dec_file.read_text(encoding="utf-8", errors="replace")

        existing_nums = [int(m) for m in re.findall(r"ADR-(\d{4})", text)]
        next_num = max(existing_nums, default=0) + 1
        adr_id = f"ADR-{next_num:04d}"
        date_s = today_str()
        auth = redact_secrets(author or self.resolve_author())

        safe_title = redact_secrets(title.strip())
        index_row = f"| {adr_id} | {date_s} | {auth} | {status} | {safe_title} |"
        entry = (
            f"\n### {adr_id}: {safe_title}\n"
            f'<!-- ai-kit:author="{auth}" updated="{date_s}" -->\n'
            f"- **Data**: {date_s}\n"
            f"- **Autore**: {auth}\n"
            f"- **Stato**: {status}\n"
            f"- **Contesto**: {redact_secrets(context.strip())}\n"
            f"- **Decisione**: {redact_secrets(decision.strip())}\n"
            f"- **Alternative scartate**: {redact_secrets(alternatives.strip())}\n"
            f"- **Conseguenze**: {redact_secrets(consequences.strip())}\n"
        )

        # Insert index row right before the first horizontal rule '---'
        if "\n---\n" in text:
            head, tail = text.split("\n---\n", 1)
            text = head.rstrip() + "\n" + index_row + "\n\n---\n" + tail
        else:
            text = text.rstrip() + "\n" + index_row + "\n"
        text = text.rstrip() + "\n" + entry

        conflicts = self._detect_section_conflicts(f"{safe_title} {decision}", dec_file)
        dec_file.write_text(text, encoding="utf-8")
        rel = str(dec_file.relative_to(self.cache_dir)).replace("\\", "/")
        sha = self.commit_and_push(list(dict.fromkeys([*created, rel])), f"docs(adr): add {adr_id} - {safe_title[:60]}")
        res: dict[str, Any] = {"id": adr_id, "file": rel, "commit": sha}
        if conflicts:
            res["conflicts"] = conflicts
        return res

    def record_lesson(
        self,
        title: str,
        area: str,
        symptom: str,
        root_cause: str,
        workaround: str,
        author: str | None = None,
    ) -> dict[str, Any]:
        self.sync_pull()
        created = self.ensure_base_files()
        root = self.docs_root
        les_file = root / "lessons.md"
        text = les_file.read_text(encoding="utf-8", errors="replace")

        date_s = today_str()
        auth = redact_secrets(author or self.resolve_author())
        safe_title = redact_secrets(title.strip())
        entry = (
            f"\n### [{date_s}] {safe_title}\n"
            f'<!-- ai-kit:author="{auth}" updated="{date_s}" -->\n'
            f"- **Autore**: {auth}\n"
            f"- **Area**: {redact_secrets(area.strip())}\n"
            f"- **Sintomo**: {redact_secrets(symptom.strip())}\n"
            f"- **Causa radice**: {redact_secrets(root_cause.strip())}\n"
            f"- **Soluzione / Workaround**: {redact_secrets(workaround.strip())}\n"
        )
        conflicts = self._detect_section_conflicts(f"{safe_title} {workaround}", les_file)
        les_file.write_text(text.rstrip() + "\n" + entry, encoding="utf-8")
        rel = str(les_file.relative_to(self.cache_dir)).replace("\\", "/")
        sha = self.commit_and_push(list(dict.fromkeys([*created, rel])), f"docs(lesson): {safe_title[:60]}")
        res: dict[str, Any] = {"title": safe_title, "file": rel, "commit": sha}
        if conflicts:
            res["conflicts"] = conflicts
        return res

    @staticmethod
    def _detect_section_conflicts(candidate: str, md_path: Path) -> list[dict[str, Any]]:
        """Detect opposing values or polarity against existing sections in decisions/lessons."""
        if not md_path.is_file():
            return []
        import difflib
        raw = md_path.read_text(encoding="utf-8", errors="replace")
        blocks = re.split(r"(?m)^###\s+", raw)
        cand_low = candidate.lower()
        cand_words = {w for w in re.findall(r"\b\w{3,}\b", cand_low)}
        cand_vals = set(re.findall(r"\b(?:\d+(?:\.\d+)?|true|false|enabled|disabled|on|off)\b", cand_low))
        cand_neg = bool(set(re.findall(r"\b\w+\b", cand_low)) & {"never", "no", "not", "forbidden", "mai", "vietato", "non"})
        cand_pos = bool(set(re.findall(r"\b\w+\b", cand_low)) & {"always", "must", "required", "enabled", "sempre", "obbligatorio"})
        hits: list[dict[str, Any]] = []
        for blk in blocks[1:]:
            lines = blk.splitlines()
            first_line = lines[0].strip() if lines else ""
            # Filter out metadata lines so dates/authors don't dilute similarity or cause false numeric diffs
            content_lines = [
                ln for ln in lines
                if not ln.strip().startswith(("<!--", "- **Data**:", "- **Autore**:", "- **Stato**:", "- **Alternative"))
            ]
            blk_low = "\n".join(content_lines).lower()
            blk_words = {w for w in re.findall(r"\b\w{3,}\b", blk_low)}
            overlap = len(cand_words & blk_words) / max(1, min(len(cand_words), len(blk_words)))
            ratio = max(difflib.SequenceMatcher(None, cand_low, blk_low).ratio(), overlap)
            if ratio < 0.35:
                continue
            blk_vals = set(re.findall(r"\b(?:\d+(?:\.\d+)?|true|false|enabled|disabled|on|off)\b", blk_low))
            blk_neg = bool(set(re.findall(r"\b\w+\b", blk_low)) & {"never", "no", "not", "forbidden", "mai", "vietato", "non"})
            blk_pos = bool(set(re.findall(r"\b\w+\b", blk_low)) & {"always", "must", "required", "enabled", "sempre", "obbligatorio"})
            if (cand_vals and blk_vals and cand_vals != blk_vals) or (cand_neg and blk_pos and not blk_neg) or (blk_neg and cand_pos and not cand_neg):
                hits.append({"existing": first_line, "similarity": round(ratio, 3)})
        return hits

    def publish_handoff(
        self,
        title: str,
        completed: list[str],
        decisions: list[str] | None = None,
        open_threads: list[str] | None = None,
        next_actions: list[str] | None = None,
        branch_or_pr: str = "",
        author: str | None = None,
    ) -> dict[str, Any]:
        self.sync_pull()
        created = self.ensure_base_files()
        root = self.docs_root
        handoffs_dir = root / "handoffs"
        handoffs_dir.mkdir(exist_ok=True)

        date_s = today_str()
        auth = redact_secrets(author or self.resolve_author())
        base_name = f"{date_s}-{slugify(auth, 20)}-{slugify(title, 35)}"
        target = handoffs_dir / f"{base_name}.md"
        idx = 2
        while target.exists():
            target = handoffs_dir / f"{base_name}-{idx}.md"
            idx += 1

        def fmt_bullets(items: list[str] | None, empty_msg: str) -> str:
            if not items:
                return f"- {empty_msg}"
            return "\n".join(f"- {redact_secrets(str(i).strip())}" for i in items if str(i).strip())

        def fmt_numbered(items: list[str] | None, empty_msg: str) -> str:
            if not items:
                return f"1. {empty_msg}"
            return "\n".join(f"{n}. {redact_secrets(str(i).strip())}" for n, i in enumerate(items, 1) if str(i).strip())

        safe_title = redact_secrets(title.strip())
        content = (
            f"# Handoff: {safe_title}\n"
            f"- **Data**: {date_s}\n"
            f"- **Autore**: {auth}\n"
            f"- **Branch / PR**: {redact_secrets(branch_or_pr.strip() or 'N/A')}\n\n"
            f"## Cosa è stato completato\n"
            f"{fmt_bullets(completed, 'Nessuna voce')}\n\n"
            f"## Decisioni / Riferimenti\n"
            f"{fmt_bullets(decisions, 'Nessuna')}\n\n"
            f"## Problemi aperti / Rischi\n"
            f"{fmt_bullets(open_threads, 'Nessuno')}\n\n"
            f"## Prossimi passi consigliati\n"
            f"{fmt_numbered(next_actions, 'Nessuno')}\n"
        )
        target.write_text(content, encoding="utf-8")
        rel = str(target.relative_to(self.cache_dir)).replace("\\", "/")
        sha = self.commit_and_push(list(dict.fromkeys([*created, rel])), f"docs(handoff): {safe_title[:60]}")
        return {"file": rel, "commit": sha}

    def sync_to_project_docs(self, project_path: str, dry_run: bool = False) -> dict[str, Any]:
        self.sync_pull()
        self.ensure_base_files()
        proj = Path(project_path).resolve()
        if not proj.is_dir():
            raise ValueError(f"Project path does not exist: {project_path}")

        target_docs = proj / "docs"
        if not dry_run:
            target_docs.mkdir(exist_ok=True)
        root = self.docs_root
        root_res = root.resolve()
        target_res = target_docs.resolve()

        synced: list[str] = []
        sync_files = ["decisions.md", "lessons.md", "architecture.md", "runbook.md", "glossary.md", "security.md"]
        for name in sync_files:
            src = root / name
            if src.exists() and not src.is_symlink():
                try:
                    if not src.resolve().is_relative_to(root_res):
                        continue
                except OSError:
                    continue
                dest = target_docs / name
                if dest.is_symlink():
                    continue
                src_text = src.read_text(encoding="utf-8", errors="replace")
                dest_text = dest.read_text(encoding="utf-8", errors="replace") if dest.exists() else None
                if src_text != dest_text:
                    if not dry_run:
                        dest.write_text(src_text, encoding="utf-8", newline="\n")
                    synced.append(f"docs/{name}")

        handoffs_src = root / "handoffs"
        if handoffs_src.exists() and not handoffs_src.is_symlink():
            handoffs_dest = target_docs / "handoffs"
            if not dry_run:
                handoffs_dest.mkdir(exist_ok=True)
            for src in sorted(handoffs_src.glob("*.md")):
                if src.is_symlink():
                    continue
                try:
                    if not src.resolve().is_relative_to(root_res):
                        continue
                except OSError:
                    continue
                dest = handoffs_dest / src.name
                if dest.is_symlink():
                    continue
                try:
                    if not dest.resolve().is_relative_to(target_res):
                        continue
                except OSError:
                    continue
                src_text = src.read_text(encoding="utf-8", errors="replace")
                dest_text = dest.read_text(encoding="utf-8", errors="replace") if dest.exists() else None
                if src_text != dest_text:
                    if not dry_run:
                        dest.write_text(src_text, encoding="utf-8", newline="\n")
                    synced.append(f"docs/handoffs/{src.name}")

        return {"project": str(proj), "dry_run": dry_run, "synced_files": synced}


# --- MCP Tool Definitions ---

TOOLS = [
    {
        "name": "team_memory_status",
        "description": "Check live Git team memory connection, branch, recent commits, and counts of decisions, lessons, and handoffs.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "team_recall",
        "description": "Pull latest team memory from Git and search across decisions, lessons, handoffs, and enterprise docs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keyword or phrase to search (empty returns recent overview)."},
                "scope": {
                    "type": "string",
                    "enum": ["all", "decisions", "lessons", "handoffs", "docs"],
                    "default": "all",
                },
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 30},
            },
        },
    },
    {
        "name": "team_record_decision",
        "description": "Record a structured Architecture Decision (ADR) in decisions.md and push live to the team Git repo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "context": {"type": "string"},
                "decision": {"type": "string"},
                "alternatives": {"type": "string"},
                "consequences": {"type": "string"},
                "status": {"type": "string", "default": "Accepted"},
                "author": {"type": "string"},
            },
            "required": ["title", "context", "decision", "alternatives", "consequences"],
        },
    },
    {
        "name": "team_record_lesson",
        "description": "Record a structured lesson learned / workaround in lessons.md and push live to the team Git repo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "area": {"type": "string"},
                "symptom": {"type": "string"},
                "root_cause": {"type": "string"},
                "workaround": {"type": "string"},
                "author": {"type": "string"},
            },
            "required": ["title", "area", "symptom", "root_cause", "workaround"],
        },
    },
    {
        "name": "team_publish_handoff",
        "description": "Publish a conflict-free per-author handoff markdown file in handoffs/ and push live to the team Git repo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "completed": {"type": "array", "items": {"type": "string"}},
                "decisions": {"type": "array", "items": {"type": "string"}},
                "open_threads": {"type": "array", "items": {"type": "string"}},
                "next_actions": {"type": "array", "items": {"type": "string"}},
                "branch_or_pr": {"type": "string"},
                "author": {"type": "string"},
            },
            "required": ["title", "completed"],
        },
    },
    {
        "name": "team_sync_to_project_docs",
        "description": "Sync structured docs and handoffs from the live Git team memory into a local project's docs/ folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["project_path"],
        },
    },
]


class MCPServer:
    """Minimal JSON-RPC 2.0 MCP server over stdio."""

    def __init__(self, backend_factory) -> None:
        self.backend_factory = backend_factory

    @staticmethod
    def _negotiate_protocol(params: dict[str, Any], default: str = PROTOCOL_VERSION) -> str:
        raw_meta = params.get("_meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        requested = params.get("protocolVersion") or meta.get("protocolVersion") or ""
        if requested in SUPPORTED_PROTOCOLS:
            return str(requested)
        return default

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(req, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Invalid params"}}
        raw_meta = params.get("_meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}

        # Notifications have no id and require no response
        if "id" not in req:
            return None

        if method == "server/discover":
            nego = self._negotiate_protocol(params, default=SUPPORTED_PROTOCOLS[0])
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": nego,
                    "protocolVersions": list(SUPPORTED_PROTOCOLS),
                    "stateless": True,
                    "capabilities": {"tools": {"listChanged": False, "caching": True}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "initialize":
            client_proto = self._negotiate_protocol(params, default=PROTOCOL_VERSION)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": client_proto,
                    "capabilities": {"tools": {"listChanged": False, "caching": True}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            res: dict[str, Any] = {"tools": TOOLS, "ttlMs": 300000}
            if meta.get("protocolVersion"):
                res["_meta"] = {"protocolVersion": self._negotiate_protocol(params)}
            return {"jsonrpc": "2.0", "id": req_id, "result": res}

        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or not name:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Invalid tool name"}}
            args = params.get("arguments") or {}
            try:
                result = self._dispatch_tool(name, args)
                res_obj: dict[str, Any] = {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}],
                    "isError": False,
                }
                if meta.get("protocolVersion"):
                    res_obj["_meta"] = {"protocolVersion": self._negotiate_protocol(params)}
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": res_obj,
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        backend: GitMemoryBackend = self.backend_factory()
        if name == "team_memory_status":
            return backend.status()
        if name == "team_recall":
            return backend.recall(
                query=args.get("query", ""),
                scope=args.get("scope", "all"),
                limit=int(args.get("limit", 10)),
            )
        if name == "team_record_decision":
            return backend.record_decision(
                title=args["title"],
                context=args["context"],
                decision=args["decision"],
                alternatives=args["alternatives"],
                consequences=args["consequences"],
                status=args.get("status", "Accepted"),
                author=args.get("author"),
            )
        if name == "team_record_lesson":
            return backend.record_lesson(
                title=args["title"],
                area=args["area"],
                symptom=args["symptom"],
                root_cause=args["root_cause"],
                workaround=args["workaround"],
                author=args.get("author"),
            )
        if name == "team_publish_handoff":
            return backend.publish_handoff(
                title=args["title"],
                completed=args["completed"],
                decisions=args.get("decisions"),
                open_threads=args.get("open_threads"),
                next_actions=args.get("next_actions"),
                branch_or_pr=args.get("branch_or_pr", ""),
                author=args.get("author"),
            )
        if name == "team_sync_to_project_docs":
            return backend.sync_to_project_docs(
                project_path=args["project_path"],
                dry_run=bool(args.get("dry_run", False)),
            )
        raise ValueError(f"Unknown tool: {name}")

    def serve_stdio(self) -> int:
        _ensure_utf8_stdio()
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err_resp) + "\n")
                sys.stdout.flush()
                continue

            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return 0


def run_selftest() -> int:
    """End-to-end selftest using a temporary bare Git repository."""
    with tempfile.TemporaryDirectory(prefix="ai-kit-mcp-test-") as tmp:
        tmp_path = Path(tmp)
        bare_repo = tmp_path / "remote-memory.git"
        cache_dir = tmp_path / "cache"
        proj_dir = tmp_path / "sample-project"
        proj_dir.mkdir()

        subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True, capture_output=True)

        backend = GitMemoryBackend(
            git_url=str(bare_repo),
            branch="team-memory",
            cache_dir=str(cache_dir),
            author="selftest-bot",
        )
        server = MCPServer(lambda: backend)

        init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init_resp and init_resp["result"]["serverInfo"]["name"] == "ai-kit-team-memory"

        list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert list_resp and len(list_resp["result"]["tools"]) == 6

        dec = server.handle_request({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "team_record_decision",
                "arguments": {
                    "title": "Use Git-backed MCP for live team memory",
                    "context": "Team needs shared structured docs without merge conflicts.",
                    "decision": "Use dedicated Git repo/branch via team-memory-mcp.",
                    "alternatives": "Commit local ltm/store/*.jsonl directly.",
                    "consequences": "Zero merge conflicts and live recall.",
                },
            },
        })
        assert dec and not dec["result"]["isError"], dec

        les = server.handle_request({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "team_record_lesson",
                "arguments": {
                    "title": "Redact tokens before Git push",
                    "area": "security",
                    "symptom": ("ghp_" + "1234567890" * 3) + " leaked in note",
                    "root_cause": "Unfiltered text written to docs.",
                    "workaround": "Run redact_secrets before write.",
                },
            },
        })
        assert les and not les["result"]["isError"], les

        ho = server.handle_request({
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "team_publish_handoff",
                "arguments": {
                    "title": "AI-KIT initial setup",
                    "completed": ["Added enterprise docs", "Built MCP server"],
                    "next_actions": ["Configure team repo URL"],
                },
            },
        })
        assert ho and not ho["result"]["isError"], ho

        rec = server.handle_request({
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "team_recall", "arguments": {"query": "Git-backed"}},
        })
        assert rec is not None
        rec_payload = json.loads(rec["result"]["content"][0]["text"])
        assert rec_payload["count"] >= 1

        sync = server.handle_request({
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "team_sync_to_project_docs", "arguments": {"project_path": str(proj_dir)}},
        })
        assert sync is not None
        sync_payload = json.loads(sync["result"]["content"][0]["text"])
        assert "docs/decisions.md" in sync_payload["synced_files"]
        assert "[REDACTED]" in (proj_dir / "docs" / "lessons.md").read_text(encoding="utf-8")

        # Verify dedicated branch handles .gitignore ignoring subdir (e.g. docs/)
        (backend.cache_dir / ".gitignore").write_text("docs/\n", encoding="utf-8")
        backend._run_git("add", ".gitignore")
        backend._run_git("commit", "-m", "chore: ignore docs on branch")
        backend._run_git("push", "origin", "team-memory")
        dec_ignored = server.handle_request({
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "team_record_decision",
                "arguments": {
                    "title": "Force-add on dedicated team-memory branch",
                    "context": "Target repo ignores docs/ in .gitignore.",
                    "decision": "Use git add -f when branch is not main/master.",
                    "alternatives": "Require manual --team-subdir change.",
                    "consequences": "Works out-of-the-box with --team-subdir docs.",
                },
            },
        })
        assert dec_ignored and not dec_ignored["result"]["isError"], dec_ignored

        print(json.dumps({
            "selftest": "passed",
            "tools": len(list_resp["result"]["tools"]),
            "synced_files": sync_payload["synced_files"],
        }, indent=2))
    return 0


def build_backend_from_env(args: argparse.Namespace) -> GitMemoryBackend:
    return GitMemoryBackend(
        git_url=args.git_url or os.environ.get("TEAM_MEMORY_GIT_URL", ""),
        branch=args.branch or os.environ.get("TEAM_MEMORY_BRANCH", "main"),
        cache_dir=args.cache_dir or os.environ.get("TEAM_MEMORY_LOCAL_CACHE") or None,
        author=args.author or os.environ.get("TEAM_MEMORY_AUTHOR") or None,
        subdir=args.subdir or os.environ.get("TEAM_MEMORY_SUBDIR", ""),
    )


def _ensure_utf8_stdio() -> None:
    """Force UTF-8 on stdio streams so Windows cp1252 consoles never crash on Unicode."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        _reconf = getattr(stream, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8", errors="replace")


def main() -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="AI-KIT Team Memory MCP Server (Git-backed)")
    parser.add_argument("--git-url", help="Git repository URL or local path (overrides TEAM_MEMORY_GIT_URL)")
    parser.add_argument("--branch", help="Git branch (overrides TEAM_MEMORY_BRANCH, default: main)")
    parser.add_argument("--cache-dir", help="Local cache clone path (overrides TEAM_MEMORY_LOCAL_CACHE)")
    parser.add_argument("--author", help="Author name for records/commits (overrides TEAM_MEMORY_AUTHOR)")
    parser.add_argument("--subdir", help="Subdirectory inside memory repo (overrides TEAM_MEMORY_SUBDIR)")
    parser.add_argument("--selftest", action="store_true", help="Run end-to-end self-test with temporary bare Git repo")
    args = parser.parse_args()

    if args.selftest:
        return run_selftest()

    server = MCPServer(lambda: build_backend_from_env(args))
    return server.serve_stdio()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
