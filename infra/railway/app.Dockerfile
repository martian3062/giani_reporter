# Giani Reels app for Railway: FastAPI + the built dashboard in ONE service,
# so there is one small container to pay for. Build context: repository root.

FROM node:22-alpine AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
ENV VITE_API_URL=/api
RUN npm run build

FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    NEWSROOM_DATA_DIR=/data \
    NEWSROOM_ASSETS_DIR=/data/media \
    NEWSROOM_DATABASE_PATH=/data/newsroom.sqlite3 \
    NEWSROOM_WEB_DIST=/opt/web \
    PORT=8000

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin newsroom
WORKDIR /opt/newsroom-api
COPY apps/api/pyproject.toml apps/api/README.md ./
COPY apps/api/src/ ./src/
RUN python -m pip install .
COPY --from=web /web/dist /opt/web
RUN mkdir -p /data/media && chown -R newsroom:newsroom /data /opt/web

USER newsroom
EXPOSE 8000
# One worker keeps memory (and the Railway bill) small; the work is I/O-bound.
CMD ["sh", "-c", "uvicorn newsroom_api.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
