# Lessons Learned & Known Workarounds

Registro condiviso di bug non ovvi, problemi di ambiente, limitazioni di librerie e workaround verificati.

## Template nuova voce

```markdown
### [YYYY-MM-DD] <Titolo breve del problema>
- **Autore**: <nome/handle>
- **Area**: <modulo / CI / DB / auth / build>
- **Sintomo**: Cosa succedeva (errore esatto o comportamento osservato)?
- **Causa radice**: Perché succedeva?
- **Soluzione / Workaround**: Come risolverlo o evitarlo in futuro.
```

---

## Voci registrate

### [2026-12-08] Falsi positivi ZIP/Drift su Windows vs Linux per CRLF/LF
- **Autore**: AI-KIT Session
- **Area**: CI / `verify_ai_kit.py` / `check_install.py`
- **Sintomo**: `check_zip_parity` e `project_drift` fallivano su checkout Git Windows/Linux per differenze `\r\n` vs `\n`.
- **Causa radice**: `core.autocrlf` converte i line ending al checkout mentre lo ZIP mantiene i byte originali.
- **Soluzione / Workaround**: Normalizzare `\r\n` → `\n` prima del confronto SHA-256 / byte-level.

### [2026-12-08] Clone Git fresco con LTM in stato `degraded`
- **Autore**: AI-KIT Session
- **Area**: LTM / `check_install.py`
- **Sintomo**: Subito dopo `git clone`, `ltm.py health` e `validate` fallivano per assenza di `ltm/store/` e `ltm/runtime/` (gitignored).
- **Causa radice**: Git non traccia directory vuote né ledger locali privati.
- **Soluzione / Workaround**: `check_install.py` esegue automaticamente `ltm.py repair` + `regenerate` se `ltm/store` o `ltm/runtime` mancano.

### [2026-12-08] Conflitto `untracked working tree files` in `team-memory-mcp`
- **Autore**: AI-KIT Session
- **Area**: `team-memory-mcp/server.py`
- **Sintomo**: `git pull --rebase` falliva su `lessons.md` non tracciato dopo che un altro dev aveva pushato prima.
- **Causa radice**: `ensure_base_files()` creava tutti i file base locali ma `commit_and_push` committava solo il file target.
- **Soluzione / Workaround**: `ensure_base_files()` ritorna i path creati e `commit_and_push` li committa subito; `sync_pull()` esegue `git clean -fd` prima del pull.

### [2026-12-08] Caveman Mode ignorato su `INIZIO SESSIONE` e collisione `.backup-*` in `~/.agents/skills`
- **Autore**: AI-KIT Session
- **Area**: `ai_kit_setup.py` / `AGENTS.md` / `~/.agents/skills/`
- **Sintomo**: Agente dichiarava `Caveman ultra` attivo ma rispondeva in prosa normale; Antigravity caricava `caveman.backup-20260829` invece di `caveman`.
- **Causa radice**: Regole Caveman in `AGENTS.md` senza vincoli per livello (`ultra`), senza esempi NO/SÌ e senza obbligo esplicito su `INIZIO SESSIONE`; cartella backup in `~/.agents/skills/` con stesso `name: caveman` generava collisione.
- **Soluzione / Workaround**: Esplicitare regole per livello (`lite`/`full`/`ultra`), esempi NO/SÌ e output caveman obbligatorio su `INIZIO SESSIONE`; rimuovere eventuali `*.backup-*` da `~/.agents/skills/`.

### [2026-12-08] Versione `AI_KIT_VERSION` hardcoded in `tests/test_ai_kit.py`
- **Autore**: AI-KIT Session
- **Area**: CI / `tests/test_ai_kit.py`
- **Sintomo**: `test_01_setup_idempotent_team_mcp_and_drift` falliva dopo bump `1.1.0` → `1.1.1`.
- **Causa radice**: Asserzione hardcoded `"1.1.0"` invece di leggere `AI_KIT_VERSION` da `ai_kit_setup.py`.
- **Soluzione / Workaround**: Estrarre `AI_KIT_VERSION` via regex da `ai-kit/scripts/ai_kit_setup.py` nel test.

