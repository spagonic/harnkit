#!/usr/bin/env python3
"""context_pack.py — Stdlib BM25 Context Packer & Doc/Rule Drift Detector for HARNKIT.

Features:
  - Local BM25 retrieval over docs/, AGENTS.md, and .harnkit/ltm/ (zero vector DB)
  - Token-budgeted snippet packing for lean agent prompts
  - Drift detection: flags referenced local file/script paths in AGENTS.md / docs/*.md
    that no longer exist in the repository
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
PATH_REF_RE = re.compile(
    r"`((?:\.harnkit/|harnkit/|scripts/|docs/|team-memory-mcp/|caveman/|tests/)[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+)`"
)
STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "not", "but", "was",
    "you", "your", "can", "will", "has", "have", "per", "con", "che", "non", "una",
    "uno", "del", "della", "dei", "degli", "nel", "nella", "sul", "sulla", "come",
})
SKIP_PARTS = frozenset({".git", "backup", "__pycache__", "node_modules", ".venv", "venv", "tmp", "dist"})
IGNORE_PLACEHOLDERS = ("YYYY", "XXXX", "<", ">", "*", "sample", "example", "my-project")
OPTIONAL_PATHS = frozenset({
    ".harnkit/overrides.md",
    ".harnkit/pricing.json",
    ".harnkit/audit/agent-audit.jsonl",
})


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text) if t.lower() not in STOPWORDS]


def _est_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def _iter_corpus_files(project: Path) -> list[Path]:
    files: list[Path] = []
    agents = project / "AGENTS.md"
    if agents.is_file():
        files.append(agents)
    for base in (project / "docs", project / ".harnkit" / "ltm"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            if any(part in SKIP_PARTS for part in p.relative_to(project).parts):
                continue
            if p.suffix.lower() in (".md", ".txt", ".json", ".jsonl"):
                files.append(p)
    return files


def _chunk_file(project: Path, path: Path, max_chars: int = 900) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    rel = str(path.relative_to(project)).replace("\\", "/")
    blocks = [b.strip() for b in re.split(r"\n{2,}", text) if b.strip()]
    chunks: list[dict[str, Any]] = []
    buf = ""
    for blk in blocks:
        if buf and len(buf) + len(blk) + 2 > max_chars:
            chunks.append({"path": rel, "text": buf})
            buf = blk[:max_chars]
        else:
            buf = f"{buf}\n\n{blk}" if buf else blk[:max_chars]
    if buf:
        chunks.append({"path": rel, "text": buf})
    return chunks


def pack_context(
    project: Path,
    query: str,
    budget_tokens: int = 1200,
    top_k: int = 8,
) -> dict[str, Any]:
    """Rank project doc/LTM chunks with BM25 and pack them within `budget_tokens`."""
    root = project.resolve()
    q_tokens = _tokenize(query)
    if not q_tokens:
        return {"ok": True, "query": query, "budget_tokens": budget_tokens, "used_tokens": 0, "chunks": []}

    chunks: list[dict[str, Any]] = []
    for f in _iter_corpus_files(root):
        chunks.extend(_chunk_file(root, f))

    if not chunks:
        return {"ok": True, "query": query, "budget_tokens": budget_tokens, "used_tokens": 0, "chunks": []}

    doc_tokens: list[list[str]] = [_tokenize(c["text"]) for c in chunks]
    doc_lens = [len(dt) for dt in doc_tokens]
    avgdl = (sum(doc_lens) / len(doc_lens)) if doc_lens else 1.0
    n_docs = len(chunks)
    df: Counter[str] = Counter()
    for dts in doc_tokens:
        for tok in set(dts):
            df[tok] += 1

    k1 = 1.5
    b = 0.75
    scored: list[tuple[float, dict[str, Any]]] = []
    for c, dts, dlen in zip(chunks, doc_tokens, doc_lens, strict=True):
        if not dts:
            continue
        tf = Counter(dts)
        score = 0.0
        for q in q_tokens:
            f_q = tf.get(q, 0)
            if f_q == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
            denom = f_q + k1 * (1.0 - b + b * (dlen / max(avgdl, 1.0)))
            score += idf * ((f_q * (k1 + 1.0)) / denom)
        if score > 0:
            scored.append((score, c))

    scored.sort(key=lambda item: -item[0])
    packed: list[dict[str, Any]] = []
    used = 0
    for score, chunk in scored[: max(1, top_k * 2)]:
        if len(packed) >= max(1, top_k):
            break
        est = _est_tokens(chunk["text"])
        if packed and used + est > budget_tokens:
            continue
        if not packed and est > budget_tokens and budget_tokens > 0:
            max_ch = max(40, budget_tokens * 4)
            trimmed = chunk["text"][:max_ch]
            packed.append({
                "path": chunk["path"],
                "score": round(score, 4),
                "estimated_tokens": _est_tokens(trimmed),
                "text": trimmed,
            })
            used += _est_tokens(trimmed)
            break
        packed.append({
            "path": chunk["path"],
            "score": round(score, 4),
            "estimated_tokens": est,
            "text": chunk["text"],
        })
        used += est

    return {
        "ok": True,
        "query": query,
        "budget_tokens": budget_tokens,
        "used_tokens": used,
        "chunks": packed,
    }


def detect_drift(project: Path) -> dict[str, Any]:
    """Scan AGENTS.md and docs/*.md for stale local file references."""
    root = project.resolve()
    targets: list[Path] = []
    if (root / "AGENTS.md").is_file():
        targets.append(root / "AGENTS.md")
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            if not any(part in SKIP_PARTS for part in md.relative_to(root).parts):
                targets.append(md)

    findings: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for md in targets:
        try:
            lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel_md = str(md.relative_to(root)).replace("\\", "/")
        for idx, line in enumerate(lines, start=1):
            for match in PATH_REF_RE.finditer(line):
                ref = match.group(1)
                if any(ph in ref for ph in IGNORE_PLACEHOLDERS) or ref in OPTIONAL_PATHS:
                    continue
                if (rel_md, ref) in seen:
                    continue
                candidate = root / ref
                if not candidate.exists():
                    matches: list[str] = []
                    name = Path(ref).name
                    for alt_dir in ("harnkit/scripts", "harnkit/resources", ".harnkit/scripts", ".harnkit/docs"):
                        if (root / alt_dir / name).exists():
                            matches.append(f"{alt_dir}/{name}")
                    hint = matches[0] if len(matches) == 1 else ""
                    seen.add((rel_md, ref))
                    entry: dict[str, str] = {
                        "doc": rel_md,
                        "line": str(idx),
                        "missing_path": ref,
                    }
                    if hint:
                        entry["hint"] = hint
                    findings.append(entry)

    return {
        "ok": len(findings) == 0,
        "project": str(root),
        "scanned_docs": len(targets),
        "drift_count": len(findings),
        "findings": findings,
    }


def _atomic_write_text(target: Path, content: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".drift.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def fix_drift(project: Path) -> dict[str, Any]:
    """Auto-fix drift entries that have a single unambiguous existing hint path."""
    root = project.resolve()
    initial = detect_drift(root)
    by_doc: dict[str, list[tuple[str, str]]] = {}
    for f in initial["findings"]:
        hint = f.get("hint")
        if hint:
            by_doc.setdefault(f["doc"], []).append((f["missing_path"], hint))

    fixed: list[dict[str, str]] = []
    for rel_doc, pairs in sorted(by_doc.items()):
        doc_path = root / rel_doc
        try:
            text = doc_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        updated = text
        changed = False
        for old_ref, new_ref in pairs:
            old_tok = f"`{old_ref}`"
            new_tok = f"`{new_ref}`"
            if old_tok in updated:
                count = updated.count(old_tok)
                updated = updated.replace(old_tok, new_tok)
                changed = True
                fixed.append({"doc": rel_doc, "from": old_ref, "to": new_ref, "count": str(count)})
        if changed:
            _atomic_write_text(doc_path, updated)

    after = detect_drift(root)
    return {
        "ok": after["ok"],
        "fixed_count": len(fixed),
        "fixed": fixed,
        "remaining_drift_count": after["drift_count"],
        "remaining": after["findings"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HARNKIT BM25 Context Packer & Doc/Rule Drift Detector")
    parser.add_argument("--project", default=".", help="Project root directory")
    parser.add_argument("--query", default="", help="Query for BM25 context packing")
    parser.add_argument("--budget-tokens", type=int, default=1200, help="Max token budget (default: 1200)")
    parser.add_argument("--top-k", type=int, default=8, help="Max snippets to return (default: 8)")
    parser.add_argument("--drift", action="store_true", help="Detect stale file references in AGENTS.md and docs/")
    parser.add_argument("--fix", action="store_true", help="With --drift, auto-rewrite unambiguous moved paths")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    project = Path(args.project).expanduser().resolve()
    if args.drift:
        if args.fix:
            res = fix_drift(project)
            if args.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                status = "OK" if res["ok"] else "PARTIAL"
                print(f"HARNKIT Drift Fix [{status}] — fixed={res['fixed_count']} refs, remaining={res['remaining_drift_count']}")
                for fx in res["fixed"]:
                    print(f"  [FIXED] {fx['doc']}: `{fx['from']}` -> `{fx['to']}` (x{fx['count']})")
                for rem in res["remaining"]:
                    print(f"  [OPEN ] {rem['doc']}:{rem['line']} -> missing `{rem['missing_path']}`")
            return 0 if res["ok"] else 1
        res = detect_drift(project)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            status = "OK" if res["ok"] else "DRIFT"
            print(f"HARNKIT Drift Check [{status}] — scanned={res['scanned_docs']} docs, missing={res['drift_count']}")
            for f in res["findings"]:
                hint_s = f" (exists at `{f['hint']}`)" if f.get("hint") else ""
                print(f"  - {f['doc']}:{f['line']} -> missing `{f['missing_path']}`{hint_s}")
        return 0 if res["ok"] else 1

    if not args.query.strip():
        print("[ERR] Provide --query <text> or --drift.", file=sys.stderr)
        return 2

    res = pack_context(project, args.query, budget_tokens=args.budget_tokens, top_k=args.top_k)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"HARNKIT Context Pack — query={res['query']!r} (~{res['used_tokens']}/{res['budget_tokens']} tokens, {len(res['chunks'])} chunks)")
        for i, ch in enumerate(res["chunks"], start=1):
            print(f"\n[{i}] {ch['path']} (score={ch['score']}, ~{ch['estimated_tokens']} tok)\n{ch['text']}")
    return 0


if __name__ == "__main__":
    try:
        log_dir = Path(__file__).resolve().parent
        if str(log_dir) not in sys.path:
            sys.path.insert(0, str(log_dir))
        from ai_kit_log import run_logged  # noqa: WPS433

        raise SystemExit(run_logged("context_pack.py", main))
    except ImportError:
        raise SystemExit(main())
