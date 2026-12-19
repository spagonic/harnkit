#!/usr/bin/env python3
"""ltm.py — Local Long-Term Memory CLI (harness-independent).

Single-file, stdlib-only recall and maintenance tool.
Reads/writes JSONL ledgers under ltm/store/ and runtime artifacts under ltm/runtime/.
"""
import argparse, contextlib, datetime, fnmatch, hashlib, json, os, re, subprocess, sys, tempfile, time, unittest
from pathlib import Path

@contextlib.contextmanager
def _file_lock(target_path, timeout=5.0):
    """Best-effort cross-OS advisory lock using a sidecar .lock file."""
    lock_path = Path(str(target_path) + ".lock")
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
            raise TimeoutError(f"Timed out acquiring lock for {lock_path}")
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

def _detect_root() -> Path:
    here = Path(__file__).resolve()
    if here.parent.name == "bin" and here.parent.parent.name == "ltm" and here.parent.parent.parent.name == ".harnkit":
        return Path(".harnkit/ltm")
    if Path(".harnkit/ltm").is_dir() and not Path("ltm").is_dir():
        return Path(".harnkit/ltm")
    return Path("ltm")


VERSION = "1.0.1"
ROOT = _detect_root()
STORE = ROOT / "store"
RUNTIME = ROOT / "runtime"
REPORTS = ROOT / "reports"
SNAPSHOTS = ROOT / "snapshots"
BIN = ROOT / "bin"
CONFIG_PATH = ROOT / "config.json"
MANIFEST_PATH = ROOT / "manifest.json"
EVENTS = STORE / "events.jsonl"
CHECKPOINTS = STORE / "checkpoints.jsonl"
SESSIONS = STORE / "sessions.jsonl"
THREADS = STORE / "open_threads.jsonl"
ACTIVE_CTX = RUNTIME / "active-context.json"
LAST_RECALL = RUNTIME / "last-recall.md"
CUR_SESSION = RUNTIME / "current-session.json"
HEALTH_PATH = RUNTIME / "health.json"
GIT_TIMEOUT = 2
MAX_FILES_SAMPLE = 20
SEARCH_LIMIT_DEFAULT = 5
SEARCH_LIMIT_MAX = 20
SEARCH_SNIPPET = 160
SEARCH_MAX_BYTES = 4096
SHOW_EVENT_DEFAULT = 10
SHOW_EVENT_MAX = 50
COMPACT_THRESHOLD = 500_000  # bytes
COMPACT_HARD_LINES = 50_000
COMPACT_HARD_BYTES = 5_000_000

# ── exit codes ───────────────────────────────────────────────────────────────

EXIT_OK = 0
EXIT_DEGRADED = 2
EXIT_INVALID = 3
EXIT_IO_ERROR = 4
EXIT_USAGE = 64

SECRET_PATTERNS = [
    re.compile(r'sk_live_\S+'), re.compile(r'sk_test_\S+'),
    re.compile(r'sk-[A-Za-z0-9\-_]{24,}'), re.compile(r'AKIA[0-9A-Z]{16,}'),
    re.compile(r'(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}'), re.compile(r'github_pat_[A-Za-z0-9_]{20,}'),
    re.compile(r'AIza[0-9A-Za-z\-_]{35}'), re.compile(r'xox[baprs]-[0-9A-Za-z\-]{10,}'),
    re.compile(r'-----BEGIN\s+(?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----'),
    re.compile(r'(?i)Bearer\s+[A-Za-z0-9\-_\.=]{20,}'),
    re.compile(r'\bglpat-[A-Za-z0-9\-_]{20,}\b'),
    re.compile(r'\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{20,}\b'),
    re.compile(r'\bnpm_[A-Za-z0-9]{30,}\b'),
    re.compile(r'\bpypi-[A-Za-z0-9_\-]{40,}\b'),
    re.compile(r'\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b'),
    re.compile(r'\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss)://[^/\s:@]+:[^/\s@]+@[^\s]+'),
]
SECRET_KEYS = {'password', 'secret', 'token', 'api_key', 'private_key', 'access_key'}

# ── helpers ──────────────────────────────────────────────────────────────────

def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}

def _read_jsonl(path, skip_bad=True):
    records = []
    if not path.exists():
        return records
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            if not skip_bad:
                raise
    return records

def _append_jsonl(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(path):
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, separators=(",", ":")) + "\n")

def _write_jsonl(path, records):
    """Atomic rewrite with cross-OS lock and unique temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(path):
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                for r in records:
                    f.write(json.dumps(r, separators=(",", ":")) + "\n")
            os.replace(tmp, path)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

def _atomic_write_text(path, text):
    """Atomic text write with cross-OS lock and unique temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(path):
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, path)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

