# Architecture Decision Log (ADR)

Registro condiviso delle decisioni architetturali e tecniche.
**Regola di aggiornamento**: non riscrivere decisioni passate; per cambiare una decisione, aggiungine una nuova con stato `Superseded by ADR-XXXX` su quella precedente.

## Indice

| ID | Data | Autore | Stato | Titolo |
|---|---|---|---|---|
| _ADR-0001_ | _YYYY-MM-DD_ | _autore_ | _Accepted_ | _Esempio: Scelta stack iniziale_ |
| ADR-0001 | 2026-12-15 | Carlo S. | Accepted | Rename AI-KIT -> HARNKIT con alias di compatibilità e banner automatico |
| ADR-0002 | 2026-12-15 | Carlo S. | Accepted | Supporto MCP 2.0 (2026-07-28) Livello 1 stateless su stdio retrocompatibile |
| ADR-0003 | 2026-12-15 | Carlo S. | Accepted | Telemetria reale read-only da transcript locali senza ritenzione prompt |
| ADR-0004 | 2026-12-15 | Carlo S. | Accepted | Doc-Merge nativo, check link rotti, conflict check live e LTM Promote |
| ADR-0005 | 2026-12-16 | Carlo S. | Accepted | Isolamento workspace HARNKIT in `.harnkit/` con migrazione content-aware |
| ADR-0006 | 2026-12-17 | Carlo S. | Accepted | Separazione `tmp/` di progetto da `.harnkit/` e auto-healing su update (v1.2.7) |
| ADR-0007 | 2026-12-21 | Carlo S. | Accepted | Override di progetto via `.harnkit/overrides.md`, `disabled_directives` e banner priorità (`v1.4.0`) |

---

## Template nuova decisione

```markdown
### ADR-NNNN: <Titolo breve>
- **Data**: YYYY-MM-DD
- **Autore**: <nome/handle>
- **Stato**: Proposed | Accepted | Deprecated | Superseded by ADR-XXXX
- **Contesto**: Quale problema o vincolo stiamo affrontando?
- **Decisione**: Cosa abbiamo deciso di fare?
- **Alternative scartate**: Quali altre opzioni sono state valutate e perché scartate?
- **Conseguenze**: Impatti su codice, team, costi, manutenzione o rischi.
```

---

### ADR-0001: Rename AI-KIT -> HARNKIT con alias di compatibilità
- **Data**: 2026-12-15
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Il nome `ai-kit` collideva con altri progetti su GitHub; serviva un brand univoco senza rompere le installazioni esistenti (`1.0.x`).
- **Decisione**: Rinominare il progetto e il repo in `spagonic/harnkit` (`v1.1.0`), mantenendo `ai-kit` come alias temporaneo con banner esplicito in `ai_kit.py` e `self_update.py` + redirect GitHub.
- **Conseguenze**: Nessuna rottura per gli script esistenti; gli utenti vengono guidati automaticamente verso `harnkit` / `/harnkit`.

### ADR-0002: Supporto MCP 2.0 (`2026-07-28`) Livello 1 stateless su stdio
- **Data**: 2026-12-15
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: La spec MCP `2026-07-28` introduce `server/discover` stateless e `_meta.protocolVersion`, mentre molti client usano ancora `2024-11-05`.
- **Decisione**: Implementare Livello 1 (`server/discover`, `_meta.protocolVersion`, `ttlMs` su `tools/list`) mantenendo `initialize` (`2024-11-05`) e architettura zero-dipendenze su `stdio`.
- **Conseguenze**: Compatibile con client v1 e v2 senza introdurre server HTTP/OAuth obbligatori.

### ADR-0003: Telemetria reale read-only da transcript locali
- **Data**: 2026-12-15
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Stimare i token risparmiati con `chars/4` non è affidabile; gli harness scrivono già transcript JSONL locali.
- **Decisione**: `harnkit/resources/transcript_telemetry.py` legge in sola lettura i transcript locali (Claude, Codex, Kiro, Copilot, Antigravity) estraendo solo aggregati numerici (`input_tokens`, `output_tokens`, `cache_read_tokens`, `tool_calls`, skill hits) senza salvare testo/prompt.
- **Conseguenze**: Metriche reali e privacy-safe integrate in `harnkit telemetry` e `observability_web.py`.

### ADR-0004: Doc-Merge nativo, check link rotti e LTM Promote
- **Data**: 2026-12-15
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Più utenti/progetti su `docs/` e `team-memory` possono generare sezioni ridondanti, conflitti o link `.md` rotti.
- **Decisione**: Implementare `harnkit/resources/doc_merge.py` (`IDENTICAL`, `REDUNDANT`, `CONFLICT`, `GIT_CONFLICT`, `BROKEN_LINK`), conflict check live in `ltm.py checkpoint` e `team-memory-mcp/server.py`, e `promote` da LTM a `docs/` con `secret_guard`.
- **Conseguenze**: Zero sovrascritture silenziose dei conflitti, attribuzione account Git tracciata e filtro `#authorFilter` in `team_web.py`.

### ADR-0005: Isolamento workspace HARNKIT in `.harnkit/` con migrazione content-aware
- **Data**: 2026-12-16
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Il setup precedente spargeva `ltm/`, `scripts/`, `.ai-kit.json`, `.ai-kit-backup/` e `tmp/` nella root del progetto, creando rischio di collisione con directory esistenti del progetto (`scripts/`, `tmp/`).
- **Decisione**: Concentrare tutti gli artefatti gestiti da HARNKIT in `.harnkit/` (`config.json`, `policy.json`, `harnkit/resources/ltm-operations.md`, `ltm/`, `scripts/`, `backup/`, `tmp/`), lasciando in root solo i file richiesti dagli harness (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, `.mcp.json`, `.vscode/mcp.json`, `.gitignore`) e `docs/` di progetto. La migrazione verifica la firma/contenuto prima di spostare ed emette `manual_actions` per file custom o ambigui.
- **Conseguenze**: Zero collisioni sui progetti esistenti, retrocompatibilità con fallback in `check_install.py`/`self_update.py`/`ai_kit.py`/`ltm.py`, e preservazione integrale della `docs/` di progetto.

