"""30s draft and preview assemble.

Extracted from assemble.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .assemble_common import (
    DRAFT_HEIGHT,
    DRAFT_LOOP_UNIT_SECONDS,
    DRAFT_MIN_REPEATS,
    DRAFT_SECONDS,
    DRAFT_WIDTH,
    DRAFT_XFADE_SECONDS,
    SEAM_QC_XFADE_SECONDS,
    SeamCheckError,
    _mix_ambient,
    _record_qc,
    _repeats_for_duration,
    _require_raw_assets,
    _require_seam_qc_pass,
    _trim_copy_replace,
    discover_assets,
)
from .assemble_mix import collect_mix_sources, ensure_music_bed
from .loop_endpoint import require_assemble_loop_endpoints
from .manifest import save_manifest, write_package_copy
from .models import RunManifest, Stage, Theme


def _draft_loop_unit(run_dir: Path, loop_clip: Path) -> tuple[Path, float]:
    """
    Keep a short loop unit (~5s) so the 30s draft can contain ≥2 visible seams.
    Longer Seedance clips are trimmed to the first DRAFT_LOOP_UNIT_SECONDS.
    """
    dur = ffmpeg_ops.media_duration(loop_clip)
    if dur <= DRAFT_LOOP_UNIT_SECONDS + 0.35:
        return loop_clip, dur
    unit = run_dir / "preview" / "draft_loop_unit.mp4"
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(loop_clip),
            "-t",
            f"{DRAFT_LOOP_UNIT_SECONDS:.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-movflags",
            "+faststart",
            str(unit),
        ]
    )
    return unit, float(DRAFT_LOOP_UNIT_SECONDS)


def build_draft_30s(
    manifest: RunManifest,
    theme: Theme,
    *,
    music_gain_db: float | None = None,
) -> dict[str, Any]:
    """30s 480p draft with ≥2 visible xfade loop transitions (no 720p upscale)."""
    run_dir = Path(manifest.run_dir)
    require_assemble_loop_endpoints(run_dir)
    assets = _require_raw_assets(run_dir, "Missing raw assets:")

    # Ensure music bed exists when theme enables it
    if bool((theme.music or {}).get("enabled", True)):
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    mix_cfg = theme.mix or {}
    wizard = (manifest.research or {}).get("wizard") or {}
    clip_gain = wizard.get("clip_gain_db")
    sources = collect_mix_sources(
        assets,
        theme,
        music_gain_db=music_gain_db,
        clip_gain_db=float(clip_gain) if clip_gain is not None else None,
    )
    loop_unit, unit_dur = _draft_loop_unit(run_dir, assets["loop"])
    xfade = DRAFT_XFADE_SECONDS
    repeats = _repeats_for_duration(unit_dur, DRAFT_SECONDS, xfade=xfade)
    seam_repeats = DRAFT_MIN_REPEATS  # exactly ≥2 seams for the Prüfvorschau
    bed_path = run_dir / "preview" / "draft_bed.wav"
    _mix_ambient(sources, bed_path, DRAFT_SECONDS + 1.0, mix_cfg)
    draft_path = run_dir / "preview" / "draft_30s.mp4"
    # Always xfade-assemble at native Seedance draft resolution (480p).
    ffmpeg_ops.build_xfade_loop_preview(
        loop_clip=loop_unit,
        audio_bed=bed_path,
        out_path=draft_path,
        repeats=repeats,
        xfade_seconds=xfade,
        width=DRAFT_WIDTH,
        height=DRAFT_HEIGHT,
        transition="fade",
    )
    _trim_copy_replace(draft_path, DRAFT_SECONDS)

    # Seam-Check: 3 Loops / 2 Übergänge — fadeblack = sichtbar + ohne Geisterbild-Doppelfläche
    seam_path = run_dir / "preview" / "draft_seam_check.mp4"
    seam_bed = run_dir / "preview" / "draft_seam_bed.wav"
    seam_xfade = SEAM_QC_XFADE_SECONDS
    seam_dur = unit_dur * seam_repeats - seam_xfade * (seam_repeats - 1) + 0.5
    _mix_ambient(sources, seam_bed, seam_dur, mix_cfg)
    ffmpeg_ops.build_xfade_loop_preview(
        loop_clip=loop_unit,
        audio_bed=seam_bed,
        out_path=seam_path,
        repeats=seam_repeats,
        xfade_seconds=seam_xfade,
        width=DRAFT_WIDTH,
        height=DRAFT_HEIGHT,
        transition="fadeblack",
    )

    music_seam = None
    music_seam_qc: dict[str, Any] | None = None
    if "music" in assets:
        music_seam = run_dir / "preview" / "music_seam_check.wav"
        music_seam_qc = ffmpeg_ops.music_seam_check(assets["music"], music_seam)
        meta_dir = run_dir / "meta"
        meta_dir.mkdir(parents=True, exist_ok=True)
        (meta_dir / "music_seam_qc.json").write_text(
            json.dumps(music_seam_qc, indent=2) + "\n",
            encoding="utf-8",
        )

    qc = ffmpeg_ops.qc_preview(seam_path)
    qc["draft_width"] = DRAFT_WIDTH
    qc["draft_height"] = DRAFT_HEIGHT
    qc["xfade_seconds"] = xfade
    qc["loop_transitions"] = seam_repeats - 1
    qc["draft_repeats"] = repeats
    qc["draft_unit_seconds"] = unit_dur
    if music_seam_qc is not None:
        qc["music_seam"] = music_seam_qc
    # Hard gate: draft seam + QC + loop endpoints + music RMS (if music present)
    qc["required_before_1080p"] = True
    if (seam_repeats - 1) < 1:
        qc["passed"] = False
    try:
        _require_seam_qc_pass(qc, kind="draft", loop_unit=loop_unit)
    except SeamCheckError:
        qc["ok_for_1080p"] = False
        _record_qc(
            run_dir,
            manifest.run_id,
            qc,
            kind="draft",
            filename="qc_draft.json",
            ok_for_1080p=False,
        )
        manifest.qc = qc
        save_manifest(manifest)
        raise
    qc["ok_for_1080p"] = True
    _record_qc(
        run_dir,
        manifest.run_id,
        qc,
        kind="draft",
        filename="qc_draft.json",
        ok_for_1080p=bool(qc.get("ok_for_1080p")),
    )
    shutil.copy2(draft_path, run_dir / "out" / "draft_30s.mp4")
    shutil.copy2(seam_path, run_dir / "out" / "draft_seam_check.mp4")

    manifest.assets = {k: str(v) for k, v in assets.items()}
    manifest.preview_path = str(seam_path)
    manifest.qc = qc
    manifest.stage = Stage.preview
    save_manifest(manifest)
    return {
        "draft": str(draft_path),
        "seam_check": str(seam_path),
        "music_seam_check": str(music_seam) if music_seam else None,
        "duration_target": DRAFT_SECONDS,
        "repeats": repeats,
        "qc": qc,
        "has_music": "music" in assets,
        "plays_twice": False,
        "loop_transitions": seam_repeats - 1,
        "width": DRAFT_WIDTH,
        "height": DRAFT_HEIGHT,
    }


def build_preview(manifest: RunManifest, theme: Theme) -> dict[str, Any]:
    """Back-compat: preview uses the 30s draft path (creator guide)."""
    wizard = (manifest.research or {}).get("wizard") or {}
    music_gain = wizard.get("music_gain_db")
    result = build_draft_30s(
        manifest,
        theme,
        music_gain_db=float(music_gain) if music_gain is not None else None,
    )
    run_dir = Path(manifest.run_dir)
    draft = run_dir / "preview" / "draft_30s.mp4"
    if draft.exists():
        shutil.copy2(draft, run_dir / "preview" / "preview.mp4")
        shutil.copy2(draft, run_dir / "out" / "preview.mp4")
    assets = discover_assets(run_dir)
    thumb_src = assets.get("thumbnail") or assets.get("scene")
    thumb_out = None
    if thumb_src:
        thumb_out = run_dir / "out" / "thumbnail.png"
        ffmpeg_ops.extract_thumbnail(thumb_src, thumb_out)
    # Reload after draft mutated manifest on disk
    from .manifest import load_manifest

    manifest = load_manifest(run_dir)
    manifest.title = theme.title_de
    manifest.description = theme.description_de
    write_package_copy(manifest, theme)
    save_manifest(manifest)
    return {
        "preview": str(run_dir / "preview" / "preview.mp4"),
        "draft": result["draft"],
        "seam_check": result.get("seam_check"),
        "music_seam_check": result.get("music_seam_check"),
        "plays_twice": False,
        "loop_transitions": result.get("loop_transitions"),
        "width": result.get("width"),
        "height": result.get("height"),
        "qc": result["qc"],
        "thumbnail": str(thumb_out) if thumb_out else None,
    }
