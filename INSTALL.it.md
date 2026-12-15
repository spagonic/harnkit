# Guida all'Installazione — HARNKIT *(ex AI-KIT)*

> **Lingua:** [English](INSTALL.md) | Italiano

Guida operativa per installare **HARNKIT** (`harnkit` + `caveman` + `team-memory-mcp`) partendo dal pacchetto distribuito `dist/harnkit.zip` o da questo repository Git.

---

## Fase 1 — Verifica i prerequisiti

- **Python 3.10+** nel `PATH` (nessuna dipendenza esterna: tutto usa la stdlib Python).
- **Git** nel `PATH` (richiesto per `team-memory-mcp` e consigliato per LTM).
- **Pre-check automatico** (dalla cartella estratta/clonata, prima di installare):
  ```bash
  python3 ./harnkit/scripts/prereq_check.py   # su Windows: python .\harnkit\scripts\prereq_check.py
  ```
  Mostra cosa è presente/mancante e i comandi esatti per installare gli elementi mancanti sul tuo OS (`winget` / `brew` / `apt`).

---

## Fase 2 — Scarica HARNKIT ed entra nella cartella

### Opzione 0 — Installer 1-riga (più veloce)
- **Linux / macOS**: `curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh`
- **Windows (PowerShell)**: `irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex`

### Opzione 1 — Da Git (consigliata)

```bash
git clone https://github.com/spagonic/harnkit.git
cd harnkit
```

### Opzione 2 — Da pacchetto `harnkit.zip`

Estrai `harnkit.zip` in una cartella locale (es. `C:\temp\harnkit-dist` su Windows o `~/harnkit-dist` su Linux/macOS):

- **Windows (PowerShell)**:
  ```powershell
  Expand-Archive -Path ".\harnkit.zip" -DestinationPath "C:\temp\harnkit-dist" -Force
  cd C:\temp\harnkit-dist
  ```
- **Linux / macOS**:
  ```bash
  unzip -q harnkit.zip -d ~/harnkit-dist
  cd ~/harnkit-dist
  ```

