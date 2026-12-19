"""Long-form full assemble.

Extracted from assemble.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .assemble_common import (
    CREATOR_BLOCK_SECONDS,
    ENCODE_CRF,
    ENCODE_PRESET,
    FULL_XFADE_SECONDS,
    _mix_ambient,
    _repeats_for_duration,
    _require_raw_assets,
    _unit_is_stale,
    discover_assets,
)
from .assemble_draft import _draft_loop_unit
from .assemble_mix import collect_mix_sources, ensure_music_bed
from .assemble_final import CREATOR_BLOCK_SOURCE, _scene_variation_units
from .loop_endpoint import require_assemble_loop_endpoints
from .manifest import save_manifest, write_package_copy
from .models import RunManifest, Stage, Theme


def build_full(
    manifest: RunManifest,
    theme: Theme,
    minutes: int | None = None,
    on_progress: Any | None = None,
) -> dict[str, Any]:
    """
    Creator Langvideo: soft xfade Seedance-Loop, separate continuous music under video.
    Builds a 2–3 min soft-loop block, then extends with soft joins to 1.5–3h.
    Optional on_progress(percent: int, step: str) for UI job polling.
    """
    def _progress(percent: float, step: str, eta_seconds: float | None = None) -> None:
        if on_progress is None:
            return
        try:
            on_progress(float(percent), str(step), eta_seconds)
        except TypeError:
            try:
                on_progress(int(round(percent)), str(step))
            except Exception:  # noqa: BLE001 — progress must never break render
                pass
        except Exception:  # noqa: BLE001 — progress must never break render
            pass

    run_dir = Path(manifest.run_dir)
    _progress(5, "Assets prüfen")
    require_assemble_loop_endpoints(run_dir)
    assets = _require_raw_assets(run_dir, "Missing raw assets for full render:")

    if bool((theme.music or {}).get("enabled", True)):
        _progress(15, "Musikbett sicherstellen (separat, durchgehend)")
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    minutes = minutes or manifest.duration_minutes or int(
        theme.full.get("default_minutes", 60)
    )
    target_seconds = minutes * 60
    xfade = FULL_XFADE_SECONDS

    wizard = (manifest.research or {}).get("wizard") or {}
    music_gain = wizard.get("music_gain_db")
    clip_gain = wizard.get("clip_gain_db")
    sources = collect_mix_sources(
        assets,
        theme,
        music_gain_db=float(music_gain) if music_gain is not None else None,
        clip_gain_db=float(clip_gain) if clip_gain is not None else None,
    )

    def _minute_label(prefix: str, done_s: float, total_s: float) -> str:
        # Same rounding for both sides — avoids "181 von 182" when done==total
        total_m = max(1, int(round(float(total_s) / 60.0)))
        done_m = max(0, min(total_m, int(round(float(done_s) / 60.0))))
        return f"{prefix} · Minute {done_m} von {total_m}"

    # Continuous separate bed for the whole runtime (Umgebungston + Musiksample)
    bed_path = run_dir / "full" / "ambient_bed.wav"
    bed_ok = False
    if bed_path.exists():
        try:
            bed_ok = ffmpeg_ops.media_duration(bed_path) >= float(target_seconds) - 1.0
        except Exception:  # noqa: BLE001
            bed_ok = False
    if bed_ok:
        _progress(44, "Musikbett vorhanden — überspringen")
    else:
        _progress(
            30,
            _minute_label(
                "Audio-Mix (Ambiente + Musik)", 0.0, float(target_seconds)
            ),
        )

        def _audio_prog(done: float, total: float | None) -> None:
            tot = float(total or target_seconds)
            frac = min(1.0, max(0.0, done / max(1.0, tot)))
            pct = 30 + int(round(frac * 14))  # 30→44
            _progress(
                pct, _minute_label("Audio-Mix (Ambiente + Musik)", done, tot)
            )

        _mix_ambient(
            sources,
            bed_path,
            float(target_seconds),
            theme.mix,
            on_progress=_audio_prog,
        )

    _progress(45, "1080p-Loop-Einheit vorbereiten")
    unit = run_dir / "preview" / "final_unit_1080p_video.mp4"
    from .higgsfield import ensure_native_1080_loop

    finalize_mode = str(
        wizard.get("finalize_mode") or "higgsfield_same_draft"
    )
    allow_fallback = bool(wizard.get("allow_ffmpeg_upscale", True))
    if finalize_mode == "local_ffmpeg_1080p":
        allow_fallback = True
    ensured = ensure_native_1080_loop(
        manifest,
        finalize_mode=finalize_mode,
        allow_ffmpeg_fallback=allow_fallback,
    )
    loop_src = Path(ensured["path"])
    if ensured.get("note") and str(ensured["note"]) not in (manifest.notes or []):
        manifest.notes.append(str(ensured["note"]))
    if not ensured.get("native"):
        note = (
            "Langvideo: loop_1080p nicht native — Finalize-Draft empfohlen "
            "(HIGGSFIELD_ALLOW_HTTP=1 + API-Key + gültige draft UUID)."
        )
        if note not in (manifest.notes or []):
            manifest.notes.append(note)

    loop_unit, _ = _draft_loop_unit(run_dir, loop_src)
    if _unit_is_stale(unit, loop_src):
        if ffmpeg_ops.is_sub_1080_source(loop_unit) and not ensured.get("native"):
            manifest.notes.append(
                "1080p unit via lanczos upscale (sub-1080 source)"
            )
        ffmpeg_ops.encode_unit_1080p_video_only(
            loop_unit, unit, crf=ENCODE_CRF, preset=ENCODE_PRESET
        )

    unit_dur = ffmpeg_ops.media_duration(unit)
    # Only the Seedance unit — no Ken-Burns still cut into the Langvideo.
    variation_units = _scene_variation_units(
        run_dir, primary_unit=unit, unit_dur=unit_dur
    )
    # Creator: ~2 min soft-loop block (independent of full minutes)
    block_target = float(CREATOR_BLOCK_SECONDS)
    block_repeats = _repeats_for_duration(unit_dur, block_target, xfade=xfade)
    block = run_dir / "full" / "creator_loop_block_1080p.mp4"
    block_marker = run_dir / "full" / "creator_loop_block.source"
    block_ok = False
    if (
        block.exists()
        and len(variation_units) <= 1
        and block_marker.is_file()
        and block_marker.read_text(encoding="utf-8").strip() == CREATOR_BLOCK_SOURCE
    ):
        try:
            block_ok = ffmpeg_ops.media_duration(block) >= block_target * 0.85
        except Exception:  # noqa: BLE001
            block_ok = False
    if block_ok:
        _progress(74, "Creator-Loop-Block vorhanden — überspringen")
    else:
        _progress(60, "Creator-Loop-Block (Seedance-Loop xfade)")

        block_eta: dict[str, float | None] = {"seconds": None}

        def _block_eta(seconds: float | None) -> None:
            block_eta["seconds"] = seconds

        def _block_prog(done: float, total: float | None) -> None:
            tot = float(total or block_target)
            frac = min(1.0, max(0.0, done / max(1.0, tot)))
            pct = 60.0 + frac * 14.0  # 60→74
            _progress(
                pct,
                f"Creator-Loop-Block · {done:.1f}s / {tot:.1f}s",
                block_eta["seconds"],
            )

        ffmpeg_ops.build_xfade_repeated_video(
            loop_clip=unit,
            out_path=block,
            repeats=block_repeats,
            xfade_seconds=xfade,
            width=None,  # already 1080p unit
            height=None,
            transition="fade",
            crf=ENCODE_CRF,
            preset=ENCODE_PRESET,
            on_progress=_block_prog,
            on_eta=_block_eta,
        )
        block_marker.write_text(CREATOR_BLOCK_SOURCE + "\n", encoding="utf-8")
        note = (
            f"Langvideo: Seedance-Loop only, {block_repeats}× xfade={xfade}s"
        )
        if note not in (manifest.notes or []):
            manifest.notes.append(note)
    block_dur = ffmpeg_ops.media_duration(block)
    # Creator: soft seams live INSIDE the 2–3 min block. Extending to 1.5–3h is
    # timeline duplication — stream-copy concat (seconds), not another xfade
    # re-encode of the whole Langvideo (was multi-hour).
    full_repeats = max(
        1, int(math.ceil(float(target_seconds) / max(block_dur, 0.1)))
    )

    _progress(
        75,
        _minute_label(
            "Langvideo erweitern (Kopie)", 0.0, float(target_seconds)
        ),
    )
    video_long = run_dir / "full" / f"full_{minutes}min_video_only.mp4"
    # Drop leftover slow xfade/chain temps from older runs
    for stale in (run_dir / "full").glob(f"full_{minutes}min_video_only_*.mp4"):
        stale.unlink(missing_ok=True)
    _progress(
        80,
        f"Langvideo erweitern — {full_repeats}× Block per Stream-Copy",
    )
    ffmpeg_ops.concat_stream_copy(block, video_long, times=full_repeats)
    _progress(
        87,
        _minute_label(
            "Langvideo erweitern",
            float(target_seconds),
            float(target_seconds),
        ),
    )

    _progress(88, "Final-Mix — Video + durchgehende Musik muxen")
    full_path = run_dir / "full" / f"full_{minutes}min_1080p.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=video_long,
        audio=bed_path,
        out_path=full_path,
        duration_seconds=float(target_seconds),
    )

    _progress(95, "Titelbild + Ausgabe speichern")
    thumb_out = run_dir / "out" / "thumbnail.png"
    selected_thumb = assets.get("thumbnail")
    if selected_thumb and selected_thumb.exists():
        # Keep the chosen Banana/YouTube thumb; do not downscale it to 1280×720.
        shutil.copy2(selected_thumb, thumb_out)
    else:
        ffmpeg_ops.extract_thumbnail(assets["scene"], thumb_out)
    shutil.copy2(full_path, run_dir / "out" / full_path.name)

    manifest.full_path = str(full_path)
    manifest.duration_minutes = minutes
    manifest.stage = Stage.full
    write_package_copy(manifest, theme)
    save_manifest(manifest)
    _progress(100, "Langvideo fertig")
    return {
        "full": str(full_path),
        "minutes": minutes,
        "has_music": "music" in assets,
        "extend_method": "stream_copy_creator_block",
        "unit": str(unit),
        "creator_block": str(block),
        "block_seconds": block_dur,
        "video_reencode": False,
        "music_continuous_separate": True,
        "xfade_seconds": xfade,
        "creator_block_seconds": block_target,
        "encode_crf": ENCODE_CRF,
        "encode_preset": ENCODE_PRESET,
        "variation_units": len(variation_units),
        "native_1080": bool(ensured.get("native")),
        "loop_1080_source": ensured.get("source"),
        "loop_1080_path": str(loop_src),
    }