### ADR-0006: Separazione `tmp/` di progetto da `.harnkit/` e auto-healing su update (`v1.2.7`)
- **Data**: 2026-12-17
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Con ADR-0005 era stato spostato anche `tmp/` in `.harnkit/tmp/`, ma gli script temporanei one-shot (e la loro promozione in `scripts/`) appartengono al flusso operativo del progetto, non al runtime distribuito di HARNKIT. Inoltre `ai_kit_setup.py` riscriveva `in \`tmp/\`` fuori dal blocco `AI-KIT:START...END` e cancellava `project/tmp/` se vuota.
- **Decisione**: Ripristinare `DEFAULT_TMP_DIR = "tmp"` (configurabile via `--tmp-dir` / `.harnkit/config.json` con validazione anti path-traversal), rimuovere la riscrittura fuori `AI-KIT:START...END` e la cancellazione di `project/tmp/`, e aggiungere auto-healing in `ai_kit_setup.py` per migrare `.harnkit/tmp` -> `tmp` e ripristinare `AGENTS.md`/`.gitignore` sui progetti `v1.2.6`.
- **Conseguenze**: Netta separazione tra runtime HARNKIT (`.harnkit/`) e scratch/promozione di progetto (`tmp/` -> `scripts/`), senza configurazioni manuali per progetto.

### ADR-0007: Override di progetto via `.harnkit/overrides.md`, `disabled_directives` e banner priorità (`v1.4.0`)
- **Data**: 2026-12-21
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Le direttive HARNKIT nel blocco `<!-- AI-KIT:START -->`…`<!-- AI-KIT:END -->` potevano andare in conflitto con le regole specifiche dei progetti e i `.replace()` legacy venivano eseguiti anche fuori dal blocco.
- **Decisione**: Introdurre in `ai_kit_setup.py` (100% opt-in e retrocompatibile): (1) banner esplicito di priorità a inizio blocco; (2) file opzionale `.harnkit/overrides.md` (no symlink/path traversal, max 64 KB, sanitizzazione marker `AI-KIT:START/END`); (3) campo `disabled_directives` whitelistato in `.harnkit/config.json` per omettere direttive conflittuali; (4) scoping dei `.replace()` legacy solo se manca il blocco gestito; (5) audit advisory `project_overrides` in `check_install.py` (warning su ID sconosciuti o security-critical disattivati).
- **Conseguenze**: Zero conflitti nel prompt, meno token, nessuna rottura sulle installazioni esistenti. *(Nota: future correzioni di design bug useranno bump `patch` salvo conferma `minor`.)*

### ADR-0008: Suite AI Capabilities stdlib-only & snellimento strutturale `AGENTS.md`
- **Data**: 2026-12-21
- **Autore**: Carlo S.
- **Stato**: Accepted
- **Contesto**: Servivano capability enterprise per governance AI (FinOps/subscription ROI, eval prompt, retrieval/drift, sicurezza skill/MCP, handoff cross-harness, guardrail runtime) mantenendo il DNA zero-dependency e riducendo i token fissi caricati da `AGENTS.md`.
- **Decisione**: Aggiungere 6 moduli stdlib-only in `harnkit/resources/` (`transcript_telemetry.py` esteso con `--project`, `--billing-mode`, `--budget-tokens`, `agent_eval.py`, `context_pack.py` con `--drift --fix`, `skill_audit.py` con SBOM SHA-256, `handoff.py`, `runtime_guard.py` hash-chained), cablati in `harnkit/scripts/ai_kit.py`, e snellire i template EN/IT in `harnkit/scripts/ai_kit_setup.py` (~1901 → ~1142 token su `AGENTS.md`, -40%) preservando tutte le keyword tecniche di sicurezza.
- **Conseguenze**: Copertura `94%` sui nuovi moduli (`tests/test_ai_capabilities.py` con test E2E via `ai_kit.py`), drift documentale `0`, e nessun vincolo esterno.


## ADR — Unified Local Web UI Server (`harnkit_ui.py`) (2026-12-19)

- **Decision:** Replace the 4 duplicated standalone HTTP servers (`ltm_web.py`, `backup_web.py`, `observability_web.py`, `team_web.py`) with a single unified loopback server (`harnkit/resources/harnkit_ui.py`, CLI `harnkit ui [--tab overview|ltm|backup|observability|team]`).
- **Context:** Keeping 4 copies of `ThreadingHTTPServer`, `Host`/`Origin`/`Referer`/`Content-Type` checks, `_drain_small_body()`, and security headers caused drift, port conflicts, and unnecessary test duplication.
- **Consequences:**
  - Single security boundary (`127.0.0.1`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: no-referrer`, 2 MB body cap).
  - Domain modules expose pure `handle_get(path, qs, ctx)` / `handle_post(path, body, ctx)` APIs; `team_web.py` remains optional.
  - Breaking change for direct standalone server callers; CLI aliases (`local-doc`, `shared-doc`, `backup`, `observability`) now route to `harnkit_ui.py`.
  - `AI-KIT` itself migrated from legacy `scripts/` + `ltm/` layout to `.harnkit/` (9 duplicate copies removed).
