# Higgsfield-Pipeline-Lücken — 18.12.2026

## Live-Stand (API `/api/health` + `/api/access`) — Update 18.12. Abend

- MCP konfiguriert; Transport-Order jetzt: `["mcp", "http"]`
- `HIGGSFIELD_ALLOW_HTTP=1` gesetzt; `HIGGSFIELD_API_KEY` gesetzt (Preflight ok)
- Open-API Auth-Probe gegen `finalize-draft`: Endpoint erreicht (kein 401)
- Native Finalize mit alten Draft-UUIDs (17.12.): **400 Completed Seedance 2.5 draft not found** — Drafts abgelaufen; frischer Seedance-Draft nötig
- Seed Audio: **MCP verdrahtet** (`generate_audio` / Modell `seed_audio`); `seed_audio_available()` = tools/list + Bearer; Worker schreibt `raw/sfx_seed_audio.wav` (+ Spiegel `sfx_clip.wav`). Smoke 18.12. Abend ok (~11 MB WAV)
- Postgres: Auth-Fehler lokal (nicht blockierend für Media-Pfad)

## Lücken vs. Sanji-/Higgsfield-Seiten-Prompt

| Anforderung (Guide/Info) | Loop-Ist | Entscheidung 18.12. |
|--------------------------|----------|---------------------|
| Nano Banana 2.1 Szene | Soul `soul_cinematic` via MCP | **Soul behalten**; Banana nicht erzwingen |
| 3 Varianten, beste wählen | `scene_options` + UI-Select | ok |
| Seedance 2.5, Start=Ende | `start_image`=`end_image`, Prompt + Endpoint-QC | ok (Loop-Endpoint-Warnung + Seam hard-fail) |
| 30s Seedance | Theme oft 5s + FFmpeg-Extend | **5s Draft + Assemble** bleibt Loop-Standard |
| 480p Draft → 1080p same draft | Finalize-HTTP | **Hart fail ohne Key**; Opt-in `local_ffmpeg_1080p` |
| Thumbnail Text | Standard textfrei | Text nur manuell 2–4 Wörter |

## Config-Klarheit

- `.env.example` um Soul/MCP vs. Finalize/HTTP und Opt-in-Upscale ergänzt (18.12.).
- Kein Platzhalter-Key setzen; Nutzer liefert Key selbst, wenn natives Finalize gewünscht.

## Nächster technischer Schritt (wenn Key da)

1. `HIGGSFIELD_ALLOW_HTTP=1` + echter Key in `.env`
2. API-Neustart (`npm run dev`)
3. Abnahme: Job-ID + Draft-Freigabe + natives `loop_1080p` + Seam + `out/`
