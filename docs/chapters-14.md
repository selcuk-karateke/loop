# 14 Kapitel → Pipeline-Stufen

Abbildung der Anleitung *KI-Schlafvideos-Transkript-DE* auf diesen Produktionsablauf.
Das Originaltranskript lag dem Chat als Upload vor und ist hier nicht erneut abgedruckt.

| # | Kapitel (Inhalt) | Umsetzung hier |
|---|------------------|----------------|
| 1 | Markt / Konkurrenz verstehen | `sleep-video start` → optionale YouTube-Recherche (`pipeline/research.py`) |
| 2 | Nische & Thema wählen | `--topic` / Theme in `themes/*.yaml` |
| 3 | Szenenkonzept & Prompt | `scene_prompt` + `meta/generation_plan.json` |
| 4 | Standbild generieren | Higgsfield `generate_image` (z. B. `soul_cinematic`) → `raw/scene_still.png` |
| 5 | Kurzen Video-Loop erzeugen | Higgsfield `generate_video` (`seedance_2_5`, `omni_reference` + `start_image`) → `raw/loop.mp4` |
| 6 | Umgebungsgeräusche | Epidemic Sound via Higgsfield `search_sound_effects` / `download_sound_effect` → `raw/sfx_*.mp3` |
| 7 | Optionale Musik | Theme-Flag `music.enabled` (Standard aus) |
| 8 | Thumbnail | Scene-Still oder separates Image → `out/thumbnail.png` |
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
