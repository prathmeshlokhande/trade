# AI ALGO TRADING PRO — Windows PowerShell Setup Script
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "=== AI ALGO TRADING PRO: Windows Setup ===" -ForegroundColor Cyan

if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment (.venv)..." -ForegroundColor Yellow
    python -m venv .venv
} else {
    Write-Host "Existing .venv detected." -ForegroundColor Green
}

Write-Host "Installing Python dependencies inside .venv..." -ForegroundColor Yellow
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\pip.exe" install -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example (LIVE_TRADING_ENABLED=false)." -ForegroundColor Green
} else {
    Write-Host ".env already exists; leaving untouched." -ForegroundColor Green
}

if (-not (Test-Path "data")) { New-Item -ItemType Directory -Path "data" | Out-Null }
if (-not (Test-Path "reports")) { New-Item -ItemType Directory -Path "reports" | Out-Null }

if (Test-Path "frontend\package.json") {
    Write-Host "Installing frontend npm dependencies..." -ForegroundColor Yellow
    Push-Location frontend
    npm install
    Pop-Location
}

Write-Host "Setup complete! Run .\scripts\start_windows.ps1 to launch the app." -ForegroundColor Green
