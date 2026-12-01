# Sleep-Video Pipeline

Wiederholbare Produktion von KI-Schlafvideos (Ambient-Loops) mit **Higgsfield** (Bild/Video/SFX) und **FFmpeg** (Mix, Loop, QC, Render).

Kein Editor, keine Web-App, kein eigener Generator, kein YouTube-Upload.

## Schnellstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Tools prüfen
sleep-video doctor

# Startbefehl: Thema + Länge
sleep-video start --topic "Regen & Kamin" --minutes 60
```

Wenn `raw/` noch leer ist, erzeugt der Startbefehl den Run-Ordner + `meta/generation_plan.json`.  
Der Cursor-Agent füllt die Rohdateien über Higgsfield MCP. Danach:

```bash
sleep-video preview --run runs/<run-id>
# nach Freigabe:
sleep-video continue --run runs/<run-id> --yes
```

Rohdateien aus einem früheren Lauf wiederverwenden (keine neuen Credits):

```bash
sleep-video start -t "Regen & Kamin" -m 60 --reuse-assets-from runs/<alter-run>
```

## Ein Startbefehl / Fortsetzung

| Befehl | Zweck |
|--------|--------|
| `sleep-video start -t "…" -m 60` | Recherche → Plan → ggf. Preview |
| `sleep-video preview` | Kurze Vorschau, Loop-Übergang ≥2×, QC |
| `sleep-video continue --yes` | Langes 1080p aus **denselben** Rohdateien |
| `sleep-video status` | Manifest / Assets / QC |

Default-Thema: **Regen & Kamin**.

## Run-Ordner

```
runs/<topic>-<timestamp>/
  raw/          # scene_still.png, loop.mp4, sfx_*.mp3  (Credits!)
  preview/      # preview.mp4, ambient_bed.wav
  full/         # full_Nmin_1080p.mp4
  meta/         # manifest.json, generation_plan.json, qc, research
  out/          # MP4, thumbnail.png, title.txt, description.txt
```

## Higgsfield

Generierung läuft über den verbundenen Higgsfield-MCP in Cursor (Image → Video → Epidemic SFX).  
Später optional die offizielle API mit vorhandenem Schlüssel — die Pipeline kauft nichts.

Siehe `themes/regen-kamin.yaml` und `docs/chapters-14.md`.

## Loop UI (Schritt-für-Schritt)

Interaktive 7-Stufen-Oberfläche für Loop-Videos (Schlaf, Affirmation, Ambient, …).
CLI/FFmpeg bleiben das Backend. Kein YouTube-Publish.

```bash
# Terminal 1 — API (wraps sleep-video / FFmpeg)
pip install -e .
loop-api   # http://127.0.0.1:8787

# Terminal 2 — UI
cd web && npm install && npm run dev   # http://127.0.0.1:4317
```

Stufen: Thema/Look → Recherche → Szene → Audio Ja/Nein → Vorschau+QC → Full 1080p → Ausgabeordner.

Für lokale Tests ohne neue Credits nutzt die UI vorhandene Rohdateien als Sample,
bis eine Higgsfield-API angebunden ist.
Default Full-Länge: 180 Minuten (`SLEEP_VIDEO_FULL_MINUTES`).

## Docs

- `docs/chapters-14.md` — 14 Kapitel → Stufen
- `docs/risks-and-gaps.md` — 10 Risiken, 10 vergessene Punkte, Projekt Zero / Repos
