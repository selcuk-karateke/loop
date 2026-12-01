"""Procedural 3-minute seamless ambient music bed (FFmpeg lavfi, no paid APIs)."""

from __future__ import annotations

from pathlib import Path

from .ffmpeg_ops import require_ffmpeg, run

DEFAULT_SECONDS = 180.0


def generate_loopable_music_wav(
    out_path: Path,
    *,
    seconds: float = DEFAULT_SECONDS,
    topic: str = "",
    gain: float = 0.35,
) -> Path:
    """
    Write a stereo PCM WAV that fades at the edges for cleaner looping.
    Soft stacked sine pad via FFmpeg aevalsrc — no external music purchase.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg, _ = require_ffmpeg()
    salt = sum(ord(c) for c in (topic or "loop")) % 11
    f0 = 110.0 + salt  # slight topic-based root shift
    # Stack root + fifth + octave; gain scales overall amplitude
    expr = (
        f"{gain * 0.55:.4f}*sin(2*PI*{f0:.2f}*t)"
        f"+{gain * 0.35:.4f}*sin(2*PI*{f0 * 1.5:.2f}*t)"
        f"+{gain * 0.22:.4f}*sin(2*PI*{f0 * 2.0:.2f}*t)"
        f"+{gain * 0.08:.4f}*sin(2*PI*{f0 * 0.5:.2f}*t)*sin(2*PI*0.05*t)"
    )
    fade_in = 0.75
    fade_out_start = max(0.0, seconds - 0.75)
    run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=exprs={expr}|{expr}:s=48000:d={seconds:.3f}",
            "-af",
            f"afade=t=in:st=0:d={fade_in},afade=t=out:st={fade_out_start:.3f}:d=0.75",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_path),
        ]
    )
    return out_path
