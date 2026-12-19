"""Ensure a 9:16 vertical render for TikTok / Instagram Reels."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import ffmpeg_ops
from ..youtube_upload import resolve_publish_video

VERTICAL_REL = "out/vertical_9x16.mp4"
VERTICAL_META_REL = "meta/vertical_9x16.json"


def ensure_vertical_9x16(
    run_dir: Path,
    *,
    mode: str = "crop",
    allow_low_quality: bool = False,
    force: bool = False,
    source: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """
    Return ``out/vertical_9x16.mp4``, building it from the publish video if needed.

    Default mode is center-crop (TikTok/Reels friendly). Letterbox available via
    ``mode="letterbox"``.
    """
    run_dir = Path(run_dir)
    out = run_dir / VERTICAL_REL
    meta_path = run_dir / VERTICAL_META_REL
    if source is None:
        source, src_meta = resolve_publish_video(
            run_dir, allow_low_quality=allow_low_quality
        )
    else:
        source = Path(source)
        src_meta = {"path": str(source), "rel": source.name}

    need = force or not out.is_file()
    if out.is_file() and source.is_file() and not force:
        try:
            if out.stat().st_mtime < source.stat().st_mtime:
                need = True
        except OSError:
            need = True

    if need:
        ffmpeg_ops.export_vertical_9x16(source, out, mode=mode)
        meta = {
            "path": str(out),
            "rel": VERTICAL_REL,
            "source": str(source),
            "mode": mode,
            "width": 1080,
            "height": 1920,
            "aspect": "9:16",
            "source_meta": src_meta,
        }
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return out, meta

    meta: dict[str, Any] = {
        "path": str(out),
        "rel": VERTICAL_REL,
        "source": str(source),
        "mode": mode,
        "width": 1080,
        "height": 1920,
        "aspect": "9:16",
        "source_meta": src_meta,
        "reused": True,
    }
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = {**loaded, **meta}
        except (OSError, json.JSONDecodeError):
            pass
    return out, meta
