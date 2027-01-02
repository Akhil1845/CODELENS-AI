param(
    [string]$BackupDir = $(if ($env:BACKUP_DIR) { $env:BACKUP_DIR } else { ".\backups\postgres" }),
    [int]$RetentionDays = $(if ($env:BACKUP_RETENTION_DAYS) { [int]$env:BACKUP_RETENTION_DAYS } else { 14 }),
    [string]$DatabaseName = $(if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "codelens" }),
    [string]$PostgresUser = $(if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "codelens" }),
    [string]$ComposeService = "postgres"
)

$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $BackupDir "codelens_${DatabaseName}_${timestamp}.dump"

Write-Host "Creating PostgreSQL backup for '$DatabaseName' -> $outFile" -ForegroundColor Cyan
cmd /c "docker compose exec -T $ComposeService pg_dump -U $PostgresUser -d $DatabaseName -Fc > `"$outFile`""
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $outFile) -or (Get-Item $outFile).Length -eq 0) {
    throw "PostgreSQL backup failed for database '$DatabaseName'."
}

if ($RetentionDays -gt 0) {
    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    Get-ChildItem -Path $BackupDir -Filter "codelens_${DatabaseName}_*.dump" |
        Where-Object { $_.LastWriteTime -lt $cutoff } |
        ForEach-Object {
            Write-Host "Pruning expired backup: $($_.FullName)" -ForegroundColor Yellow
            Remove-Item -Force $_.FullName
        }
}

Write-Host "Backup completed: $outFile ($((Get-Item $outFile).Length) bytes)" -ForegroundColor Green
