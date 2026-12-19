"""Shared assemble constants, asset discovery, and seam/step helpers.

Plan: assemble_plan. Mix: assemble_mix.
Extracted from assemble.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from . import ffmpeg_ops


REQUIRED_RAW = {
    "scene": ("scene_still.png", "scene_still.jpg", "scene.png"),
    # Prefer durable native 1080 artefact from finalize-draft when present.
    "loop": ("loop_1080p.mp4", "loop.mp4", "video_loop.mp4", "clip.mp4"),
    "sfx": (),  # handled separately
}

DRAFT_SECONDS = 30.0
MUSIC_SECONDS = 180.0  # music bed generator length (loopable stem)
# Soft creator block length — independent of full video minutes.
CREATOR_BLOCK_SECONDS = 120.0
# Seedance draft:true is 480p — never upscale the 30s Prüfvorschau to 720p.
DRAFT_WIDTH = 854
DRAFT_HEIGHT = 480
# ≥3 repeats → ≥2 xfade seams (chapters-14 / risks-and-gaps).
DRAFT_MIN_REPEATS = 3
# Short unit so a 30s window can contain multiple visible loop transitions.
DRAFT_LOOP_UNIT_SECONDS = 5.0
# Ambient crossfade defaults (see ffmpeg_ops + seamless-video-transitions rule).
DRAFT_XFADE_SECONDS = 1.0
FULL_XFADE_SECONDS = 1.5
SEAM_QC_XFADE_SECONDS = 0.4
ENCODE_CRF = 18
ENCODE_PRESET = "slow"


class SeamCheckError(RuntimeError):
    """Seam-Check failed — stop the run (no silent continue)."""


def _require_seam_qc_pass(
    qc: dict[str, Any],
    *,
    kind: str,
    loop_unit: Path | None = None,
) -> dict[str, Any]:
    """
    Hard gate: stream/silence QC plus first/last-frame loop check on the unit.
    Raises SeamCheckError instead of only setting ok_for_1080p=False.
    """
    reasons: list[str] = []
    if not qc.get("passed"):
        reasons.append(
            "Basis-QC fehlgeschlagen "
            f"(video={qc.get('has_video')} audio={qc.get('has_audio')} "
            f"duration={qc.get('duration_seconds')} "
            f"silence_events={qc.get('silence_events')})"
        )

    endpoint: dict[str, Any] | None = None
    if loop_unit is not None and Path(loop_unit).exists():
        work = Path(loop_unit).parent / "_seam_loop_endpoint_qc"
        endpoint = ffmpeg_ops.compare_loop_endpoints(Path(loop_unit), work_dir=work)
        qc["loop_endpoint"] = endpoint
        # Graduated: only severity=fail hard-stops; warn stays soft.
        if not endpoint.get("passed"):
            reasons.append(str(endpoint.get("message") or "Loop-Endpunkt verletzt"))
        elif endpoint.get("warning") or endpoint.get("severity") == "warn":
            qc["loop_endpoint_warning"] = str(
                endpoint.get("message") or "Loop-Endpunkt Warnung"
            )

    music_seam = qc.get("music_seam")
    if isinstance(music_seam, dict) and not music_seam.get("passed", True):
        reasons.append(
            str(music_seam.get("message") or "Musik-Seam RMS-Gate verletzt")
        )
    elif isinstance(music_seam, dict) and (
        music_seam.get("warning") or music_seam.get("severity") == "warn"
    ):
        qc["music_seam_warning"] = str(
            music_seam.get("message") or "Musik-Seam Warnung"
        )

    if reasons:
        qc["passed"] = False
        qc["ok_for_1080p"] = False
        qc["seam_hard_fail"] = True
        qc["seam_fail_reasons"] = reasons
        raise SeamCheckError(
            f"Seam-Check ({kind}) — Lauf gestoppt: " + " | ".join(reasons)
        )
    qc["seam_hard_fail"] = False
    return qc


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
    music = _first_existing(
        raw,
        ("music_bed.wav", "music.wav", "music_bed.mp3", "music.mp3"),
    )
    if music:
        found["music"] = music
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
        gaps.append("raw/sfx_clip.wav oder raw/sfx_*.mp3 (Seedance-Tonspur / ambient beds)")
    return gaps


def _repeats_for_duration(
    clip_dur: float, target: float, xfade: float = FULL_XFADE_SECONDS
) -> int:
    if clip_dur <= xfade + 0.2:
        return max(DRAFT_MIN_REPEATS, int(math.ceil(target / max(clip_dur, 0.1))))
    # target ≈ clip*r - xfade*(r-1)
    r = (target - xfade) / (clip_dur - xfade)
    return max(DRAFT_MIN_REPEATS, int(math.ceil(r)))


def _require_raw_assets(run_dir: Path, message: str) -> dict[str, Path]:
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError(message + "\n- " + "\n- ".join(gaps))
    return assets


def _mix_ambient(
    sources: list[tuple[Path, float]],
    out_path: Path,
    duration_seconds: float,
    mix_cfg: dict[str, Any],
    on_progress: Any | None = None,
) -> None:
    kwargs: dict[str, Any] = {
        "sources": sources,
        "out_path": out_path,
        "duration_seconds": duration_seconds,
        "target_lufs": float(mix_cfg.get("target_lufs", -16)),
        "true_peak_db": float(mix_cfg.get("true_peak_db", -1.5)),
    }
    if on_progress is not None:
        kwargs["on_progress"] = on_progress
    ffmpeg_ops.mix_ambient_audio(**kwargs)


def _trim_copy_replace(path: Path, seconds: float) -> None:
    trimmed = path.with_name(f"{path.stem}_trim{path.suffix}")
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(path),
            "-t",
            f"{seconds:.3f}",
            "-c",
            "copy",
            str(trimmed),
        ]
    )
    trimmed.replace(path)


def _unit_is_stale(unit: Path, source: Path) -> bool:
    if not unit.exists():
        return True
    try:
        return unit.stat().st_mtime < source.stat().st_mtime
    except OSError:
        return True


def _record_qc(
    run_dir: Path,
    run_id: str,
    qc: dict[str, Any],
    *,
    kind: str,
    filename: str,
    ok_for_1080p: bool,
) -> None:
    rel = f"meta/{filename}"
    (run_dir / "meta" / filename).write_text(
        json.dumps(qc, indent=2) + "\n", encoding="utf-8"
    )
    try:
        from . import db as loop_db

        loop_db.insert_qc(
            run_id,
            kind=kind,
            payload=qc,
            path=rel,
            ok_for_1080p=ok_for_1080p,
        )
    except Exception:  # noqa: BLE001
        pass
