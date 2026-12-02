# Loop

## Funktionsliste

- App steuert den Ablauf in sieben Schritten (UI `web/`, Port 4317; Backend `loop-api`, Port 8787); CLI teilt dieselbe Run-ID und denselben Status im Manifest (`meta/manifest.json` → `research.wizard`)
- Lange Schritte (Szenen, Seedance/Audio, Draft, Final-Loop) laufen als Hintergrund-Jobs (`POST` → `GET /api/jobs/{id}`); die UI pollt, statt Minuten-lange Requests offen zu halten (vermeidet „Failed to fetch“)
- Statusleiste oben: fehlende Zugänge/API-Keys (Higgsfield, YouTube Data API, OpenRouter, FFmpeg) mit Pflicht/Optional — ohne Key-Werte, nur gesetzt/fehlt (`GET /api/access`)
- Secrets lokal in Repo-Root `.env` (gitignore); API/CLI laden sie beim Start via `python-dotenv` (`YOUTUBE_API_KEY`, `HIGGSFIELD_API_KEY`, `OPENROUTER_API_KEY`)
- OpenRouter (`pipeline/llm.py`, Default-Modell `openai/gpt-4o-mini`): Themen-/Look-Beispiele und Prompt-Slots — ohne Key keine festen Listen
- Schritt 1: Thema und Look eingeben (frei) plus Beispiel-Chips nur aus OpenRouter
- Schritt 2: Recherche — mit `YOUTUBE_API_KEY` über **YouTube Data API v3** (`search` + `videos.list`: Titel, Kanal, Upload, Views); bei 403 klare Fehlermeldung in Statusleiste (kein stilles HTML-Scraping); ohne Key optionaler HTML-Scrape; Produktion läuft auch ohne Recherche
- Schritt 3: 2–3 Szenen-/Bild-Optionen erzeugen und eine auswählen (manuelle Abnahme). Änderung invalidiert Audio-/Draft-/Final-Freigaben
- Schritt 4: Audio laden
  - **Umgebungston:** aus der Seedance-Video-Tonspur (vor der Audio-Abnahme extrahiert → `raw/sfx_clip.wav`); Fallback nur lokale Sample-Beds
  - dazu 3-Minuten-Musik-WAV (lokal/`music_gen`); Lautstärke; Ja/Nein — **Nein lässt den Schritt offen**
  - Mix-/Audio-Änderung löscht abhängige Draft-/Final-Freigaben
- Schritt 5: 30-Sekunden-Draft mit genehmigter Mischung; **Prüfvorschau spielt ≥2×** (`draft_seam_check.mp4`); **Musik-Übergang separat** (`music_seam_check.wav`); Generatoren-Zeile; Ja/Nein
- Schritt 6: **Final-Loop 1080p zuerst** aus demselben freigegebenen Draft + genehmigter Mischung
  - Modus `higgsfield_same_draft` (Originalrezept: Higgsfield finalisiert denselben Draft) oder Default `local_ffmpeg_1080p` (lokale 1080p-Kodierung)
  - Final-Loop Seam-Check (≥2×), Freigabe, **erst dann** Langvideo
- Schritt 7: Ausgabe — Thumbnail aus dem Szenenbild (drei Varianten, eine exportieren); Titel/Beschreibung aus dem gewählten Thema; kein Upload
- Beispieldaten sind in UI/Export sichtbar markiert; Export eines Sample-Runs nur nach bewusster Testlauf-Freigabe
- Higgsfield HTTP-Worker (`pipeline/higgsfield.py`): `sleep-video generate` / `POST /api/runs/{id}/generate` — submit, poll, download, finalize; Rohdateien mit Provenance wiederverwenden
- Seedance-Clip-Tonspur: eine Spur → nur `clip_gain_db` vs. Musik; getrennte Beds nur wenn `sfx_rain`/`sfx_fireplace` vorliegen
- Freigaben an Datei-Hashes gebunden; `continue --yes` setzt keine Freigabe, prüft nur den Stand
- Kurzer 1080p-Unit einmal encodieren, Langvideo per Stream-Copy; Musik-Bed separat
- Eigene Mix-Entscheidungen: Thumbnail ohne Text, −16 LUFS, True Peak −1.5 dB
- `pipeline.music_gen`: 3-Minuten loopfähige Hintergrundmusik-WAV (FFmpeg lavfi, lokal) — kein Epidemic Sound
- FFmpeg: Mix, Draft, Seam-Checks, Loudnorm, QC, 1080p-Export
- CLI: `sleep-video start` / `generate` / `preview` / `continue --yes`
- Runs unter `runs/<topic>-<timestamp>/` (raw, preview, full, meta, out)
- Keine Datenbank; nichts wird auf YouTube veröffentlicht
- Theme-YAML nur als Referenz unter `themes/examples/` — Runtime lädt keine YAML

## Start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# API
loop-api   # :8787

# UI
cd web && npm install && npm run dev   # :4317

# CLI
sleep-video doctor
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
