<#
One-time setup for ShelfGuard on Windows 10/11 (PowerShell 5.1 or 7).

  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1                 everything
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -PipelineOnly   Python env + data + .env only
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -WithNeo4j      also start Neo4j in Docker
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Email me@company.com

Safe to run again. Nothing leaves this machine. The database runs in Docker Desktop
(container shelfguard-postgres, 127.0.0.1:5532); passwords are random and written only to .env.
No `make` is needed on Windows: these scripts call uv directly.
#>
param(
    [switch]$PipelineOnly,
    [switch]$WithNeo4j,
    [string]$Email = "admin@shelfguard.local"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$envFile = Join-Path $root ".env"

function Say($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Have($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
function Run($exe, [string[]]$a) {
    & $exe @a
    if ($LASTEXITCODE -ne 0) { throw "$exe $($a -join ' ') failed (exit $LASTEXITCODE)" }
}
function RandomHex($bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    ($b | ForEach-Object { $_.ToString("x2") }) -join ""
}
function EnvHas($key) {
    (Test-Path $envFile) -and [bool](Select-String -Path $envFile -Pattern "^$key=.+" -Quiet)
}
function SetEnv($key, $value) {
    if (EnvHas $key) { return }
    $lines = @(Get-Content $envFile | Where-Object { $_ -ne "$key=" })
    $lines += "$key=$value"
    # UTF-8 without BOM, as Python and the Makefile expect.
    [System.IO.File]::WriteAllLines($envFile, $lines, (New-Object System.Text.UTF8Encoding($false)))
}

Say "1/6 Checking tools"
if (-not (Have "uv")) {
    Write-Host "uv not found; installing it (https://docs.astral.sh/uv/)."
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Have "uv")) { throw "uv installed, but this window cannot see it yet. Open a new PowerShell and run the script again." }
}
Write-Host "uv ok"

Say "2/6 Settings file (.env)"
if (-not (Test-Path $envFile)) {
    Copy-Item ".env.example" $envFile
    Write-Host "Created .env from .env.example (offline mode: MODEL_PROVIDER is empty)."
} else { Write-Host ".env already exists; keeping it." }

Say "3/6 Python packages"
Run uv @("sync", "--all-extras")

Say "4/6 Made-up data (seed 42)"
if (Test-Path "data\out\deductions.csv") { Write-Host "data\out already exists; skipping." }
else { Run uv @("run", "python", "data/generate.py", "--seed", "42", "--out", "data/out") }

if ($PipelineOnly) {
    Say "Done (pipeline only)"
    Write-Host "Run:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Pipeline"
    exit 0
}

Say "5/6 Database (PostgreSQL in Docker Desktop)"
if (-not (Have "docker")) { throw "Docker Desktop is needed for the web app: https://www.docker.com/products/docker-desktop/ (or re-run with -PipelineOnly)." }
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is installed but not running. Start Docker Desktop, wait until it says running, then re-run." }
$pg = "shelfguard-postgres"
$port = if ($env:APP_DB_PORT) { $env:APP_DB_PORT } else { "5532" }
if (-not (EnvHas "APP_DATABASE_URL")) {
    $existing = docker ps -a --format "{{.Names}}" | Where-Object { $_ -eq $pg }
    if ($existing) {
        throw "Container $pg exists but .env has no password for it. Run: docker rm -f $pg ; docker volume rm shelfguard_pg  (or add APP_DATABASE_URL to .env), then re-run."
    }
    $pw = RandomHex 24
    Run docker @("run", "-d", "--name", $pg, "--restart", "unless-stopped",
        "-p", "127.0.0.1:${port}:5432",
        "-e", "POSTGRES_USER=shelfguard", "-e", "POSTGRES_PASSWORD=$pw", "-e", "POSTGRES_DB=shelfguard_app",
        "-v", "shelfguard_pg:/var/lib/postgresql/data", "postgres:16") | Out-Null
    Write-Host "Waiting for PostgreSQL..."
    for ($i = 0; $i -lt 60; $i++) {
        docker exec $pg pg_isready -U shelfguard -d shelfguard_app *> $null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Seconds 1
    }
    Run docker @("exec", $pg, "psql", "-U", "shelfguard", "-d", "shelfguard_app", "-qc", "CREATE DATABASE shelfguard_warehouse") | Out-Null
    SetEnv "APP_DATABASE_URL" "postgresql://shelfguard:$pw@127.0.0.1:${port}/shelfguard_app"
    SetEnv "WAREHOUSE_DATABASE_URL" "postgresql://shelfguard:$pw@127.0.0.1:${port}/shelfguard_warehouse"
} else {
    docker start $pg *> $null
    Write-Host "APP_DATABASE_URL already set in .env; using it."
}
# uv loads .env itself, so no `make` is needed.
Run uv @("run", "--all-extras", "--env-file", ".env", "python", "-m", "service.manage", "migrate")
if (EnvHas "WAREHOUSE_DATABASE_URL") {
    uv run --all-extras --env-file .env python -m service.manage warehouse-init
    if ($LASTEXITCODE -ne 0) { Write-Host "Warehouse check failed; the app still runs without it." }
}
if ($WithNeo4j) {
    if (-not (Have "bash")) { Write-Host "Neo4j setup uses bash (Git for Windows or WSL). Skipping Neo4j; the app runs without it." }
    else { bash service/setup_neo4j.sh }
}

Say "6/6 Web app and first user"
if (-not ((Have "node") -and (Have "npm"))) { throw "Node.js 20.19+ (22 recommended) is needed for the web app: https://nodejs.org (LTS). Then re-run." }
Push-Location frontend
try {
    Run npm @("ci", "--no-audit", "--no-fund")
    Run npm @("run", "build")
} finally { Pop-Location }
Run uv @("run", "--all-extras", "--env-file", ".env", "python", "-m", "service.manage",
    "create-user", "--email", $Email, "--name", "Admin", "--role", "admin", "--generate")

Say "Setup complete"
Write-Host "Start the app:   powershell -ExecutionPolicy Bypass -File scripts\start.ps1   (open http://127.0.0.1:8000)"
Write-Host "Sign in with:    $Email   (email only, unless APP_SIGN_IN=password in .env)"
