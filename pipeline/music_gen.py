"""Procedural 3-minute seamless ambient music bed (FFmpeg lavfi, no paid APIs).

Each topic/run gets a distinct soft piano-like pad under ambient — not one
shared sine stack for every video.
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
# Bump when the generator formula changes so existing beds get rebuilt.
# v5 = per-topic/run musical profiles (root, mode, motion, voicing).
MUSIC_BED_VERSION = "5"

# Soft piano-ish roots in Hz (around A2–D4), spaced so beds are audible different.
_ROOTS_HZ = (
    98.00,   # G2
    110.00,  # A2
    123.47,  # B2
    130.81,  # C3
    146.83,  # D3
    164.81,  # E3
    174.61,  # F3
    196.00,  # G3
    220.00,  # A3
    246.94,  # B3
    261.63,  # C4
    293.66,  # D4
)

# Interval sets relative to root (soft, under-ambient — no sharp dissonance).
_MODES: tuple[tuple[str, tuple[float, ...]], ...] = (
    ("warm", (1.0, 1.25, 1.5, 2.0, 2.5)),          # major-ish + tenth
    ("soft_minor", (1.0, 1.2, 1.5, 2.0, 2.4)),      # minor colour
    ("open_fifth", (1.0, 1.5, 2.0, 3.0)),             # sparse power
    ("lullaby", (1.0, 1.25, 1.5, 1.875, 2.5)),      # gentle cluster
    ("rain", (1.0, 1.5, 2.0, 2.25, 3.0)),           # airier upper
    ("ember", (1.0, 1.2, 1.5, 1.8, 2.4)),           # darker glow
)

_ROOT_NAMES = (
    "G2", "A2", "B2", "C3", "D3", "E3", "F3", "G3", "A3", "B3", "C4", "D4"
)


def _stable_int(*parts: str, mod: int) -> int:
    raw = "|".join((p or "").strip().casefold() for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return int(digest[:12], 16) % max(1, mod)


def music_profile(topic: str = "", *, seed: str = "") -> dict[str, Any]:
    """
    Deterministic musical profile from topic (+ optional run seed).
    Same topic+seed → same bed; different topic or seed → different bed.
    """
    topic_n = re.sub(r"\s+", " ", (topic or "").strip()) or "loop"
    seed_n = (seed or "").strip()
    root_i = _stable_int(topic_n, seed_n, "root", mod=len(_ROOTS_HZ))
    mode_i = _stable_int(topic_n, seed_n, "mode", mod=len(_MODES))
    # Slow LFO rates — still under ambient, but distinct “breathing”
    pedal_hz = 0.028 + (_stable_int(topic_n, seed_n, "pedal", mod=17) * 0.0025)
    shimmer_hz = 0.05 + (_stable_int(topic_n, seed_n, "shimmer", mod=19) * 0.003)
    # Overall quietness of the pad (before mix gain_db)
    gain_scale = 0.40 + (_stable_int(topic_n, seed_n, "gain", mod=11) * 0.012)
    # Sparse vs fuller voicing
    voice_n = 3 + _stable_int(topic_n, seed_n, "voices", mod=3)  # 3..5
    mode_name, intervals = _MODES[mode_i]
    intervals = intervals[:voice_n]
    root_hz = _ROOTS_HZ[root_i]
    label = f"{_ROOT_NAMES[root_i]} · {mode_name}"
    fingerprint = (
        f"{MUSIC_BED_VERSION}:{root_i}:{mode_i}:{voice_n}:"
        f"{pedal_hz:.4f}:{shimmer_hz:.4f}:{gain_scale:.3f}"
    )
    return {
        "version": MUSIC_BED_VERSION,
        "topic": topic_n,
        "seed": seed_n,
        "root_hz": root_hz,
        "root_name": _ROOT_NAMES[root_i],
        "mode": mode_name,
        "intervals": list(intervals),
        "pedal_hz": pedal_hz,
        "shimmer_hz": shimmer_hz,
        "gain_scale": gain_scale,
        "label": label,
        "fingerprint": fingerprint,
        "ui_label": f"Piano-Layer ({label})",
    }


def music_fingerprint(topic: str = "", *, seed: str = "") -> str:
    return str(music_profile(topic, seed=seed)["fingerprint"])


def _pad_expression(*, topic: str, seed: str = "", gain: float = 0.48) -> tuple[str, dict[str, Any]]:
    """
    Soft piano-ish pad under ambient (second mix layer).

    Profile-driven partials: different root/mode/motion per topic/run so beds
    are not interchangeable.
    """
    profile = music_profile(topic, seed=seed)
    g = float(gain) * float(profile["gain_scale"])
    root = float(profile["root_hz"])
    intervals: list[float] = list(profile["intervals"])
    pedal = f"sin(2*PI*{float(profile['pedal_hz']):.4f}*t)"
    shimmer = f"sin(2*PI*{float(profile['shimmer_hz']):.4f}*t)"

    # Weight curve: fundamental strongest, upper quieter (under ambient)
    weights = [0.42, 0.30, 0.22, 0.14, 0.10]
    parts: list[str] = []
    for i, ratio in enumerate(intervals):
        w = weights[i] if i < len(weights) else 0.08
        freq = root * float(ratio)
        if i == 0:
            parts.append(f"{g * w:.4f}*sin(2*PI*{freq:.3f}*t)")
        elif i == 1:
            parts.append(f"{g * w:.4f}*sin(2*PI*{freq:.3f}*t)*{pedal}")
        elif i == len(intervals) - 1:
            parts.append(f"{g * w:.4f}*sin(2*PI*{freq:.3f}*t)*{shimmer}")
        else:
            # Mid partials get a slower second envelope so modes differ in motion
            mid = f"sin(2*PI*{(float(profile['pedal_hz']) * 1.35):.4f}*t)"
            parts.append(f"{g * w:.4f}*sin(2*PI*{freq:.3f}*t)*{mid}")

    # Sub octave always present but very quiet — glue, not a bass lead
    parts.append(f"{g * 0.08:.4f}*sin(2*PI*{root * 0.5:.3f}*t)*{pedal}")
    return "+".join(parts), profile


def generate_loopable_music_wav(
    out_path: Path,
    *,
    seconds: float = DEFAULT_SECONDS,
    topic: str = "",
    seed: str = "",
    gain: float = 0.48,
) -> tuple[Path, dict[str, Any]]:
    """
    Write a stereo PCM WAV that fades at the edges for cleaner looping.
    Soft stacked sine pad via FFmpeg aevalsrc — unique per topic/seed.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg, _ = require_ffmpeg()
    expr, profile = _pad_expression(topic=topic, seed=seed, gain=gain)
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
    # Sidecar next to the bed for UI / reuse checks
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
