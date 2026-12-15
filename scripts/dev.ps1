<#
  QueryLens - local development launcher (Windows PowerShell).
  Usage (from repo root):   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
  Options:  -SkipInstall   skip pip/npm install   |   -BackendOnly   do not start the Vite dev server
  Opens the API on http://127.0.0.1:8000 and the UI dev server on http://localhost:5173.
  With no LLM_* values in .env the app starts in labelled DEMO mode (rule-based planner, not an LLM).
#>
param([switch]$SkipInstall, [switch]$BackendOnly)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$nodeDir = "C:\Program Files\nodejs"
if ((Test-Path $nodeDir) -and ($env:Path -notlike "*$nodeDir*")) { $env:Path += ";$nodeDir" }

if (-not (Test-Path $py)) {
    Write-Host "Creating backend virtual environment..."
    python -m venv (Join-Path $root "backend\.venv")
}
if (-not $SkipInstall) {
    & $py -m pip install -r (Join-Path $root "backend\requirements.txt")
    if (-not $BackendOnly) {
        Push-Location (Join-Path $root "frontend"); npm install; Pop-Location
    }
}
if (-not (Test-Path (Join-Path $root "data\retail.db"))) {
    Write-Host "data\retail.db missing - regenerating the fictional dataset..."
    & $py (Join-Path $root "data\generate_dataset.py")
}

Write-Host "Starting backend on http://127.0.0.1:8000 (new window)..."
$backendCmd = "Set-Location '$root\backend'; & '$py' -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $backendCmd | Out-Null

if (-not $BackendOnly) {
    Write-Host "Starting frontend dev server on http://localhost:5173 (this window; Ctrl+C to stop)..."
    Push-Location (Join-Path $root "frontend")
    try { npm run dev } finally { Pop-Location }
} else {
    Write-Host "Backend only. API docs: http://127.0.0.1:8000/api/docs"
}
