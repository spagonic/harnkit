#!/usr/bin/env python3
"""Interactive, re-runnable setup & migration wizard for AI-KIT.

Configures harness-independent workspace rules (AGENTS.md, CLAUDE.md, Copilot),
enterprise docs/, local LTM, Caveman Mode, hybrid migration with backups,
and optional Git-backed team-memory-mcp (.mcp.json + .vscode/mcp.json for Copilot,
with optional per-account GitHub auth via team_memory_gh_user).

Persists choices in .ai-kit.json so it can be re-run any time to adjust or
complete parameters without duplicating sections or losing data.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import hashlib
import json
import locale
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
RESOURCES = SKILL_ROOT / "resources"
AI_KIT_VERSION = "1.4.0"
HARNKIT_DIR = ".harnkit"
AI_KIT_CONFIG_FILE = ".harnkit/config.json"
LEGACY_CONFIG_FILE = ".ai-kit.json"
AI_KIT_START = "<!-- AI-KIT:START -->"
AI_KIT_END = "<!-- AI-KIT:END -->"
OVERRIDES_FILE = ".harnkit/overrides.md"
MAX_OVERRIDES_BYTES = 65536
DIRECTIVE_IDS = (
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
)
SECURITY_CRITICAL_DIRECTIVES = ("secure_by_design", "no_commit")

HARNKIT_MANAGED_SCRIPTS = (
    "harnkit_ui.py",
    "backup.py",
    "backup_web.py",
    "secret_guard.py",
    "ai_kit_log.py",
    "observability_web.py",
    "mcp_probe.py",
    "git_credential_gh_user.py",
    "backup.ps1",
)

DEFAULT_TMP_DIR = "tmp"


def normalize_tmp_dir(raw: Any) -> str:
    """Validate and normalize relative temporary script directory (Secure by Design)."""
    if raw is None:
        return DEFAULT_TMP_DIR
    val = str(raw).strip().replace("\\", "/")
    if not val:
        return DEFAULT_TMP_DIR
    if val.startswith("/") or (len(val) >= 2 and val[1] == ":"):
        raise ValueError(f"tmp_dir must be a relative path inside the project: {raw!r}")
    val = val.strip("/")
    if not val:
        return DEFAULT_TMP_DIR
    if any(ch in val for ch in ("\x00", "\n", "\r", "`", '"', "'")):
        raise ValueError(f"tmp_dir contains invalid characters: {raw!r}")
    parts = [p for p in val.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError(f"tmp_dir must not contain '.' or '..' segments: {raw!r}")
    return "/".join(parts)


def render_gitignore_block(tmp_dir: str = DEFAULT_TMP_DIR) -> str:
    norm_tmp = normalize_tmp_dir(tmp_dir)
    lines = [
        "# --- ltm-power ---",
        ".harnkit/ltm/store/*.jsonl",
        ".harnkit/ltm/runtime/*",
        ".harnkit/ltm/reports/*",
        ".harnkit/ltm/snapshots/*",
        ".harnkit/backup/",
        f"{norm_tmp}/",
    ]
    if norm_tmp != DEFAULT_TMP_DIR:
        lines.append(f"{DEFAULT_TMP_DIR}/")
    lines.extend(["__pycache__/", "*.py[cod]", "# --- /ltm-power ---"])
    return "\n".join(lines) + "\n"


LTM_GITIGNORE_BLOCK = render_gitignore_block(DEFAULT_TMP_DIR)

BACKUP_TARGETS = [
    ".kiro",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursorrules",
    ".cursor/rules",
    ".windsurfrules",
    ".github/copilot-instructions.md",
    ".gitignore",
    ".mcp.json",
    ".vscode/mcp.json",
    AI_KIT_CONFIG_FILE,
    LEGACY_CONFIG_FILE,
    ".harnkit/policy.json",
    "ai-kit.policy.json",
    ".harnkit/docs",
    "docs",
    ".harnkit/ltm/config.json",
    ".harnkit/ltm/manifest.json",
    ".harnkit/ltm/bin/ltm.py",
    ".harnkit/ltm/bin/ltm_web.py",
    ".harnkit/ltm/README.md",
    ".harnkit/ltm/store",
    ".harnkit/scripts/backup.py",
    "ltm/config.json",
    "ltm/manifest.json",
    "ltm/bin/ltm.py",
    "ltm/bin/ltm_web.py",
    "ltm/README.md",
    "ltm/store",
    "scripts/backup.py",
    "scripts/backup_web.py",
    "scripts/secret_guard.py",
    "scripts/ai_kit_log.py",
    "scripts/observability_web.py",
    "scripts/mcp_probe.py",
    "scripts/git_credential_gh_user.py",
    "scripts/backup.ps1",
]


def default_author(project: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "config", "user.name"],
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or "team-member"


def detect_lang(override: str = "auto") -> str:
    if override in ("en", "it"):
        return override
    env_lang = os.environ.get("AI_KIT_LANG", "").strip().lower()
    if env_lang.startswith("it"):
        return "it"
    if env_lang.startswith("en"):
        return "en"
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var, "").lower().startswith("it"):
            return "it"
    if os.name == "nt":
        try:
            if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x10:
                return "it"
        except Exception:
            pass
    try:
        if (locale.getlocale()[0] or "").lower().startswith("it"):
            return "it"
    except Exception:
        pass
    return "en"


def resolve_python_cmd() -> str:
    """Return a portable Python command for the current OS (python3 on POSIX, python on Windows)."""
    if os.name != "nt" and shutil.which("python3"):
        return "python3"
    if shutil.which("python"):
        return "python"
    if shutil.which("python3"):
        return "python3"
    return Path(sys.executable).as_posix()


def default_mcp_server_path() -> str:
    """Resolve team-memory-mcp/server.py path if present near skill or workspace."""
    candidates = [
        SKILL_ROOT.parent / "team-memory-mcp" / "server.py",
        Path.home() / ".agents" / "skills" / "team-memory-mcp" / "server.py",
    ]
    for c in candidates:
        if c.exists():
            return str(c).replace("\\", "/")
    return "team-memory-mcp/server.py"


def normalize_disabled_directives(raw: Any) -> list[str]:
    """Return deduplicated, lowercased directive IDs from config (unknown IDs retained for doctor warnings)."""
    if not isinstance(raw, (list, tuple, set)):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        val = item.strip().lower()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def load_project_overrides(project: Path | None) -> tuple[str, list[str]]:
    """Safely load optional .harnkit/overrides.md (no symlink escape, bounded size, marker sanitization)."""
    if project is None:
        return "", []
    warnings: list[str] = []
    cand = project / OVERRIDES_FILE
    if not cand.exists() and not cand.is_symlink():
        return "", []
    try:
        root_resolved = project.resolve()
        if cand.is_symlink():
            return "", [f"{OVERRIDES_FILE}: rejected symlink (Secure by Design)"]
        resolved = cand.resolve()
        if not resolved.is_relative_to(root_resolved):
            return "", [f"{OVERRIDES_FILE}: rejected path outside project root"]
        if not resolved.is_file():
            return "", []
        raw_bytes = resolved.read_bytes()
    except OSError as exc:
        return "", [f"{OVERRIDES_FILE}: unreadable ({exc})"]

    if len(raw_bytes) > MAX_OVERRIDES_BYTES:
        raw_bytes = raw_bytes[:MAX_OVERRIDES_BYTES]
        warnings.append(f"{OVERRIDES_FILE}: truncated to {MAX_OVERRIDES_BYTES} bytes")

    text = raw_bytes.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    if AI_KIT_START in text or AI_KIT_END in text:
        text = text.replace(AI_KIT_START, "<!-- ai-kit-marker-escaped -->").replace(
            AI_KIT_END, "<!-- ai-kit-marker-escaped -->"
        )
        warnings.append(f"{OVERRIDES_FILE}: sanitized embedded AI-KIT block markers")
    return text, warnings


def load_config(project: Path) -> dict[str, Any]:
    cfg_path = project / AI_KIT_CONFIG_FILE
    if not cfg_path.is_file():
        legacy_path = project / LEGACY_CONFIG_FILE
        if legacy_path.is_file():
            cfg_path = legacy_path
    base: dict[str, Any] = {
        "project_name": project.name,
        "author": default_author(project),
        "harnesses": ["antigravity", "claude", "copilot", "codex", "cursor"],
        "enable_ltm": True,
        "enable_enterprise_docs": True,
        "enable_caveman": True,
        "caveman_level": "full",
        "backup_location": "global",
        "tmp_dir": DEFAULT_TMP_DIR,
        "language": "auto",
        "log_retention_days": 7,
        "policy_url": "",
        "install_hooks": False,
        "enable_team_mcp": False,
        "team_memory_git_url": "",
        "team_memory_branch": "main",
        "team_memory_subdir": "",
        "team_memory_gh_user": "",
        "team_memory_git_email": "",
        "write_mcp_json": True,
        "mcp_server_path": default_mcp_server_path(),
        "create_backup": True,
        "migrate_hybrid": True,
        "cleanup_legacy": False,
        "disabled_directives": [],
    }
    if cfg_path.exists():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                base.update(loaded)
        except json.JSONDecodeError:
            pass
    if base.get("tmp_dir") == ".harnkit/tmp":
        base["tmp_dir"] = DEFAULT_TMP_DIR
    base["tmp_dir"] = normalize_tmp_dir(base.get("tmp_dir"))
    base["disabled_directives"] = normalize_disabled_directives(base.get("disabled_directives"))
    return base


def compute_resource_hashes() -> dict[str, str]:
    files = {
        ".harnkit/ltm/bin/ltm.py": RESOURCES / "ltm.py",
        ".harnkit/ltm/bin/ltm_web.py": RESOURCES / "ltm_web.py",
        ".harnkit/scripts/backup.py": RESOURCES / "backup.py",
        ".harnkit/docs/ltm-operations.md": RESOURCES / "ltm-operations.md",
    }
    hashes: dict[str, str] = {}
    for rel, path in files.items():
        if path.is_file():
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return hashes


def save_config(project: Path, cfg: dict[str, Any]) -> None:
    payload = dict(cfg)
    payload["ai_kit_version"] = AI_KIT_VERSION
    payload["resource_hashes"] = compute_resource_hashes()
    cfg_path = project / AI_KIT_CONFIG_FILE
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --- Interactive Prompts ---

def prompt_str(label: str, default: str) -> str:
    shown = f" [{default}]" if default else ""
    raw = input(f"{label}{shown}: ").strip()
    return raw if raw else default


def prompt_bool(label: str, default: bool) -> bool:
    hint = "S/n" if default else "s/N"
    while True:
        raw = input(f"{label} ({hint}): ").strip().lower()
        if not raw:
            return default
        if raw in ("s", "si", "sì", "y", "yes", "true", "1"):
            return True
        if raw in ("n", "no", "false", "0"):
            return False
        print("  Rispondi 's' o 'n'.")


def prompt_choice(label: str, choices: list[str], default: str) -> str:
    opts = "/".join(choices)
    while True:
        raw = input(f"{label} ({opts}) [{default}]: ").strip().lower()
        if not raw:
            return default
        if raw in choices:
            return raw
        print(f"  Scelta non valida. Opzioni: {opts}")


def run_interactive_wizard(project: Path, cfg: dict[str, Any], hybrid_detected: list[str]) -> tuple[dict[str, Any], bool, bool]:
    """Run interactive setup questionnaire; returns (updated_cfg, dry_run, cancelled)."""
    is_rerun = (project / AI_KIT_CONFIG_FILE).exists() or (project / LEGACY_CONFIG_FILE).exists()
    print("\n=== HARNKIT Setup Wizard ===")
    print(f"Progetto: {project}")
    print("Modalità: " + ("Aggiornamento configurazione esistente (.harnkit/config.json)" if is_rerun else "Nuova configurazione"))
    print("Premi Invio per mantenere il valore tra [quadre].\n")

    cfg["project_name"] = prompt_str("1. Nome progetto", str(cfg["project_name"]))
    cfg["author"] = prompt_str("2. Autore (per ADR / handoff / Git)", str(cfg["author"]))

    harnesses_default = ",".join(cfg.get("harnesses") or ["antigravity", "claude", "copilot", "codex", "cursor"])
    h_raw = prompt_str("3. Harness da supportare (es. antigravity,claude,copilot,codex,cursor)", harnesses_default)
    cfg["harnesses"] = [x.strip().lower() for x in h_raw.split(",") if x.strip()]

    cfg["enable_enterprise_docs"] = prompt_bool("4. Generare/completare template enterprise in docs/?", bool(cfg["enable_enterprise_docs"]))
    cfg["enable_ltm"] = prompt_bool("5. Abilitare memoria locale LTM (.harnkit/ltm/)?", bool(cfg["enable_ltm"]))

    cfg["enable_caveman"] = prompt_bool("6. Abilitare Caveman Mode (risposte all'osso per risparmiare token)?", bool(cfg["enable_caveman"]))
    if cfg["enable_caveman"]:
        cfg["caveman_level"] = prompt_choice("   Livello Caveman", ["lite", "full", "ultra"], str(cfg.get("caveman_level", "full")))

    cfg["enable_team_mcp"] = prompt_bool("7. Configurare team-memory-mcp (condivisione live su Git)?", bool(cfg["enable_team_mcp"]))
    if cfg["enable_team_mcp"]:
        cfg["team_memory_git_url"] = prompt_str("   URL o path repository Git di memoria", str(cfg.get("team_memory_git_url", "")))
        cfg["team_memory_branch"] = prompt_str("   Branch Git di memoria", str(cfg.get("team_memory_branch", "main")))
        cfg["team_memory_subdir"] = prompt_str("   Sottocartella nel repo memoria (vuoto = root)", str(cfg.get("team_memory_subdir", "")))
        cfg["team_memory_gh_user"] = prompt_str("   Account GitHub (gh) per push memoria, se diverso dall'attivo (vuoto = default git)", str(cfg.get("team_memory_gh_user", "")))
        cfg["team_memory_git_email"] = prompt_str("   Email commit memoria (vuoto = git config)", str(cfg.get("team_memory_git_email", "")))
        cfg["mcp_server_path"] = prompt_str("   Path a team-memory-mcp/server.py", str(cfg.get("mcp_server_path", default_mcp_server_path())))
        cfg["write_mcp_json"] = prompt_bool("   Scrivere/aggiornare .mcp.json (e .vscode/mcp.json se copilot) nel progetto?", bool(cfg.get("write_mcp_json", True)))

    if hybrid_detected:
        print(f"\nRilevati file ibridi/legacy: {', '.join(hybrid_detected)}")
        cfg["migrate_hybrid"] = prompt_bool("8. Migrare file ibridi/legacy in docs/ / docs/migrated/?", bool(cfg.get("migrate_hybrid", True)))
        if cfg["migrate_hybrid"]:
            cfg["cleanup_legacy"] = prompt_bool("   Rimuovere i file legacy originali (.cursorrules, GEMINI.md, ecc.) dopo migrazione?", bool(cfg.get("cleanup_legacy", False)))
    else:
        cfg["migrate_hybrid"] = True

    cfg["create_backup"] = prompt_bool("9. Creare backup automatico (.harnkit/backup/) prima di modificare?", bool(cfg.get("create_backup", True)))
    cfg["backup_location"] = prompt_choice(
        "   Dove salvare i backup operativi (.harnkit/scripts/backup.py)? (global=~/.ai-kit-backups, local=.harnkit/backup)",
        ["global", "local"],
        str(cfg.get("backup_location", "global")),
    )

    action = prompt_choice("\nAzione finale", ["apply", "dry-run", "cancel"], "apply")
    if action == "cancel":
        return cfg, False, True
    return cfg, (action == "dry-run"), False


# --- Core Setup & Migration ---

def strip_frontmatter(text: str) -> str:
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n", text, flags=re.DOTALL)
    if match:
        return text[match.end():].lstrip("\r\n")
    return text


def detect_hybrid_files(project: Path) -> list[str]:
    found: list[str] = []
    for rel in (".kiro", ".cursorrules", ".windsurfrules", "GEMINI.md", "CLAUDE.md", "AGENTS.md"):
        if (project / rel).exists():
            found.append(rel)
    cursor_rules = project / ".cursor" / "rules"
    if cursor_rules.is_dir():
        for p in sorted(cursor_rules.rglob("*")):
            if p.is_file():
                found.append(str(p.relative_to(project)).replace("\\", "/"))
    return found


def create_backup(project: Path, dry_run: bool = False) -> tuple[str | None, list[str]]:
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_rel = f".harnkit/backup/{ts}"
    backup_root = project / backup_rel
    backed_up: list[str] = []

    for rel in BACKUP_TARGETS:
        src = project / rel
        if not src.exists():
            continue
        backed_up.append(rel)
        if dry_run:
            continue
        dest = backup_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dest)

    if not backed_up:
        return None, []
    return backup_rel, backed_up


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _copy_if_safe(src: Path, dest: Path, project_root: Path) -> bool:
    if src.is_symlink():
        return False
    try:
        resolved = src.resolve()
        resolved.relative_to(project_root.resolve())
    except (OSError, ValueError):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(resolved, dest)
    return True


def _copytree_if_safe(src_dir: Path, dest_dir: Path, project_root: Path, overwrite: bool = True) -> list[str]:
    skipped: list[str] = []
    for item in src_dir.rglob("*"):
        if item.is_symlink():
            skipped.append(f"{item.relative_to(src_dir)} (symlink)")
            continue
        if not item.is_file():
            continue
        rel = item.relative_to(src_dir)
        dest = dest_dir / rel
        if not overwrite and dest.exists():
            try:
                if dest.read_bytes() != item.read_bytes():
                    skipped.append(f"{rel} (differs from destination)")
            except OSError:
                skipped.append(f"{rel} (unreadable)")
            continue
        if not _copy_if_safe(item, dest, project_root):
            skipped.append(f"{rel} (unsafe path)")
    return skipped


def migrate_kiro_dir(project: Path, dry_run: bool = False) -> list[str]:
    kiro = project / ".kiro"
    if not kiro.exists() or kiro.is_symlink():
        return []

    migrated: list[str] = []
    seen_sources: set[Path] = set()
    docs = project / "docs"
    if not dry_run:
        docs.mkdir(exist_ok=True)

    steering_dir = kiro / "steering"
    if steering_dir.exists() and not steering_dir.is_symlink():
        skip_names = {"ltm-operations.md", "ltm-memory-format.md"}
        for md in sorted(steering_dir.glob("*.md")):
            if md.is_symlink() or not md.is_file():
                continue
            if md.name in skip_names:
                seen_sources.add(md.resolve())
                continue
            content = strip_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
            target = docs / md.name
            if target.exists():
                if target.is_file() and target.read_text(encoding="utf-8", errors="replace").strip() == content.strip():
                    seen_sources.add(md.resolve())
                    continue
                target = docs / f"{md.stem}-from-kiro.md"
                n = 2
                while target.exists():
                    target = docs / f"{md.stem}-from-kiro-{n}.md"
                    n += 1
            migrated.append(str(target.relative_to(project)).replace("\\", "/"))
            seen_sources.add(md.resolve())
            if not dry_run:
                _atomic_write_text(target, content)

    specs_dir = kiro / "specs"
    if specs_dir.exists() and not specs_dir.is_symlink():
        for spec_sub in sorted(specs_dir.iterdir()):
            if spec_sub.is_symlink() or not spec_sub.is_dir():
                continue
            out_spec = docs / "specs" / spec_sub.name
            for item in sorted(spec_sub.rglob("*")):
                if item.is_symlink() or not item.is_file() or item.name == ".config.kiro":
                    continue
                dest = out_spec / item.relative_to(spec_sub)
                migrated.append(str(dest.relative_to(project)).replace("\\", "/"))
                seen_sources.add(item.resolve())
                if not dry_run:
                    _copy_if_safe(item, dest, project)

    for item in sorted(kiro.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        if item.resolve() in seen_sources or item.name == ".config.kiro":
            continue
        rel_kiro = item.relative_to(kiro)
        dest = docs / "migrated" / "kiro" / rel_kiro
        migrated.append(str(dest.relative_to(project)).replace("\\", "/"))
        if not dry_run:
            _copy_if_safe(item, dest, project)

    if not dry_run:
        shutil.rmtree(kiro)
    return migrated


def migrate_hybrid_rules(project: Path, cleanup_legacy: bool = False, dry_run: bool = False) -> list[str]:
    migrated: list[str] = []
    docs_migrated = project / "docs" / "migrated"

    for src_rel, dest_name in ((".cursorrules", "cursorrules.md"), (".windsurfrules", "windsurfrules.md"), ("GEMINI.md", "gemini.md")):
        src = project / src_rel
        if not src.is_file():
            continue
        dest = docs_migrated / dest_name
        migrated.append(str(dest.relative_to(project)).replace("\\", "/"))
        if not dry_run:
            docs_migrated.mkdir(parents=True, exist_ok=True)
            text = strip_frontmatter(src.read_text(encoding="utf-8", errors="replace"))
            dest.write_text(f"# Migrated from `{src_rel}`\n\n{text.strip()}\n", encoding="utf-8")
            if cleanup_legacy:
                src.unlink()

    cursor_rules = project / ".cursor" / "rules"
    if cursor_rules.is_dir():
        for item in sorted(cursor_rules.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(cursor_rules)
            dest = docs_migrated / "cursor-rules" / rel.with_suffix(".md")
            migrated.append(str(dest.relative_to(project)).replace("\\", "/"))
            if not dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                text = strip_frontmatter(item.read_text(encoding="utf-8", errors="replace"))
                dest.write_text(f"# Migrated from `.cursor/rules/{rel}`\n\n{text.strip()}\n", encoding="utf-8")
        if cleanup_legacy and not dry_run:
            shutil.rmtree(cursor_rules)

    return migrated


def _is_harnkit_ltm_dir(ltm_dir: Path) -> bool:
    """Return True only if ltm_dir is managed by HARNKIT/ltm-power."""
    if not ltm_dir.is_dir():
        return False
    if (ltm_dir / "manifest.json").is_file() or (ltm_dir / "bin" / "ltm.py").is_file():
        return True
    cfg_p = ltm_dir / "config.json"
    if cfg_p.is_file():
        try:
            return json.loads(cfg_p.read_text(encoding="utf-8")).get("created_by") == "ltm-power"
        except Exception:
            return False
    return False


def _is_harnkit_script(path: Path) -> bool:
    """Return True only if script matches bundled HARNKIT resource or explicit managed header (never clobber user scripts)."""
    if not path.is_file() or path.is_symlink():
        return False
    res_src = RESOURCES / path.name
    try:
        if res_src.is_file() and path.read_bytes().replace(b"\r\n", b"\n") == res_src.read_bytes().replace(b"\r\n", b"\n"):
            return True
        head = path.read_text(encoding="utf-8", errors="replace")[:512]
    except OSError:
        return False
    return any(sig in head for sig in ("# AI-KIT", "# HARNKIT", "AI-KIT ", "HARNKIT ", "ai_kit_log.py —", "backup.py —", "secret_guard.py —"))


def _is_harnkit_ltm_ops(path: Path) -> bool:
    """Return True only if ltm-operations.md is the HARNKIT-managed LTM guide."""
    if not path.is_file():
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:1024]
    except OSError:
        return False
    return "# LTM Operations & Memory Format" in head or "ltm/bin/ltm.py" in head or ".harnkit/ltm/bin/ltm.py" in head


def migrate_legacy_root_to_harnkit(project: Path, dry_run: bool = False) -> tuple[list[str], list[str]]:
    """Migrate legacy root-level HARNKIT files/dirs into .harnkit/ without clobbering user files.

    Returns (migrated_items, manual_actions). Ambiguous/non-HARNKIT files are left as-is
    with explicit manual instructions in manual_actions.
    """
    migrated: list[str] = []
    manual_actions: list[str] = []
    hk = project / HARNKIT_DIR

    # 1. .ai-kit.json -> .harnkit/config.json
    leg_cfg = project / LEGACY_CONFIG_FILE
    new_cfg = hk / "config.json"
    if leg_cfg.is_file() and not leg_cfg.is_symlink():
        if new_cfg.exists() and new_cfg.read_bytes() != leg_cfg.read_bytes():
            manual_actions.append(f"{LEGACY_CONFIG_FILE} differs from {AI_KIT_CONFIG_FILE}; left untouched for manual merge.")
        else:
            migrated.append(f"{LEGACY_CONFIG_FILE} -> {AI_KIT_CONFIG_FILE}")
            if not dry_run:
                hk.mkdir(parents=True, exist_ok=True)
                copied = new_cfg.exists() or _copy_if_safe(leg_cfg, new_cfg, project)
                if copied:
                    leg_cfg.unlink()
                else:
                    manual_actions.append(f"{LEGACY_CONFIG_FILE} could not be safely copied; left untouched.")

    # 2. ai-kit.policy.json -> .harnkit/policy.json
    leg_pol = project / "ai-kit.policy.json"
    new_pol = hk / "policy.json"
    if leg_pol.is_file() and not leg_pol.is_symlink():
        if new_pol.exists() and new_pol.read_bytes() != leg_pol.read_bytes():
            manual_actions.append("ai-kit.policy.json differs from .harnkit/policy.json; left untouched for manual merge.")
        else:
            migrated.append("ai-kit.policy.json -> .harnkit/policy.json")
            if not dry_run:
                hk.mkdir(parents=True, exist_ok=True)
                copied = new_pol.exists() or _copy_if_safe(leg_pol, new_pol, project)
                if copied:
                    leg_pol.unlink()
                else:
                    manual_actions.append("ai-kit.policy.json could not be safely copied; left untouched.")

    # 3. .ai-kit-backup/ -> .harnkit/backup/
    leg_bk = project / ".ai-kit-backup"
    new_bk = hk / "backup"
    if leg_bk.is_dir() and not leg_bk.is_symlink():
        if not dry_run:
            new_bk.mkdir(parents=True, exist_ok=True)
            skipped_bk = _copytree_if_safe(leg_bk, new_bk, project, overwrite=False)
            if not skipped_bk:
                migrated.append(".ai-kit-backup/ -> .harnkit/backup/")
                shutil.rmtree(leg_bk)
            else:
                manual_actions.append(f".ai-kit-backup/ partially migrated; skipped {len(skipped_bk)} item(s): {', '.join(skipped_bk[:5])}")
        else:
            migrated.append(".ai-kit-backup/ -> .harnkit/backup/")

    # 4. ltm/ -> .harnkit/ltm/ (only if ltm-power managed)
    leg_ltm = project / "ltm"
    new_ltm = hk / "ltm"
    if leg_ltm.is_dir() and not leg_ltm.is_symlink():
        if _is_harnkit_ltm_dir(leg_ltm):
            if not dry_run:
                new_ltm.mkdir(parents=True, exist_ok=True)
                skipped_ltm = _copytree_if_safe(leg_ltm, new_ltm, project, overwrite=False)
                if not skipped_ltm:
                    migrated.append("ltm/ -> .harnkit/ltm/")
                    shutil.rmtree(leg_ltm)
                else:
                    manual_actions.append(f"ltm/ partially migrated; skipped {len(skipped_ltm)} item(s): {', '.join(skipped_ltm[:5])}")
            else:
                migrated.append("ltm/ -> .harnkit/ltm/")
        else:
            manual_actions.append(
                "ltm/ does not appear HARNKIT-managed (missing created_by='ltm-power'); left untouched. "
                "Review manually and move or merge into .harnkit/ltm/ if needed."
            )

    # 5. HARNKIT-owned scripts in scripts/ -> .harnkit/scripts/ (verify signature; preserve any user scripts!)
    leg_scripts = project / "scripts"
    new_scripts = hk / "scripts"
    if leg_scripts.is_dir():
        for name in HARNKIT_MANAGED_SCRIPTS:
            src_s = leg_scripts / name
            if not src_s.is_file():
                continue
            if _is_harnkit_script(src_s):
                if not dry_run:
                    new_scripts.mkdir(parents=True, exist_ok=True)
                    dest_s = new_scripts / name
                    if dest_s.exists():
                        if src_s.read_bytes().replace(b"\r\n", b"\n") == dest_s.read_bytes().replace(b"\r\n", b"\n"):
                            migrated.append(f"scripts/{name} -> .harnkit/scripts/{name}")
                            src_s.unlink()
                        else:
                            manual_actions.append(
                                f"scripts/{name} differs from .harnkit/scripts/{name}; left untouched for manual review."
                            )
                    else:
                        if _copy_if_safe(src_s, dest_s, project):
                            migrated.append(f"scripts/{name} -> .harnkit/scripts/{name}")
                            src_s.unlink()
                        else:
                            manual_actions.append(f"scripts/{name} could not be safely copied; left untouched.")
                else:
                    migrated.append(f"scripts/{name} -> .harnkit/scripts/{name}")
            else:
                manual_actions.append(
                    f"scripts/{name} contains custom non-HARNKIT code; left untouched. "
                    f"Reconcile manually with .harnkit/scripts/{name}."
                )
        if not dry_run:
            pycache = leg_scripts / "__pycache__"
            remaining = [p for p in leg_scripts.iterdir() if p.name != "__pycache__"]
            if not remaining:
                if pycache.is_dir():
                    shutil.rmtree(pycache)
                if not any(leg_scripts.iterdir()):
                    leg_scripts.rmdir()

    # 6. Legacy tmp/ is project-owned (never delete); tmp_dir is created in apply_to_project.

    # 7. Only migrate HARNKIT's internal ltm-operations.md if signature matches; NEVER move project docs/!
    leg_ltm_ops = project / "docs" / "ltm-operations.md"
    new_ltm_ops = hk / "docs" / "ltm-operations.md"
    if leg_ltm_ops.is_file():
        if _is_harnkit_ltm_ops(leg_ltm_ops):
            migrated.append("docs/ltm-operations.md -> .harnkit/docs/ltm-operations.md")
            if not dry_run:
                new_ltm_ops.parent.mkdir(parents=True, exist_ok=True)
                if not new_ltm_ops.exists():
                    shutil.copy2(leg_ltm_ops, new_ltm_ops)
                leg_ltm_ops.unlink()
                if not any((project / "docs").iterdir()):
                    (project / "docs").rmdir()
        else:
            manual_actions.append(
                "docs/ltm-operations.md has custom non-HARNKIT content; left untouched. "
                "Review and merge manually into .harnkit/docs/ltm-operations.md if desired."
            )

    return migrated, manual_actions


def setup_ltm(project: Path, dry_run: bool = False) -> None:
    if dry_run:
        return
    ltm = project / HARNKIT_DIR / "ltm"
    for sub in ("bin", "store", "runtime", "reports", "snapshots"):
        (ltm / sub).mkdir(parents=True, exist_ok=True)

    for keep_dir in ("reports", "snapshots"):
        keep = ltm / keep_dir / ".gitkeep"
        if not keep.exists():
            keep.write_text("", encoding="utf-8")

    for ledger in ("events.jsonl", "checkpoints.jsonl", "sessions.jsonl", "open_threads.jsonl"):
        p = ltm / "store" / ledger
        if not p.exists():
            p.write_text("", encoding="utf-8")

    shutil.copy2(RESOURCES / "ltm.py", ltm / "bin" / "ltm.py")
    if (RESOURCES / "ltm_web.py").exists():
        shutil.copy2(RESOURCES / "ltm_web.py", ltm / "bin" / "ltm_web.py")

    cfg_path = ltm / "config.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        excl = cfg.setdefault("exclude_paths", [])
        if ".harnkit/**" not in excl:
            excl.append(".harnkit/**")
    else:
        cfg = {
            "created_by": "ltm-power",
            "version": "1.0.0",
            "python_cmd": resolve_python_cmd(),
            "schema_version": 1,
            "exclude_paths": [".harnkit/**", "ltm/**", "node_modules/**", "dist/**", "build/**", ".next/**", "coverage/**"],
            "sensitive_path_patterns": [
                ".env*", "secrets/**", "credentials/**", ".aws/**", ".ssh/**",
                ".kube/**", "*.pem", "*.key", "*.p12", "*.pfx", "*.crt", "*.cert",
                "id_rsa", "id_ed25519", "kubeconfig",
            ],
            "session_timeout_minutes": 60,
            "max_recent_files": 15,
            "event_retention_days": 30,
            "semantic_checkpoint_warn_hours": 8,
        }
    cfg["mode"] = "agent-managed"
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "created_by": "ltm-power",
        "version": "1.0.0",
        "ltm_py_hash": "selftest-verified",
        "files": [
            ".harnkit/ltm/README.md", ".harnkit/ltm/config.json", ".harnkit/ltm/manifest.json",
            ".harnkit/ltm/store/events.jsonl", ".harnkit/ltm/store/checkpoints.jsonl",
            ".harnkit/ltm/store/sessions.jsonl", ".harnkit/ltm/store/open_threads.jsonl",
            ".harnkit/ltm/runtime/active-context.json", ".harnkit/ltm/runtime/last-recall.md",
            ".harnkit/ltm/runtime/current-session.json", ".harnkit/ltm/runtime/health.json",
            ".harnkit/ltm/bin/ltm.py", ".harnkit/ltm/bin/ltm_web.py",
        ],
        "hooks": [],
        "steering": ["AGENTS.md", ".harnkit/docs/ltm-operations.md"],
        "managed_patches": [{"file": ".gitignore", "start_delimiter": "# --- ltm-power ---", "end_delimiter": "# --- /ltm-power ---"}],
    }
    (ltm / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    readme = """# .harnkit/ltm/ — Local Long-Term Memory

