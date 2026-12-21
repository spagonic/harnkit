#!/usr/bin/env python3
"""self_update.py — Check for AI-KIT updates on GitHub and auto-update skills & projects.

Stdlib-only updater for HARNKIT (formerly AI-KIT; default repo: spagonic/harnkit, branch: main).
Works for public GitHub repos out of the box (or private repos with --token / GITHUB_TOKEN).

Examples:
  python3 ~/.agents/skills/ai-kit/scripts/self_update.py --check
  python3 ~/.agents/skills/ai-kit/scripts/self_update.py --apply
  python3 ~/.agents/skills/ai-kit/scripts/self_update.py --apply --scan-dir ~/projects   # or C:\\temp on Windows
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

DEFAULT_REPO = "spagonic/harnkit"
DEFAULT_BRANCH = "main"
RELEASE_FILE = ".installed-release.json"
PROJECTS_REGISTRY_ENV = "HARNKIT_PROJECTS_FILE"

UPGRADE_NOTES: list[dict[str, Any]] = [
    {
        "version": "1.0.1",
        "requires_wizard": True,
        "destructive": False,
        "summary": "Initial v1.0.1 release: backup_location (global/local), backup_web.py, team_web.py, secret_guard, cross-OS CLI.",
    },
    {
        "version": "1.0.2",
        "requires_wizard": False,
        "destructive": False,
        "summary": "NDJSON observability logging + Web UI, doctor storage telemetry, Secure by Design directive, English standardization, Linux/cross-OS fixes, versionless demo GIF.",
    },
    {
        "version": "1.0.3",
        "requires_wizard": False,
        "destructive": False,
        "summary": "Daily NDJSON log rotation + configurable 7d purge, auto Git hooks (ai-kit hooks), org policy sync (policy_url), 1-line installers (install.sh / install.ps1).",
    },
    {
        "version": "1.0.4",
        "requires_wizard": False,
        "destructive": False,
        "summary": "Single-pass `ai-kit update`: upgrade both global skills and workspace in one invocation.",
    },
    {
        "version": "1.0.5",
        "requires_wizard": False,
        "destructive": False,
        "summary": "Enterprise sticky collapsible filter sidebars + Project filter across all 4 Web UIs (observability, backup, ltm, team); isolated test logging.",
    },
]


def parse_local_version(skills_root: Path) -> str:
    for folder in ("harnkit", "ai-kit"):
        setup_py = skills_root / folder / "scripts" / "ai_kit_setup.py"
        if setup_py.is_file():
            text = setup_py.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'^AI_KIT_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
            if m:
                return m.group(1)
    return "0.0.0"


def read_installed_meta(skills_root: Path) -> dict[str, Any]:
    for folder in ("harnkit", "ai-kit"):
        meta_path = skills_root / folder / RELEASE_FILE
        if meta_path.is_file():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                pass
    return {}


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        orig_parsed = urllib.parse.urlparse(req.full_url)
        orig_local = orig_parsed.scheme == "http" and orig_parsed.hostname in ("127.0.0.1", "localhost")
        parsed = urllib.parse.urlparse(newurl)
        is_local = parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost") and orig_local
        if parsed.scheme != "https" and not is_local:
            raise urllib.error.HTTPError(newurl, code, f"Refusing insecure redirect to {newurl}", headers, fp)
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and (parsed.hostname or "").lower() not in {"github.com", "api.github.com", "raw.githubusercontent.com"}:
            new_req.remove_header("Authorization")
        return new_req


def http_get_bytes(url: str, token: str = "", timeout: int = 20, max_bytes: int = 50 * 1024 * 1024, extra_headers: dict[str, str] | None = None) -> bytes:
    parsed = urllib.parse.urlparse(url)
    is_local_http = parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")
    if parsed.scheme != "https" and not is_local_http:
        raise ValueError(f"Refusing non-HTTPS URL: {url}")
    headers = {"User-Agent": "ai-kit-updater/1.0", **(extra_headers or {})}
    if token and (parsed.hostname or "").lower() in {"github.com", "api.github.com", "raw.githubusercontent.com"}:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 — scheme validated above
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    with opener.open(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise RuntimeError(f"Response exceeds {max_bytes} byte limit")
        return data


def fetch_remote_info(
    repo: str,
    branch: str,
    token: str = "",
    base_url: str = "",
) -> dict[str, Any]:
    if base_url:
        raw_setup_url = f"{base_url.rstrip('/')}/harnkit/scripts/ai_kit_setup.py"
        zip_url = f"{base_url.rstrip('/')}/dist/harnkit.zip"
        meta_url = f"{base_url.rstrip('/')}/release.json"
        remote_sha = ""
        try:
            meta = json.loads(http_get_bytes(meta_url, token).decode("utf-8"))
            remote_sha = str(meta.get("sha", ""))
        except Exception:
            pass
    else:
        api_url = f"https://api.github.com/repos/{repo}/commits/{branch}"
        remote_sha = ""
        try:
            commit_data = json.loads(http_get_bytes(api_url, token).decode("utf-8"))
            remote_sha = str(commit_data.get("sha", ""))[:12]
        except Exception:
            pass
        ref = remote_sha or branch
        raw_setup_url = f"https://raw.githubusercontent.com/{repo}/{ref}/harnkit/scripts/ai_kit_setup.py"
        zip_url = f"https://github.com/{repo}/raw/{ref}/dist/harnkit.zip"

    setup_text = http_get_bytes(raw_setup_url, token).decode("utf-8", errors="replace")
    m = re.search(r'^AI_KIT_VERSION\s*=\s*"([^"]+)"', setup_text, re.MULTILINE)
    remote_version = m.group(1) if m else "unknown"
    return {
        "repo": repo,
        "branch": branch,
        "remote_version": remote_version,
        "remote_sha": remote_sha,
        "zip_url": zip_url,
    }


def version_tuple(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", v)]
    return tuple(nums) if nums else (0,)


def pending_upgrades(from_version: str | None, to_version: str) -> dict[str, Any]:
    if not to_version or to_version == "unknown":
        return {"notes": [], "requires_wizard": False, "destructive": False}
    from_t = version_tuple(from_version or "0.0.0")
    to_t = version_tuple(to_version)
    notes = [
        n for n in UPGRADE_NOTES
        if from_t < version_tuple(n["version"]) <= to_t
    ]
    return {
        "notes": notes,
        "requires_wizard": any(bool(n.get("requires_wizard")) for n in notes),
        "destructive": any(bool(n.get("destructive")) for n in notes),
    }


def _find_project_cfg(project: Path) -> Path | None:
    for rel in (".harnkit/config.json", ".ai-kit.json"):
        p = project / rel
        if p.is_file():
            return p
    return None


def read_workspace_version(project: Path) -> str | None:
    cfg_path = _find_project_cfg(project)
    if cfg_path:
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(data, dict):
                return "0.0.0"
            ver = data.get("ai_kit_version")
            return str(ver) if ver else "0.0.0"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return "0.0.0"
    return None


def workspace_status(project: Path, global_version: str) -> dict[str, Any]:
    resolved = project.expanduser().resolve()
    ws_ver = read_workspace_version(resolved)
    if ws_ver is None:
        return {
            "project": str(resolved),
            "workspace_version": None,
            "global_version": global_version,
            "status": "uninitialized",
            "requires_wizard": True,
            "destructive": False,
            "pending_notes": [],
        }
    outdated = version_tuple(ws_ver) < version_tuple(global_version)
    pending = pending_upgrades(ws_ver, global_version) if outdated else {"notes": [], "requires_wizard": False, "destructive": False}
    status = ("outdated-wizard" if pending["requires_wizard"] else "outdated-safe") if outdated else "up-to-date"
    return {
        "project": str(resolved),
        "workspace_version": ws_ver,
        "global_version": global_version,
        "status": status,
        "requires_wizard": pending["requires_wizard"],
        "destructive": pending["destructive"],
        "pending_notes": pending["notes"],
    }


def _registry_path() -> Path:
    override = os.environ.get(PROJECTS_REGISTRY_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".harnkit-projects.json"


def _write_registry(paths: list[Path]) -> None:
    reg_path = _registry_path()
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "projects": sorted({str(p.resolve()) for p in paths}),
        "updated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    fd, tmp_name = tempfile.mkstemp(dir=str(reg_path.parent), prefix=f".{reg_path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(payload, indent=2) + "\n")
        os.replace(tmp, reg_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _load_project_registry_safe() -> tuple[list[Path], list[str], bool]:
    """Return (valid_projects, pruned_missing_paths, ok). ok=False if file exists but is unreadable/corrupt."""
    reg_path = _registry_path()
    if not reg_path.is_file():
        return [], [], True
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return [], [], False
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return [], [], False
    raw_list = data.get("projects", [])
    if not isinstance(raw_list, list):
        return [], [], False
    valid: list[Path] = []
    seen: set[str] = set()
    pruned: list[str] = []
    for raw in raw_list:
        if not isinstance(raw, str) or not raw.strip():
            continue
        p = Path(raw).expanduser()
        try:
            resolved = p.resolve()
        except Exception:
            pruned.append(raw)
            continue
        key = str(resolved)
        if key in seen:
            continue
        if resolved.is_dir() and _find_project_cfg(resolved) is not None:
            seen.add(key)
            valid.append(resolved)
        else:
            pruned.append(key)
    if pruned:
        _write_registry(valid)
    return valid, pruned, True


def load_project_registry() -> tuple[list[Path], list[str]]:
    """Return (valid_projects, pruned_missing_paths) and auto-prune deleted projects."""
    valid, pruned, _ = _load_project_registry_safe()
    return valid, pruned


def register_project(project: Path | None) -> bool:
    """Record a project in ~/.harnkit-projects.json if it has .harnkit/config.json or .ai-kit.json."""
    if project is None:
        return False
    try:
        resolved = project.expanduser().resolve()
    except Exception:
        return False
    if not (resolved.is_dir() and _find_project_cfg(resolved) is not None):
        return False
    valid, _, ok = _load_project_registry_safe()
    if not ok:
        return False
    if resolved not in valid:
        valid.append(resolved)
        _write_registry(valid)
        return True
    return False


def discover_projects(
    projects: list[Path],
    scan_dir: Path | None,
    use_registry: bool = False,
) -> list[Path]:
    targets: list[Path] = []
    for p in projects:
        if p.expanduser().is_dir():
            rp = p.expanduser().resolve()
            if rp not in targets:
                targets.append(rp)
    if use_registry:
        reg_projects, _ = load_project_registry()
        for rp in reg_projects:
            if rp not in targets:
                targets.append(rp)
    if scan_dir and scan_dir.expanduser().is_dir():
        resolved_scan = scan_dir.expanduser().resolve()
        if _find_project_cfg(resolved_scan) is not None and resolved_scan not in targets:
            targets.append(resolved_scan)
        for child in sorted(resolved_scan.iterdir(), key=lambda x: x.name.lower()):
            if child.is_dir() and _find_project_cfg(child) is not None and child not in targets:
                targets.append(child)
    return targets


def _write_release_meta(skills_root: Path, updates: dict[str, Any]) -> None:
    meta_path = skills_root / "harnkit" / RELEASE_FILE
    if not meta_path.parent.is_dir():
        return
    meta = read_installed_meta(skills_root)
    meta.update(updates)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def check_for_updates(
    skills_root: Path,
    repo: str,
    branch: str,
    token: str = "",
    base_url: str = "",
    ttl_hours: float = 0.0,
    project: Path | None = None,
) -> dict[str, Any]:
    local_version = parse_local_version(skills_root)
    meta = read_installed_meta(skills_root)
    local_sha = str(meta.get("sha", ""))

    remote: dict[str, Any] | None = None
    remote_cached = False
    remote_error: str | None = None

    if ttl_hours > 0 and meta.get("last_checked_at") and isinstance(meta.get("last_remote"), dict):
        try:
            last_dt = dt.datetime.fromisoformat(str(meta["last_checked_at"]))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=dt.timezone.utc)
            age_h = (dt.datetime.now(dt.timezone.utc) - last_dt).total_seconds() / 3600.0
            cache_key = meta.get("last_remote_key") or {}
            same_source = (
                cache_key.get("repo") == repo
                and cache_key.get("branch") == branch
                and cache_key.get("base_url", "") == base_url
            ) if isinstance(cache_key, dict) and cache_key else True
            if same_source and 0 <= age_h < ttl_hours:
                remote = dict(meta["last_remote"])
                remote_cached = True
        except (ValueError, TypeError):
            pass

    if remote is None:
        try:
            remote = fetch_remote_info(repo, branch, token=token, base_url=base_url)
            _write_release_meta(
                skills_root,
                {
                    "last_checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                    "last_remote": remote,
                    "last_remote_key": {"repo": repo, "branch": branch, "base_url": base_url},
                },
            )
        except Exception as exc:
            if ttl_hours > 0:
                remote_error = str(exc)
            else:
                raise

    if remote is not None:
        newer_ver = version_tuple(remote["remote_version"]) > version_tuple(local_version)
        same_or_newer = version_tuple(remote["remote_version"]) >= version_tuple(local_version)
        newer_sha = bool(same_or_newer and remote["remote_sha"] and local_sha and remote["remote_sha"] != local_sha)
        first_track = bool(remote["remote_sha"] and not local_sha and remote["remote_version"] == local_version)
        update_available = newer_ver or newer_sha
        remote_version = remote["remote_version"]
        remote_sha = remote["remote_sha"] or None
        zip_url = remote["zip_url"]
        pending_global = pending_upgrades(local_version, remote_version) if update_available else {"notes": [], "requires_wizard": False, "destructive": False}
    else:
        update_available = False
        first_track = False
        remote_version = None
        remote_sha = None
        zip_url = None
        pending_global = {"notes": [], "requires_wizard": False, "destructive": False}

    result: dict[str, Any] = {
        "skills_root": str(skills_root),
        "local_version": local_version,
        "local_sha": local_sha or None,
        "remote_version": remote_version,
        "remote_sha": remote_sha,
        "update_available": update_available,
        "sha_untracked_locally": first_track,
        "zip_url": zip_url,
        "remote_cached": remote_cached,
        "requires_wizard": pending_global["requires_wizard"],
        "destructive": pending_global["destructive"],
        "pending_notes": pending_global["notes"],
    }
    if remote_error:
        result["remote_error"] = remote_error
    if project is not None:
        ws = workspace_status(project, local_version)
        result["workspace"] = ws
        result["workspace_outdated"] = ws["status"] in ("outdated-safe", "outdated-wizard")
    return result


def backup_skills(skills_root: Path) -> str | None:
    targets = [skills_root / name for name in ("harnkit", "ai-kit", "caveman", "team-memory-mcp") if (skills_root / name).exists()]
    if not targets:
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest_base = Path.home() / ".ai-kit-backups" / f"skills-{stamp}"
    suffix = 2
    while dest_base.exists():
        dest_base = Path.home() / ".ai-kit-backups" / f"skills-{stamp}-{suffix}"
        suffix += 1
    dest_base.mkdir(parents=True, exist_ok=True)
    for src in targets:
        shutil.copytree(src, dest_base / src.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return str(dest_base)


def _spinner(label: str):
    try:
        from ui_progress import ProgressSpinner  # noqa: WPS433

        return ProgressSpinner(label)
    except Exception:
        class _Noop:
            def update(self, _lbl: str) -> None:
                pass

            def set_progress(self, _cur: int, _tot: int, _lbl: str | None = None) -> None:
                pass

            def finish(self, _msg: str = "") -> None:
                pass

            def __enter__(self) -> "_Noop":
                return self

            def __exit__(self, *_: Any) -> None:
                pass

        return _Noop()


def _pbar(cur: int, total: int) -> str:
    try:
        from ui_progress import progress_bar  # noqa: WPS433

        return progress_bar(cur, total)
    except Exception:
        return f"[{cur}/{total}]"


def apply_update(skills_root: Path, zip_url: str, remote_version: str, remote_sha: str, token: str = "") -> dict[str, Any]:
    with _spinner(f"Downloading HARNKIT v{remote_version}..."):
        raw_zip = http_get_bytes(zip_url, token=token, timeout=45)
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        max_files = 2000
        max_bytes = 100 * 1024 * 1024
        infos = zf.infolist()
        if len(infos) > max_files:
            raise RuntimeError(f"ZIP entry count exceeds limit ({len(infos)} > {max_files})")

        backup_dir = backup_skills(skills_root)
        prev_meta = read_installed_meta(skills_root)
        prev_version = parse_local_version(skills_root) or str(prev_meta.get("version") or "0.0.0")
        skills_root.mkdir(parents=True, exist_ok=True)

        # Stream-extract into unique staging temp inside skills_root, then swap folders atomically with rollback
        staging = Path(tempfile.mkdtemp(prefix=".harnkit-update-", dir=str(skills_root)))
        staging_resolved = staging.resolve()
        total_bytes = 0
        try:
            for member in infos:
                ext_mode = member.external_attr >> 16
                if stat.S_ISLNK(ext_mode):
                    continue
                rel_raw = member.filename.replace("\\", "/")
                rel = Path(rel_raw)
                if rel.is_absolute() or ".." in rel.parts or (len(rel_raw) >= 2 and rel_raw[1] == ":"):
                    continue
                target_out = (staging / rel).resolve()
                if not target_out.is_relative_to(staging_resolved):
                    continue
                if member.is_dir():
                    target_out.mkdir(parents=True, exist_ok=True)
                    continue
                target_out.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src_f, open(target_out, "wb") as dst_f:
                    while True:
                        chunk = src_f.read(65536)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > max_bytes:
                            raise RuntimeError("ZIP uncompressed size exceeds 100 MB safety limit")
                        dst_f.write(chunk)
                if os.name != "nt":
                    mode = (ext_mode & 0o755) or 0o644
                    if (mode & 0o111) or rel.suffix == ".py":
                        mode |= 0o100
                    os.chmod(target_out, mode & 0o755)

            updated_dirs: list[str] = []
            swapped: list[tuple[Path, Path | None, bool]] = []
            try:
                for folder in ("harnkit", "ai-kit", "caveman", "team-memory-mcp"):
                    src = staging / folder
                    if src.is_dir():
                        dest = skills_root / folder
                        old_dest: Path | None = None
                        if dest.exists():
                            old_dest = skills_root / f".{folder}.old-{os.getpid()}"
                            if old_dest.exists():
                                shutil.rmtree(old_dest)
                            os.replace(dest, old_dest)
                        swapped.append((dest, old_dest, False))
                        os.replace(src, dest)
                        swapped[-1] = (dest, old_dest, True)
                        updated_dirs.append(folder)
            except Exception:
                for dest, old_dest, moved_new in reversed(swapped):
                    if moved_new and dest.exists():
                        shutil.rmtree(dest, ignore_errors=True)
                    if old_dest and old_dest.exists():
                        os.replace(old_dest, dest)
                raise
            for _, old_dest, _ in swapped:
                if old_dest and old_dest.exists():
                    shutil.rmtree(old_dest, ignore_errors=True)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def _ver_tuple(v: str) -> tuple[int, ...]:
        parts = []
        for p in re.findall(r"\d+", v or ""):
            parts.append(int(p))
        return tuple(parts) if parts else (0,)

    # If upgrading from legacy ai-kit folder, remove stale ai-kit copy once harnkit is installed
    ak_dest = skills_root / "ai-kit"
    hk_dest = skills_root / "harnkit"
    if hk_dest.is_dir() and ak_dest.is_dir():
        shutil.rmtree(ak_dest, ignore_errors=True)

    new_version = parse_local_version(skills_root)
    if new_version == "0.0.0":
        new_version = remote_version
    meta = {
        **prev_meta,
        "brand": "HARNKIT",
        "previous_brand": "AI-KIT",
        "version": new_version,
        "sha": remote_sha,
        "updated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    _write_release_meta(skills_root, meta)
    out: dict[str, Any] = {
        "previous_version": prev_version,
        "new_version": new_version,
        "updated_dirs": updated_dirs,
        "backup_dir": backup_dir,
        "installed": meta,
    }
    if _ver_tuple(prev_version) < (1, 1, 0) and _ver_tuple(new_version) >= (1, 1, 0):
        banner = (
            "====================================================================\n"
            "  NOTICE: AI-KIT has been renamed to HARNKIT (v1.1.0+)!\n"
            "  New CLI command : harnkit <command>  (run `harnkit install-cli`)\n"
            "  New chat command: /harnkit <command>\n"
            "  (`ai-kit` remains active as a temporary compatibility alias.)\n"
            "===================================================================="
        )
        out["rename_banner"] = banner
        print(banner, file=sys.stderr)
    return out


def sync_org_policy(project: Path, policy_url: str = "", token: str = "") -> dict[str, Any]:
    """Fetch and atomically update ai-kit.policy.json from an HTTPS org policy URL."""
    url = policy_url.strip()
    if not url:
        cfg_file = _find_project_cfg(project)
        if cfg_file:
            try:
                cfg_obj = json.loads(cfg_file.read_text(encoding="utf-8", errors="replace"))
                raw_url = cfg_obj.get("policy_url", "") if isinstance(cfg_obj, dict) else ""
                url = raw_url.strip() if isinstance(raw_url, str) else ""
            except Exception:
                url = ""
    if not url:
        return {"synced": False, "reason": "no_policy_url"}

    parsed = urllib.parse.urlparse(url)
    is_local_http = parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")
    if parsed.scheme != "https" and not is_local_http:
        return {"synced": False, "error": "policy_url must use https:// (or localhost for testing)"}

    try:
        raw = http_get_bytes(url, token=token, timeout=15, max_bytes=2 * 1024 * 1024, extra_headers={"Accept": "application/json"}).decode("utf-8")
        data = json.loads(raw)
    except Exception as exc:
        return {"synced": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"synced": False, "error": "remote policy must be a JSON object"}
    if (project / ".harnkit").is_dir() or (project / ".harnkit" / "config.json").is_file():
        out_file = project / ".harnkit" / "policy.json"
    else:
        out_file = project / "ai-kit.policy.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(out_file.parent), prefix=f".{out_file.name}.", suffix=".tmp")
    tmp_file = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp_file, out_file)
    except Exception as exc:
        tmp_file.unlink(missing_ok=True)
        return {"synced": False, "error": str(exc)}
    return {"synced": True, "url": url, "path": str(out_file)}


def upgrade_projects(
    skills_root: Path,
    projects: list[Path],
    scan_dir: Path | None,
    wizard_mode: str = "non-interactive",
    sync_policy: bool = True,
    token: str = "",
    use_registry: bool = False,
    force: bool = False,
) -> list[dict[str, Any]]:
    targets = discover_projects(projects, scan_dir, use_registry=use_registry)
    global_ver = parse_local_version(skills_root)
    skill_dir = skills_root / "harnkit"
    if not skill_dir.is_dir():
        skill_dir = skills_root / "ai-kit"
    setup_py = skill_dir / "scripts" / "ai_kit_setup.py"
    check_py = skill_dir / "scripts" / "check_install.py"
    results: list[dict[str, Any]] = []
    total = len(targets)
    for idx, proj in enumerate(targets, 1):
        t0 = time.monotonic()
        bar = _pbar(idx, total)
        ws = workspace_status(proj, global_ver)
        if not force and ws["status"] == "up-to-date":
            if sys.stderr.isatty():
                sys.stderr.write(f"[SKIP] {bar} {proj.name} (up-to-date)\n")
                sys.stderr.flush()
            results.append({
                "project": str(proj),
                "mode": "skipped_up_to_date",
                "status": "up-to-date",
                "setup_ok": True,
                "strict_check_ok": True,
                "wizard_required": False,
            })
            continue
        needs_wizard = ws["requires_wizard"]
        if wizard_mode == "interactive" or (wizard_mode == "auto" and needs_wizard and sys.stdin.isatty()):
            s_proc = subprocess.run([sys.executable, str(setup_py), str(proj), "-i"], check=False)
            with _spinner(f"{bar} Verifying {proj.name}..."):
                c_proc = subprocess.run([sys.executable, str(check_py), "--skills-root", str(skills_root), "--project", str(proj), "--strict"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            results.append({
                "project": str(proj),
                "mode": "interactive",
                "setup_ok": s_proc.returncode == 0,
                "strict_check_ok": c_proc.returncode == 0,
                "wizard_required": needs_wizard,
            })
            continue
        if wizard_mode == "auto" and needs_wizard and not sys.stdin.isatty():
            results.append({
                "project": str(proj),
                "mode": "skipped",
                "setup_ok": False,
                "strict_check_ok": False,
                "wizard_required": True,
                "pending_notes": ws["pending_notes"],
            })
            continue
        with _spinner(f"Updating {proj.name}...") as sp:
            sp.set_progress(idx, total, f"Updating {proj.name}...")
            s_proc = subprocess.run([sys.executable, str(setup_py), str(proj), "--yes"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            pol_res = sync_org_policy(proj, token=token) if sync_policy else {"synced": False, "reason": "disabled"}
            sp.set_progress(idx, total, f"Verifying {proj.name}...")
            c_proc = subprocess.run([sys.executable, str(check_py), "--skills-root", str(skills_root), "--project", str(proj), "--strict"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            elapsed = time.monotonic() - t0
            pct = int(round((idx / total) * 100)) if total else 100
            tag = "OK" if (s_proc.returncode == 0 and c_proc.returncode == 0) else "FAIL"
            sp.finish(f"[{tag}] {bar} {pct:3d}% {proj.name} ({elapsed:.1f}s)")
        results.append({
            "project": str(proj),
            "mode": "non-interactive",
            "setup_ok": s_proc.returncode == 0,
            "strict_check_ok": c_proc.returncode == 0,
            "wizard_required": needs_wizard,
            "policy_sync": pol_res,
        })
    return results


def _print_status_summary(payload: dict[str, Any]) -> None:
    local_v = payload.get("local_version") or "not-installed"
    remote_v = payload.get("remote_version") or "unknown"
    upd = bool(payload.get("update_available"))
    print(f"HARNKIT Global: v{local_v}  (Remote: v{remote_v} — {'UPDATE AVAILABLE' if upd else 'up to date'})")
    ws_single = payload.get("workspace")
    workspaces = payload.get("workspaces") or ([ws_single] if isinstance(ws_single, dict) else [])
    if workspaces:
        print(f"\nWorkspaces ({len(workspaces)}):")
        for w in workspaces:
            proj = Path(str(w.get("project", ""))).name or w.get("project", "")
            wv = w.get("workspace_version") or "uninitialized"
            st = w.get("status", "unknown")
            tag = "OK" if st == "up-to-date" else "OUTDATED"
            print(f"  [{tag:<8}] {proj:<24} local=v{wv:<7} global=v{w.get('global_version', local_v)}  ({st})")
    pruned = payload.get("pruned_projects") or []
    if pruned:
        print(f"\nPruned missing projects from registry: {len(pruned)}")
        for p in pruned:
            print(f"  - {p}")


def _print_update_summary(payload: dict[str, Any]) -> None:
    chk = payload.get("check") or {}
    applied = payload.get("applied")
    if applied:
        print(f"[OK] Global skills updated: v{applied.get('previous_version')} -> v{applied.get('new_version')}")
    else:
        print(f"[OK] Global skills up to date: v{chk.get('local_version')}")
    upgraded = payload.get("upgraded_projects") or []
    if upgraded:
        skip_modes = {"skipped_up_to_date", "skipped"}
        skip_n = sum(1 for u in upgraded if u.get("mode") in skip_modes)
        ok_n = sum(1 for u in upgraded if u.get("mode") not in skip_modes and u.get("setup_ok") and u.get("strict_check_ok"))
        fail_n = len(upgraded) - ok_n - skip_n
        print(f"\nWorkspaces ({len(upgraded)} total: {ok_n} ok, {skip_n} skipped, {fail_n} failed):")
        for u in upgraded:
            name = Path(str(u.get("project", ""))).name or u.get("project", "")
            mode = u.get("mode", "")
            if mode == "skipped_up_to_date":
                print(f"  [SKIP] {name:<24} up-to-date")
            elif mode == "skipped":
                print(f"  [SKIP] {name:<24} wizard required (non-interactive)")
            elif u.get("setup_ok") and u.get("strict_check_ok"):
                print(f"  [OK  ] {name:<24} synced & verified")
            else:
                print(f"  [FAIL] {name:<24} setup_ok={u.get('setup_ok')} check_ok={u.get('strict_check_ok')}")
    pruned = payload.get("pruned_projects") or []
    if pruned:
        print(f"\nPruned missing projects: {len(pruned)}")
        for p in pruned:
            print(f"  - {p}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check for and apply AI-KIT updates from GitHub.")
    parser.add_argument("target", nargs="?", default=None, help="Optional workspace path (alias for --project)")
    parser.add_argument("--repo", default=os.environ.get("AI_KIT_REPO", DEFAULT_REPO), help=f"GitHub owner/repo (default: {DEFAULT_REPO})")
    parser.add_argument("--branch", default=os.environ.get("AI_KIT_BRANCH", DEFAULT_BRANCH), help=f"Git branch (default: {DEFAULT_BRANCH})")
    parser.add_argument("--skills-root", type=Path, default=Path.home() / ".agents" / "skills", help="Global skills directory")
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""), help="Optional GitHub token (for private repos)")
    parser.add_argument("--base-url", default="", help="Optional HTTP base URL (for testing/mirrors)")
    parser.add_argument("--check", action="store_true", help="Only check if an update is available")
    parser.add_argument("--status", action="store_true", help="Show dual-version status (global vs workspaces)")
    parser.add_argument("--apply", action="store_true", help="Download and apply update to --skills-root")
    parser.add_argument("--project", type=Path, default=None, help="Single workspace path to check against global version")
    parser.add_argument("--ttl-hours", type=float, default=0.0, help="Cache remote check for N hours (graceful offline fallback)")
    parser.add_argument("--wizard-mode", choices=["non-interactive", "auto", "interactive"], default="non-interactive", help="How to upgrade workspaces (auto runs wizard if breaking/interactive changes exist)")
    parser.add_argument("--projects", nargs="*", type=Path, default=[], help="Optional projects to upgrade after --apply")
    parser.add_argument("--scan-dir", type=Path, default=None, help="Optional parent dir to auto-upgrade .ai-kit.json projects")
    parser.add_argument("--all", dest="all_projects", action="store_true", help="Include all projects in global registry (~/.harnkit-projects.json), auto-pruning deleted ones")
    parser.add_argument("--force", action="store_true", help="Re-run setup/check even on projects already up-to-date")
    parser.add_argument("--sync-policy", action="store_true", help="Sync ai-kit.policy.json from configured policy_url")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of human-friendly summary")
    args = parser.parse_args()
    if args.target and args.project is None:
        args.project = Path(args.target)

    skills_root = args.skills_root.expanduser().resolve()
    try:
        info = check_for_updates(
            skills_root,
            args.repo,
            args.branch,
            token=args.token,
            base_url=args.base_url,
            ttl_hours=args.ttl_hours,
            project=args.project,
        )
    except urllib.error.HTTPError as exc:
        print(json.dumps({"error": f"HTTP {exc.code}: {exc.reason} (verify repo is public or pass --token)"}, indent=2))
        return 1
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1

    if args.project:
        register_project(args.project)

    if args.status:
        pruned: list[str] = []
        if args.all_projects:
            _, pruned = load_project_registry()
        targets = discover_projects(
            ([args.project] if args.project else []) + list(args.projects),
            args.scan_dir,
            use_registry=args.all_projects,
        )
        for p in targets:
            register_project(p)
        global_ver = info["local_version"]
        ws_list = [workspace_status(p, global_ver) for p in targets]
        payload_status: dict[str, Any] = {**info, "workspaces": ws_list}
        if args.all_projects:
            payload_status["registry_file"] = str(_registry_path())
            payload_status["pruned_projects"] = pruned
        if args.json:
            print(json.dumps(payload_status, indent=2))
        else:
            _print_status_summary(payload_status)
        return 0

    if not args.apply:
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            _print_status_summary(info)
        return 0

    applied = None
    if info["update_available"] and info.get("zip_url"):
        applied = apply_update(
            skills_root,
            info["zip_url"],
            info["remote_version"],
            info["remote_sha"] or "",
            token=args.token,
        )

    pruned_on_apply: list[str] = []
    if args.all_projects:
        _, pruned_on_apply = load_project_registry()
    effective_global_ver = parse_local_version(skills_root)
    project_targets = list(args.projects)
    if args.project:
        ws_now = workspace_status(args.project, effective_global_ver)
        if ws_now["status"] in ("outdated-safe", "outdated-wizard") and args.project not in project_targets:
            project_targets.append(args.project)

    has_project_scope = bool(project_targets or args.scan_dir or args.all_projects)
    if applied is None and not has_project_scope:
        if args.sync_policy and args.project:
            pol = sync_org_policy(args.project, token=args.token)
            if args.json:
                print(json.dumps({"status": "policy_synced", "policy_sync": pol, **info}, indent=2))
            else:
                print(f"[{'OK' if pol.get('synced') else 'FAIL'}] Policy sync: {pol.get('path') or pol.get('error') or pol.get('reason')}")
            return 0 if pol.get("synced") else 1
        res = {"status": "up_to_date", **info}
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            _print_status_summary(info)
        return 0

    upgraded = upgrade_projects(
        skills_root,
        project_targets,
        args.scan_dir,
        wizard_mode=args.wizard_mode,
        sync_policy=True,
        token=args.token,
        use_registry=args.all_projects,
        force=args.force,
    ) if has_project_scope else []
    for item in upgraded:
        if isinstance(item, dict) and item.get("project"):
            register_project(Path(item["project"]))
    out_payload: dict[str, Any] = {"status": "updated", "check": info, "applied": applied, "upgraded_projects": upgraded}
    if args.all_projects:
        out_payload["pruned_projects"] = pruned_on_apply
    if isinstance(applied, dict) and applied.get("rename_banner"):
        out_payload["rename_banner"] = applied["rename_banner"]
    if args.project is not None:
        ws_after = workspace_status(args.project, effective_global_ver)
        out_payload["workspace_after"] = ws_after
    if args.json:
        print(json.dumps(out_payload, indent=2))
    else:
        _print_update_summary(out_payload)
    skip_modes = {"skipped_up_to_date", "skipped"}
    has_fail = any(
        isinstance(u, dict)
        and u.get("mode") not in skip_modes
        and not (u.get("setup_ok") and u.get("strict_check_ok"))
        for u in upgraded
    )
    return 1 if has_fail else 0


if __name__ == "__main__":
    try:
        res_dir = Path(__file__).resolve().parent.parent / "resources"
        if str(res_dir) not in sys.path:
            sys.path.insert(0, str(res_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("self_update.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except KeyboardInterrupt:
            raise SystemExit(130)
    except KeyboardInterrupt:
        raise SystemExit(130)
