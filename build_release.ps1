#Requires -Version 5.1
<#
.SYNOPSIS
    Builds the S1LF1 release: portable zip, plus the Inno Setup installer when
    Inno Setup 6 is available.

.DESCRIPTION
    1. PyInstaller rebuilds dist\S1LF1 from S1LF1.spec (version from version.py,
       UPX off on purpose to avoid antivirus false positives).
    2. build_stage\ receives the deployable copy, stripped of data\, logs and caches.
    3. release\S1LF1_<version>.zip is always written; this folder is the whole app.
    4. If ISCC.exe (Inno Setup 6) is found, installer.iss compiles
       release\Setup_S1LF1_<version>.exe. A missing Inno is a warning, not a
       failure: the portable zip is still a complete release.
    5. release\SHA256SUMS.txt and release\README-FIRST.txt are written.

    Exit codes: 0 success, 3 build/staging failed, 4 packaging or ISCC failed.

.PARAMETER SkipBuild
    Reuse the existing dist\S1LF1 instead of running PyInstaller again.

.PARAMETER SkipInstaller
    Write only the portable zip, even if Inno Setup 6 is installed.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File build_release.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File build_release.ps1 -SkipBuild
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
Set-Location $repo

function Stop-WithError {
    param([string]$Message, [int]$Code)
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit $Code
}

# --- 1. Version (version.py is the only source) -----------------------------
$versionFile = Join-Path $repo 'version.py'
if (-not (Test-Path $versionFile)) {
    Stop-WithError 'version.py not found.' 3
}
$versionText = Get-Content $versionFile -Raw
$match = [regex]::Match($versionText, "__version__\s*=\s*'([^']+)'")
if (-not $match.Success) {
    Stop-WithError "Could not read __version__ from $versionFile" 3
}
$version = $match.Groups[1].Value
Write-Host "==> S1LF1 $version" -ForegroundColor Cyan

# --- 2. Interpreter ----------------------------------------------------------
$venvPython = Join-Path $repo '.venv\Scripts\python.exe'
if (Test-Path $venvPython) {
    $python = $venvPython
} else {
    $python = 'python'
}
if (-not (Test-Path $python) -and -not (Get-Command $python -ErrorAction SilentlyContinue)) {
    Stop-WithError 'Python not found. Create .venv and install requirements.txt first.' 3
}

# --- 3. Build ----------------------------------------------------------------
if ($SkipBuild) {
    Write-Host '==> Skipping PyInstaller (-SkipBuild)'
} else {
    $frontendIndex = Join-Path $repo 'frontend\dist\index.html'
    if (-not (Test-Path $frontendIndex)) {
        Stop-WithError 'frontend\dist\index.html is missing. Run: cd frontend; npm install; npm run build' 3
    }

    & $python -m PyInstaller --version *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host '==> PyInstaller missing; installing requirements-build.txt'
        $uv = Join-Path $repo '.venv\Scripts\uv.exe'
        if ((Test-Path $venvPython) -and (Test-Path $uv)) {
            & $uv pip install --python $python -r requirements-build.txt
            if ($LASTEXITCODE -ne 0) {
                Stop-WithError 'Could not install requirements-build.txt' 3
            }
        } else {
            Stop-WithError 'PyInstaller is not installed. Run: pip install -r requirements-build.txt' 3
        }
    }

    Write-Host '==> Building dist\S1LF1 with PyInstaller'
    & $python -m PyInstaller --noconfirm --clean S1LF1.spec
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError 'PyInstaller build failed' 3
    }
}

$distExe = Join-Path $repo 'dist\S1LF1\S1LF1.exe'
if (-not (Test-Path $distExe)) {
    Stop-WithError 'dist\S1LF1\S1LF1.exe not found. The build is incomplete.' 3
}

# The frozen interpreter cannot start without this zip; never ship a build that lost it.
$baseLibrary = Join-Path $repo 'dist\S1LF1\_internal\base_library.zip'
if (-not (Test-Path $baseLibrary)) {
    Stop-WithError 'dist\S1LF1\_internal\base_library.zip is missing. Rebuild without -SkipBuild.' 3
}

# --- 4. Stage a clean copy ---------------------------------------------------
$stage = Join-Path $repo 'build_stage'
if (Test-Path $stage) {
    Remove-Item $stage -Recurse -Force
}
New-Item -ItemType Directory -Path $stage -Force | Out-Null