> **Importante**: i comandi della Fase 3 devono essere eseguiti **dentro** la cartella `harnkit` (o `harnkit-dist`), dove sono presenti le sottocartelle `harnkit\`, `caveman\` e `team-memory-mcp\`.

---

## Fase 3 — Installa le skill globali (`harnkit` + `caveman` + `team-memory-mcp`)

### Opzione A — Installazione globale (consigliata, valida per tutti i progetti)

- **Windows (PowerShell)**:
  ```powershell
  New-Item -ItemType Directory -Force "$env:USERPROFILE\.agents\skills" | Out-Null
  Copy-Item -Recurse -Force ".\harnkit" "$env:USERPROFILE\.agents\skills\harnkit"
  Copy-Item -Recurse -Force ".\caveman" "$env:USERPROFILE\.agents\skills\caveman"
  Copy-Item -Recurse -Force ".\team-memory-mcp" "$env:USERPROFILE\.agents\skills\team-memory-mcp"
  ```
- **Linux / macOS**:
  ```bash
  mkdir -p ~/.agents/skills
  cp -r ./harnkit ~/.agents/skills/harnkit
  cp -r ./caveman ~/.agents/skills/caveman
  cp -r ./team-memory-mcp ~/.agents/skills/team-memory-mcp
  ```

### Opzione B — Installazione locale a un singolo progetto

```powershell
New-Item -ItemType Directory -Force "<PROGETTO>\.agents\skills" | Out-Null
Copy-Item -Recurse -Force ".\harnkit" "<PROGETTO>\.agents\skills\harnkit"
Copy-Item -Recurse -Force ".\caveman" "<PROGETTO>\.agents\skills\caveman"
```

---

## Fase 4 — Verifica l'installazione globale (`check_install.py`)

Esegui lo script di verifica incluso nel pacchetto (aggiungi `--with-mcp` per testare anche `team-memory-mcp`):

- **Windows (PowerShell)**:
  ```powershell
  python "$env:USERPROFILE\.agents\skills\harnkit\scripts\check_install.py" --with-mcp
  ```
- **Linux / macOS**:
  ```bash
  python "$HOME/.agents/skills/harnkit/scripts/check_install.py" --with-mcp
  ```

Risultato atteso: `Result: PASS`.

---

## Fase 5 — Applica HARNKIT a un progetto nuovo o esistente

Esegui il wizard interattivo (salva le scelte in `.ai-kit.json`, supporta `--yes` per modalità non-interattiva e `--dry-run` per anteprima):

- **Windows (PowerShell)**:
  ```powershell
  python "$env:USERPROFILE\.agents\skills\harnkit\scripts\ai_kit_setup.py" "<PERCORSO_PROGETTO>"
  ```
- **Linux / macOS**:
  ```bash
  python "$HOME/.agents/skills/harnkit/scripts/ai_kit_setup.py" "<PERCORSO_PROGETTO>"
  ```

### Guida ai campi del wizard (esempi pratici)

> Premi `Invio` su qualsiasi campo per accettare il valore proposto tra `[quadre]`. Il wizard è **idempotente**: puoi rilanciarlo in qualsiasi momento per cambiare scelta.

| Prompt del wizard | Cosa inserire / Esempio pratico |
|---|---|
| `1. Nome progetto` | Nome del repository/progetto (es. `snow`; default = nome cartella). |
| `2. Autore (per ADR / handoff / Git)` | Il tuo nome o handle usato nei record (es. `Mario Rossi` o `mrossi`; `Invio` per mantenere lo username OS). |
| `3. Harness da supportare` | Premi `Invio` per mantenere tutti (`antigravity,claude,copilot,codex,cursor`), oppure indica solo quelli usati dal team. |
| `4-5. docs/ e ltm/` | `S` (consigliato): crea i template in `docs/` e la memoria locale LTM in `ltm/`. |
| `6. Caveman Mode` | `S` + livello `lite` / `full` (consigliato) / `ultra` per ridurre il consumo di token. |
| `7. Configurare team-memory-mcp?` | **`N` se lavori da solo** o non hai ancora un repo Git condiviso (bastano `ltm/` + `docs/`). **`s` se vuoi condivisione live in team** (puoi anche attivarlo in seguito rilanciando il wizard). |
| ↳ `URL o path repository Git di memoria` | URL del repo Git condiviso (es. `https://github.com/tua-org/snow-memory.git` per un repo dedicato, oppure lo stesso URL del progetto se usi un branch separato). |
| ↳ `Branch Git di memoria [main]` | `main` se usi un repo dedicato alla memoria; `team-memory` (o altro branch dedicato) se punti allo stesso repo del codice. |
| ↳ `Sottocartella nel repo memoria` | Premi **`Invio`** (vuoto = salva nella root del repo memoria), oppure es. `docs` se vuoi isolare i file in una sottocartella. |
| ↳ `Path a team-memory-mcp/server.py` | Premi **`Invio`** per accettare il path precompilato nelle skill globali (`~/.agents/skills/team-memory-mcp/server.py`). |
| `9. Backup automatico (.ai-kit-backup/)` | `S` (consigliato): crea un backup locale prima di scrivere i file. |
| `Azione finale (apply/dry-run/cancel)` | `apply` per applicare, `dry-run` per simulare senza scrivere file. |

