# syntax=docker/dockerfile:1
# ── Stage 1: Builder — installs all Python dependencies ──────────────────────
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build tools — cached on disk by BuildKit so no re-download on rebuild
# (only re-runs if the RUN line itself changes)
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy ONLY requirements.txt first so this layer is cached until deps change.
# If requirements.txt hasn't changed, pip install is skipped entirely.
COPY requirements.txt .

# pip install — cached by BuildKit. Only re-runs when requirements.txt changes.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip && \
    pip install -r requirements.txt

# ── Stage 2: Runtime — lean final image ──────────────────────────────────────
FROM python:3.11-slim AS runtime

WORKDIR /app

# Runtime system deps (tesseract, poppler, etc.) — cached by BuildKit.
# Only re-runs if this RUN block changes, not on every code change.
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-hin \
    tesseract-ocr-guj \
    poppler-utils \
    libgl1 \
    libglib2.0-0 \
    libmagic1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder
COPY --from=builder /usr/local/lib/python3.11 /usr/local/lib/python3.11
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application code (this is the ONLY step that re-runs on code changes)
COPY . .

# Create storage directories (Docker volumes overlay these at runtime)
RUN mkdir -p \
    storage/uploads \
    storage/qdrant_data \
    storage/page_index \
    storage/cache \
    storage/hf_cache

# Non-root user for security
RUN useradd -m -u 1000 raguser && \
    chown -R raguser:raguser /app
USER raguser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

# Use WORKERS env var (set in docker-compose.yml) — defaults to 1 if unset
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS:-1}"]
