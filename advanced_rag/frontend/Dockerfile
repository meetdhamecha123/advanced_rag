# =============================================================================
# Frontend Dockerfile — Multi-stage: Node build → nginx serve
# =============================================================================
#
# Stage 1 (builder): Installs deps and runs `vite build`
# Stage 2 (runtime): Minimal nginx alpine serving the static dist/
#
# Build arg VITE_API_BASE_URL lets you inject the backend API URL at build time.
# In Docker Compose it points to the internal service name (e.g. http://rag-api:8000/api/v1)
# For local nginx proxy, set it to /api/v1 and let nginx proxy_pass to rag-api.
# =============================================================================

# ── Stage 1: Builder ──────────────────────────────────────────────────────────
FROM node:20-alpine AS builder

WORKDIR /app

# Accept API base URL at build time (nginx proxy default)
ARG VITE_API_BASE_URL=/api/v1
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL

# Install dependencies (leverage Docker layer cache)
COPY package.json package-lock.json* ./
RUN npm ci --frozen-lockfile

# Copy source and build
COPY . .
RUN npm run build

# ── Stage 2: Runtime (nginx) ──────────────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime

# Remove default nginx config
RUN rm /etc/nginx/conf.d/default.conf

# Custom nginx config — SPA routing + API proxy
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy built assets from builder stage
COPY --from=builder /app/dist /usr/share/nginx/html

# Non-root (nginx runs on port 80 but we remap in compose)
EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://localhost/health || exit 1

CMD ["nginx", "-g", "daemon off;"]
