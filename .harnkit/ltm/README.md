# .harnkit/ltm/ — Local Long-Term Memory

Project-local memory managed in a harness-independent way (see `AGENTS.md` and `.harnkit/docs/ltm-operations.md`).

## Commit policy: repo-portable tooling, local-private memory

**Commit:** `.harnkit/ltm/bin/ltm.py`, `.harnkit/ltm/bin/ltm_web.py`, `.harnkit/ltm/config.json`, `.harnkit/ltm/manifest.json`, this README.
**Do NOT commit:** `.harnkit/ltm/store/`, `.harnkit/ltm/runtime/`, `.harnkit/ltm/reports/`, `.harnkit/ltm/snapshots/`.

## Commands

- `python .harnkit/ltm/bin/ltm.py files --limit 10`
- `python .harnkit/ltm/bin/ltm.py health`
- `python .harnkit/ltm/bin/ltm.py checkpoint --from-json <path>`
- `python .harnkit/ltm/bin/ltm.py regenerate`
- `python .harnkit/ltm/bin/ltm.py validate`
- `python .harnkit/ltm/bin/ltm_web.py` (Web UI: search, select/delete, harmonize)