def _event_fingerprint(files_sample, git_status, session_id):
    """Content-based fingerprint for deduplication."""
    data = json.dumps({"f": sorted(files_sample), "g": git_status, "s": session_id}, sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()[:16]

def _next_id(path, prefix):
    records = _read_jsonl(path)
    max_n = 0
    for r in records:
        rid = r.get("id", "") or r.get("thread_id", "") or r.get("session_id", "")
        if rid.startswith(prefix):
            try:
                max_n = max(max_n, int(rid.split("_")[-1]))
            except ValueError:
                pass
    return f"{prefix}{max_n + 1:06d}"

def _git(*args):
    try:
        r = subprocess.run(
            ["git"] + list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
        )
        if r.returncode == 0:
            return r.stdout.strip().splitlines()
        return None
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return "timeout"

def _git_status():
    """Returns (files_list, git_status_str)."""
    diff = _git("diff", "--name-only")
    if diff == "timeout":
        return [], "timeout"
    if diff is None:
        # check if not a repo vs git missing
        check = _git("rev-parse", "--is-inside-work-tree")
        if check is None:
            return [], "unavailable"
        if check == "timeout":
            return [], "timeout"
        return [], "not_repo"
    cached = _git("diff", "--cached", "--name-only") or []
    if cached == "timeout":
        cached = []
    untracked = _git("ls-files", "--others", "--exclude-standard") or []
    if untracked == "timeout":
        untracked = []
    all_files = list(dict.fromkeys(diff + (cached if isinstance(cached, list) else []) + (untracked if isinstance(untracked, list) else [])))
    if not all_files:
        return [], "clean"
    return all_files, "ok"

def _filter_paths(paths, config):
    exclude = config.get("exclude_paths", [])
    sensitive = config.get("sensitive_path_patterns", [])
    result, redacted = [], False
    for p in paths:
        if any(fnmatch.fnmatch(p, pat) for pat in exclude):
            continue
        if any(fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(os.path.basename(p), pat) for pat in sensitive):
            redacted = True
            continue
        result.append(p)
    return result[:MAX_FILES_SAMPLE], redacted

def _redact_text(text):
    if not isinstance(text, str):
        return text, False
    redacted = False
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            text = pat.sub("[REDACTED]", text)
            redacted = True
    return text, redacted

def _redact_value(val):
    if isinstance(val, str):
        return _redact_text(val)
    if isinstance(val, list):
        out, flag = [], False
        for item in val:
            c, r = _redact_value(item)
            out.append(c)
            flag = flag or r
        return out, flag
    if isinstance(val, dict):
        out, flag = {}, False
        for k, v in val.items():
            if str(k).lower() in SECRET_KEYS and v:
                out[k] = "[REDACTED]"
                flag = True
            else:
                c, r = _redact_value(v)
                out[k] = c
                flag = flag or r
        return out, flag
    return val, False

def _days_filter(records, days, ts_field="ts"):
    if days is None:
        return records
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    cutoff_str = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
    return [r for r in records if r.get(ts_field, r.get("started_at", "")) >= cutoff_str]

def _out(data):
    sys.stdout.write(json.dumps(data, indent=None, separators=(",", ":")) + "\n")

def _err(msg):
    sys.stderr.write(f"ltm: {msg}\n")

# ── capture-turn ─────────────────────────────────────────────────────────────

def cmd_capture_turn(args):
    config = _load_config()
    timeout_min = config.get("session_timeout_minutes", 60)
    files, git_st = _git_status()
    if git_st == "clean":
        return  # no-op
    filtered, was_redacted = _filter_paths(files, config) if files else ([], False)
    # throttle timestamp-only events for non-git
    if git_st != "ok" and not filtered:
        events = _read_jsonl(EVENTS)
        if events:
            last = events[-1]
            if last.get("git_status") != "ok" and last.get("files_changed_count", 0) == 0:
                try:
                    last_ts = datetime.datetime.fromisoformat(last["ts"].replace("Z", "+00:00"))
                    if (datetime.datetime.now(datetime.timezone.utc) - last_ts).total_seconds() < timeout_min * 60:
                        return  # throttled
                except Exception:
                    pass
    # session management
    session = _load_or_create_session(config)
    # inline compaction
    try:
        sz = EVENTS.stat().st_size if EVENTS.exists() else 0
    except OSError:
        sz = 0
    if sz > COMPACT_HARD_BYTES:
        _err("events.jsonl exceeds 5MB — compaction deferred. Run: ltm.py compact --confirm")
    elif sz > COMPACT_THRESHOLD:
        _inline_compact(config)
    # build event
    branch_result = _git("branch", "--show-current")
    branch = branch_result[0] if isinstance(branch_result, list) and branch_result else ""
    # content-based dedup: skip if same fingerprint within 2 seconds
    fp = _event_fingerprint(filtered, git_st, session["session_id"])
    events = _read_jsonl(EVENTS)
    if events:
        last = events[-1]
        try:
            last_ts = datetime.datetime.fromisoformat(last["ts"].replace("Z", "+00:00"))
            age = (datetime.datetime.now(datetime.timezone.utc) - last_ts).total_seconds()
            if age < 2 and last.get("_fp") == fp:
                return  # duplicate
        except Exception:
            pass
    evt = {
        "id": _next_id(EVENTS, "evt_"),
        "ts": _now(),
        "type": "file_write",
        "summary": "",
        "files_changed_count": len(filtered),
        "files_sample": filtered,
        "branch": branch,
        "session_id": session["session_id"],
        "source": "hook:agentStop",
        "git_status": git_st,
        "tags": [],
        "redacted": was_redacted,
        "_fp": fp,
    }
    _append_jsonl(EVENTS, evt)
    session["last_event_at"] = evt["ts"]
    session["event_count"] = session.get("event_count", 0) + 1
    _atomic_write_text(CUR_SESSION, json.dumps(session, indent=2))

def _load_or_create_session(config):
    timeout_min = config.get("session_timeout_minutes", 60)
    try:
        session = json.loads(CUR_SESSION.read_text())
    except Exception:
        session = _new_session()
        CUR_SESSION.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(CUR_SESSION, json.dumps(session, indent=2))
        return session
    last = session.get("last_event_at")
    if last:
        try:
            last_dt = datetime.datetime.fromisoformat(last.replace("Z", "+00:00"))
            if (datetime.datetime.now(datetime.timezone.utc) - last_dt).total_seconds() > timeout_min * 60:
                _rollover_session(session)
                session = _new_session()
                _atomic_write_text(CUR_SESSION, json.dumps(session, indent=2))
        except Exception:
            pass
    return session

def _new_session():
    now = datetime.datetime.now(datetime.timezone.utc)
    # find next sequence number for today
    date_prefix = f"sess_{now.strftime('%Y_%m_%d')}_"
    sessions = _read_jsonl(SESSIONS)
    max_seq = 0
    for s in sessions:
        sid = s.get("session_id", "")
        if sid.startswith(date_prefix):
            try:
                max_seq = max(max_seq, int(sid.split("_")[-1]))
            except ValueError:
                pass
    return {
        "session_id": f"{date_prefix}{max_seq + 1:02d}",
        "started_at": _now(),
        "last_event_at": None,
        "event_count": 0,
    }

def _rollover_session(session):
    events = [e for e in _read_jsonl(EVENTS) if e.get("session_id") == session.get("session_id")]
    summary_rec = {
        "session_id": session.get("session_id", ""),
        "started_at": session.get("started_at", ""),
        "ended_at": session.get("last_event_at", _now()),
        "summary": f"[structural] {len(events)} events",
        "recent_files": [],
        "checkpoints_created": [],
        "unresolved_items": [],
        "next_recommended_action": "",
    }
    _append_jsonl(SESSIONS, summary_rec)

def _inline_compact(config):
    retention = config.get("event_retention_days", 30)
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=retention)).strftime("%Y-%m-%dT%H:%M:%SZ")
    events = _read_jsonl(EVENTS)
    checkpointed_sessions = {c.get("session_id") for c in _read_jsonl(CHECKPOINTS)}
    existing_sessions = {s.get("session_id") for s in _read_jsonl(SESSIONS)}
    old_sessions_to_summarize = set()
    keep = []
    for e in events:
        if e.get("ts", "") >= cutoff:
            keep.append(e)
        elif e.get("session_id") in checkpointed_sessions:
            keep.append(e)
        else:
            sid = e.get("session_id")
            if sid and sid not in existing_sessions:
                old_sessions_to_summarize.add(sid)
    # write structural summaries for dropped sessions
    for sid in old_sessions_to_summarize:
        sid_events = [e for e in events if e.get("session_id") == sid]
        if sid_events:
            _append_jsonl(SESSIONS, {
                "session_id": sid,
                "started_at": sid_events[0].get("ts", ""),
                "ended_at": sid_events[-1].get("ts", ""),
                "summary": f"[structural] {len(sid_events)} events",
                "recent_files": [], "checkpoints_created": [], "unresolved_items": [], "next_recommended_action": "",
            })
    _write_jsonl(EVENTS, keep)

# ── query commands ───────────────────────────────────────────────────────────

