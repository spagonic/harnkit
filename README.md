# HARNKIT *(formerly AI-KIT)* — Harness-Independent Workspace, Enterprise Docs & Live Team Memory

> **Language:** English | [Italiano](README.it.md)

A **zero-dependency** (Python 3.10+ stdlib-only), cross-OS (**Windows / Linux**, plus best-effort **macOS**) toolkit that makes any project **independent of the AI coding harness** (**Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, Cursor**) with:

> **CI Verification:** Automated tests run on **Windows** and **Linux** (`ubuntu-latest`, `windows-latest`). **macOS** is not tested in CI due to runner environment availability.

1. **Personal Local Long-Term Memory (LTM)** persistent across sessions (`ltm/`).
2. **Structured Enterprise Documentation** shared in Git (`docs/`), with a single consistent schema for the whole team.
3. **Live Team Sharing on Git** via [`team-memory-mcp`](team-memory-mcp/README.md) (dedicated repo or branch, multi-account `gh` support).
4. **Enterprise Security & Operations**: Secret/PII Guard (`secret_guard.py`), Org Policy (`ai-kit.policy.json`), Backup Manager Web UI (`backup_web.py`), and Caveman token-saving mode.

### Quick Demo (Walkthrough)

![HARNKIT Enterprise Demo](docs/assets/ai-kit-architecture-hero.jpg)

