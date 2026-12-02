# YouTube OAuth Upload (Loop)

## Warum OAuth und nicht der API-Key?

`YOUTUBE_API_KEY` reicht für **öffentliche Lesezugriffe** (`search.list`, `videos.list`).  
`videos.insert` braucht ein **Nutzerkonto** mit Scope:

`https://www.googleapis.com/auth/youtube.upload`

Env:

- `YOUTUBE_OAUTH_CLIENT_ID`
- `YOUTUBE_OAUTH_CLIENT_SECRET`
- optional `YOUTUBE_OAUTH_REDIRECT_URI` (Default: `http://127.0.0.1:4317/api/youtube/oauth/callback`)

## Endpunkte

| Methode | Pfad | Zweck |
|---------|------|--------|
| GET | `/api/youtube/oauth/status` | configured / authorized / setup_help |
| GET | `/api/youtube/oauth/start` | Auth-URL (Consent) |
| GET | `/api/youtube/oauth/callback` | Code → Tokens |
| POST | `/api/youtube/oauth/disconnect` | Refresh-Token löschen |
| POST | `/api/runs/{id}/youtube/publish` | Async Job → `videos.insert` |

Publish-Job pollbar über `GET /api/jobs/{id}`. Ergebnis enthält `youtube.url` / `video_id`.

## Quota

Siehe README-Abschnitt „YouTube OAuth Upload“. Kurz:

- Search-Tageslimit ≠ Upload-Kontingent (eigene Buckets).
- Upload-Default oft ~100 `videos.insert`/Tag — Cloud-Console prüfen.
- Recherche-API-Key und OAuth-Client können dasselbe GCP-Projekt nutzen; Quotas bleiben methodenbezogen.
