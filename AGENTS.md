# AGENTS.md — HARNKIT (formerly AI-KIT) Workspace Instructions (Harness-Independent)

Shared instructions for any AI coding agent/harness (Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, Cursor, etc.).

## Operational Rules

1. **Always fix verified issues**: when you find verified bugs, inconsistencies, duplicates, stale references, or technical gaps, fix them directly instead of only reporting them (ask confirmation only for destructive or irreversible actions).
2. **Read-only analysis**: if the user asks only to analyze/verify without modifications, remain strictly read-only.
3. **Automatic backup before edits (outside Git)**: before modifying project files, run `python scripts/backup.py --reason "<reason>"`. Backups are stored outside Git (`~/.ai-kit-backups/<project>/` or `.ai-kit-backup/`).
4. **Never use inline scripts — Engineered scripts in `tmp/`**: do not run inline scripts (`python -c`, complex one-liners). Always create temporary scripts in `tmp/` (gitignored), parameterized, reusable, and self-documented (`--help` / `Get-Help`, docstring/`.SYNOPSIS`).
5. **Consult `docs/` before acting**: read relevant project documentation before modifying code or configurations.
6. **Update `docs/` after discoveries**: keep project documentation aligned using the structured templates.
7. **Never infer**: report only verified facts; explicitly label any hypothesis as inferred.
8. **Mandatory release bump (only on authorization)**: on any change to distributed files (`harnkit/`, `caveman/`, `team-memory-mcp/`, `README.md`, `INSTALL.md`), before an authorized commit/push/release run `python scripts/release.py --bump <patch|minor|major> --message "<msg>"` (which increments `AI_KIT_VERSION` in `harnkit/scripts/ai_kit_setup.py`, runs `build_dist.py --sync-global`, `verify_ai_kit.py`, `test_report.py`, commits/pushes, creates `gh release` with `dist/harnkit.zip`, and deletes all older GitHub releases/tags so **only the latest release** remains). Commits touching only `docs/decisions.md` or `docs/lessons.md` do NOT require a version bump. Keep `docs/assets/ai-kit-demo.gif` version-agnostic (never hardcode version numbers in the demo video; regenerate only when showcased features change).
9. **Never commit/push/release/bump without explicit authorization**: run `git commit`, `git push`, `gh release`, or version bumps only when explicitly requested by the user, after full verification (cross-OS edge cases, paths, shells, and test suite).
10. **Observability & Structured Logging (Mandatory)**: every existing and new script in `scripts/` MUST use `scripts/ai_kit_log.py` (`run_logged`) to emit daily NDJSON logs (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, Datadog/Vector-ready) with intra-day rotation (`AI_KIT_LOG_MAX_MB=10`) and configurable retention purge (`AI_KIT_LOG_RETENTION_DAYS=7` or `.ai-kit.json` `log_retention_days`); inspect/search/purge via `harnkit observability`.
11. **Secure by Design (Mandatory)**: all existing and new code and documentation MUST follow *Secure by Design* principles (least privilege, input/path-traversal validation, zero secrets/PII via `secret_guard.py`, no `shell=True`, `127.0.0.1` binding for local Web UIs, atomic writes).
12. **Update check on first chat turn / session start**: on the first turn of any chat (and on `SESSION START`), run `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows: `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`); if `update_available` (global vs online) or `workspace.status` starts with `outdated` (local workspace vs global), report current vs available versions and ask the user if they want to run `harnkit update`.
13. **Unified command `/harnkit <command>`** *(legacy `/ai-kit` alias active)*: when the user writes `/harnkit <command>` or `/ai-kit <command>` in chat (`help`, `prereqs`, `local-doc`, `shared-doc`, `version`, `update`, `backup`, `observability`, `setup`, `doctor`, `ci-check`, `secret-scan`, `hooks`, `digest`, `doc-merge`, `promote`, `sync`, `telemetry`, `ltm`, `mcp-probe`), run `python3 ~/.agents/skills/harnkit/scripts/ai_kit.py <command>` (Windows: `$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py`).

## LTM Memory & Team Documentation (Mandatory Driver)

This workspace uses local Long-Term Memory in `ltm/` (managed via `python ltm/bin/ltm.py`, see `docs/ltm-operations.md`):

- **At session start / when context is needed**: read `ltm/runtime/last-recall.md` and `ltm/runtime/active-context.json`, or run:
  - `python ltm/bin/ltm.py files --limit 10`
  - `python ltm/bin/ltm.py sessions --limit 5`
  - `python ltm/bin/ltm.py search "<term>"`
- **Every session with decisions, edits, or discoveries**: record an LTM checkpoint and regenerate runtime:
  - `python ltm/bin/ltm.py checkpoint --from-json <json_path>` (or `capture-turn`)
  - `python ltm/bin/ltm.py regenerate`
- **Inspect, clean, and harmonize LTM**:
  - Web UI: `python ltm/bin/ltm_web.py` (search, select/delete, conflict detection, harmonize)
  - CLI: `python ltm/bin/ltm.py delete --store checkpoints --ids <id> --confirm` / `python ltm/bin/ltm.py harmonize --keep-last 20 --compact --confirm`

## Session Start Workflow ("SESSION START" / "INIZIO SESSIONE")

When the user says `"SESSION START"` or `"INIZIO SESSIONE"`, run directly:

1. Check HARNKIT version (12h TTL): `python3 ~/.agents/skills/harnkit/scripts/self_update.py --check --project . --ttl-hours 12` (Windows PowerShell: `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`); if `update_available` or `workspace_outdated`, inform the user and offer update (wizard `-i` if `requires_wizard=true`, choice between all workspaces or single project).
2. Read `ltm/runtime/last-recall.md` and `ltm/runtime/active-context.json` (or `python ltm/bin/ltm.py files --limit 10` / `sessions --limit 5` / `health`).
3. Read `docs/README.md` and relevant `docs/` files.
4. If `team-memory` is configured (`.mcp.json` / `.ai-kit.json`), pull shared team updates (`team_recall` / `harnkit shared-doc --pull`) and run `python scripts/doc_merge.py --shared` (read-only) to surface colleague updates or conflicts.
5. Activate all operational directives (`always fix`, `scripts/backup.py` before edits, no inline scripts/`tmp/`, Secure by Design, Observability, Caveman Mode) and summarize active context, open threads, and next steps. **Mandatory output in caveman `full` (no prose).**

## Session End Workflow ("SESSION END" / "FINE SESSIONE")

When the user says `"SESSION END"` or `"FINE SESSIONE"`, run directly:

1. Read relevant `docs/` files (including `docs/lessons.md` if present).
2. Auto-save `[LOCAL]` LTM checkpoint (`ltm.py checkpoint`) and regenerate runtime (`ltm.py regenerate`).
3. Present a single `[SHARED]` summary of learnings/ADRs for one-shot confirmation (including whether to `git commit/push` `docs/` after editing); on confirmation, update `docs/` (removing obsolete/duplicate info via `python scripts/doc_merge.py`) and publish via `team-memory` if configured.
4. Review scripts in `tmp/`: promote useful ones to structural scripts in `scripts/` with docs/examples in `docs/` (otherwise remove them).
5. Check backups older than 7 days (`python scripts/backup.py --check-old --retention-days 7`) and **always ask the user** whether to `--prune` or keep them.

## Project Documentation & Components

- `docs/ltm-operations.md` — LTM CLI and JSONL formats
- `harnkit/SKILL.md` — Distributable skill + enterprise templates in `resources/docs_templates/`
- `caveman/SKILL.md` — Token-efficiency skill (caveman mode)
- `team-memory-mcp/README.md` — Git-backed MCP server for live team sharing
- `README.md` / `INSTALL.md` — Overview and installation guide

## Token Efficiency & Caveman Mode (ALWAYS ACTIVE — level `full`)

EVERY user-facing reply (including `SESSION START` / `INIZIO SESSIONE` / `SESSION END` / `FINE SESSIONE`) MUST start with `🦴` and be ultra-concise in caveman **full**:
- **Mandatory prefix (`🦴`)**: start EVERY user-facing reply with `🦴` to confirm Caveman active (do NOT prepend `🦴` or prose to tool-only turns / XML tool calls).
- **Style `full`**: drop unnecessary articles, filler, pleasantries, hedging. Fragments OK, short synonyms. NO prose.
- **Keep exact**: technical terms, paths, symbols, errors, code blocks. Normal format for code, commits, and PRs.
- **Auto-Clarity**: use full clear text only for security warnings, irreversible actions, or ambiguous sequences, then resume caveman.
- **Deactivate**: only on explicit request (`"stop caveman"` / `"normal mode"`).