Step-by-step tutorial & video storyboard: [docs/tutorials/enterprise-demo.md](docs/tutorials/enterprise-demo.md) ([Italiano](docs/tutorials/enterprise-demo.it.md)) · Extended Feature-by-Feature Guide: [docs/tutorials/deep-dive.md](docs/tutorials/deep-dive.md) ([Italiano](docs/tutorials/deep-dive.it.md)) · [Interactive Animated Walkthrough](https://spagonic.github.io/harnkit/demo/).

---

## 1. Initial Setup (Once per Machine)

> **Prerequisites**: Python 3.10+ and Git in `PATH` (no external packages needed). Run `prereq_check.py` first to verify your OS and get exact install commands if anything is missing.

### Quick 1-Line Install
- **Linux / macOS**:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
  ```
- **Windows (PowerShell)**:
  ```powershell
  irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
  ```

### Manual Setup

1. **Download HARNKIT** — clone this repo or download `harnkit.zip` from [GitHub Releases](https://github.com/spagonic/harnkit/releases):
   ```bash
   git clone https://github.com/spagonic/harnkit.git
   cd harnkit
   ```
2. **Check prerequisites**:
   ```bash
   python3 ./harnkit/scripts/prereq_check.py   # Windows: python .\harnkit\scripts\prereq_check.py
   ```
3. **Install skills globally (`~/.agents/skills/`)**:
   - **Windows (PowerShell)**:
     ```powershell
     New-Item -ItemType Directory -Force "$env:USERPROFILE\.agents\skills" | Out-Null
     Copy-Item -Recurse -Force ".\harnkit" "$env:USERPROFILE\.agents\skills\harnkit"
     Copy-Item -Recurse -Force ".\caveman" "$env:USERPROFILE\.agents\skills\caveman"
     Copy-Item -Recurse -Force ".\team-memory-mcp" "$env:USERPROFILE\.agents\skills\team-memory-mcp"
     ```
   - **Linux / macOS**:
     ```bash
     mkdir -p "$HOME/.agents/skills"
     cp -r ./harnkit ./caveman ./team-memory-mcp "$HOME/.agents/skills/"
     ```
4. **Install global `harnkit` terminal command (`install-cli`) & verify** *(also installs `ai-kit` compatibility alias)*:
   - **Windows (PowerShell)**:
     ```powershell
     python "$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py" install-cli
     harnkit doctor
     ```
   - **Linux / macOS**:
     ```bash
     python3 "$HOME/.agents/skills/harnkit/scripts/ai_kit.py" install-cli
     harnkit doctor
     ```

Full step-by-step guide: [INSTALL.md](INSTALL.md) ([Italiano](INSTALL.it.md)).

---

## 2. Enable HARNKIT in Any Project

```bash
# Interactive wizard (persists choices in .ai-kit.json):
harnkit setup /path/to/project

# Non-interactive enterprise profile:
harnkit setup /path/to/project --yes --profile enterprise

# Verify strict compliance + policy + secret scan:
harnkit ci-check --project /path/to/project
```

---

## 3. Unified Command `harnkit <command>` (Terminal & Chat `/harnkit`)

Run `harnkit <command>` from any terminal, or type `/harnkit <command>` in chat *(`/ai-kit` remains active as compatibility alias)*:

| Command | Description |
|---|---|
| `harnkit help` | List all available commands and flags |
| `harnkit prereqs` | Check OS prerequisites (`Python >= 3.10`, `Git`, `gh`, skills) with install hints |
| `harnkit local-doc` | Launch LTM local memory & docs Web UI (`ltm_web.py`) |
| `harnkit shared-doc` | Launch Git-backed shared team docs Web UI (`team_web.py`) |
| `harnkit version` | Show global vs workspace vs remote versions (read-only) |
| `harnkit update` | Apply updates to global skills & workspace(s) (`--scan-dir`, `--projects`, `--wizard-mode`) |
| `harnkit backup` | Create backup (if `--reason`) and launch Backup Search & Purge Web UI (`backup_web.py`) |
| `harnkit observability` | Launch Observability Web UI to search/filter/purge daily NDJSON logs (`--purge-days`, default 7d) |
| `harnkit hooks` | Install/status/uninstall Git `pre-commit` (secret scan) & `pre-push` (`ci-check`) hooks |
| `harnkit setup` | Run setup/migration wizard (`--profile minimal\|standard\|enterprise`) |
| `harnkit doctor` | Full health check (skills, project, LTM, `.mcp.json`, MCP selftest) |
| `harnkit ci-check` | CI/PR gate (`--strict --policy --scan-secrets`) |
| `harnkit secret-scan` | Scan files or `--staged` Git diff for secrets/PII (`secret_guard.py`) |
| `harnkit digest` | Print shared team activity digest (`decisions`, `lessons`, `handoffs`) |
| `harnkit doc-merge` | Detect redundant/conflicting/broken-link docs & merge safely (`--shared`, `--apply`) |
| `harnkit promote` | Promote local LTM checkpoint/concept to shared docs (`--id`, `--target`) |
| `harnkit sync` | Check/sync global skills & harness alignment with provenance (`--apply`) |
| `harnkit telemetry` | Read-only harness transcript telemetry (real API tokens, tool calls, skill usage) |
| `harnkit ltm <args>` | Pass-through to LTM CLI (`health`, `search`, `sessions`, `harmonize`) |
| `harnkit mcp-probe` | Probe live MCP servers configured in `.mcp.json` |
| `harnkit install-cli` | Install global `harnkit` terminal shim (`WindowsApps`/`$PROFILE` or `~/.local/bin`) |

---

## 4. Daily Workflows & Operational Rules

- **Session Start (`"SESSION START"` / `"INIZIO SESSIONE"`)**: checks HARNKIT version (12h TTL), reads `ltm/runtime/` and `docs/`, recalls live `team-memory` (if enabled), activates operational rules, and summarizes active context.
- **Session End (`"SESSION END"` / `"FINE SESSIONE"`)**: updates `docs/`, saves LTM checkpoint + `regenerate`, promotes or cleans `tmp/` scripts, and checks backups older than 7 days (`--check-old --retention-days 7`).
- **Core Rules in `AGENTS.md`**: fix verified issues directly; external backup (`scripts/backup.py`, `global` or `local` via `.ai-kit.json`) before edits; no inline scripts (engineered scripts in `tmp/`); no `commit`/`push`/`release`/`bump` without explicit authorization; Caveman Mode (`full`).

---

## 5. Repository Structure

```text
harnkit/
├── harnkit/
│   ├── SKILL.md                              # Skill definition (SKILL.md standard)
│   ├── scripts/
│   │   ├── ai_kit.py                         # Unified CLI & chat dispatcher
│   │   ├── ai_kit_setup.py                   # Idempotent setup & migration wizard
│   │   ├── check_install.py                  # Prerequisites, policy, secret scan & project check
│   │   ├── prereq_check.py                   # OS prerequisites checker & install guide
│   │   └── self_update.py                    # Dual-version GitHub updater
│   └── resources/
│       ├── backup.py                         # Cross-OS backup tool (global/local)
│       ├── backup_web.py                     # Backup Search & Purge Web UI
│       ├── ai_kit_log.py                     # Unified NDJSON observability logger (Datadog/Vector-ready)
│       ├── observability_web.py              # Observability Logs Search & Purge Web UI
│       ├── secret_guard.py                   # Stdlib-only Secret & PII scanner/redactor
│       ├── ltm.py                            # Stdlib-only LTM CLI
│       ├── ltm_web.py                        # LTM Web UI (search, delete, harmonize)
│       ├── ltm-operations.md                 # LTM operations & JSONL format reference
│       └── docs_templates/                   # Enterprise doc templates
├── caveman/SKILL.md                          # Token-efficiency skill (caveman full)
├── team-memory-mcp/
│   ├── server.py                             # Git-backed stdio MCP server (stdlib-only)
│   ├── team_web.py                           # Shared Team Docs Web UI + --digest
│   └── README.md                             # MCP configuration & tools
├── docs/tutorials/enterprise-demo.md         # Enterprise tutorial & demo storyboard
├── dist/harnkit.zip                          # Distributable release package
├── INSTALL.md / INSTALL.it.md                # Step-by-step installation guide (EN / IT)
└── README.md / README.it.md                  # Overview & quick reference (EN / IT)
```

### Build, Verify & Test

```bash
python scripts/build_dist.py --sync-global
python scripts/verify_ai_kit.py
python -m unittest discover -s tests -v
python team-memory-mcp/server.py --selftest
```
