# Modelle und Dienste in der Loop-Pipeline

Werte aus dem Code gelesen (`themes/regen-kamin.yaml`, `pipeline/models.py`, `pipeline/assemble.py`, `pipeline/llm.py`, `pipeline/music_gen.py`, `pipeline/ffmpeg_ops.py`). Nichts geraten.

## Higgsfield

- **Dienst:** Higgsfield (MCP/`generate_image` + `generate_video`, später auch HTTP-API)
- **Bild-Modell:** `soul_cinematic`
  - Quelle: `themes/regen-kamin.yaml` → `image_model`; Default in `pipeline/models.py` (`Theme.image_model`)
  - Nutzung: Standbild / Szene (`raw/scene_still.png`), Tool `generate_image` im Generation-Plan
- **Video-Modell:** `seedance_2_5`
  - Quelle: `themes/regen-kamin.yaml` → `video_model`; Default in `pipeline/models.py` (`Theme.video_model`)
  - Modus: `omni_reference` mit `medias_role: start_image` (`pipeline/assemble.py` → `write_generation_plan`)
  - Nutzung: kurzer Video-Loop (`raw/loop.mp4`); Umgebungston kommt aus der Clip-Tonspur (kein Epidemic)
- **Auflösungen (Theme):** Preview `720p`, Full `1080p`; Default-Clipdauer `5` Sekunden
- **Finalize-Hinweis in der App:** Modus `higgsfield_same_draft` (gleicher Draft) oder lokal `local_ffmpeg_1080p`

## OpenRouter

- **Dienst:** OpenRouter Chat Completions (`https://openrouter.ai/api/v1/chat/completions`)
- **Default-Modell:** `openai/gpt-4o-mini`
  - Quelle: `pipeline/llm.py` → Konstante `DEFAULT_MODEL`
  - Override: Umgebungsvariable `OPENROUTER_MODEL` oder Request-Parameter
- **Nutzung:** Text — frische Themen-/Look-/Affirmations-Beispiele (Kategorien Schlaf, Affirmation, Ambient, Lofi, Natur)
- **Ohne Key:** Fallback auf feste Liste `FALLBACK_EXAMPLES` in `pipeline/llm.py` (kein LLM-Aufruf)

## music_gen

- **Dienst / Modul:** `pipeline/music_gen.py` (`generate_loopable_music_wav`)
- **Verfahren:** kein LLM, kein Kauf-Musikdienst — **FFmpeg lavfi `aevalsrc`** mit gestapelten Sinus-Pads (Grundton + Quinte + Oktave + langsames Tremolo), Kanten mit `afade` ein-/ausblenden
- **Ausgabe:** Stereo-PCM-WAV, Standard **180 Sekunden**, 48 kHz (`raw/music_bed.wav`)
- **Nutzung:** Audio — loopfähige Hintergrundmusik-Bed für Mix/Draft/Full

## FFmpeg

- **Dienst:** lokales Werkzeug (`pipeline/ffmpeg_ops.py`), **kein Modell**
- **Nutzung / Schnitt & Audio:**
  - Ambient-Mix + Loudnorm
  - Draft-/Loop-Zusammenschnitt (`xfade` / Concat)
  - Seam-Checks (Draft ≥2×, Musik-Übergang, Final-Loop)
  - Clip-Tonspur extrahieren
  - Final-Loop / Langvideo 1080p (Modus `local_ffmpeg_1080p`)
  - QC (`freezedetect` / Silence u. a.)
  - wird auch von `music_gen` für `lavfi`/`aevalsrc` aufgerufen

## Kurzüberblick

| Dienst | Modell / Verfahren | Wofür |
|--------|--------------------|--------|
| Higgsfield | `soul_cinematic` | Bild (Szene/Still) |
| Higgsfield | `seedance_2_5` (`omni_reference` + `start_image`) | Video-Loop (+ Clip-Audio) |
| OpenRouter | `openai/gpt-4o-mini` (Default) | Text (Beispiel-Optionen) |
| music_gen | FFmpeg lavfi `aevalsrc` + `afade` | Audio (3-Min-Musik-WAV) |
| FFmpeg | Werkzeug (kein Modell) | Schnitt, Mix, QC, 1080p-Export |
