# HARNKIT *(formerly AI-KIT)* — Harness-Independent Workspace, Enterprise Docs & Live Team Memory

[![CI](https://github.com/spagonic/harnkit/actions/workflows/harnkit-ci.yml/badge.svg)](https://github.com/spagonic/harnkit/actions/workflows/harnkit-ci.yml)
[![Release](https://img.shields.io/github/v/release/spagonic/harnkit)](https://github.com/spagonic/harnkit/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

> **Language:** English | [Italiano](README.it.md)

A **zero-dependency** (Python 3.10+ stdlib-only), cross-OS (**Windows / Linux**, plus best-effort **macOS**) toolkit that makes any project **independent of the AI coding harness** (**Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, Cursor**) with:

> **CI Verification:** Automated tests run on **Windows** and **Linux** (`ubuntu-latest`, `windows-latest`). **macOS** is not tested in CI due to runner environment availability.

1. **Personal Local Long-Term Memory (LTM)** persistent across sessions (`.harnkit/ltm/`).
2. **Structured Enterprise Documentation** shared in Git (`docs/`), with a single consistent schema for the whole team.
3. **Live Team Sharing on Git** via [`team-memory-mcp`](team-memory-mcp/README.md) (dedicated repo or branch, multi-account `gh` support).
4. **Enterprise Security & Operations**: Secret/PII Guard (`secret_guard.py`), Org Policy (`.harnkit/policy.json`), Backup Manager Web UI (`backup_web.py`), and Caveman token-saving mode — all isolated inside `.harnkit/` to avoid collisions with project files.

### Quick Demo (Walkthrough)

![HARNKIT Enterprise Demo](docs/assets/ai-kit-architecture-hero.jpg)

Step-by-step tutorial & video storyboard: [docs/tutorials/enterprise-demo.md](docs/tutorials/enterprise-demo.md) ([Italiano](docs/tutorials/enterprise-demo.it.md)) · Extended Feature-by-Feature Guide: [docs/tutorials/deep-dive.md](docs/tutorials/deep-dive.md) ([Italiano](docs/tutorials/deep-dive.it.md)) · AI Capabilities & Use Cases: [docs/tutorials/ai-capabilities.md](docs/tutorials/ai-capabilities.md) ([Italiano](docs/tutorials/ai-capabilities.it.md)) · [Interactive Animated Walkthrough](https://spagonic.github.io/harnkit/demo/).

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

### Manual Setup (from Git Clone)

```bash
git clone https://github.com/spagonic/harnkit.git
cd harnkit
python3 ./harnkit/scripts/ai_kit.py install-cli   # Windows: python .\harnkit\scripts\ai_kit.py install-cli
```
`install-cli` automatically copies `harnkit`, `caveman`, and `team-memory-mcp` into `~/.agents/skills/`, adds `~/.agents/bin` to Windows User `PATH` (or `~/.local/bin` on POSIX), and registers the `harnkit` command (`ai-kit` alias included). Restart your terminal and run `harnkit doctor`.

Full step-by-step guide: [INSTALL.md](INSTALL.md) ([Italiano](INSTALL.it.md)).

---

## 2. Enable HARNKIT in Any Project

```bash
# Interactive wizard (persists choices in .harnkit/config.json; auto-migrates legacy root files):
harnkit setup /path/to/project

# Non-interactive enterprise profile:
harnkit setup /path/to/project --yes --profile enterprise

# Verify strict compliance + policy + secret scan:
harnkit ci-check --project /path/to/project
```

### Example CLI Calls & Output (Human-Friendly by Default, `--json` for CI)

```text
$ harnkit projects
HARNKIT Global: v1.2.5  (Remote: v1.2.5 — up to date)

Workspaces (2):
  [OK      ] api-service              local=v1.2.5   global=v1.2.5  (up-to-date)
  [OUTDATED] web-portal               local=v1.2.3   global=v1.2.5  (outdated-safe)

$ harnkit update --all
[OK] Global skills up to date: v1.2.5
[SKIP] [########--------] 1/2 api-service (up-to-date)
[OK  ] [################] 2/2 100% web-portal (1.8s)

Workspaces (2 total: 2 ok, 1 skipped, 0 failed):
  [SKIP] api-service              up-to-date
  [OK  ] web-portal               synced & verified

$ harnkit doctor
[OK  ] python_version: 3.13.7 (need >= 3.10)
[OK  ] git: git version 2.51.0.windows.1
[OK  ] skill_ai_kit: C:\Users\carlo\.agents\skills\harnkit
[OK  ] skill_caveman: C:\Users\carlo\.agents\skills\caveman\SKILL.md
[OK  ] team_memory_mcp: selftest passed (6 tools)
...
Result: PASS (12/12 checks OK)
```
*(Pass `--json` to `version`, `projects`, `update`, `setup`, or `doctor` for machine-readable JSON.)*

---

## 3. Unified Command `harnkit <command>` (Terminal & Chat `/harnkit`)

Run `harnkit <command>` from any terminal, or type `/harnkit <command>` in chat *(`/ai-kit` remains active as compatibility alias)*:

| Command | Description |
|---|---|
| `harnkit help` | List all available commands, version, and flags |
| `harnkit --version` | Print HARNKIT version (`--json` supported) |
| `harnkit prereqs` | Check OS prerequisites (`Python >= 3.10`, `Git`, `gh`, skills) with install hints |
| `harnkit ui` | Launch unified **HARNKIT Console** Web UI (`harnkit_ui.py`, tabs: `overview`, `ltm`, `backup`, `observability`, `team`) with loading spinners, sticky headers, and sortable tables |
| `harnkit local-doc` | Open LTM panel in HARNKIT Console (alias for `ui --tab ltm`) |
| `harnkit shared-doc` | Open Team Docs panel in HARNKIT Console (alias for `ui --tab team`) |
| `harnkit version` | Show global vs workspace vs remote versions (read-only) |
| `harnkit update` | Apply updates to global skills & workspace(s) (`--scan-dir`, `--projects`, `--wizard-mode`) |
| `harnkit backup` | Create backup (if `--reason`) and open Backup panel in HARNKIT Console |
| `harnkit observability` | Open Observability panel in HARNKIT Console for daily NDJSON logs (`--purge-days`, default 7d) |
| `harnkit hooks` | Install/status/uninstall Git `pre-commit` (secret scan) & `pre-push` (`ci-check`) hooks |
| `harnkit setup` | Run setup/migration wizard (`--profile minimal\|standard\|enterprise`) |
| `harnkit doctor` | Full health check (skills, project, LTM, `.mcp.json`, MCP selftest) |
| `harnkit ci-check` | CI/PR gate (`--strict --policy --scan-secrets`) |
| `harnkit secret-scan` | Scan files or `--staged` Git diff for secrets/PII (`secret_guard.py`) |
| `harnkit digest` | Print shared team activity digest (`decisions`, `lessons`, `handoffs`) |
| `harnkit doc-merge` | Detect redundant/conflicting/broken-link docs & merge safely (`--shared`, `--apply`) |
| `harnkit promote` | Promote local LTM checkpoint/concept to shared docs (`--id`, `--target`) |
| `harnkit sync` | Check/sync global skills & harness alignment with provenance (`--apply`) |
| `harnkit telemetry` | Read-only harness transcript telemetry & FinOps (`--project`, `--days`, `--billing-mode`, `--budget-usd`, `--budget-tokens`, `--pricing-file`, `--update-pricing` → `~/.harnkit/pricing-cache.json`) |
| `harnkit eval` | Run prompt/rule eval suite & cross-harness matrix (`agent_eval.py`) |
| `harnkit context` | BM25 context packing (`--query`, `--budget-tokens`) & doc/rule drift check/auto-fix (`--drift [--fix]`) |
| `harnkit skill-audit` | Static security audit for skills/MCP + SHA-256 SBOM (`--sbom`, `--verify-sbom`) |
| `harnkit handoff` | Multi-harness handoff packet protocol (`create\|list\|show\|validate`) |
| `harnkit guard` | Runtime command guardrails (`allow\|warn\|block`) & SHA-256 hash-chained audit log (`verify`) |
| `harnkit ltm <args>` | Pass-through to LTM CLI (`health`, `search`, `sessions`, `harmonize`) |
| `harnkit mcp-probe` | Probe live MCP servers configured in `.mcp.json` |
| `harnkit install-cli` | Install global `harnkit` terminal shim (`WindowsApps`/`$PROFILE` or `~/.local/bin`) |

---

## 4. Daily Workflows & Operational Rules

- **Session Start (`"SESSION START"` / `"INIZIO SESSIONE"`)**: checks HARNKIT version (12h TTL; also runs on 1st turn of normal chats), reads `.harnkit/ltm/runtime/` and `docs/`, recalls live `team-memory` (if enabled), activates operational rules, and summarizes active context.
- **Session End (`"SESSION END"` / `"FINE SESSIONE"`)**: auto-saves `[LOCAL]` LTM checkpoint + `regenerate`, asks one-shot confirmation for `[SHARED]` `docs/` + optional `git commit/push`, promotes or cleans `tmp/` scripts, and checks backups older than 7 days (`--check-old --retention-days 7`).
- **Core Rules in `AGENTS.md`**: fix verified issues directly; external backup (`.harnkit/scripts/backup.py`, `global` or `local` via `.harnkit/config.json`) before edits; no inline scripts (engineered scripts in `tmp/`); no `commit`/`push`/`release`/`bump` without explicit authorization; Caveman Mode (`full`).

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
│   │   ├── self_update.py                    # Dual-version GitHub updater + progress bar
│   │   └── ui_progress.py                    # TTY-safe stderr spinner & percentage progress bar
│   └── resources/
│       ├── harnkit_ui.py                     # Unified local Web UI Console (single server, 5 tabs)
│       ├── backup.py                         # Cross-OS backup tool (global/local)
│       ├── backup_web.py                     # Backup domain module (API + HTML panel)
│       ├── ai_kit_log.py                     # Unified NDJSON observability logger (Datadog/Vector-ready)
│       ├── observability_web.py              # Observability domain module (API + HTML panel)
│       ├── secret_guard.py                   # Stdlib-only Secret & PII scanner/redactor
│       ├── transcript_telemetry.py           # Read-only transcript telemetry & FinOps/subscription ROI
│       ├── agent_eval.py                     # Prompt/rule eval suite & cross-harness comparison
│       ├── context_pack.py                   # Stdlib BM25 context packer & drift detector/fixer
│       ├── skill_audit.py                    # Skill/MCP static security audit & SHA-256 SBOM
│       ├── handoff.py                        # Multi-harness handoff packet protocol
│       ├── runtime_guard.py                  # Runtime command guardrails & hash-chained audit log
│       ├── ltm.py                            # Stdlib-only LTM CLI
│       ├── ltm_web.py                        # LTM domain module (API + HTML panel)
│       ├── ltm-operations.md                 # LTM operations & JSONL format reference
│       └── docs_templates/                   # Enterprise doc templates
├── caveman/SKILL.md                          # Token-efficiency skill (caveman full)
├── team-memory-mcp/
│   ├── server.py                             # Git-backed stdio MCP server (stdlib-only)
│   ├── team_web.py                           # Team Docs domain module (API + HTML panel + --digest)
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
