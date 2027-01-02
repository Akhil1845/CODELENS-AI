Write-Host "Setting up CodeLens AI on Windows..." -ForegroundColor Cyan

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $envLines = Get-Content ".env"
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes1 = New-Object byte[] 36
    $bytes2 = New-Object byte[] 36
    $rng.GetBytes($bytes1)
    $rng.GetBytes($bytes2)
    $devSecret = [Convert]::ToBase64String($bytes1).Replace('+', '-').Replace('/', '_').TrimEnd('=')
    $devVaultKey = [Convert]::ToBase64String($bytes2).Replace('+', '-').Replace('/', '_').TrimEnd('=')
    $envLines = $envLines | ForEach-Object {
        if ($_ -eq "SECRET_KEY=") { "SECRET_KEY=$devSecret" }
        elseif ($_ -eq "VAULT_MASTER_KEY=") { "VAULT_MASTER_KEY=$devVaultKey" }
        else { $_ }
    }
    Set-Content ".env" $envLines
    Write-Host "Created .env from .env.example with persistent dev SECRET_KEY and VAULT_MASTER_KEY"
}

if (-not (Test-Path ".venv")) {
    python -m venv .venv
    Write-Host "Created Python virtual environment .venv"
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\pip.exe install -r backend\requirements.txt
& .\.venv\Scripts\pip.exe install pytest pytest-asyncio ruff mypy

Push-Location frontend
npm install
Pop-Location

Write-Host "Setup complete. Run .\scripts\dev.ps1 to start services." -ForegroundColor Green
if (Get-Command docker -ErrorAction SilentlyContinue) {
    docker info *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Pre-pulling Docker sandbox runtime images..." -ForegroundColor Cyan
        docker pull python:3.12-slim
        docker pull node:20-alpine
        docker pull eclipse-temurin:21-jdk-alpine
        docker pull gcc:14-bookworm
    }
}
