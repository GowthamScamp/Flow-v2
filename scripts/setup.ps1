<# Reproducible Windows source setup, including checkouts at paths with spaces. #>
[CmdletBinding()]
param([switch]$InstallBrowser, [string]$PythonExecutable)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot

function Invoke-SetupStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}

Push-Location -LiteralPath $projectRoot
try {
    Invoke-SetupStep node @('desktop/scripts/require-node.mjs')
    if (-not (Test-Path -LiteralPath 'backend/.venv/Scripts/python.exe')) {
        if ($PythonExecutable) {
            Invoke-SetupStep $PythonExecutable @('-m', 'venv', 'backend/.venv')
        } elseif (Get-Command py -ErrorAction SilentlyContinue) {
            Invoke-SetupStep py @('-3', '-m', 'venv', 'backend/.venv')
        } else {
            Invoke-SetupStep python @('-m', 'venv', 'backend/.venv')
        }
    }
    Push-Location -LiteralPath (Join-Path $projectRoot 'backend')
    try { Invoke-SetupStep '.venv/Scripts/python.exe' @('-m', 'pip', 'install', '-r', 'requirements-dev.lock') }
    finally { Pop-Location }
    foreach ($package in @('frontend', 'desktop', 'e2e')) {
        Invoke-SetupStep npm @('--prefix', $package, 'ci')
    }
    # Handle npm installations that block dependency lifecycle scripts by default.
    if (-not (Test-Path -LiteralPath 'desktop/node_modules/electron/dist/electron.exe')) {
        Invoke-SetupStep node @('desktop/node_modules/electron/install.js')
    }
    Invoke-SetupStep npm @('--prefix', 'frontend', 'run', 'build')
    if ($InstallBrowser) {
        Invoke-SetupStep node @('e2e/node_modules/@playwright/test/cli.js', 'install', 'chromium')
    }
    Write-Host 'Setup complete. Start with: npm --prefix desktop start'
} finally { Pop-Location }
