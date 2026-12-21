# Capability AI di HARNKIT — Casi d'Uso Pratici

> **Lingua:** [English](ai-capabilities.md) | Italiano

Comandi zero-dependency (Python 3.10+ stdlib) per AI FinOps/abbonamenti, eval prompt, context packing BM25, drift auto-fix, sicurezza skill/MCP, handoff cross-harness e guardrail runtime.

> **Web UI:** Tutte le 6 capability + i controlli FinOps (`All Projects` / `This Project`, `API` / `Subscription`, `Run All Checks`) sono disponibili anche in `harnkit ui --tab observability` (pannello **AI Governance & Ops**).

---

## 1. Telemetria FinOps & Quota Abbonamenti (`harnkit telemetry`)

Legge in sola lettura i transcript locali già scritti dagli harness (**anche retroattivamente**, prima dell'installazione di HARNKIT) e filtra per singolo progetto.

```powershell
# Modalità abbonamento con soglia quota token (ultimi 90 giorni)
harnkit telemetry --project . --days 90 --billing-mode subscription --budget-tokens 1000000

# Output JSON per CI/dashboard
harnkit telemetry --project . --days 90 --eur-rate 0.92 --json
```

File opzionale `.harnkit/pricing.json` per salvare canone/quota e vedere **Sub ROI**:

```json
{
  "_meta": {
    "billing_mode": "subscription",
    "monthly_fee_usd": 20.0,
    "monthly_token_quota": 1000000
  },
  "claude": { "input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75 },
  "antigravity": { "input": 1.25, "output": 5.0, "cache_read": 0.3125, "cache_write": 0.0 }
}
```

- `billable` = `fresh_input + output` (token che consumano davvero la quota).
- `API-equiv` = valore stimato a consumo API rispetto all'abbonamento flat.
- Esce con codice `1` se superi `--budget-usd` o `--budget-tokens`.

---

## 2. Eval Suite su Prompt & Regole (`harnkit eval`)

Controlla budget token e direttive obbligatorie/vietate in `AGENTS.md` e `SKILL.md`.

```powershell
harnkit eval --project .
harnkit eval --compare tmp/run-claude.json tmp/run-codex.json
```

---

## 3. Context Packing BM25 & Drift Detection/Fix (`harnkit context`)

```powershell
# Estrae solo gli snippet rilevanti dentro un budget di token (zero vector DB)
harnkit context --project . --query "backup policy" --budget-tokens 300

# Trova riferimenti a file obsoleti/spostati in AGENTS.md e docs/*.md
harnkit context --project . --drift

# Corregge automaticamente i path spostati univoci (lascia quelli ambigui/rimossi)
harnkit context --project . --drift --fix
```

---

## 4. Audit Sicurezza Skill/MCP + SBOM SHA-256 (`harnkit skill-audit`)

Scansiona `SKILL.md`, script e `.mcp.json` cercando prompt injection, pattern rischiosi, pacchetti non pinnati, endpoint HTTP insicuri e segreti hardcoded.

```powershell
harnkit skill-audit --project .
harnkit skill-audit --project . --sbom tmp/harnkit-sbom.json
harnkit skill-audit --project . --verify-sbom tmp/harnkit-sbom.json
```

---

## 5. Protocollo Handoff Multi-Harness (`harnkit handoff`)

Crea un packet JSON standardizzato in `.harnkit/handoffs/` per passare lavoro pulito da un harness all'altro (es. Antigravity → Codex / Claude Code).

```powershell
harnkit handoff create --objective "Refactor telemetry" --from antigravity --to codex --decision "Solo stdlib" --next "Aggiornare README"
harnkit handoff list
harnkit handoff show <HANDOFF_ID>
harnkit handoff validate .harnkit/handoffs/<HANDOFF_ID>.json
```

---

## 6. Guardrail Runtime & Audit Log Hash-Chained (`harnkit guard`)

Valuta comandi (`allow | warn | block`) e registra le decisioni in una catena SHA-256 non manomissibile (`.harnkit/audit/agent-audit.jsonl`).

```powershell
harnkit guard check --cmd "git status" --harness antigravity --record
harnkit guard check --cmd "git push --force origin main" --harness claude --record
harnkit guard verify
```
