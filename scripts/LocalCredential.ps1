# Windows DPAPI (current user) credential helpers. No plaintext file is created.
function Assert-ActvernToken {
    param([string]$Token)
    if ($Token -cnotmatch '^[A-Za-z0-9_-]{32,128}$') {
        throw "Invalid bootstrap credential. Preserve the database and investigate."
    }
}

function Read-ActvernProtectedCredential {
    param([string]$Path)
    if ($env:OS -ne "Windows_NT") { throw "Windows DPAPI is required." }
    try {
        $secure = ConvertTo-SecureString -String (Get-Content -LiteralPath $Path -Raw).Trim() -ErrorAction Stop
        $token = [Net.NetworkCredential]::new("", $secure).Password
        Assert-ActvernToken $token
        return $token
    } catch { throw "Cannot decrypt the saved Actvern credential as the current Windows user. Do not overwrite it." }
}

function Initialize-ActvernCredential {
    param([string]$DataDir, [string]$Python)
    if ($env:OS -ne "Windows_NT") { throw "Windows DPAPI is required." }
    $protected = Join-Path $DataDir "bootstrap.dpapi"
    $legacy = Join-Path $DataDir "bootstrap.token"
    $database = Join-Path $DataDir "actvern.sqlite3"

    if (Test-Path -LiteralPath $protected) {
        $token = Read-ActvernProtectedCredential $protected
    } else {
        if (Test-Path -LiteralPath $legacy) {
            $token = (Get-Content -LiteralPath $legacy -Raw).Trim()
            Assert-ActvernToken $token
        } elseif (Test-Path -LiteralPath $database) {
            throw "Existing database has no bootstrap credential. Restore the saved credential; nothing was replaced."
        } else {
            $token = (& $Python -c "import secrets; print(secrets.token_urlsafe(32))").Trim()
            if ($LASTEXITCODE -ne 0) { throw "Could not generate a local credential." }
            Assert-ActvernToken $token
        }
        $secure = ConvertTo-SecureString -String $token -AsPlainText -Force
        $encrypted = ConvertFrom-SecureString -SecureString $secure -ErrorAction Stop
        $temp = Join-Path $DataDir ("bootstrap-" + [Guid]::NewGuid().ToString("N") + ".tmp")
        try {
            [IO.File]::WriteAllText($temp, $encrypted, [Text.UTF8Encoding]::new($false))
            if ((Read-ActvernProtectedCredential $temp) -cne $token) { throw "Credential encryption verification failed." }
            # Atomic no-overwrite move; any pre-existing protected file is left intact.
            [IO.File]::Move($temp, $protected)
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
        }
    }

    # Finish interrupted legacy migration only if the two credentials match.
    # Never delete the only copy or a conflicting plaintext credential.
    if (Test-Path -LiteralPath $legacy) {
        $old = (Get-Content -LiteralPath $legacy -Raw).Trim()
        if ($old -cne $token) { throw "Conflicting legacy and protected bootstrap credentials. No files were replaced." }
        Remove-Item -LiteralPath $legacy -Force
    }
    return $token
}
