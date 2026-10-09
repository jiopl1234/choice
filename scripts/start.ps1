param([switch]$Check, [switch]$Smoke, [string]$Godot)
$ErrorActionPreference = 'Stop'
$projectPath = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectPath '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Run scripts/setup.ps1 first.'
}
$launchArgs = @((Join-Path $projectPath 'tools\run_game.py'))
if ($Check) { $launchArgs += '--check' }
if ($Smoke) { $launchArgs += '--smoke' }
if ($Godot) { $launchArgs += @('--godot', $Godot) }
& $pythonPath @launchArgs
exit $LASTEXITCODE
