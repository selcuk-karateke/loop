"""Guru Upload-Defaults: Länge, Titel-Formel, Ads, Thumbnail-Wärme.

Creator-Transkript: Midroll aus, Pre-Roll an.
YouTube Data API kann Monetarisierungs-Schalter nicht setzen — wir speichern
die Absicht 1:1 in Defaults/Meta und spiegeln sie in Titel/Beschreibung.
"""

from __future__ import annotations

import re
from typing import Any

# Langvideo-Fenster laut Guru-Formel
FULL_MINUTES_MIN = 90
FULL_MINUTES_MAX = 180
FULL_MINUTES_DEFAULT = 180

# Creator ads intent (Studio; not flipped by Data API videos.insert)
ADS_PREROLL = "on"
ADS_MIDROLL = "off"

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
    # SEO autofix: soft-shorten while keeping calm/topic keywords
    try:
        from .publish.youtube_metadata import shorten_youtube_title

        title, _ = shorten_youtube_title(
            title[:TITLE_MAX],
            topic=promise,
            soft_max=min(70, TITLE_MAX),
            hard_max=TITLE_MAX,
        )
    except Exception:  # noqa: BLE001
        title = title[:TITLE_MAX]
    return title[:TITLE_MAX]


def format_youtube_description(
    *,
    topic: str,
    base_description: str = "",
    duration_minutes: int | None = None,
) -> str:
    """Description: Midroll aus, Pre-Roll an (Creator-Absicht) + SEO lead/chapters."""
    base = (base_description or "").strip()
    lines = [
        base or f"Loop-Video: {topic.strip() or 'Ambient'}.",
        "",
        "Ohne Midroll — durchgehende Atmosphäre zum Entspannen und Einschlafen.",
        "Pre-Roll an (Creator-Einstellung) · Midroll aus.",
        "Sanfte Bewegung, keine Stimme, keine harten Schnitte.",
    ]
    text = "\n".join(lines).strip() + "\n"
    try:
        from .publish.youtube_metadata import ensure_description_seo

        text, _ = ensure_description_seo(
            text,
            topic=topic,
            duration_minutes=duration_minutes,
        )
        if not text.endswith("\n"):
            text += "\n"
    except Exception:  # noqa: BLE001
        pass
    return text


def youtube_ads_defaults() -> dict[str, Any]:
    """Creator-Transkript 1:1 — Pre-Roll an, Midroll aus."""
    return {
        "preroll": ADS_PREROLL,
        "midroll": ADS_MIDROLL,
        "midroll_seconds": 0,
        "note": (
            "YouTube Studio/Partner: Pre-Roll aktiv, Midroll deaktiviert. "
            "Data API setzt Ads nicht selbst — Absicht in Meta + Beschreibung."
        ),
    }


def youtube_status_defaults() -> dict[str, Any]:
    """
    Upload status flags. Ad breaks are channel/Studio-level on YouTube;
    we declare Creator intent in metadata and keep kids=false.
    """
    ads = youtube_ads_defaults()
    return {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "license": "youtube",
        "loop_preroll": ads["preroll"],
        "loop_midroll": ads["midroll"],
        "preroll": ads["preroll"],
        "midroll": ads["midroll"],
    }


def upload_decisions_defaults() -> dict[str, Any]:
    ads = youtube_ads_defaults()
    return {
        "full_minutes_min": FULL_MINUTES_MIN,
        "full_minutes_max": FULL_MINUTES_MAX,
        "full_minutes_default": FULL_MINUTES_DEFAULT,
        "title_formula": "versprechen | ohne Midroll | szene | zweck",
        "preroll": ads["preroll"],
        "midroll": ads["midroll"],
        "midroll_seconds": ads["midroll_seconds"],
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
