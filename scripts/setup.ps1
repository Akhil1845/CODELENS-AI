Write-Host "Setting up CodeLens AI on Windows..." -ForegroundColor Cyan

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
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
