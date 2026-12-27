param(
    [ValidateRange(1024,65535)][int]$Port = 8000,
    [string]$DataDir = (Join-Path $env:LOCALAPPDATA "Actvern"),
    [switch]$NoBrowser,
    [switch]$PrepareOnly
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

# Guard the database and bootstrap token against concurrent launcher instances.
New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
$DataDir = (Resolve-Path $DataDir).Path
try {
    $launchLock = [IO.File]::Open((Join-Path $DataDir "actvern.lock"), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
} catch { throw "Actvern is already starting or running with this data directory, or the directory is not writable." }
try {
if (-not $PrepareOnly) {
$listen = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listen) { throw "Port $Port is already in use. Stop the running application or select a free port with -Port." }
}

function Invoke-Checked {
    param([string]$Command, [string[]]$Arguments)
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command failed with exit code $LASTEXITCODE" }
}
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$nodeCommand = Get-Command node -ErrorAction SilentlyContinue
$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $pythonCommand -or -not $nodeCommand -or -not $npmCommand) {
    throw "Install Python 3.12+ and Node.js 22.12+ first; then open a new PowerShell."
}
Invoke-Checked $pythonCommand.Source @("-c", "import sys; assert sys.version_info >= (3, 12), 'Python 3.12+ required'")
$nodeVersion = [version]((& $nodeCommand.Source --version).TrimStart("v"))
if ($nodeVersion -lt [version]"22.12.0") { throw "Node.js 22.12 or newer is required." }

$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $python)) { Invoke-Checked $pythonCommand.Source @("-m", "venv", $venv) }
$requirements = Join-Path $root "requirements.txt"
$dependencyStamp = Join-Path $venv "actvern-deps.sha256"
$requirementsHash = (Get-FileHash $requirements -Algorithm SHA256).Hash
if (-not (Test-Path $dependencyStamp) -or (Get-Content $dependencyStamp -Raw).Trim() -ne $requirementsHash) {
    Invoke-Checked $python @("-m", "pip", "install", "-r", $requirements)
    Set-Content -Path $dependencyStamp -Value $requirementsHash
}
$frontend = Join-Path $root "frontend"
$lock = Join-Path $frontend "package-lock.json"
$frontendStamp = Join-Path $frontend ".actvern-lock.sha256"
$lockHash = (Get-FileHash $lock -Algorithm SHA256).Hash
Push-Location $frontend
try {
    if (-not (Test-Path "node_modules") -or -not (Test-Path $frontendStamp) -or (Get-Content $frontendStamp -Raw).Trim() -ne $lockHash) {
        Invoke-Checked $npmCommand.Source @("ci", "--no-audit", "--no-fund")
        Set-Content -Path $frontendStamp -Value $lockHash
    }
    $sources = @(Get-ChildItem "src" -File -Recurse) + @(Get-Item "index.html","package-lock.json","vite.config.ts","tsconfig.json","package.json")
    $sourceHash = ($sources | Sort-Object FullName | ForEach-Object { (Get-FileHash $_.FullName -Algorithm SHA256).Hash }) -join ":"
    $buildStamp = Join-Path $frontend ".actvern-build.sha256"
    if (-not (Test-Path "dist\index.html") -or -not (Test-Path $buildStamp) -or (Get-Content $buildStamp -Raw).Trim() -ne $sourceHash) {
        Invoke-Checked $npmCommand.Source @("run", "build")
        Set-Content -Path $buildStamp -Value $sourceHash
    }
} finally { Pop-Location }

# Persist one local database and root credential under the user's profile.
New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
$DataDir = (Resolve-Path $DataDir).Path
$tokenPath = Join-Path $DataDir "bootstrap.token"
if (-not (Test-Path $tokenPath)) {
    $token = (& $python -c "import secrets; print(secrets.token_urlsafe(32))").Trim()
    if ($LASTEXITCODE -ne 0 -or $token.Length -lt 32) { throw "Could not generate a local credential." }
    [IO.File]::WriteAllText($tokenPath,$token,[Text.UTF8Encoding]::new($false))
}
$env:ACP_ADMIN_TOKEN = (Get-Content $tokenPath -Raw).Trim()
if ($env:ACP_ADMIN_TOKEN.Length -lt 32) { throw "Invalid saved bootstrap credential. Preserve the database and investigate; do not overwrite it." }
$dbPath = Join-Path $DataDir "actvern.sqlite3"
# Deliberately use local SQLite; do not inherit a shared/remote database URL.
$env:ACP_DATABASE_URL = "sqlite:///" + $dbPath.Replace("\","/")
if (Test-Path $dbPath) {
    $env:ACP_BACKUP_SOURCE = $dbPath
    $currentRevision = (& $python -c "import os, sqlite3; c=sqlite3.connect(os.environ['ACP_BACKUP_SOURCE']); row=c.execute('SELECT version_num FROM alembic_version').fetchone() if c.execute('SELECT 1 FROM sqlite_master WHERE name=?', ('alembic_version',)).fetchone() else None; print(row[0] if row else 'unversioned'); c.close()").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Cannot verify existing database version; migration stopped." }
    $targetRevision = (& $python -c "from alembic.config import Config; from alembic.script import ScriptDirectory; print(ScriptDirectory.from_config(Config('alembic.ini')).get_current_head())").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Cannot determine migration target." }
    if ($currentRevision -ne $targetRevision) {
        $backupDir = Join-Path $DataDir "backups"
        $stamp = [DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss-fffffff")
        $backupPath = Join-Path $backupDir "before-migration-$stamp.sqlite3"
        Invoke-Checked $python @("scripts/backup_local.py","--source",$dbPath,"--destination",$backupPath)
    }
    Remove-Item Env:\ACP_BACKUP_SOURCE -ErrorAction SilentlyContinue
}
Invoke-Checked $python @("-m","alembic","upgrade","head")

if ($PrepareOnly) { Write-Host "Actvern preparation complete. Local database and credential are ready."; return }
$url = "http://127.0.0.1:$Port"
Write-Host ""
Write-Host "Actvern Local: $url"
Write-Host "Data: $DataDir"
Write-Host "Bootstrap credential (keep local; paste into your dashboard):"
Write-Host $env:ACP_ADMIN_TOKEN
Write-Host "Press Ctrl+C to stop. Nothing is exposed outside your device."
$browserJob = $null
try {
    if (-not $NoBrowser) {
        $browserJob = Start-Job -ArgumentList $url -ScriptBlock {
            param($serverUrl)
            for ($attempt=0; $attempt -lt 120; $attempt++) {
                try {
                    $response = Invoke-RestMethod "$serverUrl/health" -TimeoutSec 1
                    if ($response.status -eq "ok") { Start-Process $serverUrl; return }
                } catch {}
                Start-Sleep -Milliseconds 500
            }
        }
    }
Invoke-Checked $python @("-m", "uvicorn", "app.main:from_environment", "--factory", "--host", "127.0.0.1", "--port", "$Port")

} finally { if ($browserJob) { Stop-Job $browserJob -ErrorAction SilentlyContinue; Remove-Job $browserJob -Force -ErrorAction SilentlyContinue } }
} finally { $launchLock.Dispose() }
