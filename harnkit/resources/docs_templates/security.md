# Security & Compliance Guidelines (Secure by Design)

Project security guidelines for developers and AI agents. All existing and new code and documentation MUST follow **Secure by Design** principles (least privilege, input/path-traversal validation, zero secrets/PII in code, docs or logs, atomic writes, fail-closed defaults).

## 1. Secrets & PII Management
- **Never** commit API keys, tokens, passwords, certificates, DB URIs with credentials, or `.env` files to the repository.
- Use local secret managers / environment variables; document only variable *names* in `docs/`.
- Run `harnkit secret-scan` (and `python .harnkit/scripts/secret_guard.py --pii` when handling user data) / `harnkit ci-check` before committing.

## 2. Authentication, Authorization & Web Security
- **Auth Mechanism**:
- **Permissions / Roles Model (Least Privilege)**:
- **HTTP / Local API Protection**: validate `Host`, `Origin`/`Referer`, and `Content-Type: application/json` on state-changing endpoints; bound request sizes; bind local tools strictly to `127.0.0.1`.

## 3. Supply Chain & Dependencies (Consumer Project)
- **Lockfile & Pinning**: commit lockfiles; pin exact or constrained versions for production dependencies.
- **Audit Policy**: run vulnerability and license audits (e.g., `pip-audit`, `npm audit`, SCA in CI) before introducing or upgrading dependencies.

## 4. Logging, Resilience & CI Enforcement
- **Structured Logging**: emit structured logs without secrets, tokens, or raw PII.
- **Resilience**: enforce explicit timeouts, bounded retries with backoff, atomic writes, and locking on shared mutable state.
- **Mandatory CI Gates**: local Git hooks (`harnkit hooks install`) are convenience only and bypassable with `--no-verify`; enforce `harnkit ci-check`, tests, and secret scanning in CI on protected branches.
