# Loop

## Funktionsliste

- App steuert den Ablauf in sieben Schritten (UI `web/`, Port 4317; Backend `loop-api`, Port 8787); CLI teilt dieselbe Run-ID und denselben Status im Manifest (`meta/manifest.json` → `research.wizard`)
- Lange Schritte (Szenen, Seedance/Audio, Draft, Final-Loop) laufen als Hintergrund-Jobs (`POST` → `GET /api/jobs/{id}`); die UI pollt, statt Minuten-lange Requests offen zu halten (vermeidet „Failed to fetch“)
- Statusleiste oben: fehlende Zugänge/API-Keys (Higgsfield, YouTube Data API, OpenRouter, FFmpeg) mit Pflicht/Optional — ohne Key-Werte, nur gesetzt/fehlt (`GET /api/access`)
- Secrets lokal in Repo-Root `.env` (gitignore); API/CLI laden sie beim Start via `python-dotenv` (`YOUTUBE_API_KEY`, `YOUTUBE_OAUTH_CLIENT_ID`, `YOUTUBE_OAUTH_CLIENT_SECRET`, `HIGGSFIELD_API_KEY`, `OPENROUTER_API_KEY`, `DATABASE_URL`)
- **Postgres** (optional, QualiFi/Manager-Muster): lokal `docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d` oder eigener Postgres + `DATABASE_URL` in `.env`. Coolify: managed DB + `DATABASE_URL` (kein Compose-Postgres). Speichert Metadaten (Runs, Jobs, Prompts, QC, Upload-Pakete, Asset-**Pfade**) — keine Media-Blobs. Ohne URL bleibt alles dateibasiert. API spiegelt beim Start (`LOOP_DB_MIGRATE_ON_START=1`) vorhandene `runs/*/meta` → DB; manuell: `sleep-video db-migrate`
- OpenRouter (`pipeline/llm.py`, Default-Modell `openai/gpt-4o-mini`): Themen-/Look-Beispiele und Prompt-Slots — ohne Key keine festen Listen
- Schritt 1: Thema und Look eingeben (frei) plus Beispiel-Chips nur aus OpenRouter
- Schritt 2: Recherche — mit `YOUTUBE_API_KEY` über **YouTube Data API v3** (`search` + `videos.list`: Titel, Kanal, Upload, Views); bei 403 klare Fehlermeldung in Statusleiste (kein stilles HTML-Scraping); ohne Key optionaler HTML-Scrape; Produktion läuft auch ohne Recherche. Daneben ein **Google-Trends-Proxy** (0–100, kein absolutes Suchvolumen) — siehe unten.
- Schritt 3: 2–3 Szenen-/Bild-Optionen erzeugen und eine auswählen (manuelle Abnahme). Änderung invalidiert Audio-/Draft-/Final-Freigaben
- Schritt 4: Audio laden
  - **Umgebungston:** aus der Seedance-Video-Tonspur (vor der Audio-Abnahme extrahiert → `raw/sfx_clip.wav`); Fallback nur lokale Sample-Beds
  - dazu 3-Minuten-Musik-WAV (lokal/`music_gen`); Lautstärke; Ja/Nein — **Nein lässt den Schritt offen**
  - Mix-/Audio-Änderung löscht abhängige Draft-/Final-Freigaben
- Schritt 5: 30-Sekunden-Draft mit genehmigter Mischung; **Prüfvorschau spielt ≥2×** (`draft_seam_check.mp4`); **Musik-Übergang separat** (`music_seam_check.wav`); Generatoren-Zeile; Ja/Nein
- Schritt 6: **Final-Loop 1080p zuerst** aus demselben freigegebenen Draft + genehmigter Mischung
  - Modus `higgsfield_same_draft` (Originalrezept: Higgsfield finalisiert denselben Draft) oder Default `local_ffmpeg_1080p` (lokale 1080p-Kodierung)
  - Final-Loop Seam-Check (≥2×), Freigabe, **erst dann** Langvideo
