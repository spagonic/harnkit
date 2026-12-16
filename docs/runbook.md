# Operations Runbook — HARNKIT (formerly AI-KIT) Enterprise

## Multi-Repository Rollout & Fleet Updates
```bash
export AI_KIT_TEAM_GIT_URL="https://github.com/<org>/<team-memory-repo>.git"
harnkit setup /path/repo-a --yes --profile enterprise

# List all registered projects & check drift/versions:
harnkit projects

# Update global skills + all registered projects (with live % progress):
harnkit update --all --force
```

## Compliance, Policy & Security Gate (CI/CD or Audit)
```bash
harnkit ci-check --project /path/repo-a
harnkit doctor --project /path/repo-a
```
If `project_drift` is reported, follow the printed `Fix:` command (e.g. `harnkit setup --yes` or `harnkit update`).

## LTM Maintenance (Anti-Bloat & Conflict Resolution)
- Interactive Web UI: `harnkit local-doc` (or `python .harnkit/ltm/bin/ltm_web.py`)
- Preview harmonization: `harnkit ltm harmonize --dry-run`
- Apply harmonization: `harnkit ltm harmonize --keep-last 20 --compact --confirm`
- Selective delete: `harnkit ltm delete --store checkpoints --ids <id> --confirm`

## External Backups, Observability & Releases
- Create pre-edit backup: `harnkit backup --reason "<reason>" --no-web`
- Open Backup Search & Purge UI: `harnkit backup`
- Check backups older than 7 days: `python .harnkit/scripts/backup.py --check-old --retention-days 7`
- Prune old backups (only with user confirmation): `python .harnkit/scripts/backup.py --prune --retention-days 7`
- Open Observability Logs Web UI: `harnkit observability`
- Detect redundant/conflicting/broken-link docs: `harnkit doc-merge` (`--shared` for team-memory, `--apply` to collapse identical sections with backup)
- Promote local LTM entry to shared docs: `harnkit promote --id <chk-id> --target docs/decisions.md`
- Check/sync harness alignment & provenance: `harnkit sync` (`--apply` to sync skills and stamp provenance)
- Inspect real harness transcript telemetry (tokens, tool calls, skill usage): `harnkit telemetry`
- Cut a single-latest GitHub release (from HARNKIT repo): `python scripts/release.py --bump <patch|minor|major> --message "<msg>"`
