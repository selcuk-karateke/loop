# Prompts: echte Sprachdateien — 18.12.2026

## Entscheidung

- **Ort:** `pipeline/prompts/` (neben dem Loader, nicht `docs/` — Texte sind Runtime-Assets).
- **Struktur:** **eine JSON-Datei pro Sprache** (`de.json`, `en.json`) — keine Ordner-Umbenennung, **EN neu geschrieben**.
- **Sprache:** `LOOP_PROMPT_LANG` (Default `de`); Fallback auf DE wenn unbekannt/fehlend.
- **Verdrahtung:** `pipeline/prompts/__init__.py` lädt Packs; `prompt_builder.py` liest Regeln/Templates daraus.

## Enthaltene Schlüssel (je Sprache)

`creator_system_rules`, `prompt_generation_*`, `soft_ambience_audio_rule`, `seedance_research_appendix`, Fenster-Fragmente, `scene_template`, `seedance_template`, `thumbnail_template`, `hard_rule_appendix`, `default_audience`.

## Nicht getan

- UI-Strings / App.tsx i18n (anders als Pipeline-Prompts).
- Weitere Sprachen (fr/…) — erst wenn nötig, gleiches Dateimuster.
