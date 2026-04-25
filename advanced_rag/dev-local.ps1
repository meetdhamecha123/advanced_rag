# =============================================================================
# dev-local.ps1 — Run the Advanced RAG stack LOCALLY (Python venv, no Docker rebuild)
#
# Architecture:
#   Qdrant   → Docker container  (tiny image, ~60 MB, no rebuild ever)
#   Backend  → Local Python venv (uvicorn --reload, instant code changes)
#   Frontend → run `npm run dev` separately in /frontend
#
# Why Qdrant in Docker?
#   Local Qdrant file mode supports ONLY ONE process at a time.
#   uvicorn --reload runs 2 processes (watcher + worker) → file-lock error.
#   The Qdrant Docker container has no such limit and is a 60 MB one-time pull.
#
# Usage:
#   .\dev-local.ps1           → Start Qdrant + backend (uses existing venv)
#   .\dev-local.ps1 -Setup    → Force reinstall packages (after requirements change)
#   .\dev-local.ps1 -Full     → Start Qdrant + backend + frontend
#   .\dev-local.ps1 -Stop     → Stop everything including Qdrant container
# =============================================================================

param(
    [switch]$Setup,   # Force reinstall pip packages
    [switch]$Full,    # Also start React frontend
    [switch]$Stop     # Kill running dev processes + stop Qdrant
)

$ErrorActionPreference = "Stop"

# ── Paths ────────────────────────────────────────────────────────────────────
$ROOT      = $PSScriptRoot
$VENV      = Join-Path $ROOT ".venv"
$PYTHON    = Join-Path $VENV "Scripts\python.exe"
$PIP       = Join-Path $VENV "Scripts\pip.exe"
$UVICORN   = Join-Path $VENV "Scripts\uvicorn.exe"
$REQ_FILE  = Join-Path $ROOT "requirements.local.txt"
$ENV_FILE  = Join-Path $ROOT ".env"
$ENV_LOCAL = Join-Path $ROOT ".env.local"
$STORAGE   = Join-Path $ROOT "storage"
$FRONTEND  = Join-Path $ROOT "frontend"

# ── Stop mode ─────────────────────────────────────────────────────────────────
if ($Stop) {
    Write-Host "⬇️  Stopping local dev processes..." -ForegroundColor Yellow
    Get-Process -Name "uvicorn" -ErrorAction SilentlyContinue | Stop-Process -Force
    # Stop Qdrant container (but leave it removable later)
    docker compose stop qdrant 2>$null
    Write-Host "✅ Stopped." -ForegroundColor Green
    exit 0
}

# ─────────────────────────────────────────────────────────────────────────────
# STEP 1 — Start Qdrant Docker container (lightweight, no rebuild ever)
# ─────────────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "🔷 Starting Qdrant Docker container..." -ForegroundColor Cyan
Write-Host "   (First time: ~60 MB image pull. After that: instant start)" -ForegroundColor DarkGray

# Start only the qdrant service, not rag-api or frontend
docker compose up -d qdrant

# Wait for Qdrant to be ready (health check)
Write-Host "   Waiting for Qdrant to be ready..." -ForegroundColor DarkGray
$maxWait = 20
$waited  = 0
do {
    Start-Sleep -Seconds 1
    $waited++
    try {
        $resp = Invoke-WebRequest -Uri "http://localhost:6333/health" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -eq 200) { break }
    } catch { }
} while ($waited -lt $maxWait)

if ($waited -ge $maxWait) {
    Write-Host "⚠️  Qdrant didn't respond in ${maxWait}s — continuing anyway..." -ForegroundColor Yellow
} else {
    Write-Host "✅ Qdrant ready at http://localhost:6333/dashboard" -ForegroundColor Green
}

# ── Force Qdrant HTTP mode so uvicorn --reload (2 processes) doesn't hit file lock
[System.Environment]::SetEnvironmentVariable("QDRANT_HOST", "localhost", "Process")
Write-Host "   🔗 QDRANT_HOST=localhost (HTTP mode, avoids file-lock with --reload)" -ForegroundColor DarkGray

# ─────────────────────────────────────────────────────────────────────────────
# STEP 2 — Create venv (only first time)
# ─────────────────────────────────────────────────────────────────────────────
if (-not (Test-Path $PYTHON)) {
    Write-Host ""
    Write-Host "📦 Creating Python virtual environment at .venv\ ..." -ForegroundColor Cyan
    python -m venv $VENV
    Write-Host "✅ Venv created." -ForegroundColor Green
    $Setup = $true
} else {
    Write-Host "✅ Venv exists at .venv\" -ForegroundColor Green
}

