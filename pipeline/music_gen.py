"""Procedural 3-minute seamless ambient music bed (FFmpeg lavfi, no paid APIs)."""

from __future__ import annotations

from pathlib import Path

from .ffmpeg_ops import require_ffmpeg, run

DEFAULT_SECONDS = 180.0
PREVIEW_SECONDS = 45.0
# Bump when the generator formula changes so existing beds get rebuilt.
# v4 = soft piano-like second layer under ambient (not a lead instrument).
MUSIC_BED_VERSION = "4"


def _pad_expression(*, topic: str, gain: float) -> str:
    """
    Soft piano-ish pad under ambient (second mix layer).

    Midrange partials evoke a distant piano bed; kept quieter and slower than
    the Seedance ambience stem so rain/fireplace stay foreground.
    """
    salt = sum(ord(c) for c in (topic or "loop")) % 11
    # Soft piano register (~A2–E4-ish), warm not bright
    f0 = 110.0 + salt * 0.7
    f_fifth = f0 * 1.5
    f_oct = f0 * 2.0
    f_tenth = f0 * 2.5  # soft piano colour
    f_mel = f0 * 3.0
    # Very slow “pedal” motion — under ambient, never flashy
    pedal = "sin(2*PI*0.045*t)"
    expr = (
        f"{gain * 0.38:.4f}*sin(2*PI*{f0:.2f}*t)"
        f"+{gain * 0.30:.4f}*sin(2*PI*{f_fifth:.2f}*t)*{pedal}"
        f"+{gain * 0.22:.4f}*sin(2*PI*{f_oct:.2f}*t)"
        f"+{gain * 0.16:.4f}*sin(2*PI*{f_tenth:.2f}*t)*sin(2*PI*0.06*t)"
        f"+{gain * 0.10:.4f}*sin(2*PI*{f_mel:.2f}*t)*sin(2*PI*0.09*t)"
        f"+{gain * 0.06:.4f}*sin(2*PI*{f0 * 0.5:.2f}*t)*sin(2*PI*0.03*t)"
    )
    return expr


def generate_loopable_music_wav(
    out_path: Path,
    *,
    seconds: float = DEFAULT_SECONDS,
    topic: str = "",
    gain: float = 0.48,
) -> Path:
    """
    Write a stereo PCM WAV that fades at the edges for cleaner looping.
    Soft stacked sine pad via FFmpeg aevalsrc — no external music purchase.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg, _ = require_ffmpeg()
    expr = _pad_expression(topic=topic, gain=gain)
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


def generate_music_preview_mp3(
    wav_path: Path,
    out_path: Path,
    *,
    seconds: float = PREVIEW_SECONDS,
) -> Path:
    """Compact MP3 for browser <audio> players (full WAV is ~35 MB)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg, _ = require_ffmpeg()
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(wav_path),
            "-t",
            f"{seconds:.3f}",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(out_path),
        ]
    )
    return out_path
