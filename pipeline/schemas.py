"""HTTP request-body schemas for the Loop API (View layer).

Routes import these; domain models stay in ``models.py``.
"""

from __future__ import annotations

import os

from pydantic import BaseModel, Field

from .run_payload import DEFAULT_AMBIENT_AUDIO_SOURCE
from .upload_defaults import (
    FULL_MINUTES_DEFAULT as _UPLOAD_MINUTES_DEFAULT,
    FULL_MINUTES_MAX,
    FULL_MINUTES_MIN,
    clamp_full_minutes,
)

FULL_MINUTES_DEFAULT = clamp_full_minutes(
    int(os.environ.get("SLEEP_VIDEO_FULL_MINUTES", str(_UPLOAD_MINUTES_DEFAULT)))
)


class StartBody(BaseModel):
    topic: str = ""
    look: str = ""
    # Langvideo 60–180 min (Default 60 / 1 Hour)
    minutes: int = Field(
        default=FULL_MINUTES_DEFAULT, ge=FULL_MINUTES_MIN, le=FULL_MINUTES_MAX
    )
    theme_id: str | None = None
    # Catalog niche id from step 1 (persisted for reload hydrate)
    niche_id: str | None = None
    reuse_assets_from: str | None = None
    # Default: no auto-research on run start (topic already chosen in UI)
    skip_research: bool = True
    # Soft override when niche check warns (UI „Trotzdem starten“)
    allow_niche_warning: bool = False


class NicheCheckBody(BaseModel):
    topic: str = ""


class CreateNicheBody(BaseModel):
    """User-defined niche (persisted under data/custom_niches.json)."""

    id: str | None = None
    label_de: str = ""
    default_look: str = ""
    keywords: list[str] | None = None
    notes_de: str | None = None
    default_topic: str | None = None
    live_keyword: str | None = None


class CompleteNicheLookBody(BaseModel):
    """Stichworte → sauberer default_look (OpenRouter). Optional Name vorschlagen."""

    keywords: str = ""
    name: str = ""
    fill_name: bool = False
    model: str | None = None


class ResearchPreviewBody(BaseModel):
    topic: str = ""
    # Default False: 24h-Cache nutzen; force=true für frischen Pull
    force: bool = False


class ScenesGenerateBody(BaseModel):
    """test_mode=True → three labeled sample copies; never the default path."""

    test_mode: bool = False
    force: bool = True


class SelectBody(BaseModel):
    option_id: str


class ApproveBody(BaseModel):
    approved: bool
    music_gain_db: float | None = None


class MusicGainBody(BaseModel):
    # Default: piano/music under ambient (−18)
    music_gain_db: float = Field(default=-18.0, ge=-40.0, le=0.0)


class ClipGainBody(BaseModel):
    clip_gain_db: float = Field(default=-3.0, ge=-40.0, le=6.0)


class AmbientAudioSourceBody(BaseModel):
    ambient_source: str = Field(default=DEFAULT_AMBIENT_AUDIO_SOURCE)


class AudioGenerateBody(BaseModel):
    ambient_source: str | None = None


class GenerateBody(BaseModel):
    force_scene: bool = False
    force_loop: bool = False
    finalize: bool = False


class PromptsUpdateBody(BaseModel):
    scene: str | None = None
    seedance: str | None = None
    thumbnail: str | None = None


class LookUpdate(BaseModel):
    topic: str
    look: str


class ExamplesGenerateBody(BaseModel):
    topic: str = ""
    model: str | None = None
    # UI fragt 1 Beispiel pro Kategorie; kurze Themen ohne Mindestlänge 3.
    per_category: int = Field(default=1, ge=1, le=5)


class LookVariantsBody(BaseModel):
    topic: str
    # UI fragt genau einen Look an (count=1). Mehrere Varianten bleiben möglich.
    count: int = Field(default=1, ge=1, le=8)
    model: str | None = None


class YouTubePublishBody(BaseModel):
    """Upload run video via OAuth videos.insert — requires explicit UI Freigabe."""

    privacy_status: str = Field(default="private")
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str = "10"
    allow_low_quality: bool = False
    # Ja-Nein Freigabe from step 7 — without this, PublishPort refuses upload
    confirmed: bool = False


class PlatformPublishBody(BaseModel):
    """Generic publish body for Instagram / TikTok / Spotify / Shopify."""

    confirmed: bool = False
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    allow_low_quality: bool = False
    caption: str | None = None
