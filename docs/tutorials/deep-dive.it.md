# HARNKIT (ex AI-KIT) — Guida Estesa & Demo Dettagliata per Ogni Funzionalità

> **Lingua:** [English](deep-dive.md) | Italiano | [Walkthrough Interattivo Animato](https://spagonic.github.io/harnkit/demo/)

![Architettura HARNKIT](../assets/ai-kit-architecture-hero.jpg)

---

## 1. Installazione Globale (Una volta per macchina)

```bash
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
```
```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
```
Verifica prerequisiti e versione:
```bash
harnkit prereqs
harnkit version
```

---

## 2. Istanziazione su Progetto Nuovo o Esistente

```bash
harnkit setup /percorso/progetto --profile enterprise
```
- **Nessuna sovrascrittura:** i file `.md` già presenti in `docs/` restano intatti; aggiunge solo i template mancanti.
- **Backup preventivo** in `.harnkit/backup/` prima di modificare `AGENTS.md`, `CLAUDE.md` o `.github/copilot-instructions.md` (migrazione sicura in `.harnkit/`).
- **Allineamento cross-harness:** Antigravity, Claude Code, Copilot, Codex, Kiro e Cursor condividono le stesse regole.

---

## 3. Ciclo di Sessione & Risparmio Token (`INIZIO SESSIONE` / `FINE SESSIONE`)

- **`INIZIO SESSIONE` / `SESSION START`**: controlla versione HARNKIT (TTL 12h; attivo anche al 1° turno di ogni chat), legge `.harnkit/ltm/runtime/last-recall.md` e `docs/`, scarica aggiornamenti live `team-memory` (`team_recall`) ed esegue `doc-merge --shared` per segnalare novità/conflitti dei colleghi.
- **`FINE SESSIONE` / `SESSION END`**: salva subito `[LOCAL]` in LTM (`checkpoint` + `regenerate`), chiede conferma unica per `[SHARED]` (`docs/` + eventuale `git commit/push`), pulisce `.harnkit/tmp/` e verifica backup >7 giorni.
- **Caveman Mode (`🦴`)**: elimina prosa superflua mantenendo esatti path, simboli, errori e codice.

---

## 4. Ciclo della Conoscenza: LTM ↔ Docs, `promote` & `doc-merge`

![Knowledge Lifecycle](../assets/ai-kit-knowledge-flow.jpg)

### Promuovere un concetto LTM locale verso `docs/` condivisa
```bash
harnkit promote --id chk_001 --target docs/decisions.md
```
1. Scansiona il testo con `secret_guard.py` (blocca segreti/PII).
2. Verifica eventuali conflitti contro `docs/decisions.md`.
3. Scrive la sezione con attribuzione account Git (`<!-- ai-kit:author="Nome <email>" -->`) e marca `promoted_to` in LTM.

### Rilevare e unire doc ridondanti, in conflitto o link rotti (`doc-merge`)
```bash
harnkit doc-merge --shared           # Solo analisi (IDENTICAL, REDUNDANT, CONFLICT, BROKEN_LINK)
harnkit doc-merge --shared --apply   # Backup + collassa IDENTICAL conservando tutti gli autori
```
- **Conflict check live:** anche `ltm.py checkpoint` e `team-memory-mcp` (`team_record_decision`, `team_record_lesson`) segnalano conflitti in tempo reale alla scrittura.

---

## 5. Shared Team Docs (`team-memory-mcp`) & Filtro Account

- **MCP 2.0 (`2026-07-28`) Livello 1**: `team-memory-mcp/server.py` supporta `server/discover` stateless, negoziazione `_meta.protocolVersion` e hint `ttlMs` su `tools/list`, restando retrocompatibile con `initialize` (`2024-11-05`).
- **Web UI condivisa con Filtro Account**:
  ```bash
  harnkit shared-doc --pull
  ```
  Filtra i documenti per **Progetto**, **Cartella** e **Account Git** (`#authorFilter`).

---

## 6. Allineamento & Provenienza Harness (`harnkit sync`)

```bash
harnkit sync          # Solo verifica: ALIGNED / DRIFT / MISSING
harnkit sync --apply  # Sincronizza skill globali e appone marker provenienza sui wrapper
```

---

## 7. Governance, Sicurezza, Telemetria Reale & Test Report Automatico

![Governance e Telemetria](../assets/ai-kit-governance-telemetry.jpg)

- **Git Hooks & Gate CI:**
  ```bash
  harnkit hooks install
  harnkit ci-check
  ```
- **Backup Esterni:**
  ```bash
  harnkit backup --reason "pre-refactor"
  ```
- **Telemetria Reale da Transcript** (read-only su Claude Code, Codex, Kiro, Copilot, Antigravity — non salva mai prompt):
  ```bash
  harnkit telemetry
  harnkit observability   # Web UI con barra Telemetria Harness reale + ricerca/purge log NDJSON
  ```
- **Test Report Automatico** (generato sempre in `ltm/reports/test-report-latest.md` e `.json`, più `$GITHUB_STEP_SUMMARY` in CI):
  ```bash
  python scripts/test_report.py
  ```
