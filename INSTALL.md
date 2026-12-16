# Installation Guide — HARNKIT *(formerly AI-KIT)*

> **Language:** English | [Italiano](INSTALL.it.md)

Operational guide to install **HARNKIT** (`harnkit` + `caveman` + `team-memory-mcp`) from `dist/harnkit.zip` or this Git repository on **Windows, Linux, or macOS (best-effort)**.

> **CI Verification:** Automated tests run on **Windows** and **Linux**. **macOS** is not tested in CI due to runner environment availability.

---

## Step 1 — Check Prerequisites

- **Python 3.10+** in `PATH` (zero external dependencies: Python stdlib-only).
- **Git** in `PATH` (required for `team-memory-mcp` and recommended for LTM).
- **Automatic Pre-Check** (from the cloned/extracted folder, before installing):
  ```bash
  python3 ./harnkit/scripts/prereq_check.py   # Windows: python .\harnkit\scripts\prereq_check.py
  ```
  Reports what is present or missing and prints exact OS commands (`winget` / `brew` / `apt`) for any missing tool.

---

## Step 2 — Download HARNKIT

### Option 0 — 1-Line Installer (fastest)
- **Linux / macOS**: `curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh`
- **Windows (PowerShell)**: `irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex`

### Option 1 — From Git (recommended)
```bash
git clone https://github.com/spagonic/harnkit.git
cd harnkit
```

### Option 2 — From Release ZIP (`harnkit.zip`)
Download `harnkit.zip` from [GitHub Releases](https://github.com/spagonic/harnkit/releases) and extract it:
- **Windows (PowerShell)**:
  ```powershell
  Expand-Archive -Path ".\harnkit.zip" -DestinationPath "C:\temp\harnkit-dist" -Force
  cd C:\temp\harnkit-dist
  ```
- **Linux / macOS**:
  ```bash
  unzip -o ./harnkit.zip -d ~/harnkit-dist
  cd ~/harnkit-dist
  ```

---

## Step 3 — Install Skills & Global `harnkit` CLI

If you used **Option 0 (1-Line Installer)**, skills and `harnkit` CLI are already installed.

If you used **Option 1 (`git clone`)** or **Option 2 (`harnkit.zip`)**, run a single command from the extracted/cloned folder:
- **Windows (PowerShell)**:
  ```powershell
  python .\harnkit\scripts\ai_kit.py install-cli
  ```
- **Linux / macOS**:
  ```bash
  python3 ./harnkit/scripts/ai_kit.py install-cli
  ```
This automatically copies `harnkit`, `caveman`, and `team-memory-mcp` into `~/.agents/skills/`, adds `~/.agents/bin` to Windows User `PATH` (or `~/.local/bin` in your shell profile), and installs `harnkit` + `ai-kit` shims.

Restart your terminal and verify:
```bash
harnkit doctor
```

---

## Step 4 — Initialize a Project

```bash
# Interactive wizard:
harnkit setup /path/to/project

# Non-interactive enterprise profile:
harnkit setup /path/to/project --yes --profile enterprise
```

During the interactive wizard you can configure:
- Target harnesses (`antigravity`, `claude`, `copilot`, `codex`, `cursor`)
- `docs/` enterprise templates & `.harnkit/ltm/` local memory
- Caveman Mode (`lite` / `full` / `ultra`)
- `team-memory-mcp` (shared Git repo/branch + optional `--team-gh-user` multi-account auth)
- Pre-edit backup location (`global` in `~/.ai-kit-backups/` or `local` in `.harnkit/backup/`)

---

## Step 5 — Updates (Global & Workspaces)

```bash
# List all registered projects and versions (read-only):
harnkit projects

# Update global skills + all registered workspaces (with live % progress):
harnkit update --all --force

# Or scan a parent folder for projects and register them:
harnkit update --scan-dir ~/projects   # Windows: C:\temp
```
