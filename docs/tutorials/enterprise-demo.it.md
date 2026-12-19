# HARNKIT (ex AI-KIT) — Demo Enterprise Completa (v1.1.0)

> **Lingua:** [English](enterprise-demo.md) | Italiano | [Guida Tecnica Estesa](deep-dive.it.md) | [Walkthrough Interattivo Animato](https://spagonic.github.io/harnkit/demo/)

![HARNKIT Architecture](../assets/ai-kit-architecture-hero.jpg)

Guida pratica end-to-end per onboarding team, ciclo di sessione multi-harness, condivisione Git senza conflitti, telemetria reale dai transcript e governance enterprise con **HARNKIT** (`harnkit` / `/harnkit`, alias di compatibilità `ai-kit` attivo).

---

## 1. Installazione & Onboarding in 60 secondi (`--profile enterprise`)

```powershell
# Windows (PowerShell) — installazione globale 1-line
irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
```
```bash
# Linux / macOS — installazione globale 1-line
curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
```

Verifica prerequisiti, stato globale e setup su un repository (nuovo o già esistente):

```bash
harnkit prereqs
harnkit doctor
harnkit setup /percorso/progetto --profile enterprise \
  --team-git-url "https://github.com/org/team-memory.git" \
  --team-branch team-memory --team-subdir docs
```

**Sicurezza su repository già esistenti:**
- I file `.md` già presenti in `docs/` **non vengono mai sovrascritti** (`setup` aggiunge solo i template mancanti).
- Prima di toccare `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md` o migrare file legacy in `.harnkit/`, crea un backup preventivo in `.harnkit/backup/`.
- Configura `.mcp.json` e `.vscode/mcp.json` per **`team-memory-mcp`** (supporto **MCP `2024-11-05`** + **MCP 2.0 `2026-07-28` Livello 1** stateless).

---

## 2. Tutti i Comandi `harnkit` / `/harnkit`

| Comando | Azione |
|---|---|
| `harnkit help` | Elenca tutti i comandi e opzioni (`en`/`it` auto-detect) |
| `harnkit prereqs` | Verifica Python ≥ 3.10, Git, `gh` e skill globali |
| `harnkit setup` | Wizard setup/migrazione (`minimal` \| `standard` \| `enterprise`) |
| `harnkit doctor` | Diagnostica completa skill, progetto, LTM, `.mcp.json` e MCP |
| `harnkit ui` | Avvia Web UI unificata **HARNKIT Console** (5 tab: `Overview`, `LTM`, `Backup`, `Observability`, `Team`) |
| `harnkit local-doc` | Apre pannello LTM nella HARNKIT Console (alias di `ui --tab ltm`) |
| `harnkit shared-doc` | Apre pannello Team Docs nella HARNKIT Console (alias di `ui --tab team`) |
| `harnkit doc-merge` | Rileva sezioni `IDENTICAL`, `REDUNDANT`, `CONFLICT`, `GIT_CONFLICT` e link `.md` rotti (`BROKEN_LINK`) |
| `harnkit promote` | Promuove un checkpoint LTM locale verso `docs/` condivisa (con `secret_guard` + conflict check) |
| `harnkit sync` | Verifica/sincronizza skill globali e provenienza wrapper harness (`--apply`) |
| `harnkit telemetry` | Telemetria reale read-only dai transcript locali (token API, tool call, uso skill) |
| `harnkit observability` | Apre pannello Observability & Telemetria nella HARNKIT Console (`ui --tab observability`) |
| `harnkit backup` | Backup esterno fuori Git + pannello ricerca/purge nella HARNKIT Console (`ui --tab backup`) |
| `harnkit version` | Confronto versioni globale, workspace e remota (sola lettura) |
| `harnkit update` | Aggiorna skill globali e workspace (`--scan-dir`, banner automatico rename `v1.1.0+`) |
| `harnkit hooks` | Installa/verifica/rimuove Git hooks `pre-commit` (`secret-scan`) e `pre-push` (`ci-check`) |
| `harnkit digest` | Riepilogo attività condivisa del team (`decisions`, `lessons`, `handoffs`) |
| `harnkit secret-scan` | Scansione segreti/PII su file o diff `--staged` |
| `harnkit ci-check` | Gate CI completo (`--strict --policy --scan-secrets`) |
| `harnkit ltm <args>` | Passthrough CLI LTM (`checkpoint`, `health`, `search`, `harmonize`, ...) |
| `harnkit mcp-probe` | Test live dei server MCP in `.mcp.json` |
| `harnkit install-cli` | Registra il comando globale `harnkit` (e alias `ai-kit`) nel terminale |

---

## 3. Ciclo di Sessione (`INIZIO SESSIONE` / `FINE SESSIONE` & Caveman `🦴`)

- **`INIZIO SESSIONE` / `SESSION START`**:
  1. Controlla versione HARNKIT (TTL 12h; attivo anche al 1° turno di ogni chat) e segnala eventuali update.
  2. Legge `.harnkit/ltm/runtime/last-recall.md` e `active-context.json` (contesto locale veloce).
  3. Legge `docs/README.md` e i file `docs/` pertinenti.
  4. Se `team-memory` è attivo, scarica gli aggiornamenti condivisi (`team_recall`) ed esegue `doc-merge --shared` per segnalare subito modifiche dei colleghi o conflitti.
  5. Attiva tutte le regole operative (backup pre-edit, zero script inline, `🦴` Caveman `full`).

- **`FINE SESSIONE` / `SESSION END`**:
  1. Salva subito `[LOCAL]` in `.harnkit/ltm/` (`checkpoint` + `regenerate`).
  2. Mostra un **unico riepilogo `[SHARED]`** (incluso eventuale `git commit/push` di `docs/`) per conferma in blocco, aggiorna `docs/` / `team-memory` ed esegue `harnkit doc-merge` se più autori hanno toccato le stesse sezioni.
  3. Verifica script temporanei in `.harnkit/tmp/` e backup >7 giorni (`--check-old --retention-days 7`).

---

## 4. Ciclo della Conoscenza: `promote`, `doc-merge` & Conflitti Live

![Knowledge Lifecycle](../assets/ai-kit-knowledge-flow.jpg)

### Esempio pratico: da LTM locale a `docs/` condivisa + merge multi-utente
1. **Promozione sicura da LTM (`harnkit promote`):**
   ```bash
   harnkit promote --id chk_001 --target docs/decisions.md
   ```
   - Esegue `secret_guard.py` sul testo (blocca se rileva token o PII).
   - Controlla conflitti rispetto alle decisioni già presenti in `docs/decisions.md`.
   - Aggiunge la sezione con attribuzione account Git (`<!-- ai-kit:author="Alice <alice@org.com>" -->`) e marca il checkpoint come promosso.
2. **Controllo conflitti live alla scrittura:**
   - `ltm.py checkpoint` rileva conflitti tra checkpoint locali (es. `porta 8080` vs `porta 9090`).
   - `team-memory-mcp` (`team_record_decision`, `team_record_lesson`) segnala subito eventuali ADR/lezioni opposte già salvate da un collega.
3. **Deduplica, conflitti e link rotti (`harnkit doc-merge`):**
   ```bash
   harnkit doc-merge --shared          # Sola lettura: IDENTICAL, REDUNDANT, CONFLICT, BROKEN_LINK
   harnkit doc-merge --shared --apply  # Backup + collassa IDENTICAL conservando tutti gli autori
   ```
   - I `CONFLICT` non vengono mai sovrascritti automaticamente: richiedono scelta esplicita dell'operatore.

---

## 5. I 4 Web Server Locali (`127.0.0.1`)

Tutte e 4 le Web UI girano in locale su `127.0.0.1` senza dipendenze esterne e condividono una sidebar filtri sticky e richiudibile (`☰`):

### 1. Local LTM Explorer (`harnkit local-doc`)
![Local LTM Explorer](../assets/ui-local-doc.png)
- Esplora `checkpoints`, `open_threads`, `sessions` ed `events`; filtra per **Progetto** o **Path**; ispeziona `last-recall.md`; esegui **Harmonize** (dedup + compattazione).

### 2. Shared Team Docs (`harnkit shared-doc`)
![Shared Team Docs](../assets/ui-shared-doc.png)
- Cerca nei documenti condivisi su Git (`decisions.md`, `architecture.md`, `lessons.md`, `handoffs/`).
- Filtra per **Progetto**, **Cartella** e **Account Git** (`#authorFilter`), con autore visibile su ogni documento e pulsante **Sync Git (Pull)**.
  ```bash
  harnkit shared-doc --pull
  harnkit digest
  ```

### 3. Backup Manager (`harnkit backup`)
![Backup Manager](../assets/ui-backup.png)
- Gestisce snapshot pre-edit (`global` in `~/.ai-kit-backups/`, `local` in `.ai-kit-backup/`, `skills-*`), filtrabili per Scope, Progetto ed età (`> N giorni`) con purge selettivo.
  ```bash
  harnkit backup --reason "pre-refactor"
  ```

### 4. Observability Logs & Telemetria Reale (`harnkit observability`)
![Observability Logs](../assets/ui-observability.png)
- Ispeziona i log NDJSON (`~/.ai-kit-logs/ai-kit-YYYY-MM-DD.jsonl`, rotazione 10 MB, retention 7 giorni) e mostra in testa la barra **Harness Telemetry** con i dati reali estratti dai transcript locali.

---

## 6. Sync Provenienza, Telemetria Reale & Test Report Automatico

![Governance e Telemetria](../assets/ai-kit-governance-telemetry.jpg)

1. **Allineamento Harness (`harnkit sync`):**
   ```bash
   harnkit sync          # Verifica ALIGNED / DRIFT / MISSING su skill e wrapper
   harnkit sync --apply  # Sincronizza e appone marker <!-- ai-kit:source="..." sha="..." -->
   ```
2. **Telemetria Reale da Transcript (`harnkit telemetry`):**
   ```bash
   harnkit telemetry --days 30
   ```
   - Legge in sola lettura i transcript locali (Claude Code, Codex, Kiro, Copilot, Antigravity) senza mai salvare prompt o testo dei messaggi.
   - Riporta **token API reali** (`input_tokens`, `output_tokens`, `cache_read_tokens`), `tool_calls`, errori e attivazioni skill (`ai-kit`, `harnkit`, `caveman`, `team-memory`).
3. **Sicurezza & Test Report Automatico (`scripts/test_report.py`):**
   ```bash
   harnkit hooks install
   harnkit ci-check
   python scripts/test_report.py
   ```
   - Esegue `verify_ai_kit.py`, `ltm.py selftest`, `server.py --selftest` e tutta la suite E2E/unit (**15/15 PASS**), generando automaticamente `ltm/reports/test-report-latest.md`, `.json` e il riepilogo `$GITHUB_STEP_SUMMARY` in GitHub Actions CI.
