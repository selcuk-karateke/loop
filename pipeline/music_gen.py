"""Procedural 3-minute soft piano bed under ambient (FFmpeg lavfi, no paid APIs).

Distant held piano chord — mid register, no sub-bass, no end fade-out.
Loop join via equal-power wrap (``make_loopable_audio_stem``) + Assemble acrossfade.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .ffmpeg_ops import require_ffmpeg, run

DEFAULT_SECONDS = 180.0
PREVIEW_SECONDS = 45.0
# v8 = mid-register piano chord, no end-fade (loop via acrossfade / wrap).
MUSIC_BED_VERSION = "8"

# Piano-friendly roots (C3–A4). Never below C3 — low sines read as motor.
_ROOTS_HZ = (
    130.81,  # C3
    146.83,  # D3
    164.81,  # E3
    174.61,  # F3
    196.00,  # G3
    220.00,  # A3
    246.94,  # B3
    261.63,  # C4
    293.66,  # D4
    329.63,  # E4
    349.23,  # F4
    392.00,  # G4
    440.00,  # A4
)

_ROOT_NAMES = (
    "C3",
    "D3",
    "E3",
    "F3",
    "G3",
    "A3",
    "B3",
    "C4",
    "D4",
    "E4",
    "F4",
    "G4",
    "A4",
)

# Chord shapes as scale degrees in just-ish ratios from root.
# Kept mid/high; no sub-octave.
_CHORDS: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("major", (1.0, 1.25, 1.5, 2.0)),           # 1–3–5–8
    ("minor", (1.0, 1.2, 1.5, 2.0)),            # 1–b3–5–8
    ("add9", (1.0, 1.25, 1.5, 2.25)),           # 1–3–5–9
    ("sus2", (1.0, 1.125, 1.5, 2.0)),           # 1–2–5–8
    ("sixth", (1.0, 1.25, 1.5, 1.667)),         # 1–3–5–6
    ("open", (1.0, 1.5, 2.0, 3.0)),             # 1–5–8–12 (clear, airy)
)

# Piano-like partial weights relative to each chord tone (hammer/string colour).
# Fundamental of each tone + quiet octave/fifth partial — not a bass stack.
_PARTIALS: tuple[tuple[float, float], ...] = (
    (1.0, 1.00),
    (2.0, 0.34),   # octave — piano body
    (3.0, 0.12),   # soft brightness
)


def _stable_int(*parts: str, mod: int) -> int:
    raw = "|".join((p or "").strip().casefold() for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return int(digest[:12], 16) % max(1, mod)


def music_profile(topic: str = "", *, seed: str = "") -> dict[str, Any]:
    """Deterministic mid-register piano profile from topic (+ optional run seed)."""
    topic_n = re.sub(r"\s+", " ", (topic or "").strip()) or "loop"
    seed_n = (seed or "").strip()
    root_i = _stable_int(topic_n, seed_n, "root", mod=len(_ROOTS_HZ))
    chord_i = _stable_int(topic_n, seed_n, "chord", mod=len(_CHORDS))
    # Tiny static stereo detune in cents (width, not throb)
    detune_cents = 3 + _stable_int(topic_n, seed_n, "detune", mod=7)  # 3..9
    # Overall generator level before mix gain_db (−18 etc.)
    gain_scale = 0.28 + (_stable_int(topic_n, seed_n, "gain", mod=9) * 0.01)
    # Brightness: how much of the 3rd partial
    brightness = 0.70 + (_stable_int(topic_n, seed_n, "bright", mod=8) * 0.05)
    chord_name, intervals = _CHORDS[chord_i]
    root_hz = _ROOTS_HZ[root_i]
    label = f"{_ROOT_NAMES[root_i]} · {chord_name}"
    fingerprint = (
        f"{MUSIC_BED_VERSION}:{root_i}:{chord_i}:"
        f"{detune_cents}:{gain_scale:.3f}:{brightness:.2f}"
    )
    return {
        "version": MUSIC_BED_VERSION,
        "topic": topic_n,
        "seed": seed_n,
        "root_hz": root_hz,
        "root_name": _ROOT_NAMES[root_i],
        "mode": chord_name,
        "intervals": list(intervals),
        "detune_cents": detune_cents,
        "gain_scale": gain_scale,
        "brightness": brightness,
        "label": label,
        "fingerprint": fingerprint,
        "ui_label": f"Klavier-Ambiente ({label})",
    }


def music_fingerprint(topic: str = "", *, seed: str = "") -> str:
    return str(music_profile(topic, seed=seed)["fingerprint"])


def _chord_expression(
    *,
    root: float,
    intervals: list[float],
    gain: float,
    brightness: float,
    detune_ratio: float,
) -> str:
    """
    Held soft piano chord: mid tones + quiet harmonics.
    No slow AM, no sub-octave — those sounded like motor rumble.
    """
    tone_weights = (1.00, 0.78, 0.70, 0.42)
    parts: list[str] = []
    for i, ratio in enumerate(intervals):
        base = root * float(ratio) * detune_ratio
        tw = tone_weights[i] if i < len(tone_weights) else 0.35
        for partial, pw in _PARTIALS:
            if partial >= 3.0:
                pw = pw * brightness
            freq = base * partial
            # Keep everything in a piano-ish band (~130–4k)
            if freq < 120 or freq > 4200:
                continue
            amp = gain * tw * pw
            if amp < 0.004:
                continue
            parts.append(f"{amp:.4f}*sin(2*PI*{freq:.3f}*t)")
    if not parts:
        parts.append(f"{gain * 0.5:.4f}*sin(2*PI*{root:.3f}*t)")
    return "+".join(parts)


def _pad_expression(
    *, topic: str, seed: str = "", gain: float = 0.48
) -> tuple[str, str, dict[str, Any]]:
    """Return (left_expr, right_expr, profile). Slight L/R detune for width."""
    profile = music_profile(topic, seed=seed)
    g = float(gain) * float(profile["gain_scale"])
    root = float(profile["root_hz"])
    intervals = [float(x) for x in profile["intervals"]]
    brightness = float(profile["brightness"])
    cents = float(profile["detune_cents"])
    # +cents on right, −cents/2 on left → soft stereo image, still in tune
    left_ratio = 2 ** ((-cents / 2) / 1200.0)
    right_ratio = 2 ** (cents / 1200.0)
    left = _chord_expression(
        root=root,
        intervals=intervals,
        gain=g,
        brightness=brightness,
        detune_ratio=left_ratio,
    )
    right = _chord_expression(
        root=root,
        intervals=intervals,
        gain=g,
        brightness=brightness,
        detune_ratio=right_ratio,
    )
    return left, right, profile


def generate_loopable_music_wav(
    out_path: Path,
    *,
    seconds: float = DEFAULT_SECONDS,
    topic: str = "",
    seed: str = "",
    gain: float = 0.48,
) -> tuple[Path, dict[str, Any]]:
    """
    Soft stereo piano chord WAV, loop-ready (no end fade-out).

    Short fade-in only; then equal-power wrap so end→start joins cleanly.
    Highpass removes rumble; lowpass keeps it under Seedance ambience.
    """
    from .ffmpeg_ops import make_loopable_audio_stem

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg, _ = require_ffmpeg()
    left, right, profile = _pad_expression(topic=topic, seed=seed, gain=gain)
    # No afade-out: opposing end fades caused a loudness hole on stream_loop.
    af = (
        "highpass=f=200:poles=2,"
        "lowpass=f=4500,"
        "afade=t=in:st=0:d=0.4,"
        "alimiter=limit=0.90:level=disabled"
    )
    raw_tmp = out_path.with_name(f"{out_path.stem}.rawtmp{out_path.suffix}")
    try:
        run(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"aevalsrc=exprs={left}|{right}:s=48000:d={seconds:.3f}",
                "-af",
                af,
                "-c:a",
                "pcm_s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                str(raw_tmp),
            ]
        )
        make_loopable_audio_stem(raw_tmp, out_path, crossfade_seconds=0.6)
    finally:
        if raw_tmp.exists():
            try:
                raw_tmp.unlink()
            except OSError:
                pass
    profile["loopable"] = True
    profile["end_fade"] = False
    sidecar = out_path.with_suffix(".profile.json")
    sidecar.write_text(
        json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return out_path, profile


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


def read_music_profile(run_dir: Path) -> dict[str, Any] | None:
    path = Path(run_dir) / "raw" / "music_bed.profile.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None