### Cosa configura lo script nel progetto
- **Backup pre-migrazione**: in `.ai-kit-backup/<YYYYMMDD-HHMMSS>/` (ignorato da Git).
- **Migrazione legacy/Kiro**: `.kiro/` → `docs/` e `docs/specs/`, `.cursorrules`/`.windsurfrules`/`GEMINI.md` → `docs/migrated/`.
- **Memoria LTM**: inizializza `ltm/` in modalità `agent-managed` (preservando eventuali `ltm/store/*.jsonl`).
- **Documentazione enterprise**: crea i template mancanti in `docs/` (`README.md`, `architecture.md`, `decisions.md`, `lessons.md`, `runbook.md`, `glossary.md`, `security.md`, `handoffs/README.md`, `ltm-operations.md`).
- **Script backup esterno**: installa `scripts/backup.py` (multipiattaforma, salva backup **fuori Git** in `~/.ai-kit-backups/<progetto>/`).
- **Regole cross-harness**: crea/aggiorna `AGENTS.md` (con `"INIZIO SESSIONE"`, `"FINE SESSIONE"`, `"correggi sempre"`, backup obbligatorio, mai scripting inline/`tmp/`, Caveman Mode), `CLAUDE.md`, `.github/copilot-instructions.md` e `.gitignore`.

---

## Fase 6 — Verifica il progetto configurato (anche `--strict` per anti-divergenza)

```bash
python "$HOME/.agents/skills/harnkit/scripts/check_install.py" --project "<PERCORSO_PROGETTO>" --strict
```

*(Su Windows PowerShell usa `$env:USERPROFILE\.agents\skills\harnkit\scripts\check_install.py`.)*

Controlla automaticamente `AGENTS.md`, `scripts/backup.py` (`--check-old`), `.gitignore`, `docs/`, `ltm.py health`/`validate`/`selftest`, `.mcp.json`, `.vscode/mcp.json` (se `copilot`), `scripts/git_credential_gh_user.py` (se `team_memory_gh_user`) e l'allineamento SHA-256 (`project_drift`).

---

## Fase 7 — *(Opzionale)* Configura `team-memory-mcp` (condivisione live su Git)

Vedi le istruzioni complete in [team-memory-mcp/README.md](team-memory-mcp/README.md).
Imposta `TEAM_MEMORY_GIT_URL` nel tuo client MCP verso il repository Git condiviso del team (o usa il wizard in Fase 5 per generare `.mcp.json` e, con harness `copilot`, `.vscode/mcp.json`).

Opzioni CLI: `--team-git-url`, `--team-branch`, `--team-subdir`, `--author`, `--team-gh-user` (account `gh` dedicato, senza `gh auth switch`), `--team-git-email`. Verifica: `python scripts/mcp_probe.py --config .vscode/mcp.json --server team-memory --call team_memory_status`.

---

## Uso quotidiano in sessione

- **Avvio**: scrivi `"INIZIO SESSIONE"` per caricare `ltm/runtime/`, `docs/` e attivare tutte le direttive.
- **Chiusura**: scrivi `"FINE SESSIONE"` per aggiornare `docs/`, salvare checkpoint LTM, valutare/promuovere `tmp/` e verificare se svecchiare backup > 7 giorni.
- **Gestione memoria LTM (Web UI, cancellazione, riarmonizzazione)**:
  - Apri Web UI: `python ltm/bin/ltm_web.py` (`http://127.0.0.1:8765/`)
  - Cancellazione selettiva: `python ltm/bin/ltm.py delete --store checkpoints --ids <id> --confirm`
  - Riarmonizzazione anti-bloat/conflitti: `python ltm/bin/ltm.py harmonize --keep-last 20 --compact --confirm`

---

## Aggiornamento automatico (quando il repo GitHub è pubblico)

```bash
# 1. Controlla se esiste una nuova versione su GitHub (spagonic/harnkit):
python "$HOME/.agents/skills/harnkit/scripts/self_update.py" --check

# 2. Aggiorna le skill globali e riallinea eventuali progetti esistenti:
python "$HOME/.agents/skills/harnkit/scripts/self_update.py" --apply --scan-dir "<CARTELLA_PROGETTI>"
```

*(Su Windows PowerShell usa `$env:USERPROFILE\.agents\skills\harnkit\scripts\self_update.py`. Per repo privati passa `--token` o `GITHUB_TOKEN`.)*

---

## Rebuild pacchetto (solo per chi mantiene il repo `HARNKIT`)

```bash
python scripts/build_dist.py --sync-global
python scripts/verify_ai_kit.py
```
