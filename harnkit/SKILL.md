---
name: harnkit
description: >-
  Make any project harness-independent (Antigravity, Claude Code, GitHub Copilot,
  Codex, Kiro, Cursor) with AGENTS.md, cross-harness wrappers, universal docs/,
  and agent-managed LTM memory. Use when migrating a Kiro project, setting up a
  new project, or enabling continuous LTM learning across AI harnesses.
---

# Harness-Independent Workspace & Continuous LTM

This skill standardizes any project so it works identically across **Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, and Cursor**, with persistent local Long-Term Memory (`ltm/`).

## Target Structure

- `.harnkit/`: Self-contained HARNKIT workspace folder (`config.json`, `policy.json`, `docs/ltm-operations.md`, `ltm/` local LTM, `scripts/` operational tools like `backup.py` & `secret_guard.py`, `backup/` local backups) — prevents collisions with project directories (`scripts/`, `tmp/`).
- `docs/`: Project/team documentation (`README.md`, `architecture.md`, `decisions.md`, `lessons.md`, `runbook.md`, `glossary.md`, `security.md`, `handoffs/`, `specs/`, `migrated/`) — kept at project root and never moved into `.harnkit/`.
- `AGENTS.md`: Single source of truth for workspace rules, LTM recall/checkpoint/regenerate driver, `"INIZIO SESSIONE"` / `"FINE SESSIONE"` workflows, and `docs/` map.
- `CLAUDE.md`: `@AGENTS.md` wrapper for Claude Code.
- `.github/copilot-instructions.md`: Pointer to `AGENTS.md` for GitHub Copilot.
- `.gitignore`: Includes `.harnkit/ltm/` local-private ignore block, `.harnkit/backup/`, and `tmp/` (for temporary project scripts).
- No `.kiro/` directory.

## How to Apply to Any Project

Run the interactive, re-runnable setup wizard (persists choices in `.harnkit/config.json`, auto-migrating legacy root `.ai-kit.json`, `ltm/`, `.ai-kit-backup/`, and HARNKIT-owned `scripts/`):

```bash
# Interactive wizard (asks all questions, loads .ai-kit.json defaults on re-run):
python "$HOME/.agents/skills/harnkit/scripts/ai_kit_setup.py" "<PROJECT_PATH>"

# Non-interactive preview / apply / team rollout:
python "$HOME/.agents/skills/harnkit/scripts/ai_kit_setup.py" "<PROJECT_PATH>" --yes --dry-run
python "$HOME/.agents/skills/harnkit/scripts/ai_kit_setup.py" "<PROJECT_PATH>" --yes --team-git-url "<GIT_URL>"
# Multi-account gh (no `gh auth switch`), same repo on dedicated branch:
python "$HOME/.agents/skills/harnkit/scripts/ai_kit_setup.py" "<PROJECT_PATH>" --yes --team-git-url "https://<user>@github.com/<org>/<repo>.git" --team-branch team-memory --team-subdir docs --team-gh-user <user> --team-git-email "<id>+<user>@users.noreply.github.com"
```

*(On Windows PowerShell use `$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit_setup.py`.)*

### What the script does
1. Creates a pre-migration backup in `.harnkit/backup/<YYYYMMDD-HHMMSS>/` (gitignored) of all existing configs, `.kiro/`, `docs/`, and LTM stores before touching anything, and safely migrates only verified HARNKIT files (`.ai-kit.json`, `ai-kit.policy.json`, `ltm-power`-managed `ltm/`, `docs/ltm-operations.md`, `.ai-kit-backup/`, HARNKIT-signed scripts in `scripts/`) into `.harnkit/` — any non-HARNKIT or ambiguous files are left untouched with explicit `manual_actions` instructions.
2. Migrates `.kiro/steering/*.md` → `docs/` (stripping frontmatter), `.kiro/specs/<spec>/*.md` → `docs/specs/<spec>/`, and any other custom `.kiro/` files → `docs/migrated/kiro/`.
3. Migrates hybrid/legacy rules (`.cursorrules`, `.cursor/rules/`, `.windsurfrules`, `GEMINI.md`) → `docs/migrated/` without losing content (pass `--cleanup-legacy` to remove originals after migration).
4. Initializes or updates `.harnkit/ltm/` to `mode: "agent-managed"` (preserves existing `.harnkit/ltm/store/*.jsonl` data).
5. Scaffolds missing enterprise documentation templates in `docs/` (`architecture.md`, `decisions.md`, `lessons.md`, `runbook.md`, `glossary.md`, `security.md`, `handoffs/`, `README.md`) without overwriting existing files.
6. Patches `.gitignore` with `.harnkit/ltm/`, `.harnkit/backup/`, `tmp/`, and `__pycache__/` ignore rules if missing.
7. Creates or upgrades `AGENTS.md` (with `docs/` map, structured team rules, and Caveman Mode), `CLAUDE.md`, `.github/copilot-instructions.md`, and `.harnkit/docs/ltm-operations.md`.
8. Installs `.harnkit/scripts/backup.py` for mandatory cross-platform pre-edit external backups (outside Git) and 7-day retention checks at session end (`"FINE SESSIONE"`).
   - If team memory is enabled: writes/merges `team-memory` in `.mcp.json` and (harness `copilot`) `.vscode/mcp.json`, preserving custom env keys; installs `.harnkit/scripts/mcp_probe.py`; with `--team-gh-user` installs `.harnkit/scripts/git_credential_gh_user.py` and injects it via `GIT_CONFIG_*` (multi-account `gh`, no `gh auth switch`, no token on disk).
