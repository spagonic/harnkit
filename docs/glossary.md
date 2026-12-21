# Domain Glossary

Canonical terms, acronyms, and entities used across the project.

| Term | Definition | Aliases / Notes |
|---|---|---|
| Harness | AI coding client/assistant environment (Antigravity, Claude Code, Copilot, Codex, Cursor, Kiro) | AI IDE / Agent |
| HARNKIT | Harness-independent toolkit (formerly AI-KIT) providing LTM, Enterprise Docs, Team Memory MCP 2.0, and Governance | `harnkit` / legacy `ai-kit` |
| LTM | Local Long-Term Memory stored as append-only JSONL in `ltm/` | `ltm/bin/ltm.py` |
| Team Memory MCP | Git-backed stdio MCP server (`2024-11-05` + `2026-07-28` Level 1) sharing ADRs, lessons, and handoffs across a team | `team-memory-mcp` |
| Doc Merge & Promote | Native Markdown deduplication, conflict/broken-link check, and LTM-to-shared promotion (`harnkit/resources/doc_merge.py`) | `harnkit doc-merge` / `promote` |
| Sync Provenance | Cross-harness skill & wrapper alignment with `<!-- ai-kit:source="..." -->` tracking (`ai-kit/scripts/sync_mgr.py`) | `harnkit sync` |
| Transcript Telemetry | Read-only local harness transcript scanner for real tokens, FinOps API-equiv/subscription ROI, and skill activations (`harnkit/resources/transcript_telemetry.py`) | `harnkit telemetry` |
| Agent Eval | Prompt/rule token-budget & regression suite plus cross-harness matrix (`harnkit/resources/agent_eval.py`) | `harnkit eval` |
| Context Pack & Drift | Stdlib BM25 retrieval over `docs/` + LTM and stale path detector/auto-fixer (`harnkit/resources/context_pack.py`) | `harnkit context` |
| Skill Audit & SBOM | Static security scanner for skills/MCP and SHA-256 integrity manifest (`harnkit/resources/skill_audit.py`) | `harnkit skill-audit` |
| Handoff Packet | Standardized JSON schema packet for moving work across AI harnesses (`harnkit/resources/handoff.py`) | `harnkit handoff` |
| Runtime Guard | Command safety guardrail (`allow\|warn\|block`) and SHA-256 hash-chained audit trail (`harnkit/resources/runtime_guard.py`) | `harnkit guard` |
| Secret Guard | Stdlib-only Secret & PII scanner/redactor (`harnkit/resources/secret_guard.py`) | Pre-commit / CI gate |
| Observability | Uniform NDJSON execution logging (`harnkit/resources/ai_kit_log.py`) + Web UI (`harnkit observability`) | Datadog/Vector-ready |
