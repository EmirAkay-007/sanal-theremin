# Create the project venv on Windows 11 (main platform).
#
# Usage, from the repository root in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_venv.ps1
# (or set 'Set-ExecutionPolicy -Scope CurrentUser RemoteSigned' once and run
#  .\scripts\setup_venv.ps1)
#
# Steps:
#   1. py -3.12 -m venv .venv
#   2. Install from requirements-windows.lock if it exists, otherwise from
#      requirements.txt and write requirements-windows.lock with
#      'pip freeze --exclude-editable' (the editable line would hold this
#      machine's path). Then install the theremin package itself in editable
#      mode without dependencies: 'pip install --no-deps -e .'.
#   3. Show what mediapipe requires (OpenCV comes from mediapipe).
#   4. Run scripts\check_env.py: Python version, sys.path, OpenCV packages,
#      theremin package.
#
# The venv's python.exe is called directly, so this script does not need
# Activate.ps1. Exit code is non-zero on any failure.
#
# This file must stay ASCII-only: Windows PowerShell 5.1 reads UTF-8 files
# without a BOM using the system code page.

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $RepoRoot '.venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$Lock = Join-Path $RepoRoot 'requirements-windows.lock'
$Requirements = Join-Path $RepoRoot 'requirements.txt'
$CheckEnv = Join-Path $PSScriptRoot 'check_env.py'

# $ErrorActionPreference does not stop on a failing native command in
# PowerShell 5.1, so every exe call goes through this and checks the exit code.
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: '$Exe $($Arguments -join ' ')' failed (exit code $LASTEXITCODE)." -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

Set-Location $RepoRoot

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: 'py' launcher not found. Install Python 3.12 from python.org (it includes the launcher)." -ForegroundColor Red
    exit 1
}

# 1. venv
if (Test-Path $VenvPython) {
    Write-Host '[1/4] .venv exists, reusing it'
} else {
    Write-Host '[1/4] Creating .venv with py -3.12'
    Invoke-Native 'py' @('-3.12', '-m', 'venv', $Venv)
}

# 2. Dependencies
Invoke-Native $VenvPython @('-m', 'pip', 'install', '--upgrade', 'pip')
if (Test-Path $Lock) {
    Write-Host '[2/4] Installing exact versions from requirements-windows.lock'
    Invoke-Native $VenvPython @('-m', 'pip', 'install', '-r', $Lock)
} else {
    Write-Host '[2/4] No lock file; installing from requirements.txt'
    Invoke-Native $VenvPython @('-m', 'pip', 'install', '-r', $Requirements)
    $frozen = & $VenvPython -m pip freeze --exclude-editable
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'ERROR: pip freeze failed.' -ForegroundColor Red
        exit $LASTEXITCODE
    }
    # Set-Content with ASCII: '>' in PowerShell 5.1 would write UTF-16.
    Set-Content -Path $Lock -Value $frozen -Encoding Ascii
    Write-Host '      Wrote requirements-windows.lock (commit it)'
}
Write-Host '      Installing the theremin package (editable, no dependencies)'
Invoke-Native $VenvPython @('-m', 'pip', 'install', '--no-deps', '-e', $RepoRoot)

# 3. What mediapipe pulls in
Write-Host '[3/4] mediapipe dependencies'
$show = & $VenvPython -m pip show mediapipe
if ($LASTEXITCODE -ne 0) {
    Write-Host 'ERROR: mediapipe is not installed.' -ForegroundColor Red
    exit 1
}
$show | Select-String -Pattern '^(Version|Requires):' | ForEach-Object { Write-Host "      $_" }

# 4. Checks
Write-Host '[4/4] Checking the environment'
Invoke-Native $VenvPython @($CheckEnv)

Write-Host ''
Write-Host 'Done. Activate with: .\.venv\Scripts\Activate.ps1'
