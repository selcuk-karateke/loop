"""Procedural 3-minute seamless ambient music bed (FFmpeg lavfi, no paid APIs)."""

from __future__ import annotations

from pathlib import Path

from .ffmpeg_ops import require_ffmpeg, run

DEFAULT_SECONDS = 180.0
PREVIEW_SECONDS = 45.0
# Bump when the generator formula changes so existing beds get rebuilt.
MUSIC_BED_VERSION = "3"


def _pad_expression(*, topic: str, gain: float) -> str:
    """
    Soft ambient pad with audible midrange (not only ~110 Hz bass).

    Older versions were almost pure sub/bass sine stacks — silent on laptop
    speakers. v3 keeps a warm root but adds fifth/octave/melody energy in the
    220–880 Hz band that consumer speakers can reproduce.
    """
    salt = sum(ord(c) for c in (topic or "loop")) % 11
    f0 = 146.8 + salt  # ~D3-ish root, still warm but less sub-only
    f_fifth = f0 * 1.5
    f_oct = f0 * 2.0
    f_mel = f0 * 3.0  # ~air / melody sparkle
    f_hi = f0 * 4.0
    # Slow amplitude motion so it feels alive, not a static test tone
    trem = "sin(2*PI*0.07*t)"
    expr = (
        f"{gain * 0.42:.4f}*sin(2*PI*{f0:.2f}*t)"
        f"+{gain * 0.34:.4f}*sin(2*PI*{f_fifth:.2f}*t)"
        f"+{gain * 0.28:.4f}*sin(2*PI*{f_oct:.2f}*t)"
        f"+{gain * 0.18:.4f}*sin(2*PI*{f_mel:.2f}*t)*{trem}"
        f"+{gain * 0.10:.4f}*sin(2*PI*{f_hi:.2f}*t)*sin(2*PI*0.11*t)"
        f"+{gain * 0.08:.4f}*sin(2*PI*{f0 * 0.5:.2f}*t)*sin(2*PI*0.04*t)"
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
