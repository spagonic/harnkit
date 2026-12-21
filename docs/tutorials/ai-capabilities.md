# HARNKIT AI Capabilities — Practical Use Cases

> **Language:** English | [Italiano](ai-capabilities.it.md)

Zero-dependency (Python 3.10+ stdlib) commands for AI FinOps, evals, BM25 context packing, drift auto-fix, skill/MCP supply-chain security, cross-harness handoffs, and runtime guardrails.

> **Web UI:** All 6 capabilities + FinOps controls (`All Projects` / `This Project`, `API` / `Subscription`, `Run All Checks`) are also live inside `harnkit ui --tab observability` (**AI Governance & Ops** panel).

---

## 1. FinOps & Subscription Quota Telemetry (`harnkit telemetry`)

Reads existing local harness transcripts **retroactively** (even if HARNKIT was installed months after project start) and filters by project.

```powershell
# Subscription mode with token quota check (90-day lookback)
harnkit telemetry --project . --days 90 --billing-mode subscription --budget-tokens 1000000

# Machine-readable JSON output
harnkit telemetry --project . --days 90 --eur-rate 0.92 --json
```

Optional `.harnkit/pricing.json` to persist plan settings and compute **Subscription ROI**:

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

- `billable` = `fresh_input + output` (tokens that consume real quota).
- `API-equiv` = estimated pay-per-token value vs your flat subscription.
- Exit code `1` if `--budget-usd` or `--budget-tokens` is exceeded.

---

## 2. Prompt & Rule Eval Suite (`harnkit eval`)

Checks `AGENTS.md` and `SKILL.md` token budgets and mandatory/forbidden directives.

```powershell
harnkit eval --project .
harnkit eval --compare tmp/run-claude.json tmp/run-codex.json
```

---

## 3. BM25 Context Packing & Drift Detection/Fix (`harnkit context`)

```powershell
# Extract only the most relevant snippets within a token budget (zero vector DB)
harnkit context --project . --query "backup policy" --budget-tokens 300

# Detect stale file references in AGENTS.md and docs/*.md
harnkit context --project . --drift

# Auto-fix unambiguous moved paths (leaves ambiguous/deleted paths for review)
harnkit context --project . --drift --fix
```

---

## 4. Skill & MCP Supply-Chain Audit + SHA-256 SBOM (`harnkit skill-audit`)

Scans `SKILL.md`, scripts, and `.mcp.json` for prompt-injection hints, dangerous code patterns, unpinned packages, insecure HTTP endpoints, and hardcoded secrets.

```powershell
harnkit skill-audit --project .
harnkit skill-audit --project . --sbom tmp/harnkit-sbom.json
harnkit skill-audit --project . --verify-sbom tmp/harnkit-sbom.json
```

---

## 5. Multi-Harness Handoff Protocol (`harnkit handoff`)

Creates a standardized JSON packet under `.harnkit/handoffs/` to move work cleanly between harnesses (e.g., Antigravity → Codex / Claude Code).

```powershell
harnkit handoff create --objective "Refactor telemetry" --from antigravity --to codex --decision "Stdlib only" --next "Update README"
harnkit handoff list
harnkit handoff show <HANDOFF_ID>
harnkit handoff validate .harnkit/handoffs/<HANDOFF_ID>.json
```

---

## 6. Runtime Guardrails & Hash-Chained Audit (`harnkit guard`)

Evaluates proposed commands (`allow | warn | block`) and logs decisions in a tamper-evident SHA-256 chain (`.harnkit/audit/agent-audit.jsonl`).

```powershell
harnkit guard check --cmd "git status" --harness antigravity --record
harnkit guard check --cmd "git push --force origin main" --harness claude --record
harnkit guard verify
```
