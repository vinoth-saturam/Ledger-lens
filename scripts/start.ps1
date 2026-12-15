<#
Start ShelfGuard on Windows after scripts\setup.ps1.

  powershell -ExecutionPolicy Bypass -File scripts\start.ps1             web app on http://127.0.0.1:8000
  powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Dev        API on :8000 + Vite dev server on :5173
  powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Pipeline   no web app: eval, then demo

Ctrl+C stops it. The database container keeps running.
#>
param([switch]$Dev, [switch]$Pipeline)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".env")) { throw "No .env yet: run scripts\setup.ps1 first." }
if (-not (Test-Path "data\out\deductions.csv")) { throw "No data yet: run scripts\setup.ps1 first." }

function Run($exe, [string[]]$a) {
    & $exe @a
    if ($LASTEXITCODE -ne 0) { throw "$exe $($a -join ' ') failed (exit $LASTEXITCODE)" }
}

if ($Pipeline) {
    Run uv @("run", "--env-file", ".env", "python", "-m", "research.eval", "--data-dir", "data/out")
    Run uv @("run", "--env-file", ".env", "python", "-m", "usecase.run", "usecase/usecase.yaml", "--dry-run", "--data-dir", "data/out")
    exit 0
}

if (Get-Command docker -ErrorAction SilentlyContinue) {
    docker info *> $null
    if ($LASTEXITCODE -eq 0) {
        foreach ($c in "shelfguard-postgres", "shelfguard-neo4j") {
            if (docker ps -a --format "{{.Names}}" | Where-Object { $_ -eq $c }) { docker start $c *> $null }
        }
    } else { Write-Host "Docker Desktop is not running; the database may be down." -ForegroundColor Yellow }
}
Run uv @("run", "--all-extras", "--env-file", ".env", "python", "-m", "service.manage", "migrate")

$serve = @("run", "--all-extras", "--env-file", ".env", "uvicorn", "service.main:create_app",
    "--factory", "--host", "127.0.0.1", "--port", "8000")
if ($Dev) {
    $api = Start-Process -FilePath "uv" -ArgumentList $serve -NoNewWindow -PassThru
    try {
        Push-Location frontend
        if (-not (Test-Path "node_modules")) { Run npm @("ci", "--no-audit", "--no-fund") }
        Write-Host "Open http://localhost:5173"
        npm run dev
    } finally {
        Pop-Location
        if ($api -and -not $api.HasExited) { taskkill /PID $api.Id /T /F *> $null }
    }
} else {
    if (-not (Test-Path "frontend\dist\index.html")) {
        Push-Location frontend
        try { Run npm @("ci", "--no-audit", "--no-fund"); Run npm @("run", "build") } finally { Pop-Location }
    }
    Write-Host "Open http://127.0.0.1:8000"
    Run uv $serve
}
