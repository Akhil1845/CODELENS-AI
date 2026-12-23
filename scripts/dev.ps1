Write-Host "Starting CodeLens AI local development servers..." -ForegroundColor Cyan
$env:PYTHONPATH = (Get-Location).Path

$backend = Start-Process -FilePath ".\.venv\Scripts\python.exe" -ArgumentList "-m", "uvicorn", "backend.app.main:app", "--reload", "--port", "8000" -PassThru
$frontend = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory "frontend" -PassThru

Write-Host "Backend PID: $($backend.Id) -> http://localhost:8000/docs"
Write-Host "Frontend PID: $($frontend.Id) -> http://localhost:5173"
Write-Host "Press Enter to stop both processes..."
Read-Host | Out-Null

Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
Stop-Process -Id $frontend.Id -ErrorAction SilentlyContinue