9. Removes `.kiro/` (already backed up and migrated).
10. Runs `ltm.py regenerate` and `ltm.py validate`.

## Verification

Inside `<PROJECT_PATH>`:

```bash
python "$HOME/.agents/skills/harnkit/scripts/check_install.py" --project "<PROJECT_PATH>" --strict
```

Expected: `Result: PASS` (`"overall": "healthy"`, `"valid": true`, `"project_drift": in sync`).

## LTM Web UI, Delete & Harmonize

- Launch Console (LTM tab): `harnkit ui --tab ltm` (or `python .harnkit/scripts/harnkit_ui.py --tab ltm`; snapshot via `python .harnkit/ltm/bin/ltm_web.py --export-html`).
- Selective delete: `python .harnkit/ltm/bin/ltm.py delete --store checkpoints --ids <id> --confirm` (or `--match`, `--older-than-days`).
- Harmonize: `python .harnkit/ltm/bin/ltm.py harmonize --keep-last 20 --compact --confirm`.

## Unified CLI & Chat Commands (`/harnkit <command>` or legacy `/ai-kit <command>`)

When the user types `/harnkit <command>` (or legacy `/ai-kit <command>`) in chat (or runs `harnkit` / `ai_kit.py` from CLI), dispatch to `~/.agents/skills/harnkit/scripts/ai_kit.py` (Windows: `$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py`):

- `/harnkit help`: list all commands, version, and flags (`ai_kit.py help`)
- `/harnkit --version`: print HARNKIT version (`--json` supported)
- `/harnkit prereqs`: check OS prerequisites (`python >= 3.10`, `git`, `gh`, global skills) and print install hints (`prereq_check.py`)
- `/harnkit ui`: launch unified **HARNKIT Console** Web UI (`harnkit_ui.py`, tabs: `overview`, `ltm`, `backup`, `observability`, `team`)
- `/harnkit local-doc`: open LTM panel in HARNKIT Console (alias for `ui --tab ltm`)
- `/harnkit shared-doc`: open Team Docs panel in HARNKIT Console (alias for `ui --tab team`)
- `/harnkit version`: show global vs workspace vs remote versions (read-only)
- `/harnkit update`: apply updates to global skills and workspace(s) (`--scan-dir`, `--projects`, `--wizard-mode`)
- `/harnkit backup`: create backup (if `--reason` given) and open Backup panel in HARNKIT Console
- `/harnkit observability`: open Observability panel in HARNKIT Console for structured JSONL logs
- `/harnkit setup`: run setup/migration wizard (`ai_kit_setup.py`)
- `/harnkit doctor`: full health check (`check_install.py --with-mcp --strict`)
- `/harnkit ci-check`: CI/PR gate (`check_install.py --strict --policy --scan-secrets`)
- `/harnkit secret-scan`: scan files or staged Git diff for secrets/PII (`secret_guard.py`)
- `/harnkit digest`: print shared team activity digest (`team_web.py --digest`)
- `/harnkit doc-merge`: detect redundant/conflicting/broken-link docs & merge safely (`doc_merge.py`)
- `/harnkit promote`: promote local LTM checkpoint/concept to shared docs (`doc_merge.py --promote`)
- `/harnkit sync`: check/sync global skills & harness alignment with provenance (`sync_mgr.py`)
- `/harnkit telemetry`: real harness transcript telemetry & FinOps (`--project`, `--days`, `--billing-mode`, `--budget-usd`, `--budget-tokens`)
- `/harnkit eval`: prompt/rule eval suite & cross-harness comparison (`agent_eval.py`)
- `/harnkit context`: BM25 context packing (`--query`) & drift check/fix (`--drift [--fix]`)
- `/harnkit skill-audit`: static security audit for skills/MCP + SHA-256 SBOM (`skill_audit.py`)
- `/harnkit handoff`: multi-harness handoff packet protocol (`create|list|show|validate`)
- `/harnkit guard`: runtime command guardrails & hash-chained audit log (`runtime_guard.py`)
- `/harnkit ltm <args>`: pass-through to `ltm/bin/ltm.py`
- `/harnkit mcp-probe`: test configured MCP servers (`scripts/mcp_probe.py`)
- `/harnkit install-cli`: install global `harnkit` terminal command (plus `ai-kit` alias)

## Token Efficiency & Caveman Mode (ALWAYS ACTIVE)

EVERY response (including session start/end summaries) MUST be terse ("all'osso", default **caveman full**):
- **Drop**: articles, filler, pleasantries, hedging, unnecessary conjunctions. Fragments OK. Short synonyms. NO prose paragraphs.
- **Keep**: exact technical terms, file paths, symbol names, errors, code blocks, commits/PRs (write code/commits normal).
- **Level `ultra`**: abbreviate (`DB/auth/cfg/fn/impl/req/res`), arrows for causality (`X → Y`), one word if enough, ZERO full sentences.
- **Pattern**: `[thing] [action] [reason]. [next step].`
- **Example NO**: `"Session started. I read docs/ and found no open threads. Tell me what to work on."`
- **Example YES (`full` / `ultra`)**: `"Session OK. LTM empty, docs ready, 0 open threads. Next?"` / `"Session OK. LTM: 0. Docs: ready. Threads: 0. Next?"`
- **Auto-Clarity**: drop caveman briefly for security warnings, irreversible confirmations, or ambiguous multi-step sequences; resume immediately after.
- **Off only**: when user explicitly says `"stop caveman"` or `"normal mode"`.