- Schritt 7: Ausgabe — Thumbnail wählen; Titel/Beschreibung kopieren; Dateien **herunterladen**; optional **YouTube** (OAuth → Vorschau/Metadaten editieren → `videos.insert` + `thumbnails.set`). Standard nur 1080p Full/Final-Loop; Draft nur mit Opt-in. Ohne OAuth-Client: klarer Setup-Hinweis, kein stiller Ersatz
- Beispieldaten sind in UI/Export sichtbar markiert; Export eines Sample-Runs nur nach bewusster Testlauf-Freigabe
- Higgsfield **MCP-first** (`pipeline/higgsfield.py`): Plan-Credits über Cursor/Inbox (`meta/mcp_inbox/`). Open-API-USD nur mit `HIGGSFIELD_ALLOW_HTTP=1`. Siehe `docs/cost-mcp-vs-api.md`
- Seedance-Clip-Tonspur: eine Spur → nur `clip_gain_db` vs. Musik; getrennte Beds nur wenn `sfx_rain`/`sfx_fireplace` vorliegen
- Freigaben an Datei-Hashes gebunden; `continue --yes` setzt keine Freigabe, prüft nur den Stand
- Kurzer 1080p-Unit einmal encodieren, Langvideo per Stream-Copy; Musik-Bed separat
- Eigene Mix-Entscheidungen: Thumbnail ohne Text, −16 LUFS, True Peak −1.5 dB
- `pipeline.music_gen`: 3-Minuten loopfähige Hintergrundmusik-WAV (FFmpeg lavfi, lokal) — kein Epidemic Sound
- FFmpeg: Mix, Draft, Seam-Checks, Loudnorm, QC, 1080p-Export
- CLI: `sleep-video start` / `generate` / `preview` / `continue --yes`
- Runs unter `runs/<topic>-<timestamp>/` (raw, preview, full, meta, out)
- Metadaten optional in Postgres (`DATABASE_URL`); Media weiterhin unter `runs/`; YouTube-Upload nur nach bewusstem OAuth-Consent (nicht automatisch)
- Theme-YAML nur als Referenz unter `themes/examples/` — Runtime lädt keine YAML

## YouTube OAuth Upload

Recherche und Upload sind **zwei getrennte Zugänge**:

| Zweck | Env | Auth | API |
|-------|-----|------|-----|
| Recherche (Schritt 2) | `YOUTUBE_API_KEY` | API-Key | `search.list` / `videos.list` |
| Upload (Schritt 7) | `YOUTUBE_OAUTH_CLIENT_ID` + `YOUTUBE_OAUTH_CLIENT_SECRET` | OAuth 2.0 Scope `https://www.googleapis.com/auth/youtube.upload` | `videos.insert` (+ optional `thumbnails.set`) |

### Einrichtung

1. Google Cloud Projekt → **YouTube Data API v3** aktivieren  
2. OAuth-Client (Web application), Redirect URI z. B.  
   `http://127.0.0.1:4317/api/youtube/oauth/callback`  
3. Werte in `.env` (siehe `.env.example`), API neu starten  
4. In Schritt 7 „Mit YouTube verbinden“ → Consent → danach „Auf YouTube veröffentlichen“  

**Wichtig (403 `access_denied`):** Steht der OAuth-Zustimmungsbildschirm auf **Testing**, dürfen nur eingetragene **Testnutzer** einloggen. In Google Cloud → OAuth consent screen → Test users die eigene Gmail-Adresse hinzufügen und speichern. Ohne das: „Überprüfung durch Google wurde nicht abgeschlossen“. Production-Veröffentlichung ist optional und oft prüfungspflichtig.

Tokens liegen unter `cache/youtube_oauth/` (gitignore). Ohne Client-ID/Secret zeigt der Button den Setup-Text — es gibt keinen Dummy-Upload.

### Quota (Cloud Console → APIs & Services → Quotas)

YouTube trennt inzwischen Buckets (Stand Doku 2025/2026):

- **`search.list`**: eigener Bucket (Default oft ~100 Calls/Tag). Das ist das Recherche-Tageslimit — **Upload verbraucht davon nichts**.  
- **`videos.insert`**: eigener Upload-Bucket (Default oft ~100 Uploads/Tag, 1 Unit/Call). Früher ~1600 Units aus dem gemeinsamen 10 000er-Pool — aktuelle Limits immer in der Quota-Seite des Projekts prüfen.  
- Andere Methoden (z. B. `videos.list`, `thumbnails.set`) laufen weiter über den allgemeinen Pool.

