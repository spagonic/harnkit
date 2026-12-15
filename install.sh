#!/usr/bin/env sh
# One-line HARNKIT (formerly AI-KIT) installer for macOS & Linux:
#   curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
set -eu

REPO="${AI_KIT_REPO:-spagonic/harnkit}"
BRANCH="${AI_KIT_BRANCH:-main}"
ZIP_URL="https://github.com/${REPO}/raw/${BRANCH}/dist/harnkit.zip"
SKILLS_ROOT="${HOME}/.agents/skills"

PY=""
if command -v python3 >/dev/null 2>&1; then
  PY="python3"
elif command -v python >/dev/null 2>&1; then
  PY="python"
else
  echo "[ERR] Python 3.10+ is required. Install Python 3 first." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT INT TERM
ZIP_PATH="${TMP_DIR}/harnkit.zip"

echo "[INFO] Downloading HARNKIT from ${ZIP_URL}..."
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$ZIP_URL" -o "$ZIP_PATH"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$ZIP_PATH" "$ZIP_URL"
else
  "$PY" -c "import urllib.request; urllib.request.urlretrieve('${ZIP_URL}', '${ZIP_PATH}')"
fi

mkdir -p "$SKILLS_ROOT"
"$PY" - "$ZIP_PATH" "$SKILLS_ROOT" <<'PYEOF'
import shutil, sys, zipfile
from pathlib import Path

zip_path, skills_root = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
extract_dir = zip_path.parent / "extracted"
with zipfile.ZipFile(zip_path, "r") as zf:
    for info in zf.infolist():
        dest = (extract_dir / info.filename).resolve()
        if not str(dest).startswith(str(extract_dir.resolve())):
            raise RuntimeError(f"Unsafe zip path: {info.filename}")
    zf.extractall(extract_dir)

for pkg in ("harnkit", "caveman", "team-memory-mcp"):
    src = extract_dir / pkg
    if src.is_dir():
        dst = skills_root / pkg
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
PYEOF

echo "[OK] Installed skills to ${SKILLS_ROOT}"
"$PY" "${SKILLS_ROOT}/harnkit/scripts/ai_kit.py" install-cli
"$PY" "${SKILLS_ROOT}/harnkit/scripts/ai_kit.py" prereqs || true
echo "[OK] HARNKIT ready. Restart your terminal or run: harnkit help"
