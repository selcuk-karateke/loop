"""Music bed and mix-source selection.

Extracted from assemble_common.py (Split-Vertrag 18.12.2026).
"""

from __future__ import annotations

import json
from pathlib import Path

from .assemble_common import MUSIC_SECONDS
from .models import Theme
from .music_gen import (
    generate_loopable_music_wav,
    generate_music_preview_mp3,
    music_fingerprint,
)


def default_sfx_gains(theme: Theme) -> dict[str, float]:
    return {s.role: s.gain_db for s in theme.sfx}


def _music_version_path(run_dir: Path) -> Path:
    return run_dir / "raw" / "music_bed.version"


def _ambient_source_for_run(run_dir: Path) -> str:
    manifest_path = Path(run_dir) / "meta" / "manifest.json"
    if not manifest_path.is_file():
        return ""
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    research = data.get("research") if isinstance(data.get("research"), dict) else {}
    wizard = research.get("wizard") if isinstance(research.get("wizard"), dict) else {}
    return str(
        wizard.get("ambient_audio_source")
        or wizard.get("ambientAudioSource")
        or ""
    )


def resolve_music_bed_kind(run_dir: Path, bed_kind: str | None = None) -> str:
    """Piano pad only when Tonquelle is ffmpeg_piano. Otherwise scene sample."""
    if bed_kind in {"piano", "sample"}:
        return bed_kind
    if _ambient_source_for_run(run_dir) == "ffmpeg_piano":
        return "piano"
    return "sample"


def ensure_music_bed(
    run_dir: Path,
    theme: Theme,
    *,
    topic: str,
    seed: str | None = None,
    force: bool = False,
    bed_kind: str | None = None,
) -> Path:
    """Create raw/music_bed.wav (3 min, loopable) + compact MP3 preview for the UI.

    ``ffmpeg_piano`` keeps the local pad. Other sources take a scene-true
    catalog sample. No silent swap back to the pad.
    """
    out = run_dir / "raw" / "music_bed.wav"
    preview = run_dir / "raw" / "music_preview.mp3"
    version_path = _music_version_path(run_dir)
    topic_s = topic or theme.title or ""
    seed_s = (seed or "").strip() or Path(run_dir).name
    kind = resolve_music_bed_kind(run_dir, bed_kind)
    current = version_path.read_text(encoding="utf-8").strip() if version_path.exists() else ""

    if kind == "sample":
        from .music_gen import read_music_profile
        from .music_sample import SAMPLE_BED_VERSION, build_sample_music_bed

        profile_now = read_music_profile(run_dir) or {}
        sample_ok = (
            out.exists()
            and str(profile_now.get("generator") or "") == "epidemic_sample"
            and str(profile_now.get("version") or "") == SAMPLE_BED_VERSION
            and current.startswith(SAMPLE_BED_VERSION)
        )
        if force or not sample_ok:
            profile = build_sample_music_bed(
                run_dir,
                topic=topic_s,
                theme_query=str((theme.music or {}).get("query") or ""),
            )
            version_path.write_text(str(profile["fingerprint"]) + "\n", encoding="utf-8")
            meta = Path(run_dir) / "meta"
            meta.mkdir(parents=True, exist_ok=True)
            (meta / "music_profile.json").write_text(
                json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        if not preview.exists() and out.exists():
            generate_music_preview_mp3(out, preview)
        return out

    wanted = music_fingerprint(topic_s, seed=seed_s)
    stale = current != wanted
    if force or stale or not out.exists():
        _, profile = generate_loopable_music_wav(
            out,
            seconds=MUSIC_SECONDS,
            topic=topic_s,
            seed=seed_s,
        )
        version_path.write_text(str(profile["fingerprint"]) + "\n", encoding="utf-8")
        # Preview must match the new bed
        if preview.exists():
            preview.unlink()
        meta = Path(run_dir) / "meta"
        meta.mkdir(parents=True, exist_ok=True)
        (meta / "music_profile.json").write_text(
            json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if not preview.exists() and out.exists():
        generate_music_preview_mp3(out, preview)
    return out


def collect_mix_sources(
    assets: dict[str, Path],
    theme: Theme,
    *,
    music_gain_db: float | None = None,
    clip_gain_db: float | None = None,
    prefer_clip: bool = True,
) -> list[tuple[Path, float]]:
    """
    Build mix sources. If only sfx_clip exists (combined Seedance stem),
    a single clip_gain applies — rain/fireplace cannot be separated.
    """
    gains = default_sfx_gains(theme)
    default_clip = float(gains.get("clip", -3.0))
    if clip_gain_db is not None:
        gains["clip"] = float(clip_gain_db)
    else:
        gains.setdefault("clip", default_clip)
    sources: list[tuple[Path, float]] = []
    sfx_items = [
        (key, path)
        for key, path in assets.items()
        if key.startswith("sfx_")
    ]
    clip_items = [(k, p) for k, p in sfx_items if p.stem == "sfx_clip"]
    other_sfx = [(k, p) for k, p in sfx_items if p.stem != "sfx_clip"]
    # Seedance/clip soundtrack: use extracted clip audio, not also sample beds
    if prefer_clip and clip_items:
        for _key, path in clip_items:
            sources.append((path, gains.get("clip", -3.0)))
    else:
        for _key, path in other_sfx:
            role = path.stem.replace("sfx_", "")
            sources.append((path, gains.get(role, -4.0)))
        if not other_sfx and clip_items:
            for _key, path in clip_items:
                sources.append((path, gains.get("clip", -3.0)))

    music_cfg = theme.music or {}
    music_enabled = bool(music_cfg.get("enabled", True))
    if music_enabled and "music" in assets:
        # Fixed second layer under ambient: quieter than clip/stems by default.
        default_music = float(music_cfg.get("gain_db", -18.0))
        gain = music_gain_db if music_gain_db is not None else default_music
        # Never let music sit above ambient clip default (-3) — keep under.
        ambient_floor = max(
            (g for _p, g in sources),
            default=-3.0,
        )
        if gain > ambient_floor - 6.0:
            gain = ambient_floor - 6.0
        sources.append((assets["music"], float(gain)))
    if not sources:
        raise FileNotFoundError("No audio sources (sfx/music) found")
    return sources


def mix_mode_for_assets(assets: dict[str, Path]) -> str:
    """Return 'clip' | 'stems' | 'none' for UI / gating."""
    has_clip = any(p.stem == "sfx_clip" for k, p in assets.items() if k.startswith("sfx_"))
    has_stems = any(
        p.stem.startswith("sfx_") and p.stem != "sfx_clip"
        for k, p in assets.items()
        if k.startswith("sfx_")
    )
    if has_clip and not has_stems:
        return "clip"
    if has_stems:
        return "stems"
    return "none"