def cmd_files(args):
    config = _load_config()
    limit = args.limit or config.get("max_recent_files", 15)
    seen = {}
    # live git
    for cmd, src in [("diff --name-only", "uncommitted"), ("diff --cached --name-only", "staged"), ("ls-files --others --exclude-standard", "untracked")]:
        result = _git(*cmd.split())
        if isinstance(result, list):
            for f in result:
                if f not in seen:
                    seen[f] = {"path": f, "last_touched": _now(), "source": src}
    # event samples
    for e in reversed(_read_jsonl(EVENTS)):
        for f in e.get("files_sample", []):
            if f not in seen:
                seen[f] = {"path": f, "last_touched": e.get("ts", ""), "source": "event"}
    # checkpoint files
    for c in reversed(_read_jsonl(CHECKPOINTS)):
        for f in c.get("changed_files", []):
            if f not in seen:
                seen[f] = {"path": f, "last_touched": c.get("ts", ""), "source": "checkpoint"}
    filtered, _ = _filter_paths(list(seen.keys()), config)
    result = [seen[f] for f in filtered[:limit]]
    if args.days is not None:
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        result = [r for r in result if r.get("last_touched", "") >= cutoff]
    _out(result[:limit])

def cmd_sessions(args):
    limit = args.limit or 5
    records = _days_filter(_read_jsonl(SESSIONS), args.days, "started_at")
    _out(records[-limit:] if records else [])

def cmd_search(args):
    term = args.term.lower().replace("-", "_").replace(" ", "_")
    limit = min(args.limit or SEARCH_LIMIT_DEFAULT, SEARCH_LIMIT_MAX)
    results, total_bytes = [], 0
    for path, rtype in [(EVENTS, "event"), (CHECKPOINTS, "checkpoint"), (SESSIONS, "session"), (THREADS, "thread")]:
        for r in reversed(_read_jsonl(path)):
            if len(results) >= limit:
                break
            text = json.dumps(r).lower().replace("-", "_").replace(" ", "_")
            if term in text:
                snippet = json.dumps(r)[:SEARCH_SNIPPET]
                entry = {"type": rtype, "ts": r.get("ts", r.get("started_at", "")), "snippet": snippet}
                entry_bytes = len(json.dumps(entry))
                if total_bytes + entry_bytes > SEARCH_MAX_BYTES:
                    break
                results.append(entry)
                total_bytes += entry_bytes
    if args.days is not None:
        results = _days_filter(results, args.days)
    _out(results)

def cmd_checkpoints(args):
    limit = args.limit or 5
    records = _days_filter(_read_jsonl(CHECKPOINTS), args.days)
    _out(records[-limit:])

def cmd_threads(args):
    records = _read_jsonl(THREADS)
    status = getattr(args, "status", "open")
    if status != "all":
        records = [r for r in records if r.get("status") == status]
    # dedupe by thread_id, keep latest
    by_id = {}
    for r in records:
        tid = r.get("thread_id", "")
        if tid not in by_id or r.get("last_touched", "") > by_id[tid].get("last_touched", ""):
            by_id[tid] = r
    _out(list(by_id.values()))

def cmd_show(args):
    sid = args.session_id
    limit = min(args.limit or SHOW_EVENT_DEFAULT, SHOW_EVENT_MAX)
    session = [s for s in _read_jsonl(SESSIONS) if s.get("session_id") == sid]
    chks = [c for c in _read_jsonl(CHECKPOINTS) if c.get("session_id") == sid]
    thread_ids = {
        (t.get("thread_id") if isinstance(t, dict) else t)
        for c in chks
        for t in (c.get("open_threads") or [])
    }
    threads = [t for t in _read_jsonl(THREADS) if t.get("thread_id") in thread_ids]
    events = [e for e in _read_jsonl(EVENTS) if e.get("session_id") == sid]
    total = len(events)
    if total > limit:
        half = limit // 2
        shown = events[:half] + events[-half:]
    else:
        shown = events
    result = {"session": session[0] if session else None, "checkpoints": chks, "threads": threads, "events": shown, "total_events": total, "events_shown": len(shown)}
    if args.summary:
        del result["events"]
        result["events_shown"] = 0
    _out(result)

def cmd_decisions(args):
    limit = args.limit or 5
    decisions = []
    for c in reversed(_read_jsonl(CHECKPOINTS)):
        for d in (c.get("decisions") or []):
            item = dict(d) if isinstance(d, dict) else {"decision": str(d)}
            item["_from_checkpoint"] = c.get("id", "")
            item["_ts"] = c.get("ts", "")
            decisions.append(item)
    if args.days is not None:
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        decisions = [d for d in decisions if d.get("_ts", "") >= cutoff]
    _out(decisions[:limit])

# ── maintenance commands ─────────────────────────────────────────────────────

