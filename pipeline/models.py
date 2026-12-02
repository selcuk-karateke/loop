from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class Stage(str, Enum):
    research = "research"
    assets = "assets"
    preview = "preview"
    full = "full"
    done = "done"


class SfxSpec(BaseModel):
    query: str
    role: str
    gain_db: float = 0.0
    id: str | None = None
    title: str | None = None
    file: str | None = None


class Theme(BaseModel):
    id: str
    title: str
    title_de: str
    description_de: str
    tags: list[str] = Field(default_factory=list)
    scene_prompt: str
    video_prompt: str
    thumbnail_prompt: str
    image_model: str = "soul_cinematic"
    video_model: str = "seedance_2_5"
    video_duration_seconds: int = 5
    video_resolution_preview: str = "720p"
    video_resolution_full: str = "1080p"
    sfx: list[SfxSpec] = Field(default_factory=list)
    music: dict[str, Any] = Field(default_factory=dict)
    mix: dict[str, Any] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    full: dict[str, Any] = Field(default_factory=dict)


class JobRecord(BaseModel):
    job_id: str
    kind: str
    model: str | None = None
    status: str = "submitted"
    result_url: str | None = None
    local_path: str | None = None
    prompt: str | None = None
    credits: float | None = None
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class AssetProvenance(BaseModel):
    """Per-file origin: prompt, model, settings, inputs — for reuse & credit audit."""

    path: str
    sha256: str
    kind: str
    prompt: str | None = None
    model: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None
    source: str = "unknown"  # higgsfield_http | sample | reused | extracted | music_gen | local
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ApprovalBinding(BaseModel):
    """Freigabe gebunden an konkrete Datei-Hashes und Mix-Werte."""

    stage: str  # draft | final_loop
    file_hashes: dict[str, str] = Field(default_factory=dict)
    music_gain_db: float | None = None
    clip_gain_db: float | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    approved_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class RunManifest(BaseModel):
    run_id: str
    topic: str
    theme_id: str
    duration_minutes: int
    stage: Stage = Stage.assets
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    run_dir: str
    jobs: list[JobRecord] = Field(default_factory=list)
    assets: dict[str, str] = Field(default_factory=dict)
    provenance: list[AssetProvenance] = Field(default_factory=list)
    approvals: list[ApprovalBinding] = Field(default_factory=list)
    preview_path: str | None = None
    full_path: str | None = None
    title: str | None = None
    description: str | None = None
    research: dict[str, Any] = Field(default_factory=dict)
    qc: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    # Own product decisions (not inferred from Creator guide)
    decisions: dict[str, Any] = Field(
        default_factory=lambda: {
            "thumbnail_no_text": True,
            "target_lufs": -16,
            "true_peak_db": -1.5,
            "notes": {
                "thumbnail_no_text": "Loop-Entscheidung — Creator oft 2–4 Wörter im Bild",
                "target_lufs": "Loop-Wahl für Sleep-Mix",
                "true_peak_db": "Loop-Wahl True-Peak-Grenzwert",
            },
        }
    )

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def path(self) -> Path:
        return Path(self.run_dir)
