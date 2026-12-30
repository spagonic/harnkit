# HARNKIT *(ex AI-KIT)* — Harness-Independent Workspace, Enterprise Docs & Live Team Memory

[![CI](https://github.com/spagonic/harnkit/actions/workflows/harnkit-ci.yml/badge.svg)](https://github.com/spagonic/harnkit/actions/workflows/harnkit-ci.yml)
[![Release](https://img.shields.io/github/v/release/spagonic/harnkit)](https://github.com/spagonic/harnkit/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

> **Lingua:** [English](README.md) | Italiano

Kit completo, **zero-dipendenze** (Python 3.10+ stdlib), per rendere qualsiasi progetto **indipendente dall'AI coding harness** (**Antigravity, Claude Code, GitHub Copilot, Codex, Kiro, Cursor**) e dotato di:

1. **Memoria locale personale (LTM)** persistente tra sessioni (`ltm/`).
2. **Documentazione enterprise strutturata** condivisa su Git (`docs/`), con un unico pattern di aggiornamento uguale per tutto il team.
3. **Condivisione *live* su Git** tramite il server MCP [`team-memory-mcp`](team-memory-mcp/README.md) (su repository Git separato o branch dedicato).

### Demo rapida (Walkthrough)

![HARNKIT Architecture](docs/assets/ai-kit-architecture-hero.jpg)

Guida passo-passo e storyboard completo: [docs/tutorials/enterprise-demo.it.md](docs/tutorials/enterprise-demo.it.md) ([English](docs/tutorials/enterprise-demo.md)) · Guida Estesa per Ogni Funzionalità: [docs/tutorials/deep-dive.it.md](docs/tutorials/deep-dive.it.md) ([English](docs/tutorials/deep-dive.md)) · [Walkthrough Interattivo Animato](https://spagonic.github.io/harnkit/demo/).

---

## 1. Installazione iniziale (prima volta sul PC)

> **Prerequisiti**: Python 3.10+ e Git nel `PATH` (nessuna dipendenza esterna: tutto usa la stdlib Python).

### Installazione rapida 1-riga
- **Linux / macOS**:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
  ```
- **Windows (PowerShell)**:
  ```powershell
  irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
  ```

### Installazione manuale

1. **Scarica HARNKIT ed entra nella cartella**: clona questo repository oppure estrai `dist/harnkit.zip`:
   - **Da Git (PowerShell / Bash)**:
     ```bash
     git clone https://github.com/spagonic/harnkit.git
     cd harnkit
     ```
   - **Da ZIP**: estrai `dist/harnkit.zip` in una cartella (es. `C:\temp\harnkit-dist`) ed entra in quella cartella (`cd C:\temp\harnkit-dist`).
2. **Installa skill globali + comando CLI `harnkit`** *(esegui dalla cartella `harnkit` appena aperta)*:
   - **Windows (PowerShell)**:
     ```powershell
     python .\harnkit\scripts\ai_kit.py install-cli
     ```
   - **Linux / macOS**:
     ```bash
     python3 ./harnkit/scripts/ai_kit.py install-cli
     ```
   `install-cli` copia automaticamente `harnkit`, `caveman` e `team-memory-mcp` in `~/.agents/skills/`, aggiunge `~/.agents/bin` al `PATH` utente Windows (o `~/.local/bin` su POSIX) e installa i comandi `harnkit` / `ai-kit`.
3. **Riavvia il terminale e verifica**:
   ```bash
   harnkit doctor
   ```

Per tutti i dettagli (inclusa l'installazione locale a un singolo progetto), vedi [INSTALL.md](INSTALL.md).

---

## 2. Applicazione a un progetto nuovo o esistente

1. **Esegui il wizard interattivo** sul progetto target (salva le scelte in `.harnkit/config.json`, migra automaticamente eventuali file legacy in `.harnkit/` lasciando intatta `docs/` di progetto; supporta `--yes`, `--dry-run`, `--json` e `--team-git-url`):
   ```bash
   harnkit setup "<PERCORSO_PROGETTO>"
   harnkit setup "<PERCORSO_PROGETTO>" --yes --profile enterprise
   ```
   > **Esempi rapidi per i prompt del wizard**:
   > - **Autore**: tuo nome/handle (es. `mrossi`, oppure `Invio` per default OS).
   > - **`team-memory-mcp` (punto 7)**: rispondi **`N`** se lavori da solo (bastano `.harnkit/ltm/` + `docs/`). Rispondi **`s`** solo per team live: inserisci l'URL del repo memoria (es. `https://github.com/org/progetto-memory.git`), branch (`main` su repo dedicato, `team-memory` se stesso repo del codice), sottocartella **vuota** (`Invio`), path `server.py` **default** (`Invio`). Vedi [INSTALL.md](INSTALL.md) per la tabella completa dei campi.
2. **Verifica conformità & anti-divergenza (`--strict`)**:
   ```bash
   harnkit doctor --project "<PERCORSO_PROGETTO>"
   ```

### Esempi reali di chiamate & output CLI (human-friendly di default, `--json` per CI)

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
```
*(Passa `--json` a `version`, `projects`, `update`, `setup` o `doctor` per output JSON strutturato.)*
3. *(Opzionale per team live)* Configura `team-memory-mcp/server.py` nel tuo client MCP puntando `TEAM_MEMORY_GIT_URL` al repository Git condiviso del team (vedi [team-memory-mcp/README.md](team-memory-mcp/README.md)).

---

## 3. Uso quotidiano, Comando Unico `/harnkit` e Regole

### Comando Unico `/harnkit <comando>` (Chat & CLI)

Puoi scrivere `/harnkit <comando>` direttamente in chat con l'AI agent (oppure eseguire `harnkit` / `ai_kit.py` da terminale; `/ai-kit` resta attivo come alias di compatibilità):

```bash
# Linux / macOS:
python3 "$HOME/.agents/skills/harnkit/scripts/ai_kit.py" help

# Windows PowerShell:
python "$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py" help
```

| Comando | Cosa fa |
|---|---|
| `/harnkit help` | Elenca tutti i comandi disponibili, versione e parametri |
| `/harnkit --version` | Stampa la versione di HARNKIT (`--json` supportato) |
| `/harnkit prereqs` | Pre-check prerequisiti OS (`Python >= 3.10`, `Git`, `gh`, skill) + guida installazione |
| `/harnkit ui` | Apre la Web UI unificata **HARNKIT Console** (`harnkit_ui.py`, tab: `overview`, `ltm`, `backup`, `observability`, `team`) |
| `/harnkit local-doc` | Apre il pannello LTM nella HARNKIT Console (alias di `ui --tab ltm`) |
| `/harnkit shared-doc` | Apre il pannello Team Docs nella HARNKIT Console (alias di `ui --tab team`) |
| `/harnkit version` | Confronta versione global vs workspace e aggiorna (`self_update.py`) |
| `/harnkit backup` | Esegue backup (se `--reason`) e apre il pannello Backup nella HARNKIT Console |
| `/harnkit observability` | Apre il pannello Observability nella HARNKIT Console per log NDJSON |
| `/harnkit setup` | Avvia wizard setup/migrazione (`--profile minimal\|standard\|enterprise`) |
| `/harnkit doctor` | Verifica completa skill, progetto, LTM, `.mcp.json` e selftest MCP |
| `/harnkit ci-check` | Gate CI/PR (`--strict --policy --scan-secrets`) |
| `/harnkit secret-scan` | Scansiona file o `--staged` Git per segreti/PII (`secret_guard.py`) |
| `/harnkit digest` | Riepilogo attività team condivisa (`decisions`, `lessons`, `handoffs`) |
| `/harnkit doc-merge` | Rileva doc ridondanti/in conflitto/link rotti e unisce in sicurezza (`--shared`, `--apply`) |
| `/harnkit promote` | Promuove un concetto/checkpoint LTM locale verso doc condivisa (`--id`, `--target`) |
| `/harnkit sync` | Verifica/sincronizza skill globali e allineamento harness con provenienza (`--apply`) |
| `/harnkit telemetry` | Telemetria reale da transcript harness & FinOps (`--project`, `--days`, `--billing-mode`, `--budget-usd`, `--budget-tokens`, `--pricing-file`) |
| `/harnkit eval` | Eval suite su prompt/regole (`AGENTS.md`, `SKILL.md`) e matrice cross-harness (`agent_eval.py`) |
| `/harnkit context` | Context packing BM25 (`--query`, `--budget-tokens`) e drift detection/auto-fix (`--drift [--fix]`) |
| `/harnkit skill-audit` | Audit sicurezza statico skill/MCP + SBOM SHA-256 (`--sbom`, `--verify-sbom`) |
| `/harnkit handoff` | Protocollo handoff multi-harness (`create\|list\|show\|validate`) |
| `/harnkit guard` | Guardrail runtime comandi (`allow\|warn\|block`) e audit log hash-chained SHA-256 (`verify`) |
| `/harnkit ltm <args>` | Passthrough CLI LTM (`health`, `search`, `sessions`, `harmonize`) |
| `/harnkit mcp-probe` | Test live dei server MCP in `.mcp.json` |
| `/harnkit install-cli` | Registra il comando globale `harnkit` nel terminale (`$PROFILE` / `~/.local/bin`) |

> **Uso da terminale senza path completo**: esegui una volta `python "$HOME/.agents/skills/harnkit/scripts/ai_kit.py" install-cli` (su Windows `$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit.py`), poi riapri il terminale e usa direttamente `harnkit <comando>` (es. `harnkit help`, `harnkit backup`, `harnkit local-doc`).

> **Nota sugli slash command in chat**: in Claude Code `/harnkit` / `/ai-kit` è registrato automaticamente anche in `.claude/commands/ai-kit.md`; negli altri harness (Antigravity, Copilot, Cursor, Codex) l'agente riconosce `/harnkit <comando>` tramite `AGENTS.md` e `ai-kit/SKILL.md` (anche se non compare nel menu `/` nativo dell'IDE).

- **Avvio sessione (`"INIZIO SESSIONE"`)**: check versione HARNKIT (TTL 12h), lettura `ltm/runtime/` e `docs/`, sync `team_recall` + `doc-merge --shared` (se attivo), attivazione direttive e riepilogo contesto.
- **Chiusura sessione (`"FINE SESSIONE"`)**: aggiornamento `docs/`, checkpoint LTM + `regenerate`, valutazione/promozione script `tmp/` e controllo backup > 7 giorni (`--check-old --retention-days 7`).

### Regole incluse in `AGENTS.md`
- **Correggi sempre i problemi rilevati**: fix diretto per bug, inconsistenze, duplicati, riferimenti obsoleti e gap verificati (conferma solo per azioni distruttive/irreversibili o analisi pure).
- **Backup automatico fuori Git (`scripts/backup.py`)**: eseguito prima di ogni modifica ai file di progetto in `~/.ai-kit-backups/<progetto>/`.
- **Mai scripting inline**: script temporanei sempre ingegnerizzati e parametrici in `tmp/` (gitignored), da promuovere in `scripts/` a fine sessione se utili.
- **Caveman Mode**: risposte telegrafiche ad alta efficienza token (disattivabile con `"stop caveman"`).

---

## 4. Gestione Memoria LTM (Web UI, Ricerca, Cancellazione, Riarmonizzazione)

Quando la memoria LTM cresce nel tempo, puoi ispezionarla, filtrarla, eliminare voci inutili e riarmonizzarla per evitare bloat o informazioni divergenti:

### Via Web UI (browser locale)
```bash
harnkit ui --tab ltm
# Esporta snapshot HTML statico read-only:
python .harnkit/ltm/bin/ltm_web.py --export-html tmp/ltm-snapshot.html
```
Dalla Web UI (`http://127.0.0.1:8765/`) puoi:
- **Cercare e filtrare** per ID, testo, file o tab (`Checkpoints`, `Open Threads`, `Sessions`, `Events`).
- **Selezionare ed eliminare** record obsoleti con checkbox (`Elimina selezionati` + `regenerate` automatico).
- **Rilevare conflitti & riarmonizzare** (anteprima `Dry Run` o `Applica`).

### Via CLI (`ltm.py`)
```bash
# Ricerca testuale
python ltm/bin/ltm.py search "<termine>"

# Cancellazione selettiva (ometti --confirm per anteprima dry-run)
python ltm/bin/ltm.py delete --store checkpoints --ids chk_000001 --confirm
python ltm/bin/ltm.py delete --store checkpoints --match "<parola>" --confirm

# Riarmonizzazione (deduplica summary identici, segnala conflitti, mantiene ultimi N, compatta)
python ltm/bin/ltm.py harmonize --dry-run
python ltm/bin/ltm.py harmonize --keep-last 20 --compact --confirm
```
Per tutti i dettagli vedi [docs/ltm-operations.md](docs/ltm-operations.md).

---

## 5. Struttura generata nei progetti target

| File / Cartella | Scopo | Harness supportati |
|---|---|---|
| `AGENTS.md` | Fonte unica di verità: regole operative, driver LTM, schema `docs/`, workflow `"INIZIO SESSIONE"` / `"FINE SESSIONE"` | Antigravity, Codex, Cursor, Kiro, Copilot |
| `CLAUDE.md` | Wrapper `@AGENTS.md` | Claude Code |
| `.github/copilot-instructions.md` | Puntatore a `AGENTS.md` | GitHub Copilot |
| `docs/` | Documentazione enterprise (`README.md`, `architecture.md`, `decisions.md`, `lessons.md`, `runbook.md`, `glossary.md`, `security.md`, `handoffs/`, `ltm-operations.md`) | Tutti (condivisa via Git) |
| `ltm/` | Ledger JSONL locali (`store/`), runtime (`last-recall.md`, `active-context.json`), CLI `ltm/bin/ltm.py` e Web UI `ltm/bin/ltm_web.py` | Tutti + browser |
| `scripts/backup.py` | Backup esterno automatico multipiattaforma (fuori Git) + check retention 7 giorni | Tutti |
| `team-memory-mcp` | Server MCP per recall/publish *live* su repository Git condiviso | Client MCP (Antigravity, Claude Code, Cursor, VS Code) |
| `.gitignore` | Esclude dati locali privati (`ltm/store/*.jsonl`, `ltm/runtime/*`, `ltm/reports/*`, `ltm/snapshots/*`, `.ai-kit-backup/`, `tmp/`, `__pycache__/`) | Git |

---

## 6. Contenuto del repository & Distribuzione

```text
AI-KIT/
├── harnkit/
│   ├── SKILL.md                              # Definizione della skill (standard SKILL.md)
│   ├── scripts/
│   │   ├── ai_kit.py                         # Dispatcher unico /ai-kit <comando> (CLI & chat)
│   │   ├── ai_kit_setup.py                   # Wizard idempotente (backup, migrazione ibrida, docs enterprise, LTM)
│   │   ├── check_install.py                  # Verifica prerequisiti, skill, policy, secret scan, MCP e progetto target
│   │   ├── prereq_check.py                   # Pre-check prerequisiti OS con guida installazione
│   │   └── self_update.py                    # Check dual-version e aggiornamento automatico da GitHub
│   └── resources/
│       ├── backup.py                         # Script backup esterno multipiattaforma (global/local)
│       ├── backup_web.py                     # Web UI ricerca, ispezione e purge backup
│       ├── secret_guard.py                   # Scanner/redactor segreti & PII (stdlib-only)
│       ├── ltm.py                            # CLI Python stdlib-only per la memoria LTM
│       ├── ltm_web.py                        # Web UI HTML locale per ricerca, cancellazione e riarmonizzazione LTM
│       ├── ltm-operations.md                 # Guida operativa e formato record JSONL
│       └── docs_templates/                   # Template enterprise (architecture, decisions, lessons, runbook, glossary, security, handoffs)
├── caveman/
│   └── SKILL.md                              # Skill efficienza token (caveman mode, default full)
├── team-memory-mcp/
│   ├── server.py                             # Server MCP stdio Git-backed (stdlib-only)
│   ├── team_web.py                           # Web UI documentazione condivisa su Git + --digest
│   └── README.md                             # Configurazione MCP e tool esposti
├── docs/tutorials/enterprise-demo.md         # Guida onboarding enterprise & storyboard demo video
├── scripts/
│   ├── backup.py                             # Backup esterno del repo HARNKIT (multipiattaforma)
│   ├── backup_web.py                         # Web UI backup del repo HARNKIT
│   ├── secret_guard.py                       # Scanner segreti & PII
│   ├── build_dist.py                         # Rigenera dist/harnkit.zip e sincronizza le skill globali
│   └── verify_ai_kit.py                      # Verifica sintassi, ZIP parity e setup E2E
├── dist/harnkit.zip                          # Pacchetto pronto per la distribuzione
├── INSTALL.md                                # Guida passo-passo all'installazione da ZIP o Git
└── README.md                                 # Panoramica e riferimento rapido
```

### Aggiornamento automatico del kit (da GitHub pubblico)
```bash
# Controlla se ci sono aggiornamenti su GitHub (spagonic/harnkit):
python "$HOME/.agents/skills/harnkit/scripts/self_update.py" --check

# Scarica e aggiorna le skill globali + riallinea tutti i progetti in una cartella:
# (Linux/macOS: ~/projects — Windows: C:\temp)
python3 "$HOME/.agents/skills/harnkit/scripts/self_update.py" --apply --scan-dir "$HOME/projects"
```

### Rebuild, verifica e distribuzione
```bash
python scripts/build_dist.py --sync-global
python scripts/verify_ai_kit.py
python -m unittest discover -s tests -v
python team-memory-mcp/server.py --selftest
```
