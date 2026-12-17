"""Upload-Defaults: Länge, Titel (Suchintention), Ads, Thumbnail-Wärme.

Creator-Transkript: Midroll aus, Pre-Roll an.
YouTube Data API kann Monetarisierungs-Schalter nicht setzen — wir speichern
die Absicht 1:1 in Defaults/Meta und spiegeln sie in Titel/Beschreibung.
"""

from __future__ import annotations

import re
from typing import Any

# Langvideo-Fenster: Default 60 Min (1 Hour), Max weiter 180 wählbar
FULL_MINUTES_MIN = 60
FULL_MINUTES_MAX = 180
FULL_MINUTES_DEFAULT = 60

# Creator ads intent (Studio; not flipped by Data API videos.insert)
ADS_PREROLL = "on"
ADS_MIDROLL = "off"

TITLE_MAX = 100


def clamp_full_minutes(minutes: int | None) -> int:
    m = int(minutes or FULL_MINUTES_DEFAULT)
    return max(FULL_MINUTES_MIN, min(FULL_MINUTES_MAX, m))


def format_duration_label(minutes: int | None) -> str:
    """Search-facing duration token (VidIQ-style: '1 Hour', '3 Hours')."""
    m = int(minutes or FULL_MINUTES_DEFAULT)
    if m >= 180:
        return "3 Hours"
    if m >= 120:
        return "2 Hours"
    if m >= 90:
        return "90 Min"
    if m >= 60:
        return "1 Hour"
    if m >= 30:
        return f"{m} Min"
    return f"{m} Min"


def format_youtube_title(
    *,
    topic: str,
    scene_hint: str = "",
    purpose: str = "Zum Schlafen",
    duration_minutes: int | None = None,
    research_keywords: list[str] | None = None,
) -> str:
    """
    Suchintention vor Branding (VidIQ-Style):
      {Topic-Keywords} | {1 Hour} | {Intent}
    Beispiel: Regen & Kamin Sounds | 1 Hour | Zum Schlafen

    Optional research_keywords (from YouTube step) enrich the promise.
    „Ohne Midroll“ bleibt in Beschreibung/Tags — nicht Titel-Lead.
    """
    promise = re.sub(r"\s+", " ", (topic or "").strip()) or "Ambient Sleep Sounds"
    if "—" in promise:
        promise = promise.split("—", 1)[0].strip()
    if " - " in promise and len(promise) > 60:
        promise = promise.split(" - ", 1)[0].strip()
    # Weave one distinctive research token into the topic lead (search intent).
    # Prefer single-token nouns over raw multi-word query dumps.
    ranked_kws = sorted(
        (
            re.sub(r"\s+", " ", str(kw or "").strip())
            for kw in (research_keywords or [])
        ),
        key=lambda t: (t.count(" "), len(t)),  # fewer words first
    )
    for token in ranked_kws:
        if not token or len(token) < 3:
            continue
        if token.casefold() in promise.casefold():
            continue
        if token.casefold() in {
            "sleep",
            "sleeping",
            "schlaafen",
            "schlafen",
            "ambient",
            "loop",
            "video",
            "music",
            "sounds",
            "hour",
            "hours",
            "deep",
            "soft",
        }:
            continue
        # Skip near-duplicates of the whole topic query
        if " " in token and all(
            part and part.casefold() in promise.casefold()
            for part in re.findall(r"[A-Za-zÄÖÜäöüß]{3,}", token)
        ):
            continue
        candidate = f"{promise} {token}"
        if len(candidate) <= 55:
            promise = candidate
            break
    # Soft append of scene only when it adds search tokens not already in topic
    scene = re.sub(r"\s+", " ", (scene_hint or "").strip())
    if scene and scene.casefold() not in promise.casefold() and len(scene) <= 28:
        # Prefer searchable compound: keep topic dominant
        if not any(
            tok and tok in promise.casefold()
            for tok in re.findall(r"[a-zäöüß]{4,}", scene.casefold())
        ):
            pass  # scene used only as weak hint below if title short
    purpose_s = (
        re.sub(r"\s+", " ", (purpose or "Zum Schlafen").strip()) or "Zum Schlafen"
    )
    dur = format_duration_label(duration_minutes)
    # Primary search shape
    parts = [promise, dur, purpose_s]
    title = " | ".join(parts)
    # If still very short, weave scene hint for extra tokens
    if len(title) < 40 and scene and scene.casefold() not in title.casefold():
        title = " | ".join([promise, scene[:40], dur, purpose_s])
    if len(title) > TITLE_MAX:
        title = " | ".join([promise, dur, purpose_s])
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
    """Description: search lead + duration + Midroll-Absicht + SEO chapters."""
    base = (base_description or "").strip()
    topic_s = (topic or "").strip() or "Ambient"
    dur = format_duration_label(duration_minutes)
    minutes = int(duration_minutes or FULL_MINUTES_DEFAULT)
    lines = [
        base
        or (
            f"{topic_s} — {dur} Ambient zum Schlafen und Entspannen. "
            f"Weiche Sounds, sanfte Bewegung, keine Stimme."
        ),
        "",
        f"Dauer: {minutes} Minuten ({dur}).",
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
            duration_minutes=duration_minutes or FULL_MINUTES_DEFAULT,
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
        "title_formula": "search_intent | duration | purpose",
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
