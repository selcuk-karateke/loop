"""1080p final-loop assemble.

Extracted from assemble.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .assemble_common import (
    DRAFT_MIN_REPEATS,
    DRAFT_SECONDS,
    ENCODE_CRF,
    ENCODE_PRESET,
    FULL_XFADE_SECONDS,
    SEAM_QC_XFADE_SECONDS,
    SeamCheckError,
    _mix_ambient,
    _record_qc,
    _repeats_for_duration,
    _require_raw_assets,
    _require_seam_qc_pass,
    _trim_copy_replace,
    _unit_is_stale,
    discover_assets,
)
from .assemble_draft import _draft_loop_unit
from .assemble_mix import collect_mix_sources, ensure_music_bed
from .loop_endpoint import require_assemble_loop_endpoints
from .manifest import save_manifest
from .models import RunManifest, Stage, Theme


def _xfade_and_mux(
    unit: Path,
    *,
    video_out: Path,
    audio: Path,
    mux_out: Path,
    repeats: int,
    xfade: float,
    transition: str,
    duration: float,
) -> None:
    ffmpeg_ops.build_xfade_repeated_video(
        loop_clip=unit,
        out_path=video_out,
        repeats=repeats,
        xfade_seconds=xfade,
        width=None,  # already 1080p unit
        height=None,
        transition=transition,
        crf=ENCODE_CRF,
        preset=ENCODE_PRESET,
    )
    ffmpeg_ops.mux_video_copy_with_audio(
        video=video_out,
        audio=audio,
        out_path=mux_out,
        duration_seconds=duration,
    )


# Marker written next to creator_loop_block after a Seedance-only assemble.
CREATOR_BLOCK_SOURCE = "seedance-only"


def _scene_variation_units(
    run_dir: Path,
    *,
    primary_unit: Path,
    unit_dur: float,
) -> list[Path]:
    """
    Langvideo repeats only the Seedance unit.

    A Ken-Burns still of scene_still.png used to alternate with the animated
    clip. That cut from moving leaves to a near-frozen still and broke the
    endless loop. Stills stay on the thumbnail path, not in the video.
    """
    del run_dir, unit_dur
    return [primary_unit]


def build_final_loop(
    manifest: RunManifest,
    theme: Theme,
    *,
    music_gain_db: float | None = None,
    finalize_mode: str = "higgsfield_same_draft",
) -> dict[str, Any]:
    """
    Short 1080p loop check — same soft xfade seams as the 480p draft.
    Creator: Seedance first+last frame loop, soft joins, separate continuous music.
    finalize_mode:
      - higgsfield_same_draft (default): Seedance finalize-draft → 1080p, then local mux
      - local_ffmpeg_1080p: FFmpeg scale/pad stretch of the 480p loop (fallback)
    """
    run_dir = Path(manifest.run_dir)
    require_assemble_loop_endpoints(run_dir)
    assets = _require_raw_assets(run_dir, "Missing raw assets for final loop:")

    if bool((theme.music or {}).get("enabled", True)):
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    wizard = (manifest.research or {}).get("wizard") or {}
    gain = (
        music_gain_db
        if music_gain_db is not None
        else (
            float(wizard["music_gain_db"])
            if wizard.get("music_gain_db") is not None
            else None
        )
    )
    clip_gain = (
        float(wizard["clip_gain_db"])
        if wizard.get("clip_gain_db") is not None
        else None
    )
    sources = collect_mix_sources(
        assets, theme, music_gain_db=gain, clip_gain_db=clip_gain
    )

    # Durable native 1080 via finalize-draft (keeps raw/loop_1080p.mp4).
    from .higgsfield import ensure_native_1080_loop

    allow_fallback = bool(wizard.get("allow_ffmpeg_upscale", True))
    if finalize_mode == "local_ffmpeg_1080p":
        allow_fallback = True
    ensured = ensure_native_1080_loop(
        manifest,
        finalize_mode=finalize_mode,
        allow_ffmpeg_fallback=allow_fallback,
    )
    loop_src = Path(ensured["path"])
    used_mode = (
        "higgsfield_same_draft"
        if ensured.get("native")
        else str(ensured.get("finalize_mode") or "local_ffmpeg_1080p")
    )
    upscale_note = str(ensured.get("note") or "")
    if upscale_note and upscale_note not in (manifest.notes or []):
        manifest.notes.append(upscale_note)
    assets = discover_assets(run_dir)

    # Same short unit idea as draft → ≥2 visible soft seams in ~30s
    loop_unit, unit_dur = _draft_loop_unit(run_dir, loop_src)
    unit_video = run_dir / "preview" / "final_unit_1080p_video.mp4"
    source_was_sub_1080 = (not bool(ensured.get("native"))) or ffmpeg_ops.is_sub_1080_source(
        loop_unit
    )
    # Rebuild unit whenever source is newer than cached unit (stale upscale fix).
    if _unit_is_stale(unit_video, loop_src):
        ffmpeg_ops.encode_unit_1080p_video_only(
            loop_unit, unit_video, crf=ENCODE_CRF, preset=ENCODE_PRESET
        )
    unit_dur = ffmpeg_ops.media_duration(unit_video)
    if source_was_sub_1080:
        note = (
            "1080p unit from sub-1080 source (lanczos upscale) — "
            "prefer Higgsfield finalize-draft for native 1080p"
        )
        if note not in (manifest.notes or []):
            manifest.notes.append(note)
        if not upscale_note:
            upscale_note = note

    xfade = FULL_XFADE_SECONDS
    repeats = _repeats_for_duration(unit_dur, DRAFT_SECONDS, xfade=xfade)
    seam_repeats = DRAFT_MIN_REPEATS

    bed_path = run_dir / "preview" / "final_loop_bed.wav"
    _mix_ambient(sources, bed_path, DRAFT_SECONDS + 1.0, theme.mix)

    # Soft xfade video (Creator: no hard cut) + separate continuous music bed
    video_xfade = run_dir / "preview" / "final_loop_1080p_video.mp4"
    out_path = run_dir / "preview" / "final_loop_1080p.mp4"
    _xfade_and_mux(
        unit_video,
        video_out=video_xfade,
        audio=bed_path,
        mux_out=out_path,
        repeats=repeats,
        xfade=xfade,
        transition="fade",
        duration=DRAFT_SECONDS,
    )
    _trim_copy_replace(out_path, DRAFT_SECONDS)

    # Seam-Check like draft: fadeblack, ≥2 soft transitions (QC-visible)
    seam_xfade = SEAM_QC_XFADE_SECONDS
    seam_bed = run_dir / "preview" / "final_loop_seam_bed.wav"
    seam_dur = unit_dur * seam_repeats - seam_xfade * (seam_repeats - 1) + 0.5
    _mix_ambient(sources, seam_bed, seam_dur, theme.mix)
    seam_video = run_dir / "preview" / "final_loop_seam_video.mp4"
    seam = run_dir / "preview" / "final_loop_seam_check.mp4"
    _xfade_and_mux(
        unit_video,
        video_out=seam_video,
        audio=seam_bed,
        mux_out=seam,
        repeats=seam_repeats,
        xfade=seam_xfade,
        transition="fadeblack",
        duration=seam_dur,
    )

    unit_mux = run_dir / "preview" / "final_unit_1080p.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=unit_video,
        audio=bed_path,
        out_path=unit_mux,
        duration_seconds=min(unit_dur, DRAFT_SECONDS),
    )
    shutil.copy2(out_path, run_dir / "out" / "final_loop_1080p.mp4")
    shutil.copy2(unit_mux, run_dir / "out" / "final_unit_1080p.mp4")
    shutil.copy2(seam, run_dir / "out" / "final_loop_seam_check.mp4")

    qc = ffmpeg_ops.qc_preview(seam)
    qc["loop_transitions"] = seam_repeats - 1
    qc["xfade_seconds"] = xfade
    qc["native_1080_source"] = bool(ensured.get("native")) and not source_was_sub_1080
    qc["loop_1080_source"] = ensured.get("source")
    qc["extend_method"] = "xfade"
    qc["width"] = 1920
    qc["height"] = 1080
    qc["encode_crf"] = ENCODE_CRF
    qc["encode_preset"] = ENCODE_PRESET
    try:
        _require_seam_qc_pass(qc, kind="final_loop", loop_unit=unit_video)
    except SeamCheckError:
        _record_qc(
            run_dir,
            manifest.run_id,
            qc,
            kind="final_loop",
            filename="qc_final_loop.json",
            ok_for_1080p=False,
        )
        manifest.qc = qc
        save_manifest(manifest)
        raise
    _record_qc(
        run_dir,
        manifest.run_id,
        qc,
        kind="final_loop",
        filename="qc_final_loop.json",
        ok_for_1080p=bool(qc.get("passed")),
    )
    manifest.stage = Stage.preview
    save_manifest(manifest)
    return {
        "final_loop": str(out_path),
        "final_unit": str(unit_mux),
        "seam_check": str(seam),
        "finalize_mode": used_mode,
        "finalize_mode_requested": finalize_mode,
        "native_1080": bool(ensured.get("native")),
        "loop_1080_path": str(loop_src),
        "upscale": upscale_note,
        "qc": qc,
        "mix_preserved": True,
        "video_reencoded": "xfade_1080p",
        "extend_method": "xfade",
        "loop_transitions": seam_repeats - 1,
        "width": 1920,
        "height": 1080,
        "note": (
            "Creator: Seedance-Loop mit softem xfade (wie Kurzvorschau), "
            "Musik separat durchgehend unter dem Video. "
            + (upscale_note or "")
        ),
    }
