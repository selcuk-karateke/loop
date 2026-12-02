# 14 Kapitel → Pipeline-Stufen

Abbildung der Anleitung *KI-Schlafvideos-Transkript-DE* auf diesen Produktionsablauf.
Das Originaltranskript lag dem Chat als Upload vor und ist hier nicht erneut abgedruckt.

| # | Kapitel (Inhalt) | Umsetzung hier |
|---|------------------|----------------|
| 1 | Markt / Konkurrenz verstehen | `sleep-video start` → optionale YouTube-Recherche (`pipeline/research.py`) |
| 2 | Nische & Thema wählen | `--topic` / Theme in `themes/*.yaml` |
| 3 | Szenenkonzept & Prompt | `scene_prompt` + `meta/generation_plan.json` |
| 4 | Standbild generieren | Higgsfield `generate_image` (z. B. `soul_cinematic`) → `raw/scene_still.png` |
| 5 | Kurzen Video-Loop erzeugen | Plan: Seedance `bytedance/seedance-2.5/image-to-video`, Start**=**Ende-Bild, `draft:true` (480p), `generate_audio` → `raw/loop.mp4` + `request_id`. **Backend führt Higgsfield noch nicht selbst aus.** |
| 6 | Umgebungsgeräusche | Seedance-Tonspur aus dem Video-Draft → `raw/sfx_clip.wav` (kein Epidemic Sound) |
| 7 | Optionale Musik | `pipeline.music_gen` (lavfi-Pad); Naht erst nach Seam-Check behaupten |
| 8 | Thumbnail | Szene-Still / Varianten / FFmpeg-Extract → `out/thumbnail.png` (nicht OpenRouter) |
| 9 | FFmpeg-Compositing | `pipeline/ffmpeg_ops.py` (Mix, xfade-Loop, Loudnorm) |
| 10 | QC (Sprünge, Klicks, Lautheit) | `qc_preview` → `meta/qc_preview.json` |
| 11 | Kurze Vorschau (≥2 Übergänge) | `sleep-video preview` → `preview/preview.mp4` |
| 12 | Freigabe | Mensch prüft Vorschau; kein Auto-Upload |
| 13 | Langer 1080p-Render | `sleep-video continue --yes` aus **denselben** Rohdateien |
| 14 | Ausgabe / Upload-Vorbereitung | `out/` mit MP4, Thumbnail, Titel, Beschreibung — **kein Publish** |

## Bewusst nicht gebaut

- Kein Editor, keine Web-App, kein eigener Generator
- Kein YouTube-Upload
- Kein Kauf von Tools/Credits durch die Pipeline