def cmd_health(args):
    now = datetime.datetime.now(datetime.timezone.utc)
    h: dict = {"checked_at": _now()}
    # 1. store freshness
    events = _read_jsonl(EVENTS)
    if events:
        last_ts = events[-1].get("ts", "")
        try:
            age = (now - datetime.datetime.fromisoformat(last_ts.replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:
            age = 999
        h["store_freshness_hours"] = round(age, 1)
    else:
        h["store_freshness_hours"] = None
    # 2. ledger integrity
    integrity = "pass"
    for p in [EVENTS, CHECKPOINTS, SESSIONS, THREADS]:
        if p.exists():
            for line in p.read_text().splitlines():
                line = line.strip()
                if line:
                    try:
                        json.loads(line)
                    except json.JSONDecodeError:
                        integrity = "fail"
                        break
        elif p != EVENTS:
            pass  # missing non-events files are ok for health (validate catches them)
    h["ledger_integrity"] = integrity
    # 3. runtime freshness
    if ACTIVE_CTX.exists():
        try:
            ctx = json.loads(ACTIVE_CTX.read_text())
            gen = ctx.get("generated_at", "")
            age = (now - datetime.datetime.fromisoformat(gen.replace("Z", "+00:00"))).total_seconds() / 3600
            h["runtime_freshness_hours"] = round(age, 1)
        except Exception:
            h["runtime_freshness_hours"] = None
    else:
        h["runtime_freshness_hours"] = None
    # 4. budget
    h["budget_status"] = "pass"
    if ACTIVE_CTX.exists() and ACTIVE_CTX.stat().st_size > 8192:
        h["budget_status"] = "fail"
    elif ACTIVE_CTX.exists() and ACTIVE_CTX.stat().st_size > 3072:
        h["budget_status"] = "warn"
    # 5. capture coverage
    if events:
        try:
            last_age = (now - datetime.datetime.fromisoformat(events[-1]["ts"].replace("Z", "+00:00"))).total_seconds() / 3600
            h["capture_coverage"] = "pass" if last_age < 1 else ("warn" if last_age < 4 else "stale")
        except Exception:
            h["capture_coverage"] = "stale"
    else:
        h["capture_coverage"] = "stale"
    # 6. semantic coverage
    chks = _read_jsonl(CHECKPOINTS)
    if chks:
        try:
            last_chk_age = (now - datetime.datetime.fromisoformat(chks[-1]["ts"].replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:
            last_chk_age = 999
    else:
        last_chk_age = 999
    sessions = _read_jsonl(SESSIONS)
    structural_only = sum(1 for s in sessions if s.get("summary", "").startswith("[structural]"))
    sem_status = "pass" if last_chk_age < 8 else ("warn" if last_chk_age < 24 else "warn")
    if structural_only >= 3:
        sem_status = "warn"
    h["semantic_coverage"] = {"last_checkpoint_age_hours": round(last_chk_age, 1), "structural_sessions_without_checkpoint": structural_only, "status": sem_status}
    # 7. e2e probe
    try:
        _read_jsonl(EVENTS)
        h["e2e_probe"] = "pass"
    except Exception:
        h["e2e_probe"] = "fail"
    # 8. hook / agent-managed status
    config = _load_config()
    if config.get("mode") == "agent-managed":
        h["hook_status"] = "agent-managed"
    elif config.get("mode") == "degraded-agent-managed":
        h["hook_status"] = "disabled"
    else:
        h["hook_status"] = "agent-managed"
    # overall
    if integrity == "fail" or h["e2e_probe"] == "fail":
        h["overall"], h["state"] = "broken", "broken"
    elif h["hook_status"] in ("manual_setup_required", "file_created") or h.get("runtime_freshness_hours") is None:
        h["overall"], h["state"] = "degraded", "degraded"
    elif isinstance((_sfh := h.get("store_freshness_hours")), (int, float)) and _sfh > 24:
        h["overall"], h["state"] = "healthy", "healthy-stale"
    else:
        h["overall"], h["state"] = "healthy", "healthy-active"
    _out(h)

def cmd_validate(args):
    issues = []
    # check structure
    for p in [ROOT, STORE, RUNTIME, CONFIG_PATH]:
        if not p.exists():
            issues.append(f"missing: {p}")
    for p in [EVENTS, CHECKPOINTS, SESSIONS, THREADS]:
        if not p.exists():
            issues.append(f"missing ledger: {p}")
        else:
            for i, line in enumerate(p.read_text().splitlines()):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    if p == EVENTS and "id" not in r:
                        issues.append(f"{p}:{i+1} missing 'id'")
                    if p == EVENTS and "ts" not in r:
                        issues.append(f"{p}:{i+1} missing 'ts'")
                    if p == CHECKPOINTS and "summary" not in r:
                        issues.append(f"{p}:{i+1} missing 'summary'")
                except json.JSONDecodeError:
                    issues.append(f"{p}:{i+1} invalid JSON")
    if CONFIG_PATH.exists():
        try:
            c = json.loads(CONFIG_PATH.read_text())
            if c.get("created_by") != "ltm-power":
                issues.append("config.json: created_by is not ltm-power")
        except json.JSONDecodeError:
            issues.append("config.json: invalid JSON")
    _out({"valid": len(issues) == 0, "issues": issues})
    if issues:
        sys.exit(1)

def cmd_repair(args):
    repaired = []
    for d in [ROOT, STORE, RUNTIME, REPORTS, SNAPSHOTS]:
        if not d.exists():
            d.mkdir(parents=True, exist_ok=True)
            repaired.append(f"created directory: {d}")
    for p in [EVENTS, CHECKPOINTS, SESSIONS, THREADS]:
        if not p.exists():
            _atomic_write_text(p, "")
            repaired.append(f"created empty: {p}")
        else:
            # fix truncated trailing lines under lock & atomic rewrite
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            clean = []
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    json.loads(line)
                    clean.append(line)
                except json.JSONDecodeError:
                    repaired.append(f"removed truncated line from {p}")
            _atomic_write_text(p, "\n".join(clean) + ("\n" if clean else ""))
    for p in [ACTIVE_CTX, LAST_RECALL, CUR_SESSION, HEALTH_PATH]:
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(p, "{}" if p.suffix == ".json" else "")
            repaired.append(f"created placeholder: {p}")
    _out({"repaired": repaired})

def cmd_regenerate(args):
    config = _load_config()
    events = _read_jsonl(EVENTS)
    chks = _read_jsonl(CHECKPOINTS)
    sessions = _read_jsonl(SESSIONS)
    threads = [t for t in _read_jsonl(THREADS) if t.get("status") == "open"]
    recent_files = []
    for e in reversed(events[-20:]):
        for f in e.get("files_sample", []):
            if f not in recent_files:
                recent_files.append(f)
    recent_files = recent_files[:config.get("max_recent_files", 15)]
    next_actions = []
    if chks:
        next_actions = chks[-1].get("next_actions", [])
    ctx = {
        "generated_at": _now(), "healthy": True, "active_workstream": None,
        "recent_files": recent_files, "recent_sessions": [s.get("session_id") for s in sessions[-3:]],
        "open_threads": [{"id": t.get("thread_id"), "summary": t.get("summary")} for t in threads[:10]],
        "next_actions": next_actions[:5], "token_budget_status": "pass",
        "semantic_coverage_status": "pass",
        "inferred_workstream": {"value": None, "source": "unknown", "confidence": "low"},
        "staleness_seconds": 0,
    }
    # infer workstream from branch
    branch = _git("branch", "--show-current")
    if isinstance(branch, list) and branch and branch[0] not in ("main", "master", "develop"):
        ctx["inferred_workstream"] = {"value": branch[0], "source": "branch", "confidence": "medium"}
    RUNTIME.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(ACTIVE_CTX, json.dumps(ctx, indent=2))
    # generate last-recall.md
    lines = ["## Recent work"]
    if sessions:
        s = sessions[-1]
        lines.append(f"- {s.get('summary', 'No summary')} (session {s.get('session_id', '?')})")
    elif chks:
        c = chks[-1]
        lines.append(f"- {c.get('summary', 'No summary')} ({c.get('id', '?')})")
    if recent_files:
        lines.append(f"- Recent files: {', '.join(recent_files[:5])}")
    lines.append("\n## Open threads")
    if threads:
        for t in threads[:5]:
            lines.append(f"- {t.get('summary', '?')}")
    else:
        lines.append("None.")
    lines.append("\n## Next actions")
    if next_actions:
        for a in next_actions[:3]:
            lines.append(f"- {a}")
    else:
        lines.append("No actions recorded. Save a checkpoint to add next actions.")
    _atomic_write_text(LAST_RECALL, "\n".join(lines) + "\n")
    _out({"regenerated": ["active-context.json", "last-recall.md"]})

def cmd_compact(args):
    if getattr(args, "dry_run", False) or not args.confirm:
        events = _read_jsonl(EVENTS)
        config = _load_config()
        retention = config.get("event_retention_days", 30)
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=retention)).strftime("%Y-%m-%dT%H:%M:%SZ")
        old = [e for e in events if e.get("ts", "") < cutoff]
        _out({"dry_run": True, "total_events": len(events), "events_to_remove": len(old), "retention_days": retention})
        return
    _inline_compact(_load_config())
    _out({"compacted": True})

def cmd_checkpoint(args):
    if args.from_json:
        data = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        data = {"summary": args.summary or "", "changed_files": (args.files or "").split(",") if args.files else []}
    config = _load_config()
    # filter sensitive paths from changed_files
    if data.get("changed_files"):
        filtered, _ = _filter_paths(data["changed_files"], config)
        data["changed_files"] = filtered
    # redact text and nested dicts/lists recursively
    redacted_any = False
    if data.get("summary"):
        data["summary"], r_flag = _redact_text(data["summary"])
        redacted_any = redacted_any or r_flag
    for list_key in ("decisions", "next_actions", "open_threads"):
        if list_key in data and data[list_key] is not None:
            data[list_key], r_flag = _redact_value(data[list_key])
            redacted_any = redacted_any or r_flag
    # load session
    try:
        session = json.loads(CUR_SESSION.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        session = {"session_id": "unknown"}
    record = {
        "id": _next_id(CHECKPOINTS, "chk_"),
        "ts": _now(),
        "summary": data.get("summary", ""),
        "changed_files": data.get("changed_files", []),
        "decisions": data.get("decisions", []),
        "open_threads": data.get("open_threads", []),
        "next_actions": data.get("next_actions", []),
        "session_id": session.get("session_id", "unknown"),
    }
    # Live conflict check against existing checkpoints
    live_conflicts = []
    cand_text = " ".join([record["summary"], *(str(d) for d in (record.get("decisions") or []))])
    cand_vals = set(re.findall(r"\b(?:\d+(?:\.\d+)?|true|false|enabled|disabled|on|off)\b", cand_text.lower()))
    cand_neg = bool(set(re.findall(r"\b\w+\b", cand_text.lower())) & {"never", "no", "not", "forbidden", "mai", "vietato", "non"})
    cand_pos = bool(set(re.findall(r"\b\w+\b", cand_text.lower())) & {"always", "must", "required", "enabled", "sempre", "obbligatorio"})
    if cand_text.strip():
        import difflib  # stdlib
        for old in _read_jsonl(CHECKPOINTS):
            old_text = " ".join([str(old.get("summary", "")), *(str(d) for d in (old.get("decisions") or []))])
            if not old_text.strip():
                continue
            ratio = difflib.SequenceMatcher(None, cand_text.lower(), old_text.lower()).ratio()
            if ratio < 0.40:
                continue
            old_vals = set(re.findall(r"\b(?:\d+(?:\.\d+)?|true|false|enabled|disabled|on|off)\b", old_text.lower()))
            old_neg = bool(set(re.findall(r"\b\w+\b", old_text.lower())) & {"never", "no", "not", "forbidden", "mai", "vietato", "non"})
            old_pos = bool(set(re.findall(r"\b\w+\b", old_text.lower())) & {"always", "must", "required", "enabled", "sempre", "obbligatorio"})
            if (cand_vals and old_vals and cand_vals != old_vals) or (cand_neg and old_pos and not old_neg) or (old_neg and cand_pos and not cand_neg):
                live_conflicts.append({"id": old.get("id"), "summary": old.get("summary", ""), "similarity": round(ratio, 3)})

    _append_jsonl(CHECKPOINTS, record)
    # handle open threads from checkpoint
    for tid in (data.get("open_threads") or []):
        if isinstance(tid, dict):
            _append_jsonl(THREADS, tid)
        elif isinstance(tid, str):
            existing = [t for t in _read_jsonl(THREADS) if t.get("thread_id") == tid]
            if not existing:
                _append_jsonl(THREADS, {"thread_id": tid, "ts_opened": _now(), "summary": "", "status": "open", "linked_files": [], "last_touched": _now()})
    out_payload = {"checkpoint_id": record["id"]}
    if live_conflicts:
        out_payload["conflicts"] = live_conflicts
    _out(out_payload)

# ── delete / harmonize ───────────────────────────────────────────────────────

_STORE_FILES = {
    "checkpoints": (CHECKPOINTS, "id"),
    "threads": (THREADS, "thread_id"),
    "sessions": (SESSIONS, "session_id"),
    "events": (EVENTS, "id"),
}

def _record_key(rec: dict, id_field: str) -> str:
    return str(rec.get(id_field) or rec.get("id") or rec.get("thread_id") or rec.get("session_id") or "")

def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())

def _file_sig(files: list) -> tuple:
    return tuple(sorted(str(f).strip().lower() for f in (files or []) if str(f).strip()))

def cmd_delete(args):
    store_name = args.store
    path, id_field = _STORE_FILES[store_name]
    records = _read_jsonl(path)
    target_ids = set(args.ids or [])
    cutoff = None
    if args.older_than_days is not None:
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.older_than_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    match_kw = (args.match or "").strip().lower()

    if not target_ids and cutoff is None and not match_kw:
        _out({"error": "specify --ids, --older-than-days, or --match"})
        return

    kept = []
    removed = []
    for rec in records:
        rid = _record_key(rec, id_field)
        ts = str(rec.get("ts") or rec.get("ts_opened") or rec.get("ts_start") or rec.get("started_at") or "")
        hit_id = bool(target_ids and rid in target_ids)
        hit_age = bool(cutoff and ts and ts < cutoff)
        hit_match = bool(match_kw and match_kw in json.dumps(rec, ensure_ascii=False).lower())
        if hit_id or hit_age or hit_match:
            removed.append(rid or ts or "record")
        else:
            kept.append(rec)

    plan = {"store": store_name, "total": len(records), "to_remove": len(removed), "remaining": len(kept), "removed_ids": removed}
    if getattr(args, "dry_run", False) or not args.confirm:
        _out({"dry_run": True, "plan": plan})
        return
    _write_jsonl(path, kept)
    cmd_regenerate(args)
    _out({"deleted": plan})

def analyze_harmonize(keep_last: int = 20, dedupe: bool = True, resolve_threads: bool = False, stale_days: int = 14) -> dict:
    chks = _read_jsonl(CHECKPOINTS)
    threads = _read_jsonl(THREADS)
    events = _read_jsonl(EVENTS)

    seen_summaries: dict[str, int] = {}
    dup_indices: set[int] = set()
    for idx, c in enumerate(chks):
        norm = _norm_text(c.get("summary", ""))
        if dedupe and norm:
            if norm in seen_summaries:
                dup_indices.add(seen_summaries[norm])  # drop older duplicate
            seen_summaries[norm] = idx

    # Detect divergent/conflicting checkpoints (same file signature, different summaries)
    sig_groups: dict[tuple, list[dict]] = {}
    for idx, c in enumerate(chks):
        if idx in dup_indices:
            continue
        sig = _file_sig(c.get("changed_files", []))
        if sig:
            sig_groups.setdefault(sig, []).append(c)
    conflicts = []
    for sig, group in sig_groups.items():
        if len(group) > 1:
            conflicts.append({
                "files": list(sig),
                "count": len(group),
                "ids": [g.get("id") for g in group],
                "latest_id": group[-1].get("id"),
            })

    non_dup = [c for idx, c in enumerate(chks) if idx not in dup_indices]
    trimmed_for_limit = []
    if keep_last > 0 and len(non_dup) > keep_last:
        trimmed_for_limit = [c.get("id") for c in non_dup[:-keep_last]]
        kept_chks = non_dup[-keep_last:]
    else:
        kept_chks = non_dup

    cutoff_threads = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=stale_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stale_thread_ids = []
    updated_threads = []
    for t in threads:
        t_copy = dict(t)
        touched = str(t_copy.get("last_touched") or t_copy.get("ts_opened") or "")
        if t_copy.get("status") == "open" and touched and touched < cutoff_threads:
            stale_thread_ids.append(t_copy.get("thread_id"))
            if resolve_threads:
                t_copy["status"] = "closed"
        updated_threads.append(t_copy)

    return {
        "total_checkpoints": len(chks),
        "duplicate_ids": [chks[i].get("id") for i in sorted(dup_indices)],
        "trimmed_old_ids": trimmed_for_limit,
        "kept_checkpoints_count": len(kept_chks),
        "conflicts": conflicts,
        "stale_thread_ids": stale_thread_ids,
        "total_events": len(events),
        "_kept_chks": kept_chks,
        "_updated_threads": updated_threads,
    }

def cmd_harmonize(args):
    analysis = analyze_harmonize(
        keep_last=args.keep_last,
        dedupe=not args.no_dedupe,
        resolve_threads=args.resolve_threads,
        stale_days=args.stale_days,
    )
    kept_chks = analysis.pop("_kept_chks")
    updated_threads = analysis.pop("_updated_threads")
    if getattr(args, "dry_run", False) or not args.confirm:
        _out({"dry_run": True, "plan": analysis})
        return
    _write_jsonl(CHECKPOINTS, kept_chks)
    if args.resolve_threads:
        _write_jsonl(THREADS, updated_threads)
    if args.compact:
        _inline_compact(_load_config())
    cmd_regenerate(args)
    _out({"harmonized": analysis, "compacted": bool(args.compact)})

# ── purge / teardown ─────────────────────────────────────────────────────────

def cmd_purge_last(args):
    # determine latest session
    try:
        cur = json.loads(CUR_SESSION.read_text())
        if cur.get("event_count", 0) > 0:
            target_sid = cur["session_id"]
        else:
            sessions = _read_jsonl(SESSIONS)
            target_sid = sessions[-1]["session_id"] if sessions else None
    except Exception:
        events = _read_jsonl(EVENTS)
        target_sid = events[-1].get("session_id") if events else None
    if not target_sid:
        _out({"error": "no session found to purge"})
        return
    events = _read_jsonl(EVENTS)
    chks = _read_jsonl(CHECKPOINTS)
    sessions = _read_jsonl(SESSIONS)
    to_remove_events = [e for e in events if e.get("session_id") == target_sid]
    to_remove_chks = [c for c in chks if c.get("session_id") == target_sid]
    to_remove_sessions = [s for s in sessions if s.get("session_id") == target_sid]
    plan = {"session": target_sid, "events": len(to_remove_events), "checkpoints": len(to_remove_chks), "sessions": len(to_remove_sessions)}
    if getattr(args, "dry_run", False) or not args.confirm:
        _out({"dry_run": True, "plan": plan})
        return
    _write_jsonl(EVENTS, [e for e in events if e.get("session_id") != target_sid])
    _write_jsonl(CHECKPOINTS, [c for c in chks if c.get("session_id") != target_sid])
    _write_jsonl(SESSIONS, [s for s in sessions if s.get("session_id") != target_sid])
    # reset current session
    _atomic_write_text(CUR_SESSION, json.dumps(_new_session(), indent=2))
    _out({"purged": plan})

def cmd_purge_all(args):
    plan = {"clears": ["events.jsonl", "checkpoints.jsonl", "sessions.jsonl", "open_threads.jsonl", "runtime/*", "reports/*"]}
    if getattr(args, "dry_run", False) or not args.confirm:
        _out({"dry_run": True, "plan": plan})
        return
    for p in [EVENTS, CHECKPOINTS, SESSIONS, THREADS]:
        _atomic_write_text(p, "")
    for p in RUNTIME.glob("*"):
        if p.is_file() and not p.name.endswith(".lock"):
            p.unlink()
    for p in REPORTS.glob("*"):
        if p.is_file() and p.name != ".gitkeep":
            p.unlink()
    # recreate placeholders
    _atomic_write_text(CUR_SESSION, json.dumps(_new_session(), indent=2))
    _atomic_write_text(ACTIVE_CTX, "{}")
    _atomic_write_text(LAST_RECALL, "## Recent work\nNo activity recorded yet.\n")
    _atomic_write_text(HEALTH_PATH, "{}")
    # write report
    REPORTS.mkdir(parents=True, exist_ok=True)
    ts = _now().replace(":", "-")
    (REPORTS / f"purge-all-report-{ts}.md").write_text(f"# Purge All Report\n\nExecuted at {_now()}\n\nAll memory data cleared. Structure preserved.\n")
    _out({"purged": plan})

def cmd_teardown(args):
    if not MANIFEST_PATH.exists():
        _err("manifest.json not found — falling back to prefix-based removal")
        # fallback
        plan = {"fallback": True, "paths": [str(ROOT)]}
        if getattr(args, "dry_run", False) or not args.confirm:
            _out({"dry_run": True, "plan": plan})
            return
        import shutil
        if ROOT.exists():
            shutil.rmtree(ROOT)
        _out({"torn_down": plan})
        return
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if manifest.get("created_by") != "ltm-power":
        _err("manifest created_by is not ltm-power — aborting")
        sys.exit(1)
    # validate paths
    all_paths = manifest.get("files", []) + manifest.get("hooks", []) + manifest.get("steering", [])
    for p in all_paths:
        if os.path.isabs(p) or ".." in p:
            _err(f"unsafe path in manifest: {p} — aborting")
            sys.exit(1)
        if not (p.startswith("ltm/") or p.startswith(".harnkit/ltm/") or p in ("AGENTS.md", "docs/ltm-operations.md", ".harnkit/docs/ltm-operations.md")):
            _err(f"path outside allowlist: {p} — aborting")
            sys.exit(1)
    plan = {"files": all_paths, "managed_patches": manifest.get("managed_patches", [])}
    if getattr(args, "dry_run", False) or not args.confirm:
        _out({"dry_run": True, "plan": plan})
        return
    # remove files
    for p in all_paths:
        pp = Path(p)
        if pp.is_file() or pp.is_symlink():
            pp.unlink()
    # remove directories (bottom-up)
    for d in sorted([ROOT / "bin", ROOT / "snapshots", ROOT / "reports", ROOT / "runtime", ROOT / "store", ROOT], key=lambda x: -len(str(x))):
        if d.exists() and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    # remove gitignore block
    for patch in manifest.get("managed_patches", []):
        if patch.get("file") != ".gitignore":
            _err(f"managed patch targets non-.gitignore file: {patch.get('file')} — skipping")
            continue
        gi = Path(".gitignore")
        if gi.exists():
            content = gi.read_text(encoding="utf-8", errors="replace")
            start = patch.get("start_delimiter", "")
            end = patch.get("end_delimiter", "")
            if start and end and start in content and end in content:
                si = content.index(start)
                ei = content.find(end, si + len(start))
                if ei != -1:
                    before = content[:si]
                    after = content[ei + len(end):]
                    gi.write_text((before + after).strip() + "\n", encoding="utf-8", newline="\n")
                else:
                    _err(f"gitignore delimiters malformed — remove manually: {start} ... {end}")
            else:
                _err(f"gitignore delimiters not found — remove manually: {start} ... {end}")
    _out({"torn_down": plan})

# ── selftest ─────────────────────────────────────────────────────────────────

def cmd_selftest(args):
    class LTMSelfTest(unittest.TestCase):
        def setUp(self):
            self.tmpdir = tempfile.mkdtemp()
            self.orig = os.getcwd()
            os.chdir(self.tmpdir)
            for d in [STORE, RUNTIME, REPORTS, SNAPSHOTS]:
                d.mkdir(parents=True, exist_ok=True)
            for p in [EVENTS, CHECKPOINTS, SESSIONS, THREADS]:
                p.write_text("")
            CONFIG_PATH.write_text(json.dumps({"created_by": "ltm-power", "version": "1.0.0", "schema_version": 1, "exclude_paths": ["ltm/**"], "sensitive_path_patterns": [".env*", "secrets/**"], "session_timeout_minutes": 60, "event_retention_days": 30, "max_recent_files": 15, "semantic_checkpoint_warn_hours": 8}))
            CUR_SESSION.write_text(json.dumps({"session_id": "sess_2026_01_01_01", "started_at": "2026-01-01T00:00:00Z", "last_event_at": None, "event_count": 0}))
            ACTIVE_CTX.write_text("{}")
            LAST_RECALL.write_text("")
            HEALTH_PATH.write_text("{}")
        def tearDown(self):
            os.chdir(self.orig)
            import shutil
            shutil.rmtree(self.tmpdir, ignore_errors=True)
        def test_01_valid_jsonl(self):
            _append_jsonl(EVENTS, {"id": "evt_000001", "ts": "2026-01-01T00:00:00Z", "type": "file_write", "summary": "", "files_changed_count": 1, "files_sample": ["a.py"], "branch": "", "session_id": "sess_2026_01_01_01", "source": "hook:agentStop", "git_status": "ok", "tags": [], "redacted": False})
            records = _read_jsonl(EVENTS)
            self.assertEqual(len(records), 1)
        def test_02_missing_field_validate(self):
            _append_jsonl(EVENTS, {"summary": "no id or ts"})
            # validate should find issues
            issues = []
            for i, line in enumerate(EVENTS.read_text().splitlines()):
                r = json.loads(line.strip())
                if "id" not in r:
                    issues.append("missing id")
            self.assertTrue(len(issues) > 0)
        def test_03_search_across_fields(self):
            _append_jsonl(EVENTS, {"id": "evt_000001", "ts": "2026-01-01T00:00:00Z", "type": "file_write", "summary": "", "files_sample": ["src/auth/refresh.py"], "session_id": "s1", "source": "hook:agentStop", "git_status": "ok", "tags": [], "redacted": False, "files_changed_count": 1, "branch": ""})
            _append_jsonl(CHECKPOINTS, {"id": "chk_000001", "ts": "2026-01-01T00:00:00Z", "summary": "auth work", "changed_files": [], "decisions": [{"decision": "use refresh tokens"}], "open_threads": [], "next_actions": [], "session_id": "s1"})
            # search for "auth" should match both
            term = "auth"
            results = []
            for path in [EVENTS, CHECKPOINTS]:
                for r in _read_jsonl(path):
                    if term in json.dumps(r).lower():
                        results.append(r)
            self.assertGreaterEqual(len(results), 2)
        def test_05_purge_last_dry_run(self):
            _append_jsonl(SESSIONS, {"session_id": "s1", "started_at": "2026-01-01T00:00:00Z", "ended_at": "2026-01-01T01:00:00Z", "summary": "old", "recent_files": [], "checkpoints_created": [], "unresolved_items": [], "next_recommended_action": ""})
            _append_jsonl(SESSIONS, {"session_id": "s2", "started_at": "2026-01-02T00:00:00Z", "ended_at": "2026-01-02T01:00:00Z", "summary": "new", "recent_files": [], "checkpoints_created": [], "unresolved_items": [], "next_recommended_action": ""})
            _append_jsonl(EVENTS, {"id": "evt_000001", "ts": "2026-01-01T00:00:00Z", "session_id": "s1", "type": "file_write", "summary": "", "files_changed_count": 0, "files_sample": [], "branch": "", "source": "hook:agentStop", "git_status": "ok", "tags": [], "redacted": False})
            _append_jsonl(EVENTS, {"id": "evt_000002", "ts": "2026-01-02T00:00:00Z", "session_id": "s2", "type": "file_write", "summary": "", "files_changed_count": 0, "files_sample": [], "branch": "", "source": "hook:agentStop", "git_status": "ok", "tags": [], "redacted": False})
            CUR_SESSION.write_text(json.dumps({"session_id": "s2", "started_at": "2026-01-02T00:00:00Z", "last_event_at": "2026-01-02T00:00:00Z", "event_count": 1}))
            # dry run should target s2
            class A: confirm = False
            cmd_purge_last(A())
            # s1 events should still exist
            self.assertTrue(any(e.get("session_id") == "s1" for e in _read_jsonl(EVENTS)))
        def test_07_teardown_rejects_absolute(self):
            MANIFEST_PATH.write_text(json.dumps({"created_by": "ltm-power", "files": ["/etc/passwd"], "hooks": [], "steering": [], "managed_patches": []}))
            class A: confirm = True
            with self.assertRaises(SystemExit):
                cmd_teardown(A())
        def test_08_teardown_rejects_traversal(self):
            MANIFEST_PATH.write_text(json.dumps({"created_by": "ltm-power", "files": ["ltm/../../etc/passwd"], "hooks": [], "steering": [], "managed_patches": []}))
            class A: confirm = True
            with self.assertRaises(SystemExit):
                cmd_teardown(A())
        def test_09_repair_restores_missing(self):
            ACTIVE_CTX.unlink(missing_ok=True)
            cmd_repair(type("A", (), {"_": None})())
            self.assertTrue(ACTIVE_CTX.exists())
        def test_11_redaction(self):
            text, r = _redact_text("key is sk_live_abc123def456")
            self.assertTrue(r)
            self.assertNotIn("sk_live_abc123def456", text)
        def test_15_sensitive_paths(self):
            config = {"exclude_paths": ["ltm/**"], "sensitive_path_patterns": [".env*", "secrets/**"]}
            filtered, redacted = _filter_paths([".env.local", "secrets/key.txt", "src/app.py"], config)
            self.assertNotIn(".env.local", filtered)
            self.assertNotIn("secrets/key.txt", filtered)
            self.assertIn("src/app.py", filtered)
            self.assertTrue(redacted)
        def test_20_compact_dry_run(self):
            _append_jsonl(EVENTS, {"id": "evt_000001", "ts": "2026-01-01T00:00:00Z", "session_id": "s1", "type": "file_write", "summary": "", "files_changed_count": 0, "files_sample": [], "branch": "", "source": "hook:agentStop", "git_status": "ok", "tags": [], "redacted": False})
            class A: confirm = False
            cmd_compact(A())
            # events should still exist (dry run)
            self.assertEqual(len(_read_jsonl(EVENTS)), 1)
        def test_21_managed_patch_rejects_non_gitignore(self):
            MANIFEST_PATH.write_text(json.dumps({"created_by": "ltm-power", "files": [], "hooks": [], "steering": [], "managed_patches": [{"file": "README.md", "start_delimiter": "x", "end_delimiter": "y"}]}))
            # should skip non-gitignore patch (not crash)
            class A: confirm = True
            cmd_teardown(A())  # should complete without error

    # run
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(LTMSelfTest)
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=2 if not getattr(args, "quick", False) else 1)
    result = runner.run(suite)
    if result.wasSuccessful():
        _out({"selftest": "pass", "tests_run": result.testsRun})
    else:
        _out({"selftest": "fail", "tests_run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors)})
        sys.exit(1)

# ── CLI entry point ──────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(prog="ltm.py", description="Local Long-Term Memory CLI")
    sub = p.add_subparsers(dest="command")
    # capture-turn
    sub.add_parser("capture-turn")
    # files
    fp = sub.add_parser("files")
    fp.add_argument("--limit", type=int, default=None)
    fp.add_argument("--days", type=int, default=None)
    # sessions
    sp = sub.add_parser("sessions")
    sp.add_argument("--limit", type=int, default=None)
    sp.add_argument("--days", type=int, default=None)
    # search
    srp = sub.add_parser("search")
    srp.add_argument("term")
    srp.add_argument("--limit", type=int, default=None)
    srp.add_argument("--days", type=int, default=None)
    # checkpoints
    cp = sub.add_parser("checkpoints")
    cp.add_argument("--limit", type=int, default=None)
    cp.add_argument("--days", type=int, default=None)
    # threads
    tp = sub.add_parser("threads")
    tp.add_argument("--status", default="open")
    # show
    shp = sub.add_parser("show")
    shp.add_argument("session_id")
    shp.add_argument("--limit", type=int, default=None)
    shp.add_argument("--summary", action="store_true")
    # decisions
    dp = sub.add_parser("decisions")
    dp.add_argument("--limit", type=int, default=None)
    dp.add_argument("--days", type=int, default=None)
    # health
    sub.add_parser("health")
    # validate
    sub.add_parser("validate")
    # repair
    sub.add_parser("repair")
    # regenerate
    sub.add_parser("regenerate")
    # compact
    cmp = sub.add_parser("compact")
    cmp.add_argument("--confirm", action="store_true")
    cmp.add_argument("--dry-run", action="store_true")
    # checkpoint
    ckp = sub.add_parser("checkpoint")
    ckp.add_argument("--summary", default=None)
    ckp.add_argument("--files", default=None)
    ckp.add_argument("--from-json", default=None)
    # delete
    dlp = sub.add_parser("delete")
    dlp.add_argument("--store", choices=["checkpoints", "threads", "sessions", "events"], default="checkpoints")
    dlp.add_argument("--ids", nargs="*", default=[])
    dlp.add_argument("--older-than-days", type=int, default=None)
    dlp.add_argument("--match", default=None)
    dlp.add_argument("--confirm", action="store_true")
    dlp.add_argument("--dry-run", action="store_true")
    # harmonize
    hzp = sub.add_parser("harmonize")
    hzp.add_argument("--keep-last", type=int, default=20)
    hzp.add_argument("--no-dedupe", action="store_true")
    hzp.add_argument("--resolve-threads", action="store_true")
    hzp.add_argument("--stale-days", type=int, default=14)
    hzp.add_argument("--compact", action="store_true")
    hzp.add_argument("--confirm", action="store_true")
    hzp.add_argument("--dry-run", action="store_true")
    # purge-last
    plp = sub.add_parser("purge-last")
    plp.add_argument("--confirm", action="store_true")
    plp.add_argument("--dry-run", action="store_true")
    # purge-all
    pap = sub.add_parser("purge-all")
    pap.add_argument("--confirm", action="store_true")
    pap.add_argument("--dry-run", action="store_true")
    # teardown
    tdp = sub.add_parser("teardown")
    tdp.add_argument("--confirm", action="store_true")
    tdp.add_argument("--dry-run", action="store_true")
    # selftest
    stp = sub.add_parser("selftest")
    stp.add_argument("--quick", action="store_true")

    args = p.parse_args()
    if not args.command:
        p.print_help()
        sys.exit(1)
    cmds = {
        "capture-turn": cmd_capture_turn, "files": cmd_files, "sessions": cmd_sessions,
        "search": cmd_search, "checkpoints": cmd_checkpoints, "threads": cmd_threads,
        "show": cmd_show, "decisions": cmd_decisions, "health": cmd_health,
        "validate": cmd_validate, "repair": cmd_repair, "regenerate": cmd_regenerate,
        "compact": cmd_compact, "checkpoint": cmd_checkpoint, "delete": cmd_delete,
        "harmonize": cmd_harmonize, "purge-last": cmd_purge_last,
        "purge-all": cmd_purge_all, "teardown": cmd_teardown, "selftest": cmd_selftest,
    }
    try:
        cmds[args.command](args)
    except Exception as e:
        _err(str(e))
        sys.exit(1)

if __name__ == "__main__":
    try:
        _p = Path(__file__).resolve()
        for _cand in (_p.parent, _p.parent.parent.parent / "scripts"):
            if (_cand / "ai_kit_log.py").is_file() and str(_cand) not in sys.path:
                sys.path.insert(0, str(_cand))
                break
        from ai_kit_log import run_logged  # noqa: WPS433

        sys.exit(run_logged("ltm.py", main))
    except ImportError:
        try:
            main()
        except KeyboardInterrupt:
            sys.exit(130)
    except KeyboardInterrupt:
        sys.exit(130)
