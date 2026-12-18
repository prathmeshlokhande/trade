# AI ALGO TRADING PRO — Automated SQLite Backup Script
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Source = Join-Path $Root "data\ai_algo_trading.db"
$BackupDir = Join-Path $Root "backups"

if (-not (Test-Path $Source)) {
    Write-Error "Database file not found at $Source"
    exit 1
}

if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir | Out-Null
}

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$Dest = Join-Path $BackupDir "ai_algo_trading_$Timestamp.db"
Copy-Item -Path $Source -Destination $Dest -Force

Write-Host "Backup created: $Dest" -ForegroundColor Green
