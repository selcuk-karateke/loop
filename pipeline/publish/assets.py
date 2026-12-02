"""Resolve media files for publish adapters (no generation)."""

from __future__ import annotations

from pathlib import Path


def resolve_publish_audio(run_dir: Path) -> Path | None:
    """Prefer music bed / mixed audio from the render folder."""
    candidates = [
        run_dir / "raw" / "music_bed.wav",
        run_dir / "out" / "music_bed.wav",
        run_dir / "raw" / "music_bed.mp3",
        run_dir / "preview" / "music_seam_check.wav",
        run_dir / "raw" / "sfx_clip.wav",
    ]
    # Also any mp3/m4a in out/
    out = run_dir / "out"
    if out.is_dir():
        candidates.extend(sorted(out.glob("*.mp3")))
        candidates.extend(sorted(out.glob("*.m4a")))
        candidates.extend(sorted(out.glob("*.wav")))
    for p in candidates:
        if p.is_file() and p.stat().st_size > 0:
            return p
    return None
