# Loop

## Funktionsliste

- App steuert den Ablauf in sieben Schritten (UI `web/`, Port 4317; Backend `loop-api`, Port 8787); CLI teilt dieselbe Run-ID und denselben Status im Manifest (`meta/manifest.json` → `research.wizard`)
- Statusleiste oben: fehlende Zugänge/API-Keys (Higgsfield, YouTube Data API, OpenRouter, FFmpeg) mit Pflicht/Optional — ohne Key-Werte, nur gesetzt/fehlt (`GET /api/access`)
- Secrets lokal in Repo-Root `.env` (gitignore); API/CLI laden sie beim Start via `python-dotenv` (`YOUTUBE_API_KEY`, `HIGGSFIELD_API_KEY`, `OPENROUTER_API_KEY`)
- OpenRouter (`pipeline/llm.py`, Default-Modell `openai/gpt-4o-mini`): frische Themen-/Look-Beispiele; ohne Key Fallback auf feste Liste
- Schritt 1: Thema und Look eingeben (frei) plus Beispiel-Vorlagen (Schlaf, Affirmation, Ambient, Lofi, Natur) — per KI neu generierbar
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
- Higgsfield: Bild/Szene und Video-Loop (Seedance inkl. Umgebungsgeräusche)
- `pipeline.music_gen`: 3-Minuten loopfähige Hintergrundmusik-WAV (FFmpeg lavfi, lokal, kein Kauf) — kein Epidemic Sound

- FFmpeg: Audio-Mix, Draft-/Loop-Zusammenschnitt, Seam-Checks, Loudnorm, QC, 1080p-Export
- CLI bleibt Backend (`sleep-video start` / `preview` / `continue --yes`); kompatibel zur App
- Runs liegen als Dateiordner auf der Platte unter `runs/<topic>-<timestamp>/` (raw, preview, full, meta, out)
- Keine Datenbank
- Nichts wird auf YouTube veröffentlicht (nur lokales Paket zur manuellen Prüfung)
- Themes/Vorlagen unter `themes/` (z. B. `regen-kamin.yaml`)
- Kein eigener Editor/Generator-UI jenseits der Schritt-App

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
sleep-video start --topic "Regen & Kamin" --minutes 180
sleep-video preview
sleep-video continue --yes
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
- `docs/chapters-14.md`
- `docs/risks-and-gaps.md`
