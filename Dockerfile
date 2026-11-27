# One image, one port: the React app is built here and served by the FastAPI backend on :8000.

# ---- 1. Build the frontend ----
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# No VITE_API_URL: the built app calls the API on its own origin.
RUN npm run build

# ---- 2. Backend + built frontend ----
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/app ./app
COPY --from=web /web/dist ./static

# The SQLite file is created here on first start (mounted as a volume in docker-compose.yml).
ENV DB_PATH=/app/data/app.db \
    STATIC_DIR=/app/static
RUN mkdir -p /app/data

# PORT is set by hosts like Render; docker compose leaves it unset, so 8000.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.getenv('PORT', '8000'), timeout=4)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
