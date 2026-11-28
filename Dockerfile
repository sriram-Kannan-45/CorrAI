# Multi-stage Dockerfile: builds React UI and serves FastAPI + UI via correlateiq serve

FROM node:20-alpine AS web-builder
WORKDIR /app/web
COPY web/package.json web/package-lock.json* ./
RUN npm install
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CORRELATEIQ_DATA_DIR=/app/data \
    CORRELATEIQ_WEB_DIST=/app/web/dist

COPY pyproject.toml config.default.yaml ./
COPY correlateiq ./correlateiq
COPY api ./api
COPY fixtures ./fixtures
COPY --from=web-builder /app/web/dist ./web/dist

RUN pip install --no-cache-dir -e ".[api]" && mkdir -p /app/data

EXPOSE 8000
CMD ["correlateiq", "serve", "--host", "0.0.0.0", "--port", "8000"]
