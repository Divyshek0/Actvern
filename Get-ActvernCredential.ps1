param([string]$DataDir = (Join-Path $env:LOCALAPPDATA "Actvern"))
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "scripts\LocalCredential.ps1")
$path = Join-Path $DataDir "bootstrap.dpapi"
if (-not (Test-Path -LiteralPath $path)) {
    throw "No protected credential. Run Start-Actvern.ps1 first."
}
# Explicit operator-requested reveal only. Do not redirect this output to logs.
Read-ActvernProtectedCredential $path
