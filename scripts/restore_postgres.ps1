param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$DatabaseName = $(if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "codelens" }),
    [string]$PostgresUser = $(if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "codelens" }),
    [string]$ComposeService = "postgres"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BackupFile)) {
    throw "Backup file not found: $BackupFile"
}

Write-Host "Restoring '$BackupFile' into database '$DatabaseName'..." -ForegroundColor Cyan
Get-Content -Raw -Encoding Byte $BackupFile | Out-Null
cmd /c "docker compose exec -T $ComposeService pg_restore -U $PostgresUser -d $DatabaseName --clean --if-exists --no-owner --no-privileges < `"$BackupFile`""
if ($LASTEXITCODE -ne 0) {
    throw "pg_restore failed with exit code $LASTEXITCODE."
}

Write-Host "Restore completed into '$DatabaseName'." -ForegroundColor Green
