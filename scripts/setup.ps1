$ErrorActionPreference = 'Stop'
$projectPath = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $projectPath
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'Install uv, then run this script again: https://docs.astral.sh/uv/'
    }
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        uv venv --python 3.12 .venv
        if ($LASTEXITCODE -ne 0) { throw 'Creating the Python environment failed.' }
    }
    uv sync --locked --extra dev
    if ($LASTEXITCODE -ne 0) { throw 'Installing dependencies failed.' }
    Write-Host 'Python environment ready. Run scripts/start.ps1 to start the game.'
} finally {
    Pop-Location
}
