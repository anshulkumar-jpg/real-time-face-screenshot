<#
  One-command pipeline (Windows / PowerShell):
    install deps -> download models -> build frontend -> start backend -> start frontend

    .\run.ps1                 # full pipeline
    .\run.ps1 -SkipInstall    # skip pip/npm install (faster restarts)
    .\run.ps1 -Stop           # stop backend + frontend

  Defaults use SQLite (no PostgreSQL needed). Override with env vars before running, e.g.
    $env:DATABASE_URL = "postgresql+psycopg://user:pw@localhost:5432/lookcam"; .\run.ps1
#>
param([switch]$SkipInstall, [switch]$Stop)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$BackendPort = 8000
$FrontendPort = 5173

function Stop-Port([int]$port) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}
function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Wait-Url($url, $seconds = 60) {
    for ($i = 0; $i -lt $seconds; $i++) {
        try { if ((Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { return $true } } catch {}
        Start-Sleep 1
    }
    return $false
}

if ($Stop) {
    Step "Stopping backend and frontend"
    Stop-Port $BackendPort; Stop-Port $FrontendPort
    return
}

if (-not $SkipInstall) {
    Step "1/5 Installing backend dependencies"
    python -m pip install -q -r "$Root\backend\requirements.txt"
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    Step "2/5 Installing frontend dependencies"
    Push-Location "$Root\frontend"; npm install --no-audit --no-fund; $code = $LASTEXITCODE; Pop-Location
    if ($code -ne 0) { throw "npm install failed" }
}

Step "3/5 Downloading models (skips files already present)"
python "$Root\scripts\download_models.py"
if ($LASTEXITCODE -ne 0) { throw "model download failed" }

Step "4/5 Building frontend"
Push-Location "$Root\frontend"; npx vite build; $code = $LASTEXITCODE; Pop-Location
if ($code -ne 0) { throw "frontend build failed" }

Step "5/5 Starting backend (:$BackendPort) and frontend (:$FrontendPort)"
Stop-Port $BackendPort; Stop-Port $FrontendPort
if (-not $env:DATABASE_URL)   { $env:DATABASE_URL = "sqlite:///./lookcam.db" }
if (-not $env:ADMIN_PASSWORD) { $env:ADMIN_PASSWORD = "admin12345" }
if (-not $env:ENVIRONMENT)    { $env:ENVIRONMENT = "development" }

Start-Process python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", $BackendPort `
    -WorkingDirectory "$Root\backend" -RedirectStandardOutput "$Root\backend.log" -RedirectStandardError "$Root\backend.err" -WindowStyle Hidden
Start-Process cmd.exe -ArgumentList "/c", "npx vite preview" `
    -WorkingDirectory "$Root\frontend" -RedirectStandardOutput "$Root\frontend.log" -RedirectStandardError "$Root\frontend.err" -WindowStyle Hidden

$be = Wait-Url "http://127.0.0.1:$BackendPort/health"
$fe = Wait-Url "http://localhost:$FrontendPort"
Write-Host ""
Write-Host ("Backend  : " + $(if ($be) { "OK   http://127.0.0.1:$BackendPort/docs" } else { "FAILED (see backend.err)" }))
Write-Host ("Frontend : " + $(if ($fe) { "OK   http://localhost:$FrontendPort" } else { "FAILED (see frontend.err)" }))
if ($be -and $fe) { Write-Host "Login    : admin / $env:ADMIN_PASSWORD"; Write-Host "Stop     : .\run.ps1 -Stop" }