Project-local memory managed in a harness-independent way (see `AGENTS.md` and `.harnkit/docs/ltm-operations.md`).

## Commit policy: repo-portable tooling, local-private memory

**Commit:** `.harnkit/ltm/bin/ltm.py`, `.harnkit/ltm/bin/ltm_web.py`, `.harnkit/ltm/config.json`, `.harnkit/ltm/manifest.json`, this README.
**Do NOT commit:** `.harnkit/ltm/store/`, `.harnkit/ltm/runtime/`, `.harnkit/ltm/reports/`, `.harnkit/ltm/snapshots/`.

## Commands

- `python .harnkit/ltm/bin/ltm.py files --limit 10`
- `python .harnkit/ltm/bin/ltm.py health`
- `python .harnkit/ltm/bin/ltm.py checkpoint --from-json <path>`
- `python .harnkit/ltm/bin/ltm.py regenerate`
- `python .harnkit/ltm/bin/ltm.py validate`
- `python .harnkit/ltm/bin/ltm_web.py` (Web UI: search, select/delete, harmonize)
"""
    (ltm / "README.md").write_text(readme, encoding="utf-8")

    docs = project / HARNKIT_DIR / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    shutil.copy2(RESOURCES / "ltm-operations.md", docs / "ltm-operations.md")


def scaffold_enterprise_docs(project: Path, dry_run: bool = False) -> list[str]:
    templates_dir = RESOURCES / "docs_templates"
    if not templates_dir.exists():
        return []
    docs = project / "docs"
    if not dry_run:
        docs.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    for src in sorted(templates_dir.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(templates_dir)
        dest = docs / rel
        if not dest.exists():
            created.append(str(dest.relative_to(project)).replace("\\", "/"))
            if not dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
    return created


def install_backup_script(project: Path, dry_run: bool = False) -> str | None:
    src = RESOURCES / "backup.py"
    if not src.exists():
        return None
    dest_dir = project / HARNKIT_DIR / "scripts"
    dest = dest_dir / "backup.py"
    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        for extra in ("harnkit_ui.py", "backup_web.py", "secret_guard.py", "ai_kit_log.py", "observability_web.py"):
            ex_src = RESOURCES / extra
            if ex_src.exists():
                shutil.copy2(ex_src, dest_dir / extra)
        legacy_ps1 = dest_dir / "backup.ps1"
        if legacy_ps1.exists():
            legacy_ps1.unlink()
    return str(dest.relative_to(project)).replace("\\", "/")


def install_team_mcp_tools(project: Path, cfg: dict[str, Any], dry_run: bool = False) -> list[str]:
    """Install MCP probe and (if a gh account is configured) the per-account git credential helper."""
    if not cfg.get("enable_team_mcp"):
        return []
    names = ["mcp_probe.py"]
    if cfg.get("team_memory_gh_user"):
        names.append("git_credential_gh_user.py")
    installed = []
    dest_dir = project / HARNKIT_DIR / "scripts"
    for name in names:
        src = RESOURCES / name
        if not src.exists():
            continue
        if not dry_run:
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest_dir / name)
        installed.append(f".harnkit/scripts/{name}")
    return installed


def patch_gitignore(project: Path, tmp_dir: str = DEFAULT_TMP_DIR, dry_run: bool = False) -> None:
    if dry_run:
        return
    block = render_gitignore_block(tmp_dir)
    gi = project / ".gitignore"
    if gi.exists():
        text = gi.read_text(encoding="utf-8", errors="replace")
        if "# --- ltm-power ---" in text and "# --- /ltm-power ---" in text:
            new_text = re.sub(
                r"# --- ltm-power ---[\s\S]*?# --- /ltm-power ---\r?\n?",
                lambda _m: block,
                text,
            )
            if new_text != text:
                gi.write_text(new_text, encoding="utf-8")
            return
        sep = "\n" if text.endswith("\n") else "\n\n"
        gi.write_text(text + sep + block, encoding="utf-8")
    else:
        gi.write_text(block, encoding="utf-8")


def render_ai_kit_block(cfg: dict[str, Any], project: Path | None = None) -> str:
    lang = detect_lang(str(cfg.get("language", "auto")))
    tmp_dir = normalize_tmp_dir(cfg.get("tmp_dir"))
    tmp_slash = f"{tmp_dir}/"
    disabled = set(normalize_disabled_directives(cfg.get("disabled_directives")))
    overrides_text, _override_warnings = load_project_overrides(project)
    caveman_enabled = bool(cfg.get("enable_caveman", True)) and ("caveman" not in disabled)
    parts: list[str] = [AI_KIT_START]

    if lang == "en":
        parts.append(f"> **Precedence**: Project rules outside this block and `{OVERRIDES_FILE}` always take precedence over HARNKIT default directives below.")
        parts.append("")
        if overrides_text:
            parts.append("## Project Overrides (Highest Priority)")
            parts.append("")
            parts.append(overrides_text)
            parts.append("")

        op_directives: list[tuple[str, str]] = [
            ("always_fix", "- **Always fix verified issues**: when you find verified bugs, inconsistencies, duplicates, stale references, or technical gaps, fix them directly instead of only reporting them (ask confirmation only for destructive/irreversible actions or read-only analysis requests)."),
            ("backup", "- **External backup before edits (outside Git)**: before modifying project files, run `python .harnkit/scripts/backup.py --reason \"<reason>\"` (stored in `~/.ai-kit-backups/<project>/` if `global` or `.harnkit/backup/` if `local` in `.harnkit/config.json`; Web UI search/purge: `python .harnkit/scripts/backup_web.py`)."),
            ("inline_scripts", f"- **Never use inline scripts — Engineered scripts in `{tmp_slash}`**: do not run inline scripts (`python -c`, complex one-liners). Put temporary scripts in `{tmp_slash}` (gitignored), parameterized and documented (`--help` / `Get-Help`)."),
            ("no_commit", "- **Never commit/push/release/bump without explicit authorization**: run `git commit`, `git push`, `gh release`, or version bumps only when explicitly requested by the user after full cross-OS verification."),
            ("observability", "- **Observability & Structured Logging (Mandatory)**: every existing and new script in `.harnkit/scripts/` MUST use `.harnkit/scripts/ai_kit_log.py` (`run_logged`) to emit uniform daily NDJSON logs (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, Datadog/Vector-ready, never logging secrets or PII); inspect/purge via `harnkit observability`."),
            ("secure_by_design", "- **Secure by Design (Mandatory)**: all existing and new code and documentation MUST follow *Secure by Design* principles (least privilege, input/path-traversal validation, zero hardcoded secrets/PII via `secret_guard.py --pii`, no `shell=True`, CSRF/Origin/Host/Content-Type validation and `127.0.0.1` binding for local Web UIs, parameterized queries, fail-closed security defaults)."),
            ("enterprise_gates", "- **Enterprise Engineering Gates (Mandatory)**: add/update automated tests for every behavior change or bug fix; pin and audit project dependencies (lockfile + CVE/license check before adding packages); use atomic writes, explicit timeouts, bounded retries with backoff, and file locking for concurrent shared state; enforce `harnkit ci-check` in CI (local Git hooks are convenience only and bypassable via `--no-verify`)."),
            ("update_check", "- **Update check on first chat turn / session start**: on the first turn of any chat (and on `SESSION START`), run `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\self_update.py`); if `update_available` (global vs online) or `workspace.status` starts with `outdated` (local workspace vs global), report current vs available versions and ask the user if they want to run `harnkit update`."),
            ("unified_command", "- **Unified command `/harnkit <command>`** *(legacy `/ai-kit` alias active)*: when the user writes `/harnkit <command>` or `/ai-kit <command>` in chat (`help`, `prereqs`, `local-doc`, `shared-doc`, `version`, `update`, `backup`, `observability`, `setup`, `doctor`, `ci-check`, `secret-scan`, `hooks`, `digest`, `doc-merge`, `promote`, `sync`, `telemetry`, `ltm`, `mcp-probe`), run `python3 ~/.agents/skills/harnkit/scripts/ai_kit.py <command>` (Windows: `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\ai_kit.py`)."),
        ]
        active_ops = [line for did, line in op_directives if did not in disabled]
        if active_ops:
            parts.append("## HARNKIT Operational Directives (Mandatory — Enterprise Standard)")
            parts.append("")
            parts.extend(active_ops)
            parts.append("")
            parts.append("")

        if "session_workflows" not in disabled and (cfg.get("enable_ltm", True) or cfg.get("enable_enterprise_docs", True)):
            parts.append("## LTM Memory & Team Documentation (Mandatory Driver)")
            parts.append("")
            if cfg.get("enable_ltm", True):
                parts.append("- **Personal local memory**: `.harnkit/ltm/` (CLI `python .harnkit/ltm/bin/ltm.py`, Web UI `python .harnkit/ltm/bin/ltm_web.py`, see `.harnkit/docs/ltm-operations.md`).")
            if cfg.get("enable_enterprise_docs", True):
                parts.append("- **Shared team docs**: `docs/` with fixed structured schema (see `docs/README.md`).")
            if cfg.get("enable_team_mcp", False):
                parts.append(f"- **Live Git sharing (MCP)**: `team-memory` on branch `{cfg.get('team_memory_branch', 'main')}`.")
            parts.append("")
            parts.append("### Session Start Workflow (\"SESSION START\" / \"INIZIO SESSIONE\")")
            parts.append("When the user says `\"SESSION START\"` or `\"INIZIO SESSIONE\"`, run directly:")
            init_idx = 1
            parts.append(f"{init_idx}. Check HARNKIT version (12h TTL): `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\self_update.py`); if `update_available` or `workspace_outdated`, inform the user and offer update.")
            init_idx += 1
            if cfg.get("enable_ltm", True):
                parts.append(f"{init_idx}. Read `.harnkit/ltm/runtime/last-recall.md` and `.harnkit/ltm/runtime/active-context.json`, or run `python .harnkit/ltm/bin/ltm.py files --limit 10` / `sessions --limit 5` / `health`.")
                init_idx += 1
            if cfg.get("enable_enterprise_docs", True):
                parts.append(f"{init_idx}. Read `docs/README.md` and relevant `docs/` files.")
                init_idx += 1
            if cfg.get("enable_team_mcp", False):
                parts.append(f"{init_idx}. Pull live shared team updates (`team_recall` on `team-memory-mcp`) and check for doc redundancies/conflicts (`harnkit doc-merge --shared`).")
                init_idx += 1
            caveman_note = f" **Mandatory output in caveman `{cfg.get('caveman_level', 'full')}` (no prose).**" if caveman_enabled else ""
            parts.append(f"{init_idx}. Activate operational directives (`always fix`, `.harnkit/scripts/backup.py`, `{tmp_slash}` scripts, Caveman Mode) and summarize active context, open threads, and next steps.{caveman_note}")
            parts.append("")
            parts.append("### Session End Workflow (\"SESSION END\" / \"FINE SESSIONE\")")
            parts.append("When the user says `\"SESSION END\"` or `\"FINE SESSIONE\"`, run directly:")
            parts.append("1. Read relevant `docs/` files (`docs/README.md`, `docs/decisions.md`, `docs/lessons.md`, `docs/architecture.md`, `docs/runbook.md`).")
            step_idx = 2
            if cfg.get("enable_ltm", True):
                parts.append(f"{step_idx}. Auto-save `[LOCAL]` session checkpoint (`ltm.py checkpoint`) and regenerate runtime (`ltm.py regenerate`).")
                step_idx += 1
            parts.append(f"{step_idx}. Present a single `[SHARED]` summary of learnings/ADRs for one-shot confirmation (including whether to `git commit/push` `docs/` after editing); on confirmation, update `docs/` using existing templates and run `harnkit doc-merge` if sections overlap.")
            step_idx += 1
            if cfg.get("enable_team_mcp", False):
                parts.append(f"{step_idx}. Publish live to Git via `team-memory-mcp` (`team_record_decision`, `team_record_lesson`, `team_publish_handoff`).")
                step_idx += 1
            parts.append(f"{step_idx}. Review `{tmp_slash}` scripts: promote useful ones to project `scripts/` with docs, otherwise remove them.")
            step_idx += 1
            parts.append(f"{step_idx}. Check backups older than 7 days (`python .harnkit/scripts/backup.py --check-old --retention-days 7`) and **always ask the user** whether to `--prune` or keep them.")

        if caveman_enabled:
            level = cfg.get("caveman_level", "full")
            level_rules_en = {
                "lite": "No filler/hedging. Keep articles + short, crisp sentences.",
                "full": "Drop articles, filler, pleasantries, hedging. Fragments OK, short synonyms. NO prose.",
                "ultra": "MAX COMPRESSION: abbreviations (`DB/auth/cfg/fn/impl/req/res`), zero conjunctions, causal arrows (`X -> Y`), 1 word if enough.",
            }
            parts.append("")
            parts.append(f"## Token Efficiency & Caveman Mode (ALWAYS ACTIVE — level `{level}`)")
            parts.append("")
            parts.append(f"EVERY user-facing reply (including `SESSION START` / `SESSION END`) MUST start with `🦴` and be ultra-concise in caveman **{level}**:")
            parts.append("- **Mandatory prefix (`🦴`)**: start EVERY user-facing reply with `🦴` to confirm Caveman active (do NOT prepend `🦴` or prose to tool-only turns / XML tool calls).")
            parts.append(f"- **Style `{level}`**: {level_rules_en.get(level, level_rules_en['full'])}")
            parts.append("- **Keep exact**: technical terms, paths, symbols, errors, code blocks. Normal format for code/commits/PRs.")
            parts.append("- **Deactivate**: only on explicit request (`\"stop caveman\"` / `\"normal mode\"`).")

        parts.append(AI_KIT_END)
        return "\n".join(parts) + "\n"

    parts.append(f"> **Priorità**: Le regole del progetto fuori da questo blocco e `{OVERRIDES_FILE}` hanno sempre priorità sulle direttive HARNKIT predefinite sotto.")
    parts.append("")
    if overrides_text:
        parts.append("## Override del Progetto (Priorità massima)")
        parts.append("")
        parts.append(overrides_text)
        parts.append("")

    op_directives_it: list[tuple[str, str]] = [
        ("always_fix", "- **Correggi sempre i problemi rilevati**: quando individui bug, inconsistenze, duplicati, riferimenti obsoleti o gap tecnici verificati, correggili direttamente invece di limitarti a segnalarli (chiedi conferma solo per azioni distruttive/irreversibili o analisi pure)."),
        ("backup", "- **Backup automatico prima di ogni modifica (fuori Git)**: prima di qualsiasi modifica ai file di progetto, esegui `python .harnkit/scripts/backup.py --reason \"<motivo>\"` (salva in `~/.ai-kit-backups/<progetto>/` se `global` o `.harnkit/backup/` se `local` in `.harnkit/config.json`; Web UI ricerca/purge: `python .harnkit/scripts/backup_web.py`)."),
        ("inline_scripts", f"- **Mai scripting inline — Script ingegnerizzati in `{tmp_slash}`**: non eseguire script inline (`python -c`, one-liner complessi). Crea sempre script temporanei in `{tmp_slash}` (gitignored) ingegnerizzati, parametrici, riutilizzabili e con documentazione automatica (`--help` / `Get-Help`, docstring/`.SYNOPSIS`)."),
        ("no_commit", "- **Mai commit/push/release/bump senza autorizzazione esplicita**: esegui `git commit`, `git push`, `gh release` o bump versione solo quando richiesto dall'utente, dopo verifica completa (edge case cross-OS, path, shell e test suite)."),
        ("observability", "- **Observability & Logging Strutturato (Obbligatorio)**: ogni script esistente e nuovo in `.harnkit/scripts/` DEVE usare `.harnkit/scripts/ai_kit_log.py` (`run_logged`) per emettere log NDJSON giornalieri uniformi (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, compatibili Datadog/Vector, mai segreti/PII nei log); ispezione/ricerca/purge via `harnkit observability`."),
        ("secure_by_design", "- **Secure by Design (Obbligatorio)**: tutto il codice e la documentazione (esistenti e nuovi) DEVONO seguire i principi *Secure by Design* (least privilege, validazione input/path traversal, zero segreti/PII via `secret_guard.py --pii`, nessuna chiamata `shell=True`, validazione CSRF/Origin/Host/Content-Type e binding solo `127.0.0.1` per Web UI locali, query parametrizzate, default fail-closed)."),
        ("enterprise_gates", "- **Quality & Enterprise Engineering Gates (Obbligatorio)**: aggiungi/aggiorna test automatici per ogni modifica funzionale o bug fix; blocca/verifica le dipendenze del progetto (lockfile + audit CVE/licenze prima di aggiungere pacchetti); usa scritture atomiche, timeout espliciti, retry con backoff e locking su stato condiviso concorrente; esegui `harnkit ci-check` in CI (gli hook Git locali sono bypassabili con `--no-verify`)."),
        ("update_check", "- **Check versione al 1° turno / inizio sessione**: al primo turno di qualsiasi chat (e su `INIZIO SESSIONE`), esegui `python ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\self_update.py`); se `update_available` (globale vs online) o `workspace.status` inizia con `outdated` (workspace locale vs globale), indica le versioni e chiedi all'utente se vuole eseguire `harnkit update`."),
        ("unified_command", "- **Comando unico `/harnkit <comando>`** *(alias `/ai-kit` attivo)*: se l'utente scrive `/harnkit <comando>` o `/ai-kit <comando>` in chat (`help`, `prereqs`, `local-doc`, `shared-doc`, `version`, `update`, `backup`, `observability`, `setup`, `doctor`, `ci-check`, `secret-scan`, `hooks`, `digest`, `doc-merge`, `promote`, `sync`, `telemetry`, `ltm`, `mcp-probe`), esegui `python ~/.agents/skills/harnkit/scripts/ai_kit.py <comando>` (Windows: `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\ai_kit.py`)."),
    ]
    active_ops_it = [line for did, line in op_directives_it if did not in disabled]
    if active_ops_it:
        parts.append("## Direttive operative HARNKIT (Obbligatorie — Standard Enterprise)")
        parts.append("")
        parts.extend(active_ops_it)
        parts.append("")
        parts.append("")

    if "session_workflows" not in disabled and (cfg.get("enable_ltm", True) or cfg.get("enable_enterprise_docs", True)):
        parts.append("## Memoria LTM & Documentazione Team (Driver obbligatorio)")
        parts.append("")
        if cfg.get("enable_ltm", True):
            parts.append("- **Memoria locale personale**: `.harnkit/ltm/` (CLI `python .harnkit/ltm/bin/ltm.py`, Web UI `python .harnkit/ltm/bin/ltm_web.py`, vedi `.harnkit/docs/ltm-operations.md`).")
        if cfg.get("enable_enterprise_docs", True):
            parts.append("- **Documentazione condivisa di team**: `docs/` con schema strutturato fisso (vedi `docs/README.md`).")
        if cfg.get("enable_team_mcp", False):
            parts.append(f"- **Condivisione live Git (MCP)**: `team-memory` su branch `{cfg.get('team_memory_branch', 'main')}`.")
        parts.append("")
        parts.append("### Workflow di inizio sessione (\"SESSION START\" / \"INIZIO SESSIONE\")")
        parts.append("Quando l'utente dice `\"SESSION START\"` o `\"INIZIO SESSIONE\"`, esegui direttamente:")
        init_idx = 1
        parts.append(f"{init_idx}. Check versione HARNKIT (TTL 12h): `python ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (su Windows PowerShell `$env:USERPROFILE\\.agents\\skills\\harnkit\\scripts\\self_update.py`); se `update_available` o `workspace_outdated`, informa l'utente e proponi update (wizard `-i` se `requires_wizard=true`, scelta tra tutti i workspace o singolo progetto).")
        init_idx += 1
        if cfg.get("enable_ltm", True):
            parts.append(f"{init_idx}. Leggi `.harnkit/ltm/runtime/last-recall.md` e `.harnkit/ltm/runtime/active-context.json`, oppure esegui `python .harnkit/ltm/bin/ltm.py files --limit 10` / `sessions --limit 5` / `health`.")
            init_idx += 1
        if cfg.get("enable_enterprise_docs", True):
            parts.append(f"{init_idx}. Leggi `docs/README.md` e i file `docs/` pertinenti.")
            init_idx += 1
        if cfg.get("enable_team_mcp", False):
            parts.append(f"{init_idx}. Scarica aggiornamenti live condivisi (`team_recall` su `team-memory-mcp`) e verifica ridondanze/conflitti (`harnkit doc-merge --shared`).")
            init_idx += 1
        caveman_note = (
            f" **Output obbligatorio in caveman `{cfg.get('caveman_level', 'full')}` (no prosa).**"
            if caveman_enabled
            else ""
        )
        parts.append(
            f"{init_idx}. Attiva direttive operative (`correggi sempre`, backup `.harnkit/scripts/backup.py`, mai scripting inline/`{tmp_slash}`, Caveman Mode) e riassumi contesto, thread aperti e prossimi passi.{caveman_note}"
        )
        parts.append("")
        parts.append("### Workflow di fine sessione (\"SESSION END\" / \"FINE SESSIONE\")")
        parts.append("Quando l'utente dice `\"SESSION END\"` o `\"FINE SESSIONE\"`, esegui direttamente:")
        parts.append("1. Leggi i file pertinenti in `docs/` (`docs/README.md`, `docs/decisions.md`, `docs/lessons.md`, `docs/architecture.md`, `docs/runbook.md`).")
        step_idx = 2
        if cfg.get("enable_ltm", True):
            parts.append(f"{step_idx}. Salva subito `[LOCAL]` in LTM (`ltm.py checkpoint` + `ltm.py regenerate`).")
            step_idx += 1
        parts.append(f"{step_idx}. Mostra un riepilogo unico `[SHARED]` (ADR/lessons) chiedendo conferma in blocco (incluso se fare `git commit/push` di `docs/`); dopo conferma aggiorna `docs/` rispettando i template esistenti ed esegui `harnkit doc-merge` se ci sono sezioni sovrapposte.")
        step_idx += 1
        if cfg.get("enable_team_mcp", False):
            parts.append(f"{step_idx}. Pubblica live su Git via `team-memory-mcp` (`team_record_decision`, `team_record_lesson`, `team_publish_handoff`).")
            step_idx += 1
        parts.append(f"{step_idx}. Valuta gli script in `{tmp_slash}`: se utili al progetto, promuovili a script strutturali in `scripts/` con documentazione ed esempi d'uso in `docs/` (altrimenti rimuovili).")
        step_idx += 1
        parts.append(f"{step_idx}. Controlla i backup più vecchi di 1 settimana (`python .harnkit/scripts/backup.py --check-old --retention-days 7`) e **chiedi sempre all'utente** se svecchiarli (`--prune`) oppure mantenerli.")

    if caveman_enabled:
        level = cfg.get("caveman_level", "full")
        level_rules = {
            "lite": "Niente riempitivi/hedging. Mantieni articoli + frasi brevi e asciutte.",
            "full": "Elimina articoli, congiunzioni superflue, convenevoli, hedging. Frammenti OK, sinonimi corti. NO prosa.",
            "ultra": "MASSIMA COMPRESSIONE: abbreviazioni (`DB/auth/cfg/fn/impl/req/res`), zero congiunzioni, frecce causalità (`X → Y`), 1 parola se basta. VIETATE frasi complete.",
        }
        level_rule = level_rules.get(level, level_rules["full"])
        parts.append("")
        parts.append(f"## Efficienza Token & Caveman Mode (SEMPRE ATTIVO — livello `{level}`)")
        parts.append("")
        parts.append(f"OGNI risposta all'utente (incluso `INIZIO SESSIONE` / `FINE SESSIONE`) DEVE iniziare con `🦴` ed essere all'osso in caveman **{level}**:")
        parts.append("- **Indicatore obbligatorio (`🦴`)**: inizia OGNI risposta all'utente con `🦴` (es. `🦴 ...`) per confermare Caveman attivo (NON mettere `🦴` o testo nei turni intermedi di sola chiamata tool / XML).")
        parts.append(f"- **Stile `{level}`**: {level_rule}")
        parts.append("- **Mantieni esatti**: termini tecnici, path, simboli, errori, blocchi di codice. Codice/commit/PR in formato normale.")
        parts.append("- **Esempio NO**: `\"Sessione avviata. Ho letto i file in docs/ e non risultano thread aperti. Dimmi su cosa lavorare.\"`")
        if level == "ultra":
            parts.append("- **Esempio SÌ (`ultra`)**: `\"🦴 Sessione OK. LTM: 0. Docs: template. Thread: 0. Next?\"`")
        else:
            parts.append("- **Esempio SÌ**: `\"🦴 Sessione OK. LTM vuoto, docs pronti, 0 thread aperti. Su cosa lavoriamo?\"`")
        parts.append("- **Auto-Clarity**: testo chiaro completo solo per warning di sicurezza, azioni irreversibili o sequenze ambigue, poi riprendi caveman.")
        parts.append("- **Disattivazione**: solo su richiesta esplicita (`\"stop caveman\"` / `\"normal mode\"`).")

    parts.append(AI_KIT_END)
    return "\n".join(parts) + "\n"


def write_cross_harness_instructions(project: Path, cfg: dict[str, Any], dry_run: bool = False) -> None:
    if dry_run:
        return
    docs = project / "docs"
    doc_files = sorted(
        str(p.relative_to(project)).replace("\\", "/")
        for p in docs.rglob("*.md")
    ) if docs.exists() else []

    ai_kit_block = render_ai_kit_block(cfg, project=project)
    agents_path = project / "AGENTS.md"
    if agents_path.exists():
        text = agents_path.read_text(encoding="utf-8", errors="replace")
        has_managed_block = AI_KIT_START in text and AI_KIT_END in text
        if not has_managed_block:
            text = text.replace(".kiro/steering/", "docs/")
            text = text.replace("python scripts/backup.py", "python .harnkit/scripts/backup.py")
            if normalize_tmp_dir(cfg.get("tmp_dir")) == "tmp":
                text = text.replace("in `.harnkit/tmp/`", "in `tmp/`")
            text = text.replace("`.harnkit/docs/README.md`", "`docs/README.md`")
            text = text.replace("`.harnkit/docs/`", "`docs/`")
            text = text.replace("`docs/ltm-operations.md`", "`.harnkit/docs/ltm-operations.md`")
        if has_managed_block:
            text = re.sub(
                re.escape(AI_KIT_START) + r"[\s\S]*?" + re.escape(AI_KIT_END) + r"\r?\n?",
                lambda _m: ai_kit_block,
                text,
            )
        else:
            # Replace only a bounded legacy unmarked LTM/Caveman section without truncating trailing user rules
            if "\n## Memoria LTM & " in text:
                head, tail = text.split("\n## Memoria LTM & ", 1)
                m_next = re.search(r"\n## (?!Token Efficiency|Efficienza Token|Caveman Mode|Workflow )", tail)
                rest_after = tail[m_next.start():] if m_next else ""
                text = head.rstrip() + "\n\n" + ai_kit_block + ("\n" + rest_after.lstrip("\n") if rest_after else "")
            else:
                text = text.rstrip() + "\n\n" + ai_kit_block
        agents_path.write_text(text, encoding="utf-8")
    else:
        lang = detect_lang(str(cfg.get("language", "auto")))
        tmp_slash = f"{normalize_tmp_dir(cfg.get('tmp_dir'))}/"
        docs_list = "\n".join(f"- `{d}`" for d in doc_files) if doc_files else "- `.harnkit/docs/ltm-operations.md`"
        if lang == "en":
            content = f"""# AGENTS.md — {cfg.get('project_name', project.name)} (AI-KIT Harness-Independent)

