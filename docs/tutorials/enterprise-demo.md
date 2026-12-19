# HARNKIT (formerly AI-KIT) — Complete Enterprise Demo (v1.1.0)

> **Language:** English | [Italiano](enterprise-demo.it.md) | [Extended Deep-Dive Guide](deep-dive.md) | [Interactive Animated Walkthrough](https://spagonic.github.io/harnkit/demo/)

![HARNKIT Architecture](../assets/ai-kit-architecture-hero.jpg)

End-to-end practical guide covering installation, existing-repo onboarding, multi-harness session workflows, conflict-free Git team sharing, real transcript telemetry, and automated test reporting with **HARNKIT** (`harnkit` / `/harnkit`, with `ai-kit` legacy alias active).

---

## 1. 60-Second Install & Onboarding (`--profile enterprise`)

```powershell
# Windows (PowerShell) — 1-line global install
irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
```
```bash
# Linux / macOS — 1-line global install
curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
```

Check prerequisites and initialize any new or existing repository:

```bash
harnkit prereqs
harnkit doctor
harnkit setup /path/to/repo --profile enterprise \
  --team-git-url "https://github.com/org/team-memory.git" \
  --team-branch team-memory --team-subdir docs
```

**Existing repository safety:**
- Existing `docs/*.md` files are **never overwritten** (`setup` only adds missing structured templates).
- Creates a pre-edit backup in `.harnkit/backup/` before updating `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, or migrating legacy root files into `.harnkit/`.
- Configures `.mcp.json` and `.vscode/mcp.json` for **`team-memory-mcp`** (**MCP `2024-11-05`** + **MCP 2.0 `2026-07-28` Level 1** stateless support).

---

## 2. All `harnkit` / `/harnkit` Commands

| Command | Action |
|---|---|
| `harnkit help` | List all available commands & options (`en`/`it` auto-detect) |
| `harnkit prereqs` | Check Python ≥ 3.10, Git, `gh`, and global skills |
| `harnkit setup` | Setup/migration wizard (`minimal` \| `standard` \| `enterprise`) |
| `harnkit doctor` | Full health check (skills, project, LTM, `.mcp.json`, MCP) |
| `harnkit ui` | Launch unified **HARNKIT Console** Web UI (5 tabs: `Overview`, `LTM`, `Backup`, `Observability`, `Team`) |
| `harnkit local-doc` | Open LTM panel in HARNKIT Console (alias for `ui --tab ltm`) |
| `harnkit shared-doc` | Open Team Docs panel in HARNKIT Console (alias for `ui --tab team`) |
| `harnkit doc-merge` | Detect `IDENTICAL`, `REDUNDANT`, `CONFLICT`, `GIT_CONFLICT`, and `BROKEN_LINK` (`.md`) |
| `harnkit promote` | Promote a local LTM checkpoint/concept to shared `docs/` (with `secret_guard` + conflict check) |
| `harnkit sync` | Check/sync global skills & harness wrapper provenance (`--apply`) |
| `harnkit telemetry` | Read-only local harness transcript telemetry (real API tokens, tool calls, skill usage) |
| `harnkit observability` | Open Observability & Telemetry panel in HARNKIT Console (`ui --tab observability`) |
| `harnkit backup` | Create external backup + open Backup Search/Purge panel in HARNKIT Console (`ui --tab backup`) |
| `harnkit version` | Compare global, workspace, and remote versions (read-only) |
| `harnkit update` | Update global skills & workspaces (`--scan-dir`, automatic `v1.1.0+` rename banner) |
| `harnkit hooks` | Install/check/uninstall Git `pre-commit` (`secret-scan`) & `pre-push` (`ci-check`) hooks |
| `harnkit digest` | Shared team activity digest (`decisions`, `lessons`, `handoffs`) |
| `harnkit secret-scan` | Scan files or `--staged` Git diff for secrets/PII |
| `harnkit ci-check` | Full CI gate (`--strict --policy --scan-secrets`) |
| `harnkit ltm <args>` | Pass-through to LTM CLI (`checkpoint`, `health`, `search`, `harmonize`, ...) |
| `harnkit mcp-probe` | Probe live MCP servers configured in `.mcp.json` |
| `harnkit install-cli` | Install global `harnkit` terminal command (plus `ai-kit` alias) |

---

## 3. Session Loop (`SESSION START` / `SESSION END` & Caveman `🦴`)

- **`SESSION START` / `INIZIO SESSIONE`**:
  1. Checks HARNKIT version (12h TTL; also runs on 1st turn of normal chats) and offers updates if available.
  2. Reads `.harnkit/ltm/runtime/last-recall.md` and `active-context.json`.
  3. Reads `docs/README.md` and relevant `docs/` files.
  4. If `team-memory` is configured, pulls live shared updates (`team_recall`) and runs `doc-merge --shared` to surface colleague changes or conflicts.
  5. Activates operational rules (`always fix`, external backups, no inline scripts, `🦴` Caveman `full`).

- **`SESSION END` / `FINE SESSIONE`**:
  1. Auto-saves `[LOCAL]` `.harnkit/ltm/` checkpoint + `regenerate`.
  2. Presents a single `[SHARED]` summary for **one-shot confirmation** (including optional `git commit/push` of `docs/`), updating `docs/` / `team-memory` and running `harnkit doc-merge` if sections overlap.
  3. Reviews `.harnkit/tmp/` scripts and checks backups older than 7 days (`--check-old --retention-days 7`).

---

## 4. Knowledge Lifecycle: `promote`, `doc-merge` & Live Conflict Detection

![Knowledge Lifecycle](../assets/ai-kit-knowledge-flow.jpg)

1. **Promote local LTM to shared `docs/`:**
   ```bash
   harnkit promote --id chk_001 --target docs/decisions.md
   ```
   - Scans content with `secret_guard.py` (blocks secrets/PII).
   - Checks for conflicts against existing `docs/decisions.md` entries.
   - Appends section with Git account attribution (`<!-- ai-kit:author="Alice <alice@org.com>" -->`) and marks the checkpoint as promoted.
2. **Live conflict detection at write time:**
   - `ltm.py checkpoint` flags conflicting local checkpoints (e.g., `port 8080` vs `port 9090`).
   - `team-memory-mcp` (`team_record_decision`, `team_record_lesson`) detects opposing values/polarity against existing shared ADRs/lessons.
3. **Deduplication, conflicts & broken links (`harnkit doc-merge`):**
   ```bash
   harnkit doc-merge --shared          # Read-only: IDENTICAL, REDUNDANT, CONFLICT, BROKEN_LINK
   harnkit doc-merge --shared --apply  # Backup + collapse IDENTICAL preserving all authors
   ```
   - `CONFLICT` items are never overwritten silently; explicit human choice is always required.

---

## 5. The 4 Local Web UIs (`127.0.0.1`)

All 4 Web UIs bind strictly to `127.0.0.1` (zero external dependencies) with a sticky collapsible filter sidebar (`☰`):

### 1. Local LTM Explorer (`harnkit local-doc`)
![Local LTM Explorer](../assets/ui-local-doc.png)
- Browse `checkpoints`, `open_threads`, `sessions`, and `events`; filter by **Project** or **Path**; inspect `last-recall.md`; run **Harmonize**.

### 2. Shared Team Docs (`harnkit shared-doc`)
![Shared Team Docs](../assets/ui-shared-doc.png)
- Search shared Git docs (`decisions.md`, `architecture.md`, `lessons.md`, `handoffs/`).
- Filter by **Project**, **Folder**, and **Git Account** (`#authorFilter`), with author attribution and **Sync Git (Pull)**.
  ```bash
  harnkit shared-doc --pull
  harnkit digest
  ```

### 3. Backup Manager (`harnkit backup`)
![Backup Manager](../assets/ui-backup.png)
- Search and selectively purge external pre-edit snapshots (`global` in `~/.ai-kit-backups/`, `local` in `.ai-kit-backup/`, `skills-*`).
  ```bash
  harnkit backup --reason "pre-refactor"
  ```

### 4. Observability Logs & Real Telemetry (`harnkit observability`)
![Observability Logs](../assets/ui-observability.png)
- Inspect daily NDJSON logs (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, 10 MB rotation, 7d retention) alongside the live **Harness Telemetry** bar from local transcripts.

---

## 6. Provenance Sync, Real Telemetry & Automated Test Reports

![Governance and Telemetry](../assets/ai-kit-governance-telemetry.jpg)

1. **Harness Alignment (`harnkit sync`):**
   ```bash
   harnkit sync          # Check ALIGNED / DRIFT / MISSING across skills & wrappers
   harnkit sync --apply  # Sync global skills and stamp <!-- ai-kit:source="..." sha="..." -->
   ```
2. **Real Transcript Telemetry (`harnkit telemetry`):**
   ```bash
   harnkit telemetry --days 30
   ```
   - Read-only scanner across Claude Code, Codex, Kiro, Copilot, and Antigravity local transcripts (never stores prompts or message text).
   - Reports **real API tokens** (`input_tokens`, `output_tokens`, `cache_read_tokens`), `tool_calls`, errors, and skill activations.
3. **Security Gates & Automated Test Report (`scripts/test_report.py`):**
   ```bash
   harnkit hooks install
   harnkit ci-check
   python scripts/test_report.py
   ```
   - Runs `verify_ai_kit.py`, `ltm.py selftest`, `server.py --selftest`, and all 15 E2E/unit tests (**15/15 PASS**), automatically writing `ltm/reports/test-report-latest.md`, `.json`, and GitHub Actions `$GITHUB_STEP_SUMMARY`.
