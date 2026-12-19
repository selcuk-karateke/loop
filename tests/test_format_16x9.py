"""Scene stills are cropped to exact 16:9."""

from __future__ import annotations

import subprocess
from pathlib import Path

from pipeline.ffmpeg_ops import ensure_image_aspect_16x9, require_ffmpeg, video_stream_size


def _solid(path: Path, size: str) -> None:
    ffmpeg, _ = require_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={size}",
            "-frames:v",
            "1",
            str(path),
        ],
        check=True,
    )


def test_wide_still_is_cropped_to_16x9(tmp_path: Path) -> None:
    path = tmp_path / "still.png"
    _solid(path, "170x90")
    ensure_image_aspect_16x9(path)
    width, height = video_stream_size(path)
    assert width and height
    assert abs((width / height) - (16 / 9)) <= 0.002


def test_exact_16x9_still_is_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "still.png"
    _solid(path, "160x90")
    before = path.read_bytes()
    ensure_image_aspect_16x9(path)
    assert path.read_bytes() == before