Shared instructions for any AI coding agent/harness ({', '.join(cfg.get('harnesses', []))}).

## Operational Rules

1. **Always fix verified issues**: when you find verified bugs, inconsistencies, duplicates, stale references, or technical gaps, fix them directly instead of only reporting them (ask confirmation only for destructive or irreversible actions).
2. **Read-only analysis**: if the user asks only to analyze/verify without modifications, remain strictly read-only.
3. **Automatic backup before edits (outside Git)**: before modifying project files, run `python .harnkit/scripts/backup.py --reason "<reason>"`.
4. **Never use inline scripts — Engineered scripts in `{tmp_slash}`**: always create temporary scripts in `{tmp_slash}` (parameterized, reusable, with `--help`/`Get-Help`) and promote useful ones to `scripts/` at session end.
5. **Consult `docs/` before acting**: read relevant project documentation before modifying code or configurations.
6. **Update `docs/` after discoveries**: keep project documentation aligned using the structured templates.
7. **Never infer**: report only verified facts; explicitly label any hypothesis as inferred.

{ai_kit_block}
## Project Documentation

{docs_list}
"""
        else:
            content = f"""# AGENTS.md — {cfg.get('project_name', project.name)} (AI-KIT Harness-Independent)

Istruzioni condivise per qualsiasi AI coding agent/harness ({', '.join(cfg.get('harnesses', []))}).

