# ── Stage 1: Builder — installs all Python dependencies ──────────────────────
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build tools for compiled packages (torch, etc.)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# ── Stage 2: Runtime — lean final image ──────────────────────────────────────
FROM python:3.11-slim AS runtime

WORKDIR /app

# Install only runtime system deps
# - tesseract-ocr: for scanned/image PDF OCR
# - tesseract-ocr-all: all language packs (100+ languages)
# - poppler-utils: PDF utilities used by some loaders
# - libgl1: OpenCV dependency
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-all \
    poppler-utils \
    libgl1 \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder stage
COPY --from=builder /usr/local/lib/python3.11 /usr/local/lib/python3.11
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application code
COPY . .

# Create storage directories (volumes will overlay these at runtime)
RUN mkdir -p \
    storage/uploads \
    storage/qdrant_data \
    storage/page_index \
    storage/cache

# Non-root user for security
RUN useradd -m -u 1000 raguser && \
    chown -R raguser:raguser /app
USER raguser

# Expose API port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

# Start server
# --workers 1: required for local Qdrant file lock + SQLite
# Use Docker Qdrant service for multi-worker setups
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
