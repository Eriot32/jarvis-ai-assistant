#Requires -Version 5.1
<#
.SYNOPSIS
  Full release pipeline for the J.A.R.V.I.S. desktop assistant.

.DESCRIPTION
  1. Builds the onedir app with PyInstaller using Jarvis.spec
     (exe version metadata comes from version.py).
  2. Stages dist\Jarvis into build_stage, stripping everything the
     installer must never ship (data/, logs, __pycache__).
  3. Compiles installer.iss with Inno Setup 6 (ISCC) into
     release\Setup_Jarvis_<version>.exe, passing /DAppVersion from version.py.
  4. Writes release\SHA256SUMS.txt and release\README-FIRST.txt.

  Exit codes: 0 = full success, 2 = build OK but Inno Setup compiler not
  installed (installer skipped), 3 = build/stage failure, 4 = ISCC failure.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File build_release.ps1            # full
  powershell -ExecutionPolicy Bypass -File build_release.ps1 -SkipBuild # recompile installer only
#>
param(
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repo

# --- 1. Python interpreter (venv preferred) --------------------------------
$venvPy = Join-Path $repo '.venv\Scripts\python.exe'
if (Test-Path $venvPy) { $py = $venvPy } else { $py = 'python' }
Write-Host "==> Python: $py"

# --- 2. Version from the single source of truth ----------------------------
$versionSrc = Get-Content (Join-Path $repo 'version.py') -Raw
if ($versionSrc -notmatch "__version__\s*=\s*'([^']+)'") {
    Write-Error 'version.py does not define a quoted __version__'
    exit 3
}
$version = $Matches[1]
Write-Host "==> Jarvis version $version"

# --- 3. Build ---------------------------------------------------------------
if (-not $SkipBuild) {
    & $py -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) {
        if ((Test-Path $venvPy) -and (Get-Command uv -ErrorAction SilentlyContinue)) {
            Write-Host '==> Installing PyInstaller into .venv via uv'
            uv pip install --python $py -r (Join-Path $repo 'requirements-build.txt')
            if ($LASTEXITCODE -ne 0) { Write-Error 'PyInstaller install failed'; exit 3 }
        } else {
            Write-Error "PyInstaller is not available for $py. Install with: python -m pip install -r requirements-build.txt"
            exit 3
        }
    }
    Write-Host '==> PyInstaller build'
    & $py -m PyInstaller --noconfirm --clean Jarvis.spec
    if ($LASTEXITCODE -ne 0) { Write-Error 'PyInstaller build failed'; exit 3 }
} else {
    Write-Host '==> Skipping PyInstaller build (-SkipBuild)'
}

$distApp = Join-Path $repo 'dist\Jarvis\Jarvis.exe'
if (-not (Test-Path $distApp)) { Write-Error "Build output missing: $distApp"; exit 3 }

# --- 4. Stage: dist\Jarvis -> build_stage (files the installer ships) -------
$stage = Join-Path $repo 'build_stage'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
# /XD strips any directory with these names at any depth: the runtime data/
# folder, logs, and caches must never enter the installer manifest.
robocopy (Join-Path $repo 'dist\Jarvis') $stage /E /XD data logs __pycache__ /NFL /NDL /NJH /NJS
if ($LASTEXITCODE -ge 8) {
    Write-Error "Staging failed (robocopy code $LASTEXITCODE)"
    exit 3
}
Write-Host "==> Staged $(($stage | Get-ChildItem -Recurse -File | Measure-Object).Count) files into build_stage"

# --- 5. Installer (Inno Setup 6) --------------------------------------------
$isccCandidates = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Write-Warning @"
Inno Setup 6 is not installed -> the installer was NOT compiled.
The PyInstaller build and staging completed; you can recompile without
rebuilding later. To finish the release:
  1. Install Inno Setup 6 (default location) from https://jrsoftware.org/isdl.php
  2. Run: powershell -ExecutionPolicy Bypass -File build_release.ps1 -SkipBuild
"@
    Write-Host '==> build_release.ps1: exiting 2 (build OK, installer skipped)'
    exit 2
}

Write-Host "==> ISCC: $iscc"
& $iscc (Join-Path $repo 'installer.iss') "/DAppVersion=$version"
if ($LASTEXITCODE -ne 0) { Write-Error 'ISCC compile failed'; exit 4 }

# --- 6. Checksums + first-run notes -----------------------------------------
$setupExe = Join-Path $repo "release\Setup_Jarvis_$version.exe"
if (-not (Test-Path $setupExe)) { Write-Error "Installer output missing: $setupExe"; exit 4 }

$hash = (Get-FileHash $setupExe -Algorithm SHA256).Hash.ToLower()
$sums = Join-Path $repo 'release\SHA256SUMS.txt'
"{0}  Setup_Jarvis_{1}.exe" -f $hash, $version | Out-File -FilePath $sums -Encoding ascii
Write-Host "==> SHA-256: $hash (written to release\SHA256SUMS.txt)"

$notes = Join-Path $repo 'release\README-FIRST.txt'
@"
J.A.R.V.I.S. $version -- README FIRST
====================================
Install: run Setup_Jarvis_$version.exe. No admin rights needed; the app
installs to %LOCALAPPDATA%\Programs\Jarvis.

First run: enter YOUR AI endpoint, API key and model in the Settings
dialog (gear button). Nothing is sent anywhere until you do; the app
ships without any credentials.

Everything the app owns lives in one folder next to Jarvis.exe: data\
(config.json, memory database, logs, app catalogs). Copy the app folder
anywhere; nothing else on the system stores state. Your API key is not
in data\: it lives in the Windows Credential Manager.

Uninstall: Windows Settings > Apps, or the Start-menu shortcut group.
J.A.R.V.I.S. data\ survives uninstall and upgrades; delete it by hand
when you are done with the app.
"@ | Out-File -FilePath $notes -Encoding utf8

Write-Host ''
Write-Host "==> RELEASE COMPLETE: release\Setup_Jarvis_$version.exe"