### [2026-12-11] team-memory-mcp: push fallisce con più account `gh` / Copilot non vede il server
- **Autore**: spagonicgit
- **Area**: `ai_kit_setup.py` / `team-memory-mcp` / `check_install.py`
- **Sintomo**: (1) `fatal: unable to get password from user` su push memoria quando l'account `gh` attivo non è quello con accesso al repo; (2) Copilot VS Code non carica `team-memory` (legge `.vscode/mcp.json`, non `.mcp.json`); (3) re-run del setup cancellava env custom in `.mcp.json`; (4) `--team-subdir`/`--author` solo via edit manuale `.ai-kit.json`; (5) `check_install --with-mcp` crash `TimeoutExpired` (selftest ~55s su Windows vs timeout 30s).
- **Causa radice**: helper globale `gh auth git-credential` usa l'account attivo; setup scriveva solo `.mcp.json` sovrascrivendo `env`; `run_cmd` non gestiva timeout.
- **Soluzione / Workaround**: v1.1.6: `--team-gh-user`/`--team-git-email` → `harnkit/resources/git_credential_gh_user.py` iniettato via `GIT_CONFIG_*` (no `gh auth switch`, no token su file); `.vscode/mcp.json` se harness `copilot`; merge env; flag `--team-subdir`/`--author`; `harnkit/resources/mcp_probe.py` per verifica E2E; timeout selftest 180s + gestione `TimeoutExpired`.

### [2026-12-13] `ai-kit update` richiedeva 2 esecuzioni e test E2E inquinavano `~/.ai-kit-logs/`
- **Autore**: AI-KIT Session
- **Area**: `self_update.py` / `verify_ai_kit.py` / `tests/test_ai_kit.py`
- **Sintomo**: (1) `ai-kit update` aggiornava global skills al primo lancio e il workspace solo al secondo lancio; (2) i test E2E scrivevano centinaia di voci `Temp\ai-kit-e2e-*` nei log reali `~/.ai-kit-logs/`.
- **Causa radice**: `workspace_outdated` veniva valutato prima di `apply_update()`, e `verify_ai_kit.py`/`test_ai_kit.py` lanciavano subprocessi senza isolare `AI_KIT_LOG_DIR`/`AI_KIT_LOG_DISABLE`.
- **Soluzione / Workaround**: In `self_update.py` (v1.0.4) rivalutare `workspace_status` dopo `apply_update()` nello stesso comando; in `test_ai_kit.py` redirigere `AI_KIT_LOG_DIR` in temp dir e in `verify_ai_kit.py` passare `AI_KIT_LOG_DISABLE=1` a tutti i subprocessi.

### [2026-12-15] Conflitti numerici mascherati da `IDENTICAL` e metadata ADR in `doc_merge` / `server.py`
- **Autore**: Carlo S.
- **Area**: `harnkit/resources/doc_merge.py` / `team-memory-mcp/server.py`
- **Sintomo**: (1) Due sezioni uguali tranne la porta (`8080` vs `9090`) avevano `SequenceMatcher` > `0.92` e venivano classificate `IDENTICAL` invece di `CONFLICT`; (2) in `server.py` le righe metadati ADR (`Data`, `Autore`, `Stato`) diluivano la similarità sotto `0.35`.
- **Causa radice**: Ordine di valutazione (`ratio >= 0.92` prima del check conflitti) e confronto sul blocco ADR grezzo incluse le righe metadati.
- **Soluzione / Workaround**: Valutare `_has_conflicting_values()` prima di `IDENTICAL` in `doc_merge.py`; filtrare le righe metadati in `server.py._detect_section_conflicts()` e combinare `SequenceMatcher` con overlap sui token.

### [2026-12-15] Link relativi a `.html` su GitHub mostrano il codice sorgente invece della pagina
- **Autore**: Carlo S.
- **Area**: `README.md` / `docs/demo/index.html` / GitHub Pages
- **Sintomo**: Cliccando su `docs/demo/index.html` da GitHub.com si apriva il codice HTML grezzo.
- **Causa radice**: GitHub Blob UI non esegue/renderizza file `.html` statici senza GitHub Pages.
- **Soluzione / Workaround**: Abilitare GitHub Pages su `main` (`/docs`) e puntare i link della demo live a `https://spagonic.github.io/harnkit/demo/`.

### [2026-12-16] Migrazione `.harnkit/` non deve spostare `docs/` di progetto né script custom
- **Autore**: Carlo S.
- **Area**: `harnkit/scripts/ai_kit_setup.py` / `check_install.py`
- **Sintomo**: Spostare `docs/` (inclusi `README.md`, `architecture.md`, `specs/`) in `.harnkit/docs/` rompe la documentazione di progetto; spostare per solo nome file rischia di toccare script custom in `scripts/`.
- **Causa radice**: Mancato controllo di ownership/contenuto prima dello spostamento.
- **Soluzione / Workaround**: Verificare firma HARNKIT (`_is_harnkit_ltm_dir`, `_is_harnkit_script`, `_is_harnkit_ltm_ops`), lasciare intatta `docs/` di progetto, ed emettere `manual_actions` per qualsiasi file ambiguo/custom.

