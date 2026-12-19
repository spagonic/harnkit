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
## HARNKIT Operational Directives (Mandatory — Enterprise Standard)

- **Always fix verified issues**: when you find verified bugs, inconsistencies, duplicates, stale references, or technical gaps, fix them directly instead of only reporting them (ask confirmation only for destructive/irreversible actions or read-only analysis requests).
- **External backup before edits (outside Git)**: before modifying project files, run `python .harnkit/scripts/backup.py --reason "<reason>"` (stored in `~/.ai-kit-backups/<project>/` if `global` or `.harnkit/backup/` if `local` in `.harnkit/config.json`; Web UI search/purge: `python .harnkit/scripts/backup_web.py`).
- **Never use inline scripts — Engineered scripts in `tmp/`**: do not run inline scripts (`python -c`, complex one-liners). Put temporary scripts in `tmp/` (gitignored), parameterized and documented (`--help` / `Get-Help`).
- **Never commit/push/release/bump without explicit authorization**: run `git commit`, `git push`, `gh release`, or version bumps only when explicitly requested by the user after full cross-OS verification.
- **Observability & Structured Logging (Mandatory)**: every existing and new script in `.harnkit/scripts/` MUST use `.harnkit/scripts/ai_kit_log.py` (`run_logged`) to emit uniform daily NDJSON logs (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, Datadog/Vector-ready, never logging secrets or PII); inspect/purge via `harnkit observability`.
- **Secure by Design (Mandatory)**: all existing and new code and documentation MUST follow *Secure by Design* principles (least privilege, input/path-traversal validation, zero hardcoded secrets/PII via `secret_guard.py --pii`, no `shell=True`, CSRF/Origin/Host/Content-Type validation and `127.0.0.1` binding for local Web UIs, parameterized queries, fail-closed security defaults).
- **Enterprise Engineering Gates (Mandatory)**: add/update automated tests for every behavior change or bug fix; pin and audit project dependencies (lockfile + CVE/license check before adding packages); use atomic writes, explicit timeouts, bounded retries with backoff, and file locking for concurrent shared state; enforce `harnkit ci-check` in CI (local Git hooks are convenience only and bypassable via `--no-verify`).
- **Update check on first chat turn / session start**: on the first turn of any chat (and on `SESSION START`), run `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`); if `update_available` (global vs online) or `workspace.status` starts with `outdated` (local workspace vs global), report current vs available versions and ask the user if they want to run `harnkit update`.
- **Unified command `/harnkit <command>`** *(legacy `/ai-kit` alias active)*: when the user writes `/harnkit <command>` or `/ai-kit <command>` in chat (`help`, `prereqs`, `local-doc`, `shared-doc`, `version`, `update`, `backup`, `observability`, `setup`, `doctor`, `ci-check`, `secret-scan`, `hooks`, `digest`, `doc-merge`, `promote`, `sync`, `telemetry`, `ltm`, `mcp-probe`), run `python3 ~/.agents/skills/harnkit/scripts/ai_kit.py <command>` (Windows: `$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py`).


## LTM Memory & Team Documentation (Mandatory Driver)

- **Personal local memory**: `.harnkit/ltm/` (CLI `python .harnkit/ltm/bin/ltm.py`, Web UI `python .harnkit/ltm/bin/ltm_web.py`, see `.harnkit/docs/ltm-operations.md`).
- **Shared team docs**: `docs/` with fixed structured schema (see `docs/README.md`).

### Session Start Workflow ("SESSION START" / "INIZIO SESSIONE")
When the user says `"SESSION START"` or `"INIZIO SESSIONE"`, run directly:
1. Check HARNKIT version (12h TTL): `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`); if `update_available` or `workspace_outdated`, inform the user and offer update.
2. Read `.harnkit/ltm/runtime/last-recall.md` and `.harnkit/ltm/runtime/active-context.json`, or run `python .harnkit/ltm/bin/ltm.py files --limit 10` / `sessions --limit 5` / `health`.
3. Read `docs/README.md` and relevant `docs/` files.
4. Activate operational directives (`always fix`, `.harnkit/scripts/backup.py`, `tmp/` scripts, Caveman Mode) and summarize active context, open threads, and next steps. **Mandatory output in caveman `full` (no prose).**

### Session End Workflow ("SESSION END" / "FINE SESSIONE")
When the user says `"SESSION END"` or `"FINE SESSIONE"`, run directly:
1. Read relevant `docs/` files (`docs/README.md`, `docs/decisions.md`, `docs/lessons.md`, `docs/architecture.md`, `docs/runbook.md`).
2. Auto-save `[LOCAL]` session checkpoint (`ltm.py checkpoint`) and regenerate runtime (`ltm.py regenerate`).
3. Present a single `[SHARED]` summary of learnings/ADRs for one-shot confirmation (including whether to `git commit/push` `docs/` after editing); on confirmation, update `docs/` using existing templates and run `harnkit doc-merge` if sections overlap.
4. Review `tmp/` scripts: promote useful ones to project `scripts/` with docs, otherwise remove them.
5. Check backups older than 7 days (`python .harnkit/scripts/backup.py --check-old --retention-days 7`) and **always ask the user** whether to `--prune` or keep them.

## Token Efficiency & Caveman Mode (ALWAYS ACTIVE — level `full`)

EVERY user-facing reply (including `SESSION START` / `SESSION END`) MUST start with `🦴` and be ultra-concise in caveman **full**:
- **Mandatory prefix (`🦴`)**: start EVERY user-facing reply with `🦴` to confirm Caveman active (do NOT prepend `🦴` or prose to tool-only turns / XML tool calls).
- **Style `full`**: Drop articles, filler, pleasantries, hedging. Fragments OK, short synonyms. NO prose.
- **Keep exact**: technical terms, paths, symbols, errors, code blocks. Normal format for code/commits/PRs.
- **Deactivate**: only on explicit request (`"stop caveman"` / `"normal mode"`).
<!-- AI-KIT:END -->