robocopy (Join-Path $repo 'dist\S1LF1') $stage /E /XD data logs __pycache__ /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) {
    Stop-WithError "Staging failed (robocopy exit $LASTEXITCODE)" 3
}
$fileCount = (Get-ChildItem $stage -Recurse -File | Measure-Object).Count
Write-Host "==> Staged $fileCount files in build_stage"

# --- 5. Portable zip (always) ------------------------------------------------
$release = Join-Path $repo 'release'
New-Item -ItemType Directory -Path $release -Force | Out-Null
$zip = Join-Path $release "S1LF1_$version.zip"
if (Test-Path $zip) {
    Remove-Item $zip -Force
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory(
    $stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
if (-not (Test-Path $zip)) {
    Stop-WithError 'The portable zip was not created.' 4
}
Write-Host "==> Portable build: release\S1LF1_$version.zip" -ForegroundColor Green
$artifacts = @($zip)

# --- 6. Installer (optional) -------------------------------------------------
if ($SkipInstaller) {
    Write-Host '==> Installer skipped (-SkipInstaller)'
} else {
    $candidates = @()
    if (${env:ProgramFiles(x86)}) {
        $candidates += (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
    }
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
    }
    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
    }
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

    if (-not $iscc) {
        Write-Warning 'Inno Setup 6 (ISCC.exe) not found; installer skipped.'
        Write-Warning 'Install it from https://jrsoftware.org/isdl.php, then rerun with -SkipBuild.'
        Write-Warning 'The portable zip above is a complete release.'
    } else {
        Write-Host '==> Compiling installer with Inno Setup 6'
        & $iscc (Join-Path $repo 'installer.iss') "/DAppVersion=$version"
        if ($LASTEXITCODE -ne 0) {
            Stop-WithError 'ISCC failed to compile installer.iss' 4
        }
        $setupExe = Join-Path $release "Setup_S1LF1_$version.exe"
        if (-not (Test-Path $setupExe)) {
            Stop-WithError "Expected installer not found: $setupExe" 4
        }
        Write-Host "==> Installer: release\Setup_S1LF1_$version.exe" -ForegroundColor Green
        $artifacts += $setupExe
    }
}

# --- 7. Checksums + release notes -------------------------------------------
$hashLines = foreach ($file in $artifacts) {
    $hash = (Get-FileHash $file -Algorithm SHA256).Hash.ToLowerInvariant()
    '{0}  {1}' -f $hash, (Split-Path $file -Leaf)
}
$hashLines | Out-File (Join-Path $release 'SHA256SUMS.txt') -Encoding ascii

$readmeFirst = @"
S1LF1 $version
=====================

You get one or two files:

  Setup_S1LF1_$version.exe   Installer (per-user, no admin rights)
  S1LF1_$version.zip         Portable build (the whole app folder)

OPTION 1 - Installer
  Run Setup_S1LF1_$version.exe. It installs to
  %LOCALAPPDATA%\Programs\S1LF1 with Start-menu and optional desktop
  shortcuts, and adds a normal uninstaller (Apps & Features).

OPTION 2 - Portable
  Extract the zip to any writable folder, for example
  %LOCALAPPDATA%\Programs\S1LF1, then run S1LF1.exe. No install, no admin.
  To remove it, delete the folder.

FIRST RUN
  The settings dialog opens. Enter any OpenAI-compatible endpoint, your API
  key, and a model, then Test connection and Save & Start. The key is stored
  in the Windows Credential Manager, never in a file. Press "Scan my apps" so
  "open <app>" can find your programs.

YOUR DATA
  Everything mutable lives in data\ next to S1LF1.exe: config.json, the
  memory database, logs and app catalogs. It survives upgrades and uninstall.
  Back it up by copying that folder.

REQUIREMENTS
  Windows 10/11 (64-bit) and the Microsoft Edge WebView2 runtime, which is
  already present on Windows 11 and current Windows 10. Internet is needed for
  the AI model, speech recognition and neural voices; local models on your own
  machine work offline through a localhost endpoint.

NOTE
  The exe is not code-signed, so SmartScreen may show "Windows protected your
  PC" on first run: More info -> Run anyway. Verify downloads with
  SHA256SUMS.txt (PowerShell: Get-FileHash <file> -Algorithm SHA256).
"@
$readmeFirst | Out-File (Join-Path $release 'README-FIRST.txt') -Encoding utf8

Write-Host ''
Write-Host "Release $version ready in release\" -ForegroundColor Cyan
$artifacts | ForEach-Object { Write-Host "  $(Split-Path $_ -Leaf)" }
exit 0
