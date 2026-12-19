"""Stable import surface for FFmpeg assemble steps.

Step modules: assemble_draft, assemble_final, assemble_full.
Shared: assemble_common, assemble_plan, assemble_mix.
"""

from __future__ import annotations

from .assemble_common import (
    CREATOR_BLOCK_SECONDS,
    DRAFT_HEIGHT,
    DRAFT_LOOP_UNIT_SECONDS,
    DRAFT_MIN_REPEATS,
    DRAFT_SECONDS,
    DRAFT_WIDTH,
    DRAFT_XFADE_SECONDS,
    ENCODE_CRF,
    ENCODE_PRESET,
    FULL_XFADE_SECONDS,
    MUSIC_SECONDS,
    REQUIRED_RAW,
    SEAM_QC_XFADE_SECONDS,
    SeamCheckError,
    asset_gaps,
    discover_assets,
)
from .assemble_draft import build_draft_30s, build_preview
from .assemble_final import build_final_loop
from .assemble_full import build_full
from .assemble_mix import (
    collect_mix_sources,
    default_sfx_gains,
    ensure_music_bed,
    mix_mode_for_assets,
)
from .assemble_plan import write_generation_plan

__all__ = [
    "CREATOR_BLOCK_SECONDS",
    "DRAFT_HEIGHT",
    "DRAFT_LOOP_UNIT_SECONDS",
    "DRAFT_MIN_REPEATS",
    "DRAFT_SECONDS",
    "DRAFT_WIDTH",
    "DRAFT_XFADE_SECONDS",
    "ENCODE_CRF",
    "ENCODE_PRESET",
    "FULL_XFADE_SECONDS",
    "MUSIC_SECONDS",
    "REQUIRED_RAW",
    "SEAM_QC_XFADE_SECONDS",
    "SeamCheckError",
    "asset_gaps",
    "build_draft_30s",
    "build_final_loop",
    "build_full",
    "build_preview",
    "collect_mix_sources",
    "default_sfx_gains",
    "discover_assets",
    "ensure_music_bed",
    "mix_mode_for_assets",
    "write_generation_plan",
]
