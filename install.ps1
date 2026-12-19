<#
.SYNOPSIS
One-line HARNKIT (formerly AI-KIT) installer for Windows PowerShell:
  irm https://raw.githubusercontent.com/spagonic/harnkit/main/install.ps1 | iex
#>
& {
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSVersion.Major -lt 6) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    }

    $Repo = if ($env:AI_KIT_REPO) { $env:AI_KIT_REPO } else { 'spagonic/harnkit' }
    $Branch = if ($env:AI_KIT_BRANCH) { $env:AI_KIT_BRANCH } else { 'main' }
    if ($Repo -notmatch '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$' -or $Repo -match '\.\.') {
        throw "Invalid AI_KIT_REPO: $Repo"
    }
    if (-not $Branch -or $Branch -match '\.\.|[?#\s]') {
        throw "Invalid AI_KIT_BRANCH: $Branch"
    }
    $ZipUrl = "https://github.com/$Repo/raw/$Branch/dist/harnkit.zip"
    $SkillsRoot = Join-Path $env:USERPROFILE '.agents\skills'

    $PyExe = $null
    $PyArgs = @()
    foreach ($cand in @(
        @{ Exe = 'python'; Args = @() },
        @{ Exe = 'python3'; Args = @() },
        @{ Exe = 'py'; Args = @('-3') }
    )) {
        $cmd = Get-Command $cand.Exe -ErrorAction SilentlyContinue
        if ($cmd) {
            try {
                & $cmd.Source @($cand.Args) -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" *> $null
                if ($LASTEXITCODE -eq 0) {
                    $PyExe = $cmd.Source
                    $PyArgs = $cand.Args
                    break
                }
            } catch {}
        }
    }
    if (-not $PyExe) {
        throw 'Python 3.10+ is required. Install Python from https://www.python.org/downloads/ first.'
    }

    $TmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("ai-kit-install-" + [System.Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $TmpDir -Force | Out-Null
    try {
        $ZipPath = Join-Path $TmpDir 'harnkit.zip'
        Write-Host "[INFO] Downloading HARNKIT from $ZipUrl..."
        $iwrParams = @{ Uri = $ZipUrl; OutFile = $ZipPath; TimeoutSec = 60 }
        if ($PSVersionTable.PSVersion.Major -lt 6) { $iwrParams['UseBasicParsing'] = $true }
        Invoke-WebRequest @iwrParams

        New-Item -ItemType Directory -Path $SkillsRoot -Force | Out-Null
        $PyExtract = @'
import os, shutil, stat, sys, tempfile, zipfile
from pathlib import Path

zip_path, skills_root = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
extract_root = (zip_path.parent / "extracted").resolve()
extract_root.mkdir(parents=True, exist_ok=True)
MAX_FILES, MAX_BYTES = 2000, 100 * 1024 * 1024
total = 0

with zipfile.ZipFile(zip_path, "r") as zf:
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise RuntimeError(f"ZIP entry limit exceeded ({len(infos)})")
    for info in infos:
        if stat.S_ISLNK(info.external_attr >> 16):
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
'@
        $ExtractScript = Join-Path $TmpDir 'extract.py'
        Set-Content -Path $ExtractScript -Value $PyExtract -Encoding UTF8
        & $PyExe @($PyArgs) $ExtractScript $ZipPath $SkillsRoot
        if ($LASTEXITCODE -ne 0) { throw "Extraction failed (exit $LASTEXITCODE)" }

        Write-Host "[OK] Installed skills to $SkillsRoot"
        $AiKitPy = Join-Path $SkillsRoot 'harnkit\scripts\ai_kit.py'
        if (-not (Test-Path $AiKitPy)) { throw "Missing installed entry point: $AiKitPy" }
        & $PyExe @($PyArgs) $AiKitPy install-cli
        if ($LASTEXITCODE -ne 0) { throw "install-cli failed (exit $LASTEXITCODE)" }
        & $PyExe @($PyArgs) $AiKitPy prereqs
        if ($LASTEXITCODE -ne 0) { Write-Warning "Some prerequisites are missing; see output above." }
        Write-Host '[OK] HARNKIT ready. Restart PowerShell or run: harnkit help'
    }
    finally {
        if (Test-Path $TmpDir) { Remove-Item -Path $TmpDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
