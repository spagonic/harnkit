# Security & Compliance Guidelines (Secure by Design)

Project security guidelines for developers and AI agents. All existing and new code and documentation MUST follow **Secure by Design** principles (least privilege, input/path-traversal validation, zero secrets/PII in code or docs, atomic writes).

## 1. Secrets Management
- **Never** commit API keys, tokens, passwords, certificates, or `.env` files to the repository.
- Use local secret managers / environment variables; document only variable *names* in `docs/`.
- Run `ai-kit secret-scan` / `ai-kit ci-check` before committing.

## 2. Authentication & Authorization
- **Auth Mechanism**:
- **Permissions / Roles Model**:

## 3. Attack Surface & Dependencies
- **Input Validation**:
- **Dependency Update / Audit Policy**:
