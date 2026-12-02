"""Guru Upload-Defaults: Länge, Titel-Formel, Midroll aus, Thumbnail-Wärme."""

from __future__ import annotations

import re
from typing import Any

# Langvideo-Fenster laut Guru-Formel
FULL_MINUTES_MIN = 90
FULL_MINUTES_MAX = 180
FULL_MINUTES_DEFAULT = 180

TITLE_MAX = 100


def clamp_full_minutes(minutes: int | None) -> int:
    m = int(minutes or FULL_MINUTES_DEFAULT)
    return max(FULL_MINUTES_MIN, min(FULL_MINUTES_MAX, m))


def format_youtube_title(
    *,
    topic: str,
    scene_hint: str = "",
    purpose: str = "Zum Schlafen",
) -> str:
    """
    Titel-Formel: Versprechen + ohne Midroll + Szene + Zweck.
    Beispiel: Regen & Kamin | Ohne Midroll | Warme Kabine | Zum Schlafen
    """
    promise = re.sub(r"\s+", " ", (topic or "").strip()) or "Ambient Loop"
    # Keep first clause as „Versprechen“
    if "—" in promise:
        promise = promise.split("—", 1)[0].strip()
    if " - " in promise and len(promise) > 60:
        promise = promise.split(" - ", 1)[0].strip()
    scene = re.sub(r"\s+", " ", (scene_hint or "").strip())
    if not scene:
        scene = "Ruhige Szene"
    # Shorten scene hint
    if len(scene) > 40:
        scene = scene[:37].rstrip() + "…"
    purpose_s = re.sub(r"\s+", " ", (purpose or "Zum Schlafen").strip()) or "Zum Schlafen"
    parts = [promise, "Ohne Midroll", scene, purpose_s]
    title = " | ".join(parts)
    if len(title) > TITLE_MAX:
        # Drop scene first if too long
        title = " | ".join([promise, "Ohne Midroll", purpose_s])
    return title[:TITLE_MAX]


def format_youtube_description(
    *,
    topic: str,
    base_description: str = "",
) -> str:
    """Description with explicit no-midroll promise (channel monetization still separate)."""
    base = (base_description or "").strip()
    lines = [
        base or f"Loop-Video: {topic.strip() or 'Ambient'}.",
        "",
        "Ohne Midroll — durchgehende Atmosphäre zum Entspannen und Einschlafen.",
        "Sanfte Bewegung, keine Stimme, keine harten Schnitte.",
    ]
    return "\n".join(lines).strip() + "\n"


def youtube_status_defaults() -> dict[str, Any]:
    """
    Upload status flags. Midroll ads are channel-level on YouTube;
    we still declare intent in metadata and keep kids=false.
    """
    return {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "license": "youtube",
        # Intent for editors / later Studio — not a Data-API midroll kill switch
        "loop_midroll": "off",
    }


def upload_decisions_defaults() -> dict[str, Any]:
    return {
        "full_minutes_min": FULL_MINUTES_MIN,
        "full_minutes_max": FULL_MINUTES_MAX,
        "full_minutes_default": FULL_MINUTES_DEFAULT,
        "title_formula": "versprechen | ohne Midroll | szene | zweck",
        "midroll": "off",
        "thumbnail_text": "optional_2_to_4_words",
        "thumbnail_warmth": "high",
    }


def format_instagram_caption(
    *,
    topic: str,
    base_description: str = "",
) -> str:
    """Short IG Reel caption — no Midroll promise, soft CTA."""
    base = (base_description or "").strip()
    topic_s = re.sub(r"\s+", " ", (topic or "").strip()) or "Ambient"
    head = base.split("\n", 1)[0].strip() if base else f"{topic_s} — zum Entspannen."
    if len(head) > 180:
        head = head[:177].rstrip() + "…"
    return f"{head}\n\nOhne Midroll · durchgehende Atmosphäre.\n#sleep #ambient #relax"


def format_spotify_episode_description(
    *,
    topic: str,
    base_description: str = "",
) -> str:
    """Podcast episode description for Spotify for Creators."""
    return format_youtube_description(topic=topic, base_description=base_description)
