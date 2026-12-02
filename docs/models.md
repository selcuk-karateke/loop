# Modelle und Dienste in der Loop-Pipeline

Werte aus dem Code und (wo vermerkt) aus der Higgsfield-HTTP-API gelesen. Nichts geraten.

## Ist-Stand vs. Anspruch (kurz)

| Punkt | Ist-Stand im Repo |
|-------|-------------------|
| **Higgsfield-Aufruf** | Plan in `meta/generation_plan.json` **plus** HTTP-Worker `pipeline/higgsfield.py` (`sleep-video generate`, `POST /api/runs/{id}/generate`). MCP allein ≠ unbeaufsichtigter Lauf. |
| **Seedance-Loop** | Plan nannte bisher nur Startbild (`omni_reference` / `start_image`). **Endbild fehlte** — laut Original und HTTP-API soll dasselbe Bild als Start **und** Ende dienen (`end_image_url`). 5s-Rohclip ≠ 30s-FFmpeg-Prüfvorschau. |
| **720p vs. 1080p / Draft** | Theme hatte `video_resolution_preview: 720p`. Für **`higgsfield_same_draft`** über die dokumentierte HTTP-API braucht ihr einen **480p-Draft mit `draft: true`**, dessen **`request_id`**, und danach `bytedance/seedance-2.5/finalize-draft`. Normale 720p-Generierung ≠ finalisierbarer Draft. |
| **OpenRouter** | Nur Textvorschläge (`openai/gpt-4o-mini`). Kein Thumbnail-/Titel-Generator. |
| **Musik** | Lokal synthetisiertes Pad (`aevalsrc` + `afade`). „Nahtlos“ erst nach Prüfung von `music_seam_check.wav` / Mix-Übergang behaupten. |
| **Thumbnail / Titel / Beschreibung** | Siehe Abschnitt unten — Erzeuger jetzt klar zugeordnet. |
| **Epidemic / Claude** | Nicht Teil dieses Stands. |

**Nächster Nachweis (noch offen):** echter Run mit Higgsfield-`request_id`, freigegebener Vorschau, geprüftem 1080p-Übergang und vollständigem Exportordner — siehe verbindliche Korrekturen in [`pre-implementation.md`](./pre-implementation.md).

---

## Higgsfield

- **Dienst:** Higgsfield — HTTP-Worker in `pipeline/higgsfield.py` (Auth `Key KEY_ID:KEY_SECRET`). MCP bleibt optional für manuelle Agent-Läufe; Credits von MCP und Open-API-Key können **getrennte** Wallets sein.
- **Bild (Theme-Alias):** `soul_cinematic` in `themes/regen-kamin.yaml` / Default `Theme.image_model`
  - HTTP-Katalog (Live-API `/models`): u. a. `higgsfield-ai/soul/standard`, `higgsfield-ai/soul/v2/standard` (kein Slug exakt `soul_cinematic` — Alias muss beim HTTP-Client gemappt werden)
  - Nutzung: Standbild / Szene → `raw/scene_still.png`
- **Video (Theme-Alias):** `seedance_2_5`
  - HTTP-Modell-ID: `bytedance/seedance-2.5/image-to-video`
  - Finalize: `bytedance/seedance-2.5/finalize-draft` (braucht Draft mit `draft: true`)
  - Plan-Felder (nach Korrektur): Startbild = Endbild = `raw/scene_still.png`, `generate_audio: true`, Preview-Draft `draft: true` → effektiv **480p**, Full über Finalize **1080p** oder lokal FFmpeg
  - Rohclip-Dauer Theme: **5 Sekunden**; 30s-Prüfvorschau baut **FFmpeg** daraus
- **Modi in der App:** `higgsfield_same_draft` (HTTP-Finalize, sobald verdrahtet) · `local_ffmpeg_1080p` (heute der lokale Full-Pfad)

## OpenRouter

- **Dienst:** `https://openrouter.ai/api/v1/chat/completions`
- **Default-Modell:** `openai/gpt-4o-mini` (`pipeline/llm.py` → `DEFAULT_MODEL`)
- **Nutzung:** nur Text — Themen-/Look-Beispiele; **nicht** Thumbnail, Titel oder Beschreibung des Exportpakets
- **Ohne Key:** `FALLBACK_EXAMPLES`

## music_gen

- **Modul:** `pipeline/music_gen.py`
- **Verfahren:** FFmpeg lavfi `aevalsrc` (Sinus-Pad) + `afade` — **kein LLM**
- **Ausgabe:** ~180s Stereo-WAV `raw/music_bed.wav`
- **Hinweis:** `afade` mindert Klicks; ein hörbares Lautstärkeloch am Loop-Join ist möglich → Prüfung über `preview/music_seam_check.wav`

## FFmpeg

- **Werkzeug** (`pipeline/ffmpeg_ops.py`), kein Modell
- Mix, Loudnorm, Draft/Seam/Final-Loop, Clip-Audio extrahieren, QC, lokaler 1080p-Langexport

## Thumbnail, Titel, Beschreibung (Zuordnung)

| Artefakt | Erzeuger heute | Quelle im Code |
|----------|----------------|----------------|
| Thumbnail | **Szene-Still** (Kopie / Varianten) oder FFmpeg-`extract_thumbnail` aus Szene/Video | `api._seed_options`, `thumbnails/select`, `assemble.build_*` |
| Titel | **Theme-Template** aus gewähltem Thema (`theme.title_de`), nicht OpenRouter | `manifest.write_package_copy`, `load_theme` |
| Beschreibung | **Theme-Template** (`theme.description_de` ± Look-Zeile) | wie Titel |
| OpenRouter-Beispiele | nur UI-Chips für Thema/Look in Schritt 1 | `pipeline/llm.py` |

## Kurzüberblick

| Dienst | Modell / Verfahren | Wofür | Backend führt aus? |
|--------|--------------------|--------|--------------------|
| Higgsfield | Alias `soul_cinematic` → HTTP z. B. Soul-Standard | Bild | Nein (nur Plan + Samples) |
| Higgsfield | `bytedance/seedance-2.5/image-to-video` (+ optional `finalize-draft`) | Video-Loop / 1080p-Draft-Pfad | Nein (nur Plan + Samples) |
| OpenRouter | `openai/gpt-4o-mini` | Text-Beispiele | Ja |
| music_gen | lavfi `aevalsrc` + `afade` | Musik-Bed | Ja |
| FFmpeg | Werkzeug | Schnitt, Mix, QC, Export | Ja |
