# Lanceur PowerShell pour Chroniques — MJ IA Local
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "Vérification d'Ollama..." -ForegroundColor Cyan
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
    Write-Host "Ollama est actif." -ForegroundColor Green
} catch {
    Write-Host "Démarrage d'Ollama en arrière-plan..." -ForegroundColor Yellow
    Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Environnement .venv introuvable. Exécutez : python -m venv --system-site-packages .venv && .\.venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

# Ouvrir automatiquement la Table PC dans le navigateur après 2 secondes
Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process "http://localhost:8000"
} | Out-Null

& $py "run_server.py"
