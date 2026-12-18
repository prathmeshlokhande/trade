# AI ALGO TRADING PRO — Windows Startup Script
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Error "Virtual environment not found. Run .\scripts\setup_windows.ps1 first."
    exit 1
}

Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 (PAPER TRADING / SIMULATED DATA)..." -ForegroundColor Cyan
$backend = Start-Process -FilePath "$Root\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory $Root -PassThru

Write-Host "Starting Vite React dashboard on http://127.0.0.1:5173..." -ForegroundColor Cyan
$frontend = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" `
    -WorkingDirectory "$Root\frontend" -PassThru

Write-Host "Backend PID: $($backend.Id) | Frontend PID: $($frontend.Id)" -ForegroundColor Green
Write-Host "Open http://127.0.0.1:5173 in your browser. Press Ctrl+C to exit this launcher." -ForegroundColor Yellow
