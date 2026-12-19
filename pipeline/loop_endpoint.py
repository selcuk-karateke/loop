"""Hard gate: Seedance first and last frame must match (SSIM >= 0.65)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .assemble_common import REQUIRED_RAW, SeamCheckError, _first_existing

# First draft, then exactly one retry. A second fail aborts.
LOOP_ENDPOINT_MAX_ATTEMPTS = 2

_LOOP_FILES = (
    "loop.mp4",
    "loop_1080p.mp4",
    "loop_draft_480p.mp4",
    "video_loop.mp4",
    "clip.mp4",
)


def assemble_loop_path(run_dir: Path) -> Path | None:
    """Same preference as assemble: native 1080p, then draft loop."""
    return _first_existing(Path(run_dir) / "raw", REQUIRED_RAW["loop"])


def quarantine_rejected_loops(run_dir: Path) -> list[str]:
    """Move rejected loop files out of raw/ so assemble cannot pick them up."""
    run_dir = Path(run_dir)
    raw = run_dir / "raw"
    meta = run_dir / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    for name in _LOOP_FILES:
        src = raw / name
        if not src.exists():
            continue
        dest = meta / f"loop_endpoint_rejected_{name}"
        if dest.exists():
            dest.unlink()
        shutil.move(str(src), str(dest))
        moved.append(name)
    return moved


def check_loop_endpoints(video: Path, *, work_dir: Path) -> dict[str, Any]:
    return ffmpeg_ops.compare_loop_endpoints(Path(video), work_dir=work_dir)


def endpoint_failed(qc: dict[str, Any] | None) -> bool:
    if not qc:
        return True
    if qc.get("severity") == "fail":
        return True
    return not bool(qc.get("passed"))


def persist_loop_endpoint_qc(run_dir: Path, qc: dict[str, Any]) -> Path:
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    path = meta / "loop_endpoint_qc.json"
    path.write_text(json.dumps(qc, indent=2) + "\n", encoding="utf-8")
    return path


def require_assemble_loop_endpoints(run_dir: Path) -> dict[str, Any]:
    """
    Hard stop before draft, final loop, or Langvideo.
    Fail (SSIM < 0.65) quarantines the clip and raises. Warn band stays soft.
    """
    run_dir = Path(run_dir)
    video = assemble_loop_path(run_dir)
    if video is None:
        raise SeamCheckError(
            "Loop-Endpunkt Fail: kein Seedance-Clip für den Assemble."
        )
    work = run_dir / "meta" / "loop_endpoint_frames"
    qc = check_loop_endpoints(video, work_dir=work)
    persist_loop_endpoint_qc(run_dir, qc)
    if endpoint_failed(qc):
        quarantine_rejected_loops(run_dir)
        msg = str(qc.get("message") or "Loop-Endpunkt verletzt")
        raise SeamCheckError(
            f"{msg} Clip verworfen — kein Einbau in Draft, Final-Loop oder Langvideo."
        )
    return qc
