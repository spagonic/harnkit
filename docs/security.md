# Security & Compliance Guidelines (Secure by Design)

Project security guidelines for developers and AI agents. All existing and new code and documentation follow **Secure by Design** principles:
- **Least Privilege & Isolation**: no tokens stored on disk, `127.0.0.1` localhost-only binding for Web UIs, explicit allowlists for file/API paths.
- **Input & Path Validation**: path-traversal guards (`..` / absolute paths blocked in ZIP and HTTP APIs), no `shell=True` / `eval` / `exec`, safe HTML/JS escaping.
- **Fail-Safe & Atomicity**: atomic file writes (`os.replace`), automatic secret redaction/blocking before persistence.

## 1. Secrets Management
- **Never** commit API keys, tokens, passwords, certificates, or `.env` files to the repository.
- Use local secret managers / environment variables; document only variable *names* in `docs/`.
- **Secret & PII Guard (`harnkit/resources/secret_guard.py`)**: `stdlib-only` scanner for private keys, GitHub tokens (`ghp_`, `github_pat_`), AWS (`AKIA...`), Google (`AIza...`), Slack (`xox...`), Stripe (`sk_live_`), Bearer tokens, and `password=/secret=/api_key=` assignments.
  - **LTM (`ltm/bin/ltm.py`)**: automatic redaction (`[REDACTED]`) before writing checkpoints/summaries/decisions to `ltm/store/*.jsonl`.
  - **Team Memory MCP (`team-memory-mcp/server.py`)**: mandatory pre-commit scan; blocks shared `git commit`/`git push` if secrets are detected.
  - **CI / Pre-commit**: `harnkit secret-scan --staged` or `harnkit ci-check`.

## 2. Authentication & Authorization
- **Auth Mechanism**: isolated per-project GitHub multi-account auth via `harnkit/resources/git_credential_gh_user.py` (`gh auth token --user <account>`) injected via `GIT_CONFIG_*` in `.mcp.json` / `.vscode/mcp.json` (no tokens on disk, no global `gh auth switch`).
- **Permissions / Roles Model**: org policy in `ai-kit.policy.json` (`require_backup`, `require_team_mcp`, `block_secrets`, `required_docs`) verified by `check_install.py --policy --scan-secrets`.

## 3. Attack Surface & Dependencies
- **Input Validation**: zero external dependencies (`stdlib-only`), path traversal blocked in `backup_web.py` (backup directory allowlist) and `self_update.py` (blocks `..`/absolute paths in ZIP).
- **Dependency Update / Audit Policy**: `self_update.py` verifies GitHub commit SHA, creates pre-update backups in `~/.ai-kit-backups/skills-*`, and classifies upgrades (`requires_wizard` / `destructive`).
