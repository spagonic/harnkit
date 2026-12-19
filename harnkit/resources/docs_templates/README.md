# Project Documentation Index

Project documentation structured according to the **HARNKIT** standard.
All AI coding agents and team members must follow the schemas defined in these files.

## Documentation Map

| File | Purpose | Updated When |
|---|---|---|
| [architecture.md](architecture.md) | Architecture, components, data flows, constraints | On every structural change |
| [decisions.md](decisions.md) | Architecture Decision Log (ADR) | When choosing between technical alternatives |
| [lessons.md](lessons.md) | Discovered bugs, root causes, and workarounds | When resolving non-obvious bugs or blocks |
| [runbook.md](runbook.md) | Build, local setup, deploy, troubleshooting | When commands, env, or procedures change |
| [glossary.md](glossary.md) | Domain glossary and key terms | When introducing new domain concepts |
| [security.md](security.md) | Security, secrets, permissions, compliance | When auth, roles, or policies change |
| [ltm-operations.md](../.harnkit/docs/ltm-operations.md) | `ltm.py` CLI commands and JSONL ledger format | Managed by HARNKIT |
| [handoffs/](handoffs/README.md) | Per-author/per-task handoffs (`YYYY-MM-DD-<author>-<topic>.md`) | At task/session end (zero merge conflicts) |

## Golden Rule

- **Do not create scattered files** outside this structure (except `docs/specs/` for feature specs).
- **Use existing templates** in each file (`decisions.md`, `lessons.md`, `handoffs/`).
- If `team-memory-mcp` is enabled, use MCP tools (`team_record_decision`, `team_record_lesson`, `team_publish_handoff`) to share knowledge *live* on the team Git repository.