### [2026-12-16] `/api/telemetry` in `observability_web.py` falliva fuori da `resources/` e `check_install` senza `--project`
- **Autore**: Carlo S.
- **Area**: `harnkit/resources/observability_web.py` / `ai_kit.py` / `check_install.py`
- **Sintomo**: (1) `harnkit observability` non caricava il pannello telemetria in alcuni progetti; (2) `check_install.py` senza `--project` andava in `TypeError: unsupported operand type(s) for /: 'NoneType' and 'str'`.
- **Causa radice**: `observability_web.py` cercava `transcript_telemetry.py` solo nella propria directory (`scripts/` del progetto non lo contiene); `check_storage_telemetry` valutava `project / ".harnkit"` prima del guard `if project`.
- **Soluzione / Workaround**: Fallback su `~/.agents/skills/harnkit/resources` in `observability_web.py`, lookup `.harnkit/scripts/observability_web.py` in `ai_kit.py`, e guard `if project else []` in `check_install.py`.

### [2026-12-16] Release coerente con singolo artefatto `Latest` su GitHub
- **Autore**: Carlo S.
- **Area**: `scripts/release.py` / `AGENTS.md`
- **Sintomo**: Push multipli incrementavano la versione senza aggiornare la GitHub Release o lasciavano release vecchie.
- **Causa radice**: Passi di bump, verify, push e `gh release` eseguiti manualmente.
- **Soluzione / Workaround**: `scripts/release.py` esegue in sequenza bump → `build_dist.py --sync-global` → `verify_ai_kit.py` → `test_report.py` → `git commit/push` → `gh release create` → eliminazione di tutte le release/tag precedenti.

### [2026-12-16] `harnkit` non riconosciuto su Windows dopo `git clone` + `install-cli`
- **Autore**: Carlo S.
- **Area**: `harnkit/scripts/ai_kit.py` (`install-cli`)
- **Sintomo**: Su Windows PowerShell dopo `git clone`, `harnkit` restituiva `CommandNotFoundException` anche dopo `install-cli`.
- **Causa radice**: `install-cli` scriveva `harnkit.cmd` in `~/.agents/bin` (non presente in `HKCU\Environment\Path`), si affidava a `WindowsApps` / `$PROFILE` (bloccato se `ExecutionPolicy Restricted`), e non copiava le skill in `~/.agents/skills/`.
- **Soluzione / Workaround**: `_ensure_windows_user_path()` registra `%USERPROFILE%\.agents\bin` in `HKCU\Environment\Path` via `winreg` + `WM_SETTINGCHANGE`; `_sync_skills_from_clone()` copia automaticamente `harnkit`, `caveman`, `team-memory-mcp` in `~/.agents/skills/`.

### [2026-12-16] CLI human-friendly di default, spinner `%` su `stderr` e guard fuori progetto
- **Autore**: Carlo S.
- **Area**: `ui_progress.py` / `self_update.py` / `check_install.py` / `ai_kit.py` / `transcript_telemetry.py`
- **Sintomo**: Comandi lunghi (`update --all`, `doctor`) senza avanzamento `%`, output JSON grezzo in terminale, `doctor`/`ltm` eseguiti fuori progetto generavano errori.
- **Causa radice**: Mancanza di formatter CLI separati da `--json` e di guard sul contesto progetto.
- **Soluzione / Workaround**: Output human-friendly + colori ANSI su TTY di default (tabella `telemetry`, riepiloghi `update`/`projects`/`setup`/`ltm`) con `--json` per CI/test; `ProgressSpinner` con barra `%` su `stderr` (`ui_progress.py`); `doctor` globale fuori progetto e blocco `[INFO]` per comandi project-only.

