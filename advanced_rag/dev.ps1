# dev.ps1 — Start the full dev stack with one command
# ─────────────────────────────────────────────────────
# Backend (Docker):  http://localhost:8000
# API Docs:          http://localhost:8000/docs
# Qdrant:            http://localhost:6333/dashboard
# Frontend (local):  run `npm run dev` separately in /frontend
#
# Usage:
#   .\dev.ps1          → Start stack (no rebuild; uses cached code bind mount)
#   .\dev.ps1 -Build   → Rebuild image first (only needed when requirements.txt changes)
#   .\dev.ps1 -Logs    → Follow API logs after starting
#   .\dev.ps1 -Down    → Stop all containers

param(
    [switch]$Build,    # rebuild image (only needed when requirements.txt changes)
    [switch]$Logs,     # follow logs after start
    [switch]$Down      # stop everything
)

$COMPOSE_FILES = "-f docker-compose.yml -f docker-compose.dev.yml"

if ($Down) {
    Write-Host "⬇️  Stopping all containers..." -ForegroundColor Yellow
    Invoke-Expression "docker compose $COMPOSE_FILES down"
    exit 0
}

# Enable BuildKit for faster builds with caching
$env:DOCKER_BUILDKIT = "1"
$env:COMPOSE_DOCKER_CLI_BUILD = "1"

if ($Build) {
    Write-Host "🔨 Building backend image (with cache)..." -ForegroundColor Cyan
    Write-Host "   ✅ apt packages: cached on disk — no re-download" -ForegroundColor Green
    Write-Host "   ✅ pip packages: cached on disk — no re-download unless requirements.txt changed" -ForegroundColor Green
    Invoke-Expression "docker compose $COMPOSE_FILES build rag-api"
}

Write-Host ""
Write-Host "🚀 Starting dev stack..." -ForegroundColor Cyan
Invoke-Expression "docker compose $COMPOSE_FILES up -d"

Write-Host ""
Write-Host "✅ Backend running at: http://localhost:8000" -ForegroundColor Green
Write-Host "📚 API Docs:           http://localhost:8000/docs" -ForegroundColor Green
Write-Host "🗄️  Qdrant Dashboard:  http://localhost:6333/dashboard" -ForegroundColor Green
Write-Host ""
Write-Host "💡 Code changes: Just save your .py file — uvicorn auto-reloads in ~1s (no rebuild!)" -ForegroundColor Yellow
Write-Host "💡 Frontend: cd frontend && npm run dev" -ForegroundColor Yellow
Write-Host ""

if ($Logs) {
    Write-Host "📋 Following logs (Ctrl+C to exit)..." -ForegroundColor Gray
    Invoke-Expression "docker compose $COMPOSE_FILES logs -f rag-api"
}
