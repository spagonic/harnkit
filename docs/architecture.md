# Architecture — HARNKIT (formerly AI-KIT) Enterprise Core

## Goal
Standardize any repository so it is **harness-independent** (Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, Cursor) and **cross-OS** (Windows, macOS, Linux), with persistent personal memory (`.harnkit/ltm/`), structured documentation (`docs/`), external backups (`.harnkit/scripts/backup.py`), observability (`.harnkit/scripts/ai_kit_log.py`), unified local Web UI (`.harnkit/scripts/harnkit_ui.py`), and live team sharing on Git (`team-memory-mcp`).

## Main Components
1. **Distributable Skill (`ai-kit/` + `harnkit/` alias)**:
   - `harnkit/scripts/ai_kit.py`: unified CLI & chat dispatcher `/harnkit <command>` (plus deprecated `/ai-kit` alias with migration notice; `install-cli` installs both `harnkit` and `ai-kit`, OS locale auto-detect `en`/`it`).
   - `harnkit/scripts/sync_mgr.py`: checks and syncs global skills (`~/.agents/skills/`) and harness wrappers (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`) with provenance markers (`<!-- ai-kit:source="..." synced="..." sha="..." -->`).
   - `harnkit/scripts/hooks_mgr.py`: installs/removes/checks cross-OS Git `pre-commit` (`secret_guard --staged`) and `pre-push` (`ci-check`) hooks.
   - `harnkit/scripts/ai_kit_setup.py`: idempotent wizard & batch multi-repo setup (`--profile minimal|standard|enterprise`, `--backup-location global|local`, `--team-git-url`). Persists `ai_kit_version` and `resource_hashes` in `.ai-kit.json`.
   - `harnkit/scripts/check_install.py`: verifies prerequisites, global skills, target project, `.mcp.json`, org policy (`--policy`), secrets (`--scan-secrets`), **drift detection** (`--strict`), storage telemetry, and actionable `Fix:` hints.
   - `harnkit/scripts/prereq_check.py`: OS prerequisites pre-check with install hints (`winget`/`brew`/`apt`).
   - `harnkit/scripts/self_update.py`: single-pass dual-version updater (global + workspace) with 12h TTL cache, wizard detection, HTTPS `policy_url` org policy sync, and automatic `HARNKIT` rename banner when upgrading from `< 1.1.0`.
   - `resources/`: `harnkit_ui.py`, `ltm.py`, `ltm_web.py`, `backup.py`, `backup_web.py`, `secret_guard.py`, `ai_kit_log.py`, `observability_web.py`, `doc_merge.py`, `transcript_telemetry.py`, `agent_eval.py`, `context_pack.py`, `skill_audit.py`, `handoff.py`, `runtime_guard.py`, `mcp_probe.py`, `git_credential_gh_user.py`, `ltm-operations.md`, `docs_templates/`.
2. **LTM Memory (`ltm/`) & Doc Lifecycle (`harnkit/resources/doc_merge.py`)**:
   - Append-only JSONL ledgers (`ltm/store/*.jsonl`), gitignored, with live conflict detection on `checkpoint`.
   - Synthetic runtime (`last-recall.md` max ~400 words, `active-context.json` max ~8KB) to avoid context saturation.
   - Unified **HARNKIT Console** Web UI (`harnkit ui --tab ltm`, backed by `harnkit_ui.py` + `ltm_web.py` domain API) + `delete`, `harmonize`, `compact`, `regenerate`.
   - `harnkit/resources/doc_merge.py`: detects `IDENTICAL`, `REDUNDANT`, `CONFLICT`, `GIT_CONFLICT`, and `BROKEN_LINK` across `docs/` and `--shared` team-memory; `--apply` collapses identical sections preserving Git account attribution (`<!-- ai-kit:author="..." -->`); `--promote` promotes local LTM checkpoints to `docs/` after `secret_guard` & conflict checks.
3. **Live Team Memory (`team-memory-mcp/`)**:
   - `server.py`: `stdlib-only` stdio MCP server supporting both **MCP `2024-11-05`** (`initialize`) and **MCP 2.0 `2026-07-28` Level 1** (`server/discover`, stateless `_meta.protocolVersion`, `ttlMs` caching hints), backed by a separate Git repo/branch with live conflict detection on `record_decision`/`record_lesson`, pre-push secret blocking (`secret_guard`), and automatic `*-conflict-*` fallback branch.
   - `team_web.py`: shared Git docs domain module (Project, Folder, and **Git Account (`#authorFilter`)** filters + `--digest`), mounted in `harnkit ui --tab team`.
4. **Safety, Security, Telemetry & Automated Testing**:
   - `.harnkit/scripts/backup.py` & `backup_web.py`: timestamped snapshots (`global` in `~/.ai-kit-backups/` or `local` in `.harnkit/backup/`) before edits + Search & Purge panel (`harnkit ui --tab backup`).
   - `.harnkit/scripts/ai_kit_log.py`, `transcript_telemetry.py` & `observability_web.py`: daily NDJSON structured logging (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, intra-day 10MB rotation, 7d purge) + read-only local harness transcript scanner + Search & Purge panel (`harnkit ui --tab observability` / `/api/observability/telemetry`).
   - `scripts/test_report.py`: automated verification & unittest runner generating `.harnkit/ltm/reports/test-report-latest.md`/`.json` and CI `$GITHUB_STEP_SUMMARY`.
   - `install.sh` / `install.ps1`: 1-line cross-OS installers (`curl | sh` and `irm | iex`).
   - `harnkit/resources/secret_guard.py` + `ai-kit.policy.json`: Secret/PII scanning and CI gate (`ai-kit ci-check`).
   - `tmp/` gitignored for temporary engineered scripts (no inline scripting; promote useful ones to `scripts/` at `"SESSION END"` / `"FINE SESSIONE"`).
