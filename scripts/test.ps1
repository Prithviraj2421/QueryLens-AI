<#
  QueryLens - run every automated check (Windows PowerShell).
  Usage (from repo root):   powershell -ExecutionPolicy Bypass -File scripts\test.ps1
  Options:  -SkipFrontend   backend + evaluation tests only
  Runs: backend pytest, evaluation compare tests, frontend typecheck, frontend vitest, frontend production build.
  Exits non-zero if any step fails. Does NOT run the benchmark (see README) and never needs an LLM key.
#>
param([switch]$SkipFrontend)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
$nodeDir = "C:\Program Files\nodejs"
if ((Test-Path $nodeDir) -and ($env:Path -notlike "*$nodeDir*")) { $env:Path += ";$nodeDir" }
$failed = @()

function Step([string]$name, [scriptblock]$body) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    & $body
    if ($LASTEXITCODE -ne 0) { $script:failed += $name; Write-Host "FAILED: $name" -ForegroundColor Red }
}

Push-Location (Join-Path $root "backend")
Step "backend pytest"           { & $py -m pytest -q }
Step "evaluation compare tests" { & $py -m pytest ../evaluation/tests -q }
Pop-Location

if (-not $SkipFrontend) {
    Push-Location (Join-Path $root "frontend")
    Step "frontend typecheck" { npm run typecheck }
    Step "frontend vitest"    { npm test }
    Step "frontend build"     { npm run build }
    Pop-Location
}

if ($failed.Count -gt 0) { Write-Host "`nFAILED steps: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "`nAll steps passed." -ForegroundColor Green
