# Lanceur PowerShell pour Chroniques — MJ IA Local
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

# Ollama ne sert qu'à la mémoire de l'histoire. Sans lui, le jeu démarre et cherche les souvenirs par mots.
Write-Host "Vérification d'Ollama (mémoire de l'histoire)..." -ForegroundColor Cyan
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
    Write-Host "Ollama est actif." -ForegroundColor Green
} catch {
    Write-Host "Démarrage d'Ollama en arrière-plan..." -ForegroundColor Yellow
    try {
        Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep -Seconds 2
    } catch {
        Write-Host "Ollama est absent : la recherche de souvenirs se fera par mots." -ForegroundColor Yellow
    }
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