### [2026-12-21] `test_04_self_update_check_and_apply` inquinava `~/.harnkit-projects.json` causando prune ricorrente
- **Autore**: Carlo S.
- **Area**: `tests/test_ai_kit.py` / `tests/test_coverage_boost.py` / `harnkit/scripts/self_update.py`
- **Sintomo**: Ogni `harnkit update --all` riportava `Pruned missing projects: 1` senza indicare il percorso, anche con tutti i 22 progetti reali presenti e validi.
- **Causa radice**: `test_04_self_update_check_and_apply` eseguiva `self_update.py` senza `HARNKIT_PROJECTS_FILE`, registrando directory temporanee poi eliminate nel registro reale `~/.harnkit-projects.json`; inoltre `self_update.py` stampava solo il conteggio dei progetti rimossi.
- **Soluzione / Workaround**: Isolato `HARNKIT_PROJECTS_FILE` (e `AI_KIT_LOG_DIR`) a livello modulo in `tests/test_ai_kit.py` e `tests/test_coverage_boost.py` (più env dedicato in `test_04`), e aggiornato `self_update.py` per stampare anche i path prunati (`  - <path>`).

### [2026-12-17] `.harnkit/tmp/` confliggeva con le regole di progetto su `tmp/` (`v1.2.6` -> `v1.2.7`)
- **Autore**: Carlo S.
- **Area**: `harnkit/scripts/ai_kit_setup.py` / `check_install.py`
- **Sintomo**: Nei progetti con convenzione `tmp/` (es. `.github/copilot-instructions.md`, regole custom `AGENTS.md`), `ai_kit_setup.py` riscriveva `in \`tmp/\`` in `in \`.harnkit/tmp/\`` anche fuori da `AI-KIT:START...END`, eliminava `project/tmp/` se vuota e creava `.harnkit/tmp/` in `install_backup_script()`.
- **Causa radice**: Confusione tra runtime HARNKIT (`.harnkit/`) e cartella scratch temporanea del progetto (`tmp/`), più `text.replace()` globale su `AGENTS.md` e `mkdir` residuo in `install_backup_script()`.
- **Soluzione / Workaround**: `DEFAULT_TMP_DIR = "tmp"` (override opzionale via `--tmp-dir`), stop a `text.replace` fuori blocco e a `leg_tmp.rmdir()`, rimosso `mkdir` di `.harnkit/tmp` in `install_backup_script()`, e auto-healing in `ai_kit_setup.py` su `harnkit update` (`tmp_dir: .harnkit/tmp` -> `tmp`, ripristino `in \`tmp/\`` in `AGENTS.md`, rimozione `.harnkit/tmp/` vuota).


## Lesson — Coverage, Dogfooding & Subprocess Traps (2026-12-19)

- **Problem:** Initial `coverage.py` report showed only `28%` because (a) subprocesses weren't patched (`patch = ["subprocess"]`, `parallel = true`), (b) duplicate legacy copies in `scripts/` counted as `0%`, and (c) tests ran temp copies of `ltm.py` instead of `harnkit/resources/ltm.py`.
- **Fix:** Removed legacy duplicates by migrating `AI-KIT` itself to `.harnkit/`, enabled `parallel = true` + `patch = ["subprocess"]` in `pyproject.toml`, pointed tests at `harnkit/resources/`, and isolated `HARNKIT_PROJECTS_FILE` in `test_08` (stopped leaking temp paths into `~/.harnkit-projects.json`).
- **Result:** Real verified coverage climbed **28% → 72%** (`43/43` tests passing; `ruff` `E9,F,B,S` and `pyright` at `0 errors`).
- **Prevention:** Always isolate global user state (`HARNKIT_PROJECTS_FILE`, `AI_KIT_LOG_FILE`) in E2E tests and run `python harnkit/scripts/ai_kit.py --version` / `help` to verify CLI branding & version visibility.

### [2026-12-23] `overflow: hidden` su `<table>` rompe `position: sticky` & precedenza `.harnkit/scripts/` in test locale
- **Autore**: Carlo S.
- **Area**: `harnkit/resources/backup_web.py` / `observability_web.py` / `ltm_web.py` / `harnkit_ui.py`
- **Sintomo**: Intestazioni tabella non sticky durante lo scroll; lanciando `python harnkit/resources/harnkit_ui.py` dentro il repo stesso compariva la vecchia UI senza il bottone `Aggiorna tariffe`.
- **Causa radice**: (1) `overflow: hidden` su `<table>` impedisce a `position: sticky` di ancorarsi allo scrolling del `.table-wrapper`; (2) `harnkit_ui.py` carica `project_root/.harnkit/scripts/` prima di `here` (`harnkit/resources/`).
- **Soluzione / Workaround**: Rimosso `overflow: hidden` da `<table>`, applicato `position: sticky; top: 0; z-index: 2` direttamente su `<th>` con sfondo opaco (+ ordinamento colonne cliccabile); sincronizzare sempre le copie dogfooding `.harnkit/scripts/` e `.harnkit/ltm/bin/` quando si testa localmente.
