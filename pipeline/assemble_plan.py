"""Generation plan: prompts and model hints for the agent/MCP.

Extracted from assemble_common.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import json
from pathlib import Path

from .assemble_common import MUSIC_SECONDS
from .models import Theme


def write_generation_plan(run_dir: Path, theme: Theme, duration_minutes: int) -> Path:
    """Write prompts + model hints for the agent/MCP (no local API required)."""
    from .prompt_builder import prompts_for_generation

    prompts = prompts_for_generation(run_dir, theme)
    plan = {
        "topic": theme.title,
        "duration_minutes": duration_minutes,
        "steps": [
            {
                "id": "scene",
                "tool": "generate_image",
                "model": (
                    theme.image_model
                    if not str(theme.image_model or "").startswith("soul")
                    else "nano_banana_2_1"
                ),
                "prompt": prompts["scene"],
                "prompt_file": "meta/scene_prompt.txt",
                "save_as": "raw/scene_still.png",
            },
            {
                "id": "loop",
                "tool": "generate_video",
                "model": theme.video_model,
                "http_model": "bytedance/seedance-2.5/image-to-video",
                "mode": "omni_reference",
                # Original recipe: same still as start AND end for a cleaner loop
                "start_image": "raw/scene_still.png",
                "end_image": "raw/scene_still.png",
                "medias_role": "start_image",
                "prompt": prompts["seedance"],
                "prompt_file": "meta/seedance_prompt.txt",
                "duration": theme.video_duration_seconds,
                # HTTP draft workflow: draft:true forces 480p preview (not a normal 720p gen)
                "draft": True,
                "resolution_draft": "480p",
                "resolution_preview_legacy": theme.video_resolution_preview,
                "resolution_full": theme.video_resolution_full,
                "finalize_http_model": "bytedance/seedance-2.5/finalize-draft",
                "generate_audio": True,
                "save_as": "raw/loop.mp4",
                "save_request_id_as": "meta/seedance_draft_request_id.txt",
            },
            {
                "id": "sfx",
                "tool": "extract_audio from raw/loop.mp4 (Seedance soundtrack)",
                "fallback": "optional local sample beds — no Epidemic",
                "save_as": "raw/sfx_clip.wav",
            },
            {
                "id": "music",
                "tool": "pipeline.music_gen (3min lavfi aevalsrc pad + afade)",
                "save_as": "raw/music_bed.wav",
                "seconds": MUSIC_SECONDS,
                "note": "Not proven seamless until music_seam_check / mix review",
            },
            {
                "id": "ffmpeg_preview",
                "tool": "ffmpeg 30s draft assembled FROM the ~5s loop (≥2× seam check)",
                "save_as": "preview/draft_30s.mp4",
                "note": "Distinct from the 5s Seedance raw clip",
            },
            {
                "id": "thumbnail",
                "tool": "Higgsfield image from scene reference (or local copy/ffmpeg until generate)",
                "prompt": prompts["thumbnail"],
                "prompt_file": "meta/thumbnail_prompt.txt",
                "save_as": "raw/thumbnail.png",
                "note": "Loop-Entscheidung: ohne Text; Parameter Start/Ende/Dauer/Ton separat",
            },
            {
                "id": "package_copy",
                "tool": "theme.title_de / theme.description_de via write_package_copy — not OpenRouter",
                "save_as": ["out/title.txt", "out/description.txt"],
            },
        ],
        "notes": [
            "Plan + optional HTTP-Worker (pipeline.higgsfield). MCP alone ≠ unattended run.",
            "For higgsfield_same_draft: draft:true (480p), store request_id, then finalize-draft at 1080p.",
            "Do not re-generate if raw files already exist with matching provenance — saves credits.",
            "Never publish to YouTube from this pipeline.",
        ],
        "execution": {
            "higgsfield_backend": True,
            "higgsfield_module": "pipeline.higgsfield",
            "cli": "sleep-video generate --run <dir>",
            "api": "POST /api/runs/{id}/generate",
            "openrouter_examples": True,
            "music_gen": True,
            "ffmpeg": True,
            "notes": [
                "MCP-Plan allein belegt keinen automatischen Lauf.",
                "Worker nutzt offizielle HTTP-API (submit/poll/download/finalize).",
            ],
        },
    }
    path = run_dir / "meta" / "generation_plan.json"
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
