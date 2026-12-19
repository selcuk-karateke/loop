"""Audio loop must stay within Windows command-line limits."""

from pathlib import Path

from pipeline.ffmpeg_ops import (
    _ACROSSFADE_LOOP_MAX_COPIES,
    _acrossfade_segment_count,
    audio_acrossfade_loop,
    media_duration,
    require_ffmpeg,
    run,
)


def test_sixty_min_from_short_clip_needs_many_copies() -> None:
    n = _acrossfade_segment_count(3600.0, 10.0, 0.8)
    assert n > _ACROSSFADE_LOOP_MAX_COPIES
    assert n >= 300


def test_acrossfade_loop_extends_short_tone(tmp_path: Path) -> None:
    ffmpeg, _ = require_ffmpeg()
    src = tmp_path / "tone.wav"
    run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=2.5",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(src),
        ]
    )
    out = tmp_path / "looped.wav"
    audio_acrossfade_loop(src, out, duration_seconds=40.0, crossfade_seconds=0.4)
    assert out.exists()
    got = media_duration(out)
    assert 39.0 <= got <= 41.0
    leftover = list(tmp_path.glob("*.xfade_grow_*"))
    assert leftover == []