## Regole operative

1. **Correggi sempre i problemi rilevati**: quando individui bug, inconsistenze, duplicati, riferimenti obsoleti o gap tecnici verificati, correggili direttamente invece di limitarti a segnalarli (chiedi conferma solo per azioni distruttive o irreversibili).
2. **Analisi esplicita**: se l'utente chiede solo di analizzare/verificare senza modifiche, resta in sola lettura.
3. **Backup automatico prima di ogni modifica (fuori Git)**: prima di qualsiasi modifica ai file di progetto, esegui `python .harnkit/scripts/backup.py --reason "<motivo>"`.
4. **Mai scripting inline — Script ingegnerizzati in `{tmp_slash}`**: crea sempre script temporanei in `{tmp_slash}` (parametrici, riutilizzabili, con `--help`/`Get-Help`) e promuovi quelli utili in `scripts/` a fine sessione.
5. **Consultare `docs/` prima di operare**: leggere la documentazione di progetto pertinente prima di modificare codice o configurazioni.
6. **Aggiornare `docs/` dopo scoperte**: mantenere allineata la documentazione di progetto seguendo i template strutturati.
7. **Mai inferire**: solo fatti verificati, dichiarare ipotesi come tali.

{ai_kit_block}
## Documentazione del progetto

{docs_list}
"""
        agents_path.write_text(content, encoding="utf-8")

    harnesses = set(cfg.get("harnesses") or [])
    if "claude" in harnesses:
        claude_path = project / "CLAUDE.md"
        if not claude_path.exists():
            claude_path.write_text("@AGENTS.md\n", encoding="utf-8")
        cmd_dir = project / ".claude" / "commands"
        cmd_dir.mkdir(parents=True, exist_ok=True)
        (cmd_dir / "ai-kit.md").write_text(
            "Run the unified AI-KIT dispatcher for `$ARGUMENTS`:\n\n"
            "```bash\n"
            'python3 "$HOME/.agents/skills/harnkit/scripts/ai_kit.py" $ARGUMENTS\n'
            "```\n",
            encoding="utf-8",
        )

    if "copilot" in harnesses:
        gh_dir = project / ".github"
        gh_dir.mkdir(exist_ok=True)
        copilot_path = gh_dir / "copilot-instructions.md"
        if not copilot_path.exists():
            copilot_path.write_text(
                "# Copilot Instructions\n\nFollow all workspace instructions, operational rules, documentation paths, and LTM memory conventions defined in [AGENTS.md](../AGENTS.md).\n",
                encoding="utf-8",
            )


MANAGED_MCP_ENV_KEYS = ("TEAM_MEMORY_GIT_URL", "TEAM_MEMORY_BRANCH", "TEAM_MEMORY_AUTHOR", "TEAM_MEMORY_SUBDIR")


def _load_json_dict(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass
    return {}


def build_team_mcp_env(project: Path, cfg: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, str]:
    """Merge managed team-memory env into existing env, preserving user-added keys.

    If team_memory_gh_user / team_memory_git_email are set, git identity and a per-account
    credential helper are injected via GIT_CONFIG_COUNT/KEY_n/VALUE_n (no token on disk,
    no `gh auth switch`). Otherwise any existing GIT_CONFIG_* keys are kept untouched.
    """
    env = {k: v for k, v in (existing or {}).items() if k not in MANAGED_MCP_ENV_KEYS}
    env["TEAM_MEMORY_GIT_URL"] = cfg.get("team_memory_git_url", "")
    env["TEAM_MEMORY_BRANCH"] = cfg.get("team_memory_branch", "main")
    env["TEAM_MEMORY_AUTHOR"] = cfg.get("author", "")
    if cfg.get("team_memory_subdir"):
        env["TEAM_MEMORY_SUBDIR"] = cfg["team_memory_subdir"]

    gh_user = str(cfg.get("team_memory_gh_user", "") or "").strip()
    email = str(cfg.get("team_memory_git_email", "") or "").strip()
    if gh_user and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", gh_user):
        raise ValueError(f"Invalid team_memory_gh_user: {gh_user!r}")
    if gh_user or email:
        env = {k: v for k, v in env.items() if not k.startswith("GIT_CONFIG_")}
        pairs: list[tuple[str, str]] = []
        if gh_user:
            helper = (project / HARNKIT_DIR / "scripts" / "git_credential_gh_user.py").resolve().as_posix()
            py_cmd = resolve_python_cmd()
            py_q = shlex.quote(py_cmd) if ("/" in py_cmd or " " in py_cmd) else py_cmd
            # Empty value resets inherited helpers (GCM / gh active account) before ours.
            pairs.append(("credential.https://github.com.helper", ""))
            pairs.append(("credential.https://github.com.helper", f"!{py_q} {shlex.quote(helper)} --user {shlex.quote(gh_user)}"))
        u_name = str(cfg.get("author", "") or gh_user).strip()
        if u_name:
            pairs.append(("user.name", u_name))
        if email:
            pairs.append(("user.email", email))
        env["GIT_CONFIG_COUNT"] = str(len(pairs))
        for i, (k, v) in enumerate(pairs):
            env[f"GIT_CONFIG_KEY_{i}"] = k
            env[f"GIT_CONFIG_VALUE_{i}"] = v
    return env


def write_mcp_config(project: Path, cfg: dict[str, Any], dry_run: bool = False) -> bool:
    """Write team-memory server to .mcp.json (Claude/Cursor) and .vscode/mcp.json (Copilot)."""
    if not cfg.get("enable_team_mcp") or not cfg.get("write_mcp_json", True):
        return False
    if dry_run:
        return True
    server_path = cfg.get("mcp_server_path") or default_mcp_server_path()

    mcp_path = project / ".mcp.json"
    data = _load_json_dict(mcp_path)
    servers = data.setdefault("mcpServers", {})
    prev = servers.get("team-memory") or {}
    py_cmd = resolve_python_cmd()
    servers["team-memory"] = {
        **prev,
        "command": py_cmd,
        "args": [server_path],
        "env": build_team_mcp_env(project, cfg, prev.get("env")),
    }
    mcp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if "copilot" in [h.lower() for h in cfg.get("harnesses", [])]:
        vs_path = project / ".vscode" / "mcp.json"
        vs_data = _load_json_dict(vs_path)
        vs_servers = vs_data.setdefault("servers", {})
        vs_prev = vs_servers.get("team-memory") or {}
        vs_servers["team-memory"] = {
            **vs_prev,
            "type": "stdio",
            "command": py_cmd,
            "args": [server_path],
            "env": build_team_mcp_env(project, cfg, vs_prev.get("env")),
        }
        vs_path.parent.mkdir(exist_ok=True)
        vs_path.write_text(json.dumps(vs_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def run_ltm(project: Path, *args: str) -> dict:
    try:
        proc = subprocess.run(
            [sys.executable, ".harnkit/ltm/bin/ltm.py", *args],
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"rc": 124 if isinstance(exc, subprocess.TimeoutExpired) else 127, "error": str(exc)}
    out = proc.stdout.strip() or proc.stderr.strip()
    try:
        parsed = json.loads(out.splitlines()[-1]) if out else {"rc": proc.returncode}
        return parsed if isinstance(parsed, dict) else {"rc": proc.returncode, "output": out}
    except json.JSONDecodeError:
        return {"rc": proc.returncode, "output": out}


def apply_to_project(project: Path, cfg: dict[str, Any], dry_run: bool = False) -> dict:
    hybrid_detected = detect_hybrid_files(project)
    backup_dir: str | None = None
    backed_up: list[str] = []
    if cfg.get("create_backup", True):
        backup_dir, backed_up = create_backup(project, dry_run=dry_run)

    migrated: list[str] = []
    root_mig, manual_actions = migrate_legacy_root_to_harnkit(project, dry_run=dry_run)
    migrated.extend(root_mig)
    if cfg.get("migrate_hybrid", True):
        migrated.extend(migrate_kiro_dir(project, dry_run=dry_run))
        migrated.extend(migrate_hybrid_rules(project, cleanup_legacy=bool(cfg.get("cleanup_legacy", False)), dry_run=dry_run))

    if cfg.get("enable_ltm", True):
        setup_ltm(project, dry_run=dry_run)

    tmp_dir = normalize_tmp_dir(cfg.get("tmp_dir"))
    cfg["tmp_dir"] = tmp_dir
    if not dry_run:
        (project / tmp_dir).mkdir(parents=True, exist_ok=True)
        old_hk_tmp = project / HARNKIT_DIR / "tmp"
        if tmp_dir == "tmp" and old_hk_tmp.is_dir() and not any(old_hk_tmp.iterdir()):
            old_hk_tmp.rmdir()
    scaffolded_docs = scaffold_enterprise_docs(project, dry_run=dry_run) if cfg.get("enable_enterprise_docs", True) else []
    backup_script = install_backup_script(project, dry_run=dry_run)
    patch_gitignore(project, tmp_dir=tmp_dir, dry_run=dry_run)
    write_cross_harness_instructions(project, cfg, dry_run=dry_run)
    mcp_updated = write_mcp_config(project, cfg, dry_run=dry_run)
    team_tools = install_team_mcp_tools(project, cfg, dry_run=dry_run)

    if not dry_run:
        save_config(project, cfg)

    result: dict[str, Any] = {
        "project": cfg.get("project_name", project.name),
        "dry_run": dry_run,
        "config_file": AI_KIT_CONFIG_FILE,
        "hybrid_detected": hybrid_detected,
        "backup_dir": backup_dir,
        "backed_up": backed_up,
        "migrated_files": migrated,
        "manual_actions": manual_actions,
        "scaffolded_docs": scaffolded_docs,
        "backup_script": backup_script,
        "mcp_json_updated": mcp_updated,
        "mcp_reload_required": bool(mcp_updated and not dry_run),
        "team_mcp_tools": team_tools,
    }
    if mcp_updated and not dry_run:
        result["mcp_reload_note"] = "Reload MCP server / restart IDE if team-memory is already running."
    if not dry_run and cfg.get("enable_ltm", True):
        regen = run_ltm(project, "regenerate")
        health = run_ltm(project, "health")
        validate = run_ltm(project, "validate")
        result.update({
            "regenerated": regen.get("regenerated"),
            "health": health.get("overall"),
            "hook_status": health.get("hook_status"),
            "valid": validate.get("valid"),
            "issues": validate.get("issues"),
        })
    return result


def _print_setup_summary(results: list[dict[str, Any]]) -> None:
    for r in results:
        name = r.get("project", "?")
        if r.get("error"):
            print(f"[FAIL] {name}: {r['error']}")
            continue
        if r.get("cancelled"):
            print(f"[CANCELLED] {name}")
            continue
        mode = "DRY-RUN" if r.get("dry_run") else "OK"
        print(f"[{mode}] HARNKIT Setup — {name} (config: {r.get('config_file')})")
        if r.get("backup_dir"):
            print(f"  Backup  : {r['backup_dir']} ({len(r.get('backed_up') or [])} items)")
        mig = r.get("migrated_files") or []
        if mig:
            print(f"  Migrated: {len(mig)} item(s)")
        docs = r.get("scaffolded_docs") or []
        if docs:
            print(f"  Docs    : {len(docs)} template(s) created")
        if "health" in r:
            print(f"  LTM     : health={r.get('health')} valid={r.get('valid')}")
        if r.get("mcp_reload_note"):
            print(f"  MCP     : {r['mcp_reload_note']}")
        for hint in r.get("manual_actions") or []:
            print(f"  [MANUAL] {hint}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Interactive & re-runnable AI-KIT setup wizard.")
    parser.add_argument("projects", nargs="*", help="Target project path(s) (default: current directory in interactive mode)")
    parser.add_argument("-i", "--interactive", action="store_true", help="Force interactive wizard even when stdin is not a TTY")
    parser.add_argument("-y", "--yes", "--non-interactive", dest="non_interactive", action="store_true", help="Run non-interactively using .ai-kit.json + defaults")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    parser.add_argument("--cleanup-legacy", action="store_true", help="Remove legacy rule files after migrating to docs/migrated/")
    parser.add_argument("--no-backup", action="store_true", help="Skip pre-migration backup in .ai-kit-backup/")
    parser.add_argument("--backup-location", choices=["global", "local"], default=None, help="Where scripts/backup.py stores backups (global=~/.ai-kit-backups or local=.ai-kit-backup)")
    parser.add_argument("--tmp-dir", default=None, help="Relative folder for temporary engineered scripts (default: tmp)")
    parser.add_argument("--profile", choices=["minimal", "standard", "enterprise"], default=None, help="Onboarding preset profile")
    parser.add_argument("--lang", choices=["auto", "en", "it"], default=None, help="Preferred CLI language (auto=OS locale, en, it)")
    parser.add_argument("--log-retention-days", type=int, default=None, help="NDJSON log retention days before purge (default: 7, 0=disable)")
    parser.add_argument("--policy-url", default=None, help="HTTPS URL to sync org ai-kit.policy.json during updates")
    parser.add_argument("--install-hooks", action="store_true", help="Install Git pre-commit (secret scan) and pre-push (ci-check) hooks")
    parser.add_argument("--team-git-url", default="", help="Enable team-memory-mcp with shared Git URL (or set AI_KIT_TEAM_GIT_URL)")
    parser.add_argument("--team-branch", default="", help="Team memory Git branch (default: main or AI_KIT_TEAM_BRANCH)")
    parser.add_argument("--team-subdir", default=None, help="Subfolder inside team memory repo (e.g. docs)")
    parser.add_argument("--team-gh-user", default=None, help="GitHub account (logged in gh) used to push team memory, without gh auth switch")
    parser.add_argument("--team-git-email", default=None, help="Commit email for team memory (e.g. <id>+<user>@users.noreply.github.com)")
    parser.add_argument("--author", default=None, help="Author name for AGENTS/team records (overrides .ai-kit.json)")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of human-friendly summary")
    args = parser.parse_args()

    use_interactive = args.interactive or (not args.non_interactive and sys.stdin.isatty())
    targets = args.projects if args.projects else (["."] if use_interactive else [])
    if not targets:
        parser.error("Provide at least one project path (or run interactively).")

    results = []
    for arg in targets:
        p = Path(arg).resolve()
        if not p.is_dir():
            results.append({"project": arg, "error": "not a directory"})
            continue

        cfg = load_config(p)
        if args.cleanup_legacy:
            cfg["cleanup_legacy"] = True
        if args.no_backup:
            cfg["create_backup"] = False
        if args.backup_location:
            cfg["backup_location"] = args.backup_location
        if args.tmp_dir is not None:
            cfg["tmp_dir"] = normalize_tmp_dir(args.tmp_dir)
        if args.lang:
            cfg["language"] = args.lang
        if args.log_retention_days is not None:
            cfg["log_retention_days"] = max(0, args.log_retention_days)
        if args.policy_url is not None:
            cfg["policy_url"] = args.policy_url.strip()
        if args.install_hooks:
            cfg["install_hooks"] = True
        if args.profile == "minimal":
            cfg["enable_ltm"] = False
            cfg["enable_enterprise_docs"] = False
            cfg["enable_caveman"] = False
        elif args.profile == "standard":
            cfg["enable_ltm"] = True
            cfg["enable_enterprise_docs"] = True
            cfg["enable_caveman"] = True
        elif args.profile == "enterprise":
            cfg["enable_ltm"] = True
            cfg["enable_enterprise_docs"] = True
            cfg["enable_caveman"] = True
            cfg["backup_location"] = args.backup_location or "global"
            if (p / ".git").exists():
                cfg["install_hooks"] = True
            policy_file = p / HARNKIT_DIR / "policy.json"
            if not policy_file.exists() and not args.dry_run:
                policy_file.parent.mkdir(parents=True, exist_ok=True)
                policy_file.write_text(
                    json.dumps(
                        {
                            "require_backup": True,
                            "require_team_mcp": False,
                            "block_secrets": True,
                            "required_docs": ["README.md", "architecture.md", "decisions.md", "lessons.md", "security.md"],
                        },
                        indent=2,
                    ) + "\n",
                    encoding="utf-8",
                )
        team_url = args.team_git_url.strip() or os.environ.get("AI_KIT_TEAM_GIT_URL", "").strip()
        team_branch = args.team_branch.strip() or os.environ.get("AI_KIT_TEAM_BRANCH", "").strip()
        if team_url:
            cfg["enable_team_mcp"] = True
            cfg["team_memory_git_url"] = team_url
        if team_branch:
            cfg["team_memory_branch"] = team_branch
        for arg_val, key in (
            (args.team_subdir, "team_memory_subdir"),
            (args.team_gh_user, "team_memory_gh_user"),
            (args.team_git_email, "team_memory_git_email"),
            (args.author, "author"),
        ):
            if arg_val is not None:
                cfg[key] = arg_val.strip()

        dry_run = args.dry_run
        if use_interactive:
            cfg, wiz_dry, cancelled = run_interactive_wizard(p, cfg, detect_hybrid_files(p))
            if cancelled:
                results.append({"project": p.name, "cancelled": True})
                continue
            dry_run = dry_run or wiz_dry

        res = apply_to_project(p, cfg, dry_run=dry_run)
        if not dry_run and cfg.get("install_hooks") and (p / ".git").exists():
            try:
                import hooks_mgr
                res["hooks"] = hooks_mgr.install_hooks(p)
            except Exception as exc:
                res["hooks"] = {"ok": False, "error": str(exc)}
        results.append(res)

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        _print_setup_summary(results)
    has_err = any(
        bool(r.get("error")) or (isinstance(r.get("hooks"), dict) and r["hooks"].get("ok") is False)
        for r in results
    )
    return 1 if has_err else 0


if __name__ == "__main__":
    try:
        if str(RESOURCES) not in sys.path:
            sys.path.insert(0, str(RESOURCES))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("ai_kit_setup.py", main))
    except ImportError:
        try:
            raise SystemExit(main())
        except (KeyboardInterrupt, EOFError):
            print("\n[OK] Setup cancelled.")
            raise SystemExit(130)
    except (KeyboardInterrupt, EOFError):
        print("\n[OK] Setup cancelled.")
        raise SystemExit(130)
