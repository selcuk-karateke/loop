from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .manifest import save_manifest, write_package_copy
from .models import RunManifest, Stage, Theme


REQUIRED_RAW = {
    "scene": ("scene_still.png", "scene_still.jpg", "scene.png"),
    "loop": ("loop.mp4", "video_loop.mp4", "clip.mp4"),
    "sfx": (),  # handled separately
}


def _first_existing(folder: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        p = folder / name
        if p.exists():
            return p
    return None


def discover_assets(run_dir: Path) -> dict[str, Path]:
    raw = run_dir / "raw"
    found: dict[str, Path] = {}
    scene = _first_existing(raw, REQUIRED_RAW["scene"])
    loop = _first_existing(raw, REQUIRED_RAW["loop"])
    if scene:
        found["scene"] = scene
    if loop:
        found["loop"] = loop
    # Collect all sfx_*.mp3 / ambient_*.mp3
    sfx_files = sorted(raw.glob("sfx_*.mp3")) + sorted(raw.glob("sfx_*.wav"))
    for i, p in enumerate(sfx_files):
        found[f"sfx_{i}"] = p
    thumb = _first_existing(raw, ("thumbnail.png", "thumbnail.jpg"))
    if thumb:
        found["thumbnail"] = thumb
    return found


def asset_gaps(assets: dict[str, Path]) -> list[str]:
    gaps: list[str] = []
    if "scene" not in assets:
        gaps.append("raw/scene_still.png (Higgsfield image)")
    if "loop" not in assets:
        gaps.append("raw/loop.mp4 (Higgsfield short video loop)")
    if not any(k.startswith("sfx_") for k in assets):
        gaps.append("raw/sfx_*.mp3 (Epidemic Sound / ambient beds)")
    return gaps


def write_generation_plan(run_dir: Path, theme: Theme, duration_minutes: int) -> Path:
    """Write prompts + model hints for the agent/MCP (no local API required)."""
    plan = {
        "topic": theme.title,
        "duration_minutes": duration_minutes,
        "steps": [
            {
                "id": "scene",
                "tool": "generate_image",
                "model": theme.image_model,
                "prompt": theme.scene_prompt.strip(),
                "save_as": "raw/scene_still.png",
            },
            {
                "id": "loop",
                "tool": "generate_video",
                "model": theme.video_model,
                "mode": "omni_reference",
                "medias_role": "start_image",
                "prompt": theme.video_prompt.strip(),
                "duration": theme.video_duration_seconds,
                "resolution_preview": theme.video_resolution_preview,
                "resolution_full": theme.video_resolution_full,
                "generate_audio": False,
                "save_as": "raw/loop.mp4",
            },
            {
                "id": "sfx",
                "tool": "search_sound_effects + download_sound_effect",
                "items": [s.model_dump() for s in theme.sfx],
                "save_as": "raw/sfx_<role>.mp3",
            },
            {
                "id": "thumbnail",
                "tool": "generate_image or extract from scene",
                "prompt": theme.thumbnail_prompt.strip(),
                "save_as": "raw/thumbnail.png",
            },
        ],
        "notes": [
            "Generation happens via Higgsfield MCP in Cursor (or official API later).",
            "Do not re-generate if raw files already exist — saves credits.",
            "Never publish to YouTube from this pipeline.",
        ],
    }
    path = run_dir / "meta" / "generation_plan.json"
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def default_sfx_gains(theme: Theme) -> dict[str, float]:
    return {s.role: s.gain_db for s in theme.sfx}


def build_preview(manifest: RunManifest, theme: Theme) -> dict[str, Any]:
    run_dir = Path(manifest.run_dir)
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError(
            "Missing raw assets:\n- "
            + "\n- ".join(gaps)
            + "\nGenerate via Higgsfield (see meta/generation_plan.json), then re-run preview."
        )

    preview_loops = int(theme.preview.get("loops", 3))
    mix_cfg = theme.mix or {}
    target_lufs = float(mix_cfg.get("target_lufs", -16))
    true_peak = float(mix_cfg.get("true_peak_db", -1.5))

    # Map sfx gains by filename role
    gains = default_sfx_gains(theme)
    sources: list[tuple[Path, float]] = []
    for key, path in assets.items():
        if not key.startswith("sfx_"):
            continue
        role = path.stem.replace("sfx_", "")
        gain = gains.get(role, -4.0)
        sources.append((path, gain))
    if not sources:
        raise FileNotFoundError("No sfx files found")

    loop_dur = ffmpeg_ops.media_duration(assets["loop"])
    audio_dur = loop_dur * preview_loops + 1.0
    bed_path = run_dir / "preview" / "ambient_bed.wav"
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=bed_path,
        duration_seconds=audio_dur,
        target_lufs=target_lufs,
        true_peak_db=true_peak,
    )

    preview_path = run_dir / "preview" / "preview.mp4"
    ffmpeg_ops.build_xfade_loop_preview(
        loop_clip=assets["loop"],
        audio_bed=bed_path,
        out_path=preview_path,
        repeats=preview_loops,
        width=1280,
        height=720,
    )

    thumb_src = assets.get("thumbnail") or assets["scene"]
    thumb_out = run_dir / "out" / "thumbnail.png"
    ffmpeg_ops.extract_thumbnail(thumb_src, thumb_out)
    shutil.copy2(thumb_out, run_dir / "preview" / "thumbnail.png")

    qc = ffmpeg_ops.qc_preview(preview_path)
    (run_dir / "meta" / "qc_preview.json").write_text(
        json.dumps(qc, indent=2) + "\n", encoding="utf-8"
    )

    manifest.assets = {k: str(v) for k, v in assets.items()}
    manifest.preview_path = str(preview_path)
    manifest.qc = qc
    manifest.stage = Stage.preview
    manifest.title = theme.title_de
    manifest.description = theme.description_de
    write_package_copy(manifest, theme)
    if preview_path.exists():
        shutil.copy2(preview_path, run_dir / "out" / "preview.mp4")
    save_manifest(manifest)
    return {"preview": str(preview_path), "qc": qc, "thumbnail": str(thumb_out)}


