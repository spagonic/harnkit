# AGENTS.md — HARNKIT (formerly AI-KIT) Repository Instructions

Shared repo-specific rules for any AI coding agent working on HARNKIT itself.

## Repo-Specific Rules

1. **Mandatory release bump (only on authorization)**: on any change to distributed files (`harnkit/`, `caveman/`, `team-memory-mcp/`, `README.md`, `INSTALL.md`), before an authorized commit/push/release run `python scripts/release.py --bump <patch|minor|major> --message "<msg>"` (increments `AI_KIT_VERSION` in `harnkit/scripts/ai_kit_setup.py`, runs `build_dist.py --sync-global`, `verify_ai_kit.py`, `test_report.py`, commits/pushes, creates `gh release` with `dist/harnkit.zip`, and keeps **only the latest release**). Commits touching only `docs/decisions.md` or `docs/lessons.md` do NOT require a version bump. Keep `docs/assets/ai-kit-demo.gif` version-agnostic.
2. **Project layout**:
   - `harnkit/resources/` — Canonical distributable runtime scripts & templates
   - `harnkit/scripts/` — CLI, setup, sync, check, update, hooks
   - `scripts/` — Repo-internal tooling only (`build_dist.py`, `release.py`, `test_report.py`, `verify_ai_kit.py`)
   - `.harnkit/` — HARNKIT dogfooding install (`scripts/`, `ltm/`, `docs/`, `config.json`, `backup/`)
   - `caveman/` — Token-efficiency skill
   - `team-memory-mcp/` — Git-backed MCP server for live team sharing
   - `README.md` / `INSTALL.md` — Overview and installation guide

<!-- AI-KIT:START -->
> **Precedence**: Project rules outside this block and `.harnkit/overrides.md` always take precedence over HARNKIT default directives below.

## HARNKIT Operational Directives (Mandatory — Enterprise Standard)

- **Always fix verified issues** directly (ask only for destructive/irreversible actions or read-only analysis).
- **Backup before edits**: run `python .harnkit/scripts/backup.py --reason "<reason>" --files <p1> <p2>` (omit `--files` only for broad refactors; Web UI: `backup_web.py`).
- **Never use inline scripts**: no `python -c`/complex one-liners; put parameterized documented scripts (`--help`/`Get-Help`) in `tmp/`.
- **No commit/push/release/bump** without explicit user authorization after cross-OS verification.
- **Observability**: scripts in `.harnkit/scripts/` MUST use `ai_kit_log.py` (`run_logged`) for daily NDJSON logs (`~/.ai-kit-logs/`, no secrets/PII; `harnkit observability`).
- **Secure by Design**: least privilege, input/path-traversal validation, zero secrets/PII (`secret_guard.py --pii`), no `shell=True`, CSRF/Origin/Host/Content-Type + `127.0.0.1` for local Web UIs, parameterized queries, fail-closed defaults.
- **Enterprise Gates**: tests for every change/fix; pin & audit deps (lockfile + CVE/license); atomic writes, explicit timeouts, bounded retries/backoff, file locking; run `harnkit ci-check` in CI.
- **Update check (1st turn / start)**: `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Win: `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`); if outdated, report versions and offer `harnkit update`.
- **CLI `/harnkit <cmd>`** (alias `/ai-kit`): run `~/.agents/skills/harnkit/scripts/ai_kit.py <cmd>` (details: `harnkit help`).


## LTM Memory & Team Documentation (Mandatory Driver)

- **Personal local memory**: `.harnkit/ltm/` (CLI `python .harnkit/ltm/bin/ltm.py`, Web UI `python .harnkit/ltm/bin/ltm_web.py`, see `.harnkit/docs/ltm-operations.md`).
- **Shared team docs**: `docs/` with fixed structured schema (see `docs/README.md`).

### Session Start ("SESSION START" / "INIZIO SESSIONE")
1. Run update check above.
2. Read `.harnkit/ltm/runtime/last-recall.md` & `active-context.json` (or `ltm.py health/sessions`).
3. Read `docs/README.md` + relevant `docs/`.
4. Activate rules (`always fix`, backup, `tmp/`, Caveman) & summarize context/next steps. Output in caveman `full`.

### Session End ("SESSION END" / "FINE SESSIONE")
1. Read relevant `docs/` (`decisions`, `lessons`, `architecture`, `runbook`).
2. Save `[LOCAL]` checkpoint (`ltm.py checkpoint` + `ltm.py regenerate`).
3. Confirm `[SHARED]` summary (incl. optional `git commit/push` of `docs/`); update templates + `harnkit doc-merge` if overlapping.
4. Review `tmp/` (promote or delete); check old backups (`backup.py --check-old --retention-days 7`) and **ask** before `--prune`.

## Caveman Mode (ALWAYS ACTIVE — `full`)
Start EVERY user-facing reply with `🦴` (not tool-only turns). Drop articles, filler, pleasantries, hedging. Fragments OK. NO prose. Keep exact terms/paths/symbols/code. Deactivate: `"stop caveman"` / `"normal mode"`.
<!-- AI-KIT:END -->
