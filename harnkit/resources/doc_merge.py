#!/usr/bin/env python3
"""doc_merge.py — Native AI-KIT Markdown deduplication, conflict merge, and LTM-to-Shared promotion.

Zero-dependency (Python 3.10+ stdlib) tool to:
1. Detect IDENTICAL, REDUNDANT, and CONFLICT sections across docs/ and shared team-memory.
2. Merge identical sections safely (preserving Git account attribution) and surface conflicts for human choice.
3. Promote local LTM entries (`ltm/store/checkpoints.jsonl`) to shared docs/team-memory with secret scanning.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

AUTHOR_TAG_RE = re.compile(r'<!--\s*ai-kit:author="([^"]+)"(?:\s+updated="([^"]+)")?\s*-->')
BOLD_AUTHOR_RE = re.compile(r"^\s*[-*]?\s*\*\*Author:\*\*\s*(.+)$", re.MULTILINE)
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
NUM_OR_PORT_RE = re.compile(r"\b(?:\d+(?:\.\d+)?|true|false|enabled|disabled|on|off)\b", re.IGNORECASE)
NEGATION_WORDS = frozenset({
    "never", "no", "not", "forbidden", "disallow", "disabled", "must not", "don't", "cannot",
    "mai", "vietato", "disabilitato", "proibito", "non",
})
POSITIVE_WORDS = frozenset({
    "always", "must", "required", "enabled", "allow", "mandatory",
    "sempre", "obbligatorio", "abilitato", "consentito",
})


@dataclass
class DocSection:
    file: str
    heading: str
    norm_heading: str
    level: int
    body: str
    authors: list[str]
    start_line: int
    end_line: int


@dataclass
class MergeFinding:
    kind: str  # IDENTICAL | REDUNDANT | CONFLICT | GIT_CONFLICT
    similarity: float
    reason: str
    section_a: dict[str, Any]
    section_b: dict[str, Any] | None = None


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _safe_rel(path: Path, root: Path) -> str:
    resolved = path.resolve()
    root_res = root.resolve()
    try:
        return resolved.relative_to(root_res).as_posix()
    except ValueError as exc:
        raise ValueError(f"Path outside root boundary: {path}") from exc


def resolve_git_account(project_dir: Path, explicit_author: str = "") -> str:
    """Resolve current user's Git account as 'Name <email>' when available."""
    if explicit_author.strip():
        return explicit_author.strip()
    env_author = os.environ.get("TEAM_MEMORY_AUTHOR", "").strip()
    if env_author:
        return env_author
    try:
        name = subprocess.run(
            ["git", "config", "user.name"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        email = subprocess.run(
            ["git", "config", "user.email"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if name and email:
            return f"{name} <{email}>"
        if name:
            return name
    except Exception:
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or "team-member"


def git_file_author(path: Path, repo_root: Path) -> str:
    """Return last Git commit author for a file, or empty string if unavailable."""
    try:
        res = subprocess.run(
            ["git", "log", "-1", "--format=%an <%ae>", "--", str(path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def format_author_tag(authors: list[str], updated: str = "") -> str:
    unique = []
    seen = set()
    for a in authors:
        clean = a.strip()
        if clean and clean not in seen:
            seen.add(clean)
            unique.append(clean)
    ts = updated or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f'<!-- ai-kit:author="{"; ".join(unique)}" updated="{ts}" -->'


def extract_authors_from_text(text: str, fallback: str = "") -> list[str]:
    authors: list[str] = []
    for m in AUTHOR_TAG_RE.finditer(text):
        for part in m.group(1).split(";"):
            p = part.strip()
            if p and p not in authors:
                authors.append(p)
    for m in BOLD_AUTHOR_RE.finditer(text):
        p = m.group(1).strip()
        if p and p not in authors:
            authors.append(p)
    if not authors and fallback:
        authors.append(fallback)
    return authors


def _normalize_text(text: str) -> str:
    cleaned = AUTHOR_TAG_RE.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return cleaned


def _normalize_heading(heading: str) -> str:
    h = re.sub(r"[^\w\s-]", "", heading.lower())
    return re.sub(r"\s+", " ", h).strip()


def parse_markdown_sections(path: Path, root: Path, fallback_author: str = "") -> list[DocSection]:
    rel = _safe_rel(path, root)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    sections: list[DocSection] = []
    cur_heading = "(root)"
    cur_level = 0
    cur_start = 1
    buf: list[str] = []

    def _flush(end_line: int) -> None:
        body = "\n".join(buf).strip()
        if not body:
            return
        authors = extract_authors_from_text(body, fallback=fallback_author)
        sections.append(
            DocSection(
                file=rel,
                heading=cur_heading,
                norm_heading=_normalize_heading(cur_heading),
                level=cur_level,
                body=body,
                authors=authors,
                start_line=cur_start,
                end_line=end_line,
            )
        )

    for idx, line in enumerate(lines, start=1):
        m = HEADING_RE.match(line)
        if m:
            _flush(idx - 1)
            cur_level = len(m.group(1))
            cur_heading = m.group(2).strip()
            cur_start = idx
            buf = []
        else:
            buf.append(line)
    _flush(len(lines))
    return sections


def _has_conflicting_values(text_a: str, text_b: str) -> tuple[bool, str]:
    """Detect opposing polarity or differing numbers/booleans in comparable sections."""
    low_a = AUTHOR_TAG_RE.sub("", text_a).lower()
    low_b = AUTHOR_TAG_RE.sub("", text_b).lower()

    vals_a = set(NUM_OR_PORT_RE.findall(low_a))
    vals_b = set(NUM_OR_PORT_RE.findall(low_b))
    if vals_a and vals_b and vals_a != vals_b:
        diff = (vals_a ^ vals_b)
        return True, f"differing values/flags: {', '.join(sorted(diff)[:6])}"

    tokens_a = set(re.findall(r"\b\w+\b", low_a))
    tokens_b = set(re.findall(r"\b\w+\b", low_b))
    neg_a = bool(tokens_a & NEGATION_WORDS)
    pos_a = bool(tokens_a & POSITIVE_WORDS)
    neg_b = bool(tokens_b & NEGATION_WORDS)
    pos_b = bool(tokens_b & POSITIVE_WORDS)
    if (neg_a and pos_b and not neg_b) or (neg_b and pos_a and not neg_a):
        return True, "opposing rule polarity (allow/require vs forbid/never)"

    return False, ""


MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+\.md)(?:#[^)]*)?\)")


def _check_broken_links(md_file: Path, label_root: Path) -> list[MergeFinding]:
    """Detect broken relative .md links inside a Markdown file (ignoring fenced code blocks)."""
    broken: list[MergeFinding] = []
    rel = _safe_rel(md_file, label_root)
    in_fence = False
    for idx, line in enumerate(md_file.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for m in MD_LINK_RE.finditer(line):
            target = m.group(1)
            if target.startswith(("http://", "https://", "file://", "mailto:", "#")):
                continue
            resolved = (md_file.parent / target).resolve()
            if not resolved.exists():
                broken.append(
                    MergeFinding(
                        kind="BROKEN_LINK",
                        similarity=0.0,
                        reason=f"Broken markdown link to '{target}' at line {idx}",
                        section_a={"file": rel, "heading": f"line {idx}", "authors": []},
                    )
                )
    return broken


def detect_text_conflicts(candidate: str, existing_items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Compare candidate text against (label, text) items for potential conflicts."""
    norm_cand = _normalize_text(candidate)
    if len(norm_cand) < 15:
        return []
    hits: list[dict[str, Any]] = []
    for label, text in existing_items:
        norm_ex = _normalize_text(text)
        if len(norm_ex) < 15:
            continue
        ratio = difflib.SequenceMatcher(None, norm_cand, norm_ex).ratio()
        is_conf, reason = _has_conflicting_values(candidate, text)
        if is_conf and ratio >= 0.40:
            hits.append({"target": label, "similarity": round(ratio, 3), "reason": reason})
    return hits


def _collect_markdown_files(docs_dir: Path) -> list[Path]:
    if not docs_dir.is_dir():
        return []
    docs_root_res = docs_dir.resolve()
    skip_dirs = {".git", "assets", "__pycache__"}
    files: list[Path] = []
    for p in sorted(docs_dir.rglob("*.md"), key=lambda x: x.as_posix().lower()):
        if p.is_symlink():
            continue
        if any(part in skip_dirs for part in p.relative_to(docs_dir).parts):
            continue
        if p.name.lower() == "readme.md":
            continue
        try:
            if not p.resolve().is_relative_to(docs_root_res):
                continue
        except OSError:
            continue
        files.append(p)
    return files


def analyze_docs(
    project_dir: Path,
    shared_docs_dir: Path | None = None,
    use_git_authors: bool = True,
) -> dict[str, Any]:
    """Analyze local docs/ (and optional shared team-memory docs) for duplicates & conflicts."""
    docs_dir = project_dir / "docs"
    all_sections: list[DocSection] = []
    findings: list[MergeFinding] = []

    def _ingest_root(base_dir: Path, label_root: Path) -> None:
        for md_file in _collect_markdown_files(base_dir):
            try:
                rel = _safe_rel(md_file, label_root)
            except ValueError:
                continue
            text = md_file.read_text(encoding="utf-8", errors="replace")
            if "<<<<<<<" in text and "=======" in text and ">>>>>>>" in text:
                findings.append(
                    MergeFinding(
                        kind="GIT_CONFLICT",
                        similarity=1.0,
                        reason="Unresolved Git conflict markers found",
                        section_a={"file": rel, "heading": "(git conflict)", "authors": []},
                    )
                )
            fb = git_file_author(md_file, label_root) if use_git_authors else ""
            all_sections.extend(parse_markdown_sections(md_file, label_root, fallback_author=fb))
            findings.extend(_check_broken_links(md_file, label_root))

    _ingest_root(docs_dir, project_dir)
    if shared_docs_dir and shared_docs_dir.is_dir() and shared_docs_dir.resolve() != docs_dir.resolve():
        _ingest_root(shared_docs_dir, shared_docs_dir)

    for i in range(len(all_sections)):
        sa = all_sections[i]
        norm_a = _normalize_text(sa.body)
        if len(norm_a) < 25:
            continue
        for j in range(i + 1, len(all_sections)):
            sb = all_sections[j]
            if sa.file == sb.file and sa.start_line == sb.start_line:
                continue
            norm_b = _normalize_text(sb.body)
            if len(norm_b) < 25:
                continue

            same_heading = (
                sa.norm_heading
                and sa.norm_heading == sb.norm_heading
                and sa.norm_heading not in ("root", "overview", "notes")
            )
            ratio = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
            is_conflict, conflict_reason = _has_conflicting_values(sa.body, sb.body)

            if is_conflict and (same_heading or ratio >= 0.50):
                findings.append(
                    MergeFinding(
                        kind="CONFLICT",
                        similarity=round(ratio, 3),
                        reason=conflict_reason,
                        section_a=asdict(sa),
                        section_b=asdict(sb),
                    )
                )
            elif ratio >= 0.92:
                findings.append(
                    MergeFinding(
                        kind="IDENTICAL",
                        similarity=round(ratio, 3),
                        reason="Nearly identical section content",
                        section_a=asdict(sa),
                        section_b=asdict(sb),
                    )
                )
            elif (same_heading or ratio >= 0.65) and ratio >= 0.65:
                findings.append(
                    MergeFinding(
                        kind="REDUNDANT",
                        similarity=round(ratio, 3),
                        reason="Redundant overlapping section",
                        section_a=asdict(sa),
                        section_b=asdict(sb),
                    )
                )

    counts = {
        "IDENTICAL": sum(1 for f in findings if f.kind == "IDENTICAL"),
        "REDUNDANT": sum(1 for f in findings if f.kind == "REDUNDANT"),
        "CONFLICT": sum(1 for f in findings if f.kind == "CONFLICT"),
        "GIT_CONFLICT": sum(1 for f in findings if f.kind == "GIT_CONFLICT"),
        "BROKEN_LINK": sum(1 for f in findings if f.kind == "BROKEN_LINK"),
    }
    return {
        "ok": True,
        "sections_scanned": len(all_sections),
        "counts": counts,
        "findings": [asdict(f) for f in findings],
    }


def _resolve_harnkit_script(project_dir: Path, name: str) -> Path | None:
    for cand in (
        project_dir / ".harnkit" / "scripts" / name,
        Path(__file__).resolve().parent / name,
        project_dir / "scripts" / name,
    ):
        if cand.is_file():
            return cand
    return None


def _run_backup(project_dir: Path, reason: str) -> None:
    bk = _resolve_harnkit_script(project_dir, "backup.py")
    if bk is not None:
        subprocess.run(
            [sys.executable, str(bk), "--project", str(project_dir), "--reason", reason],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )


def _scan_secrets(project_dir: Path, target_files: list[Path]) -> list[dict[str, Any]]:
    sg = _resolve_harnkit_script(project_dir, "secret_guard.py")
    if sg is None:
        return [{"source": "secret_guard", "line": 0, "kind": "scan_error", "preview": "secret_guard.py not found (fail-closed)"}]
    try:
        if str(sg.parent) not in sys.path:
            sys.path.insert(0, str(sg.parent))
        import secret_guard  # noqa: WPS433

        existing = [f for f in target_files if f.is_file()]
        return secret_guard.scan_paths(existing)
    except Exception as exc:
        return [{"source": "secret_guard", "line": 0, "kind": "scan_error", "preview": str(exc)}]


def apply_identical_merges(project_dir: Path, analysis: dict[str, Any]) -> dict[str, Any]:
    """Safely collapse IDENTICAL sections in local docs/, preserving all authors."""
    identical = [f for f in analysis.get("findings", []) if f["kind"] == "IDENTICAL"]
    if not identical:
        return {"merged": 0, "modified_files": []}

    _run_backup(project_dir, "doc-merge identical auto-collapse")
    modified: set[Path] = set()
    merged_count = 0

    for item in identical:
        sa = item["section_a"]
        sb = item["section_b"]
        if not sb:
            continue
        pa = (project_dir / sa["file"]).resolve()
        pb = (project_dir / sb["file"]).resolve()
        if not pa.is_file() or not pb.is_file():
            continue
        # Only mutate files inside project_dir/docs
        try:
            _safe_rel(pa, project_dir / "docs")
            _safe_rel(pb, project_dir / "docs")
        except ValueError:
            continue

        all_authors = list(dict.fromkeys([*sa.get("authors", []), *sb.get("authors", [])]))
        tag = format_author_tag(all_authors)

        # Update attribution tag on section A only if B is also located
        text_a = pa.read_text(encoding="utf-8", errors="replace")
        text_b = pb.read_text(encoding="utf-8", errors="replace")
        heading_prefix = f"{'#' * max(1, sb.get('level', 2))} {sb['heading']}" if sb.get("level", 0) > 0 else ""
        if heading_prefix:
            pat_b = re.compile(re.escape(heading_prefix) + r"\r?\n+" + re.escape(sb["body"]))
        else:
            pat_b = re.compile(re.escape(sb["body"]))
        m_b = pat_b.search(text_b)
        if sa["body"] in text_a and m_b is not None:
            cleaned_body = AUTHOR_TAG_RE.sub("", sa["body"]).strip()
            new_block = f"{tag}\n{cleaned_body}"
            _atomic_write(pa, text_a.replace(sa["body"], new_block, 1))
            modified.add(pa)
            # Re-read if same file
            if pb == pa:
                text_b = pa.read_text(encoding="utf-8", errors="replace")
                m_b = pat_b.search(text_b)
            if m_b is not None:
                updated_b = re.sub(r"\n{3,}", "\n\n", text_b[:m_b.start()] + text_b[m_b.end():]).strip() + "\n"
                _atomic_write(pb, updated_b)
                modified.add(pb)
                merged_count += 1

    sec_findings = _scan_secrets(project_dir, sorted(modified))
    return {
        "merged": merged_count,
        "modified_files": [str(p) for p in sorted(modified)],
        "secret_findings": sec_findings,
    }


def promote_ltm_to_shared(
    project_dir: Path,
    checkpoint_id: str = "",
    target_doc: str = "docs/decisions.md",
    explicit_author: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Promote a local LTM checkpoint entry into shared docs/ with secret & conflict checks."""
    ckpt_file = project_dir / ".harnkit" / "ltm" / "store" / "checkpoints.jsonl"
    if not ckpt_file.is_file():
        ckpt_file = project_dir / "ltm" / "store" / "checkpoints.jsonl"
    if not ckpt_file.is_file():
        return {"ok": False, "error": f"Missing {ckpt_file}"}

    records: list[dict[str, Any]] = []
    for line in ckpt_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    if not records:
        return {"ok": False, "error": "No checkpoints in LTM store."}

    chosen = None
    if checkpoint_id:
        for r in records:
            if r.get("id") == checkpoint_id:
                chosen = r
                break
        if chosen is None:
            return {"ok": False, "error": f"Checkpoint '{checkpoint_id}' not found."}
    else:
        chosen = records[-1]

    summary = str(chosen.get("summary") or chosen.get("goal") or "").strip()
    decisions = chosen.get("decisions") or []
    body_lines = [summary]
    if decisions:
        body_lines.append("")
        body_lines.extend(f"- {d}" for d in decisions)
    candidate_body = "\n".join(line for line in body_lines if line is not None).strip()

    # 1. Secret & PII scan on candidate text (fail-closed)
    sg = _resolve_harnkit_script(project_dir, "secret_guard.py")
    if sg is None:
        return {"ok": False, "error": "secret_guard.py not found; promotion blocked (fail-closed)."}
    try:
        if str(sg.parent) not in sys.path:
            sys.path.insert(0, str(sg.parent))
        import secret_guard  # noqa: WPS433

        hits = secret_guard.scan_text(candidate_body, source=f"ltm:{chosen.get('id', 'latest')}", include_pii=True)
    except Exception as exc:
        return {"ok": False, "error": f"secret_guard scan failed; promotion blocked (fail-closed): {exc}"}
    if hits:
        return {"ok": False, "error": "Secret/PII detected in local checkpoint; promotion blocked.", "secrets": hits}

    docs_root = (project_dir / "docs").resolve()
    target_path = (project_dir / target_doc).resolve()
    try:
        _safe_rel(target_path, docs_root)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if target_path.suffix.lower() != ".md":
        return {"ok": False, "error": f"Promotion target must be a .md file under docs/: {target_doc}"}

    # 2. Check redundancy/conflict against existing target doc
    conflicts: list[dict[str, Any]] = []
    if target_path.is_file():
        for sec in parse_markdown_sections(target_path, project_dir):
            ratio = difflib.SequenceMatcher(None, _normalize_text(candidate_body), _normalize_text(sec.body)).ratio()
            is_conf, reason = _has_conflicting_values(candidate_body, sec.body)
            if ratio >= 0.85:
                conflicts.append({"kind": "IDENTICAL", "heading": sec.heading, "similarity": round(ratio, 3)})
            elif is_conf and ratio >= 0.45:
                conflicts.append({"kind": "CONFLICT", "heading": sec.heading, "reason": reason})

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "checkpoint_id": chosen.get("id"),
            "target": _safe_rel(target_path, project_dir),
            "conflicts": conflicts,
            "preview": candidate_body,
        }

    if any(c["kind"] == "CONFLICT" for c in conflicts):
        return {
            "ok": False,
            "error": "Conflict detected with existing shared documentation. Resolve before promoting.",
            "conflicts": conflicts,
        }

    _run_backup(project_dir, f"promote {chosen.get('id', 'ltm')} to {target_doc}")
    author = resolve_git_account(project_dir, explicit_author)
    tag = format_author_tag([author])
    date_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    heading = f"## {date_str} — {summary[:72]}"
    block = f"\n{heading}\n{tag}\n{candidate_body}\n"

    existing = target_path.read_text(encoding="utf-8", errors="replace") if target_path.is_file() else f"# {target_path.stem.title()}\n"
    _atomic_write(target_path, existing.rstrip() + "\n" + block)

    # Mark checkpoint as promoted in LTM store
    chosen["promoted_to"] = _safe_rel(target_path, project_dir)
    chosen["promoted_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _atomic_write(ckpt_file, "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")

    return {
        "ok": True,
        "checkpoint_id": chosen.get("id"),
        "target": _safe_rel(target_path, project_dir),
        "author": author,
        "conflicts": conflicts,
    }


def _discover_shared_cache(project_dir: Path) -> Path | None:
        # Check .mcp.json and .vscode/mcp.json for team-memory cache
    for rel_mcp in (".mcp.json", ".vscode/mcp.json"):
        mcp_file = project_dir / rel_mcp
        if mcp_file.is_file():
            try:
                data = json.loads(mcp_file.read_text(encoding="utf-8", errors="replace"))
                srvs = data.get("mcpServers") or data.get("servers") or {}
                env = (srvs.get("team-memory") or {}).get("env") or {}
                local_cache = env.get("TEAM_MEMORY_LOCAL_CACHE", "")
                if local_cache and Path(local_cache).is_dir():
                    base = Path(local_cache).resolve()
                    sub = str(env.get("TEAM_MEMORY_SUBDIR", "")).strip("/\\")
                    if not sub:
                        return base
                    cand = (base / sub).resolve()
                    if not cand.is_relative_to(base):
                        return None
                    return cand
            except Exception:
                pass
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AI-KIT Doc Merge & LTM-to-Shared Promotion (stdlib-only)."
    )
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--shared", action="store_true", help="Include configured team-memory cache in scan")
    parser.add_argument("--apply", action="store_true", help="Auto-collapse IDENTICAL sections with backup")
    parser.add_argument("--promote", action="store_true", help="Promote an LTM checkpoint to shared docs")
    parser.add_argument("--id", default="", help="LTM checkpoint ID to promote (default: latest)")
    parser.add_argument("--target", default="docs/decisions.md", help="Target shared doc for --promote")
    parser.add_argument("--author", default="", help="Override Git account attribution")
    parser.add_argument("--dry-run", action="store_true", help="Preview without modifying files")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    proj = Path(args.project).expanduser().resolve()

    if args.promote:
        res = promote_ltm_to_shared(
            proj,
            checkpoint_id=args.id,
            target_doc=args.target,
            explicit_author=args.author,
            dry_run=args.dry_run,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            if res.get("ok"):
                print(f"[OK] Promoted {res.get('checkpoint_id')} -> {res.get('target')} (author: {res.get('author', 'preview')})")
            else:
                print(f"[ERR] {res.get('error')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    shared_dir = _discover_shared_cache(proj) if args.shared else None
    analysis = analyze_docs(proj, shared_docs_dir=shared_dir)
    out: dict[str, Any] = {"analysis": analysis}
    if args.apply and not args.dry_run:
        out["apply"] = apply_identical_merges(proj, analysis)

    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        c = analysis["counts"]
        print(
            f"[DOC-MERGE] scanned={analysis['sections_scanned']} | "
            f"IDENTICAL={c['IDENTICAL']} REDUNDANT={c['REDUNDANT']} "
            f"CONFLICT={c['CONFLICT']} GIT_CONFLICT={c['GIT_CONFLICT']} BROKEN_LINK={c['BROKEN_LINK']}"
        )
        for f in analysis["findings"]:
            sa = f["section_a"]
            sb = f.get("section_b") or {}
            b_desc = f" <-> {sb.get('file')} ({sb.get('heading')})" if sb else ""
            print(f"  [{f['kind']}] {sa.get('file')} ({sa.get('heading')}){b_desc} — {f['reason']}")
        if "apply" in out:
            print(f"[APPLIED] merged={out['apply']['merged']} files={out['apply']['modified_files']}")
    return 0


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("doc_merge.py", main))
    except ImportError:
        raise SystemExit(main())
