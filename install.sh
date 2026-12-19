#!/usr/bin/env sh
# One-line HARNKIT (formerly AI-KIT) installer for macOS & Linux:
#   curl -fsSL https://raw.githubusercontent.com/spagonic/harnkit/main/install.sh | sh
set -eu

REPO="${AI_KIT_REPO:-spagonic/harnkit}"
BRANCH="${AI_KIT_BRANCH:-main}"
case "$REPO" in
  *..*|*\?*|*\#*|*[[:space:]]*) echo "[ERR] Invalid AI_KIT_REPO: $REPO" >&2; exit 1 ;;
  */*) ;;
  *) echo "[ERR] AI_KIT_REPO must be owner/repo: $REPO" >&2; exit 1 ;;
esac
case "$BRANCH" in
  *..*|*\?*|*\#*|*[[:space:]]*|"") echo "[ERR] Invalid AI_KIT_BRANCH: $BRANCH" >&2; exit 1 ;;
esac
ZIP_URL="https://github.com/${REPO}/raw/${BRANCH}/dist/harnkit.zip"
SKILLS_ROOT="${HOME}/.agents/skills"

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "[ERR] Python 3.10+ is required. Install Python 3.10+ first." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
ZIP_PATH="${TMP_DIR}/harnkit.zip"

echo "[INFO] Downloading HARNKIT from ${ZIP_URL}..."
if command -v curl >/dev/null 2>&1; then
  curl --proto '=https' --proto-redir '=https' --max-time 60 -fsSL "$ZIP_URL" -o "$ZIP_PATH"
elif command -v wget >/dev/null 2>&1; then
  wget --https-only --timeout=60 -qO "$ZIP_PATH" "$ZIP_URL"
else
  "$PY" - "$ZIP_URL" "$ZIP_PATH" <<'PYDL'
import sys, urllib.error, urllib.parse, urllib.request
url, out = sys.argv[1], sys.argv[2]
MAX_BYTES = 50 * 1024 * 1024
class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme != "https":
            raise urllib.error.HTTPError(newurl, code, "Insecure redirect blocked", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)
if urllib.parse.urlparse(url).scheme != "https":
    raise SystemExit("Refusing non-HTTPS URL")
opener = urllib.request.build_opener(_HttpsOnly())
with opener.open(url, timeout=45) as resp:
    data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SystemExit("Download exceeds safety limit")
with open(out, "wb") as f:
    f.write(data)
PYDL
fi

mkdir -p "$SKILLS_ROOT"
"$PY" - "$ZIP_PATH" "$SKILLS_ROOT" <<'PYEOF'
import os, shutil, stat, sys, tempfile, zipfile
from pathlib import Path

zip_path, skills_root = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
extract_dir = zip_path.parent / "extracted"
extract_dir.mkdir(parents=True, exist_ok=True)
extract_root = extract_dir.resolve()
MAX_FILES, MAX_BYTES = 2000, 100 * 1024 * 1024
total = 0

with zipfile.ZipFile(zip_path, "r") as zf:
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise RuntimeError(f"ZIP entry limit exceeded ({len(infos)})")
    for info in infos:
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            continue
        rel_raw = info.filename.replace("\\", "/")
        rel = Path(rel_raw)
        if rel.is_absolute() or ".." in rel.parts or (len(rel_raw) >= 2 and rel_raw[1] == ":"):
            raise RuntimeError(f"Unsafe zip path: {info.filename}")
        dest = (extract_root / rel).resolve()
        if not dest.is_relative_to(extract_root):
            raise RuntimeError(f"Unsafe zip path: {info.filename}")
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(dest, "wb") as dst:
            while True:
                chunk = src.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise RuntimeError("ZIP decompressed size exceeds 100 MB limit")
                dst.write(chunk)
        perm = 0o755 if ((mode & 0o111) or rel.suffix in (".py", ".sh")) else 0o644
        os.chmod(dest, perm)

staging = Path(tempfile.mkdtemp(prefix=".harnkit-install-", dir=str(skills_root)))
swapped = []
try:
    for pkg in ("harnkit", "caveman", "team-memory-mcp"):
        src = extract_root / pkg
        if src.is_dir():
            st_pkg = staging / pkg
            shutil.copytree(src, st_pkg)
            dst = skills_root / pkg
            old = None
            if dst.exists() or dst.is_symlink():
                old = skills_root / f".{pkg}.old-{os.getpid()}"
                if old.exists():
                    shutil.rmtree(old)
                os.replace(dst, old)
            swapped.append((dst, old, False))
            os.replace(st_pkg, dst)
            swapped[-1] = (dst, old, True)
    for _, old, _ in swapped:
        if old and old.exists():
            shutil.rmtree(old, ignore_errors=True)
except Exception:
    for dst, old, moved in reversed(swapped):
        if moved and dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        if old and old.exists():
            try:
                os.replace(old, dst)
            except OSError:
                pass
    raise
finally:
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
PYEOF

echo "[OK] Installed skills to ${SKILLS_ROOT}"
"$PY" "${SKILLS_ROOT}/harnkit/scripts/ai_kit.py" install-cli
"$PY" "${SKILLS_ROOT}/harnkit/scripts/ai_kit.py" prereqs || echo "[WARN] Some prerequisites are missing; see output above." >&2
echo "[OK] HARNKIT ready. Restart your terminal or run: harnkit help"
