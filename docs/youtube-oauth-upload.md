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

## 403 access_denied / „Überprüfung nicht abgeschlossen“

Die OAuth-App (z. B. „kawai-labs-website“) steht oft auf **Testing**. Dann dürfen nur **Testnutzer** den Consent sehen.

1. [Google Cloud Console](https://console.cloud.google.com/) → APIs & Services → **OAuth consent screen**
2. **Test users** → Add users → deine Google-Adresse → Save
3. Erneut in Loop „Mit YouTube verbinden“ (ggf. Inkognito / anderer Account vermeiden)

Production freischalten ist optional und kann eine Google-Verifizierung brauchen.

## Quota

Siehe README-Abschnitt „YouTube OAuth Upload“. Kurz:

- Search-Tageslimit ≠ Upload-Kontingent (eigene Buckets).
- Upload-Default oft ~100 `videos.insert`/Tag — Cloud-Console prüfen.
- Recherche-API-Key und OAuth-Client können dasselbe GCP-Projekt nutzen; Quotas bleiben methodenbezogen.