def build_full(manifest: RunManifest, theme: Theme, minutes: int | None = None) -> dict[str, Any]:
    run_dir = Path(manifest.run_dir)
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError("Missing raw assets for full render:\n- " + "\n- ".join(gaps))

    minutes = minutes or manifest.duration_minutes or int(theme.full.get("default_minutes", 60))
    target_seconds = minutes * 60
    loop_dur = ffmpeg_ops.media_duration(assets["loop"])
    # Number of hard loops needed (xfade across hours is expensive; use concat for full)
    loops = max(1, int(target_seconds / loop_dur) + 1)

    gains = default_sfx_gains(theme)
    sources: list[tuple[Path, float]] = []
    for key, path in assets.items():
        if not key.startswith("sfx_"):
            continue
        role = path.stem.replace("sfx_", "")
        sources.append((path, gains.get(role, -4.0)))

    bed_path = run_dir / "full" / "ambient_bed.wav"
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=bed_path,
        duration_seconds=float(target_seconds),
        target_lufs=float(theme.mix.get("target_lufs", -16)),
        true_peak_db=float(theme.mix.get("true_peak_db", -1.5)),
    )

    full_path = run_dir / "full" / f"full_{minutes}min_1080p.mp4"
    ffmpeg_ops.build_looped_video(
        loop_clip=assets["loop"],
        audio_bed=bed_path,
        out_path=full_path,
        loops=loops,
        width=1920,
        height=1080,
        crf=18,
    )

    # Trim exactly to target length
    trimmed = run_dir / "full" / f"full_{minutes}min_1080p_trim.mp4"
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(full_path),
            "-t",
            str(target_seconds),
            "-c",
            "copy",
            str(trimmed),
        ]
    )
    trimmed.replace(full_path)

    thumb_src = assets.get("thumbnail") or assets["scene"]
    thumb_out = run_dir / "out" / "thumbnail.png"
    ffmpeg_ops.extract_thumbnail(thumb_src, thumb_out)
    shutil.copy2(full_path, run_dir / "out" / full_path.name)

    manifest.full_path = str(full_path)
    manifest.duration_minutes = minutes
    manifest.stage = Stage.full
    write_package_copy(manifest, theme)
    save_manifest(manifest)
    return {"full": str(full_path), "minutes": minutes}