Bei Quota-Erschöpfung: Upload schlägt mit klarer API-Fehlermeldung fehl; Recherche bleibt separat betroffen.

## Google Trends (relativer Proxy)

`pipeline/research.py` → `fetch_google_trends_proxy` holt über **pytrends** das relative Interesse (Skala **0–100**) für die Gewinner-Nischen Rain+Fireplace, Cozy Jazz, Fantasy Worlds und die überhitzten Keywords white noise, rain sounds, relaxing jazz. Filter `gprop=youtube`, solange Google dort ein Signal liefert; sonst Web-Suche.

Das ist **kein** Suchvolumen und **keine** Keyword-Planner-Zahl. 100 ist nur der Peak in diesem Vergleichsset im Fenster `today 3-m`. Die Snapshot-Zahlen der empfohlenen Nischen in der UI bleiben getrennt daneben stehen.

Punkte liegen pro Keyword und Datum in Postgres (`google_trends_proxy`) und unter `cache/google_trends/proxy.json` (TTL 7 Tage, wie der YouTube-Suchcache). Die Recherche-UI kennzeichnet die Spalte ausdrücklich als relativen Proxy.

## Postgres

```bash
# Variante A — optionaler Compose-Postgres (lokal, nicht Coolify)
docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d

# Variante B — lokaler Postgres
# CREATE USER loop WITH PASSWORD 'loop'; CREATE DATABASE loop OWNER loop;

# .env (siehe .env.example)
DATABASE_URL=postgresql://loop:loop@127.0.0.1:5432/loop

# Schema + bestehende Runs spiegeln
sleep-video db-migrate
```

Tabellen: `runs`, `jobs`, `prompts`, `qc_results`, `upload_packages`, `assets`, `youtube_research_cache`, `google_trends_proxy`, `schema_migrations`.  
Nur Metadaten und Storage-Pfade — keine Media-Blobs.

## Coolify / GitHub

Produktives Hosting: **Coolify** (nicht Cursor). Compose nur **`app`**; Postgres = Coolify managed DB + `DATABASE_URL`.

→ Schritt-für-Schritt: [docs/coolify.md](./docs/coolify.md)

```bash
# Lokal wie Coolify
docker compose up -d --build
# → http://127.0.0.1:8787
```

## Start (Dev)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# API
loop-api   # :8787

# UI
cd web && npm install && npm run dev   # :4317

# CLI
sleep-video doctor
sleep-video db-migrate   # optional: runs/*/meta → Postgres
sleep-video start --topic "Dein Thema" --minutes 180
sleep-video generate --run runs/<id>   # Higgsfield HTTP (Credits auf API-Key)
sleep-video preview --run runs/<id>
# Draft + Final-Loop in der App freigeben, dann:
sleep-video continue --yes --run runs/<id>
```

## Run-Ordner

```
runs/<topic>-<timestamp>/
  raw/       # Szene, Loop, sfx_*.mp3|wav, music_bed.wav, thumb_variant_*.png
  preview/   # draft_30s.mp4, draft_seam_check.mp4, music_seam_check.wav,
             # final_loop_1080p.mp4, final_loop_seam_check.mp4
  full/      # full_*min_1080p.mp4
  meta/      # manifest (Status/Freigaben), plan, qc, research
  out/       # MP4, thumbnail, title.txt, description.txt
```

## Docs

- `docs/models.md` — Modelle/Dienste (Higgsfield, OpenRouter, music_gen, FFmpeg)
- `docs/pre-implementation.md` — sechs Korrekturen vor dem nächsten Bau (Loop bleibt eigenständig)
- `docs/cost-mcp-vs-api.md` — MCP (Ultra-Credits) vs Open HTTP-API (USD)
- `docs/chapters-14.md`
- `docs/risks-and-gaps.md`
- `docs/open-youtube-quality.md` — YouTube-Qualität: erledigt vs. kanalabhängige Offene
