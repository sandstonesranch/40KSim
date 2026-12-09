param(
    [ValidateSet('both', 'backend', 'frontend')]
    [string]$Target = 'both'
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Activate = Join-Path $Root 'roster_creator\venv\Scripts\Activate.ps1'

if (-not (Test-Path $Activate)) {
    throw "Python virtual environment not found at $Activate. Create it with: python -m venv roster_creator\venv"
}

$backendCommand = "& '$Activate'; Set-Location '$Root'; python -m uvicorn roster_creator.api:app --app-dir '$Root\roster_creator\src' --host 127.0.0.1 --port 8000 --reload"
$frontendCommand = "Set-Location '$Root'; npm --prefix '$Root\client' run dev"

if ($Target -in @('both', 'backend')) {
    Start-Process powershell.exe -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $backendCommand)
}

if ($Target -in @('both', 'frontend')) {
    Start-Process powershell.exe -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $frontendCommand)
}
