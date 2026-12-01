# Loop

## Funktionsliste

- App steuert den Ablauf in sieben Schritten (UI `web/`, Port 4317; Backend `loop-api`, Port 8787)
- Schritt 1: Thema und Look eingeben (frei) plus Beispiel-Vorlagen (Schlaf, Affirmation, Ambient, Lofi, Natur)
- Schritt 2: Recherche anzeigen (YouTube-Titel, optional; ohne API-Key; Pipeline läuft auch ohne Recherche)
- Schritt 3: 2–3 Szenen-/Bild-Optionen erzeugen und eine auswählen (manuelle Abnahme)
- Schritt 4: Audio laden — Umgebungsgeräusche + 3-Minuten-Musik-WAV; anhören; Lautstärke der Musik einstellen; Ja/Nein-Abnahme
- Schritt 5: 30-Sekunden-Draft mit Loop-Übergang und gemischter Musik; abspielen; QC; Ja/Nein-Freigabe vor Langexport
- Schritt 5 zeigt eine Generatoren-Zeile pro Artefakt (wer was erzeugt hat)
- Schritt 6: Full-Render 1080p aus denselben Rohdateien (Zielänge konfigurierbar, Default 180 Min)
- Schritt 7: Ausgabeordner mit MP4, Thumbnail, Titel, Beschreibung
- Higgsfield: Bild/Szene und Video-Loop (sowie Epidemic-SFX, sofern angebunden)
- `pipeline.music_gen`: 3-Minuten loopfähige Hintergrundmusik-WAV (FFmpeg lavfi, lokal, kein Kauf)
- FFmpeg: Audio-Mix, Draft-/Loop-Zusammenschnitt, Loudnorm, QC, Langvideo-Export
- CLI bleibt Backend (`sleep-video start` / `preview` / `continue`); kompatibel zur App
- Runs liegen als Dateiordner auf der Platte unter `runs/<topic>-<timestamp>/` (raw, preview, full, meta, out)
- Keine Datenbank
- Nichts wird auf YouTube veröffentlicht (nur lokales Paket zur manuellen Prüfung)
- Pro Schritt Beispiel-Optionen bzw. Sample-Daten, wo Generatoren fehlen; Nutzer muss Optionen/Audio/Draft abnehmen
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
  raw/       # Szene, Loop, sfx_*.mp3, music_bed.wav
  preview/   # draft_30s.mp4, Beds
  full/      # full_*min_1080p.mp4
  meta/      # manifest, plan, qc, research
  out/       # MP4, thumbnail, title.txt, description.txt
```

## Docs

- `docs/chapters-14.md`
- `docs/risks-and-gaps.md`
