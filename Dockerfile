# Nachtloop / Loop — single image for Coolify (UI build + API + ffmpeg)
# Build: docker build -t nachtloop .
# Run:   docker run --env-file .env -p 8787:8787 -v nachtloop_runs:/app/runs nachtloop

FROM node:22-bookworm AS web
# Mirror repo layout: /src/web + /src/config (Vite alias @loop/wizard.json)
WORKDIR /src/web
COPY web/package.json web/package-lock.json* ./
RUN npm ci
COPY web/ ./
COPY config /src/config
# Same-origin /api when served from the API container
ENV VITE_API_BASE=
RUN npm run build

FROM python:3.12-bookworm AS app
RUN apt-get update \
  && apt-get install -y --no-install-recommends ffmpeg \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY pipeline ./pipeline
COPY migrations ./migrations
COPY themes ./themes
COPY config ./config
RUN pip install --no-cache-dir -e .

COPY --from=web /src/web/dist ./web/dist

ENV LOOP_HOST=0.0.0.0 \
    LOOP_API_PORT=8787 \
    LOOP_WEB_DIST=/app/web/dist \
    LOOP_DB_MIGRATE_ON_START=1 \
    PYTHONUNBUFFERED=1

RUN mkdir -p /app/runs /app/cache
VOLUME ["/app/runs", "/app/cache"]

EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3)"

CMD ["loop-api"]
