FROM node:24-bookworm-slim AS web
WORKDIR /src/apps/web
COPY apps/web/package*.json ./
RUN npm ci
COPY apps/web/ ./
COPY packages/contracts/fixtures /src/packages/contracts/fixtures
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.12.18 AS uv
FROM python:3.12-slim AS runtime
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv
COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/
RUN uv sync --project apps/api --frozen --no-dev
COPY apps/api/app apps/api/app
COPY scripts scripts
COPY data data
RUN python -m scripts.seed_demo
COPY --from=web /src/apps/web/dist apps/web/dist
RUN useradd --system --create-home --home-dir /home/copilot copilot && chown -R copilot:copilot /srv
USER copilot
ENV PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 CMD ["apps/api/.venv/bin/python", "-c", "import os, urllib.request; port = os.getenv('PORT', '8080'); urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz', timeout=2)"]
CMD ["sh", "-c", "exec apps/api/.venv/bin/uvicorn apps.api.app.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --proxy-headers --forwarded-allow-ips=*"]
