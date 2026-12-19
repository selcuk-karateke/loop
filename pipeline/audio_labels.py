"""Canonical German audio labels and slot keys.

Internal ids such as ``ffmpeg_piano`` stay stable for stored runs.
Display text and decision roles use these strings only.
"""

from __future__ import annotations

# Stored source id — do not rename (wizard / manifests).
SOURCE_KLAVIER_AMBIENTE = "ffmpeg_piano"

LABEL_KLAVIER_AMBIENTE = "Klavier-Ambiente"
LABEL_MUSIKSAMPLE = "Musiksample"
LABEL_MUSIKBETT = "Musikbett"
LABEL_SEEDANCE_CLIP = "Seedance-Clip (Video-Tonspur)"
LABEL_SEED_AUDIO = "Higgsfield Seed Audio"

ROLE_KLAVIER_AMBIENTE = "klavier_ambiente"
ROLE_KLAVIER_AMBIENTE_LEGACY = "piano_under_ambient"

SLOT_UMGEBUNGSTON = "geraeusche"
SLOT_MUSIKSAMPLE = "musik"


def display_music_label(raw: str | None, *, piano: bool) -> str:
    text = (raw or "").strip()
    lowered = text.casefold()
    if (
        not text
        or "klavier-layer" in lowered
        or "piano-layer" in lowered
        or text == "Klavier-Layer"
    ):
        return LABEL_KLAVIER_AMBIENTE if piano else (text or LABEL_MUSIKSAMPLE)
    if text.startswith("Klavier-Layer"):
        return LABEL_KLAVIER_AMBIENTE + text[len("Klavier-Layer") :]
    if text.startswith("Sample ·"):
        return LABEL_MUSIKSAMPLE + text[len("Sample") :]
    return text
