# Nachtloop auf Coolify (+ GitHub)

Ein Container: UI (Vite-Build) + FastAPI + ffmpeg. Postgres = **Coolify managed DB** (nicht im Compose).

## 1. GitHub

1. Neues Repo anlegen (z. B. `nachtloop` oder `loop`), **ohne** README überschreiben.
2. Lokal Remote setzen und pushen:

```bash
git remote add github https://github.com/<org-oder-user>/nachtloop.git
git push -u github main
```

Origin (Cursor) kann parallel bleiben. Coolify zieht von GitHub.

### Public Repo — aufpassen

- `.env`, OAuth-Token-Caches und Media sind gitignored — **nie** `git add -f .env`.
- Secrets **nur** in Coolify Env (oder lokal `.env`), nicht in Issues/PRs/Screenshots.
- Compose enthält **keinen** Postgres-Service. Passwörter nur an der managed DB / in `DATABASE_URL`.
- Higgsfield auf dem Server: MCP-Inbox von Cursor greift dort nicht; HTTP-Key oder Bearer nur als Env.

## 2. Coolify

1. **New Resource** → Docker Compose (dieses Repo).
2. Compose-Datei: `docker-compose.yml` (nur Service **`app`**). **Kein** Compose-Postgres in Coolify.
3. Separat: Coolify **managed Postgres** anlegen (oder bestehende Instanz).
4. Domain auf Service **`app`**, Port **8787**, HTTPS.
5. Env setzen (Coolify → Environment):

| Variable | Beispiel / Hinweis |
|----------|--------------------|
| `LOOP_PUBLIC_URL` | `https://nachtloop.dein-domain.de` |
| `LOOP_CORS_ORIGINS` | dieselbe URL (kommagetrennt, falls mehrere) |
| `DATABASE_URL` | **Pflicht** — Coolify-interne URL der managed Postgres (nicht `@postgres` aus Compose) |
| `YOUTUBE_API_KEY` | Recherche |
| `YOUTUBE_OAUTH_CLIENT_ID` / `_SECRET` | Upload |
| `YOUTUBE_OAUTH_REDIRECT_URI` | `https://nachtloop.dein-domain.de/api/youtube/oauth/callback` |
| `OPENROUTER_API_KEY` | Looks / Prompts |
| `HIGGSFIELD_*` | je nach MCP/HTTP-Setup |
| `SLEEP_VIDEO_FULL_MINUTES` | Default `180` |

6. Volumes `loop_runs` und `loop_cache` bleiben persistent (Medien + OAuth-Tokens). Kein `loop_pg_data` im Coolify-Compose.
7. Deploy. Health: `GET /api/health`.

## 3. Google OAuth

In Google Cloud → OAuth-Client (Web) Redirect hinzufügen:

`https://<deine-domain>/api/youtube/oauth/callback`

Gleicher Wert in `YOUTUBE_OAUTH_REDIRECT_URI`.

## 4. Lokal mit optionalem Postgres

App-only (DB extern / schon laufend), `DATABASE_URL` in `.env` setzen:

```bash
cp .env.example .env   # Keys + DATABASE_URL eintragen
docker compose up -d --build
# App: http://127.0.0.1:8787
```

Lokal Compose-Postgres (nicht Coolify):

```bash
docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d --build
# Default-DATABASE_URL: postgresql://loop:loop@postgres:5432/loop
```

Host-Port für psql/Debug:

```bash
# Host-Port publishen (Default 5432), dann DATABASE_URL=@127.0.0.1:5432/…
docker compose -f docker-compose.yml -f docker-compose.postgres.yml \
  -f docker-compose.postgres-publish.yml up -d
# Anderer Host-Port: POSTGRES_PUBLISH_PORT=5433 …
```

## 5. Hinweise

- ffmpeg steckt im Image — Langvideo braucht CPU/RAM; Coolify-Host nicht zu knapp wählen.
- `runs/` wächst (GB pro Video). Volume + Disk-Quota beobachten.
- Higgsfield MCP über Cursor-Inbox funktioniert auf dem Server nicht wie lokal; für Server eher `HIGGSFIELD_ALLOW_HTTP=1` + API-Key oder MCP-Bearer setzen.