# ─────────────────────────────────────────────────────────────────────────────
# STEP 2 — Install packages (only when -Setup or first time)
# ─────────────────────────────────────────────────────────────────────────────
if ($Setup) {
    Write-Host ""
    Write-Host "📥 Installing packages from requirements.local.txt ..." -ForegroundColor Cyan
    Write-Host "   ℹ️  Installing CPU-only PyTorch first (saves ~1.8 GB vs CUDA build)..." -ForegroundColor Yellow

    # Install CPU torch separately to avoid downloading CUDA wheels
    & $PIP install torch --index-url https://download.pytorch.org/whl/cpu --quiet

    Write-Host "   ℹ️  Installing remaining packages..." -ForegroundColor Yellow
    & $PIP install -r $REQ_FILE --quiet

    Write-Host "✅ All packages installed into .venv\" -ForegroundColor Green
    Write-Host "   💡 Next time, run without -Setup — packages are cached!" -ForegroundColor Yellow
} else {
    Write-Host "✅ Using cached packages in .venv\  (run with -Setup to reinstall)" -ForegroundColor Green
}

# ─────────────────────────────────────────────────────────────────────────────
# STEP 3 — Create local storage folders
# ─────────────────────────────────────────────────────────────────────────────
$folders = @(
    "$STORAGE\uploads",
    "$STORAGE\qdrant_data",
    "$STORAGE\page_index",
    "$STORAGE\cache",
    "$STORAGE\hf_cache"
)

foreach ($f in $folders) {
    if (-not (Test-Path $f)) {
        New-Item -ItemType Directory -Path $f -Force | Out-Null
        Write-Host "📁 Created: $f" -ForegroundColor DarkGray
    }
}

Write-Host "✅ Storage folders ready at storage\" -ForegroundColor Green

# ─────────────────────────────────────────────────────────────────────────────
# STEP 4 — Load .env.local
# ─────────────────────────────────────────────────────────────────────────────
if (-not (Test-Path $ENV_LOCAL)) {
    Write-Host ""
    Write-Host "⚠️  .env.local not found! Copying from .env as base..." -ForegroundColor Yellow
    Copy-Item (Join-Path $ROOT ".env") $ENV_LOCAL
    Write-Host "   Edit .env.local and set QDRANT_HOST= (empty) for local file mode." -ForegroundColor Yellow
}

# Load .env.local into current process environment
Write-Host ""
Write-Host "⚙️  Loading .env.local ..." -ForegroundColor Cyan
Get-Content $ENV_LOCAL | ForEach-Object {
    if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
        $key   = $Matches[1].Trim()
        $value = $Matches[2].Trim().Trim('"')
        [System.Environment]::SetEnvironmentVariable($key, $value, "Process")
    }
}

# Ensure HuggingFace models are cached in local storage (not AppData)
$env:HF_HOME       = "$STORAGE\hf_cache"
$env:TRANSFORMERS_CACHE = "$STORAGE\hf_cache"

Write-Host "✅ Environment loaded." -ForegroundColor Green

# ─────────────────────────────────────────────────────────────────────────────
# STEP 5 — Start FastAPI backend
# ─────────────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor DarkGray
Write-Host "🚀 Starting FastAPI backend (uvicorn --reload)..." -ForegroundColor Cyan
Write-Host "   URL:      http://localhost:8000" -ForegroundColor Green
Write-Host "   API Docs: http://localhost:8000/docs" -ForegroundColor Green
Write-Host "   Mode:     LOCAL (no Docker, Qdrant in-process file mode)" -ForegroundColor Yellow
Write-Host "   Reload:   Save any .py file → auto-restarts in ~1s" -ForegroundColor Yellow
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor DarkGray
Write-Host ""

# ─────────────────────────────────────────────────────────────────────────────
# STEP 6 — (Optional) Start React frontend in a parallel process
# ─────────────────────────────────────────────────────────────────────────────
if ($Full) {
    Write-Host "🌐 Starting React frontend (npm run dev) in background..." -ForegroundColor Cyan
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$FRONTEND'; npm run dev" -WindowStyle Normal
    Write-Host "   Frontend: http://localhost:5173" -ForegroundColor Green
    Write-Host ""
}

# Run uvicorn in THIS window so logs stream directly
Set-Location $ROOT
& $UVICORN app.main:app `
    --host 127.0.0.1 `
    --port 8000 `
    --reload `
    --reload-dir app `
    --log-level info
