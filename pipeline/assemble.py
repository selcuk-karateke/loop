from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .manifest import save_manifest, write_package_copy
from .models import RunManifest, Stage, Theme
from .music_gen import (
    generate_loopable_music_wav,
    generate_music_preview_mp3,
    music_fingerprint,
)


REQUIRED_RAW = {
    "scene": ("scene_still.png", "scene_still.jpg", "scene.png"),
    # Prefer durable native 1080 artefact from finalize-draft when present.
    "loop": ("loop_1080p.mp4", "loop.mp4", "video_loop.mp4", "clip.mp4"),
    "sfx": (),  # handled separately
}

DRAFT_SECONDS = 30.0
MUSIC_SECONDS = 180.0  # music bed generator length (loopable stem)
# Soft creator block length — independent of full video minutes.
CREATOR_BLOCK_SECONDS = 120.0
# Seedance draft:true is 480p — never upscale the 30s Prüfvorschau to 720p.
DRAFT_WIDTH = 854
DRAFT_HEIGHT = 480
# ≥3 repeats → ≥2 xfade seams (chapters-14 / risks-and-gaps).
DRAFT_MIN_REPEATS = 3
# Short unit so a 30s window can contain multiple visible loop transitions.
DRAFT_LOOP_UNIT_SECONDS = 5.0
# Ambient crossfade defaults (see ffmpeg_ops + seamless-video-transitions rule).
DRAFT_XFADE_SECONDS = 1.0
FULL_XFADE_SECONDS = 1.5
SEAM_QC_XFADE_SECONDS = 0.4
ENCODE_CRF = 18
ENCODE_PRESET = "slow"


class SeamCheckError(RuntimeError):
    """Seam-Check failed — stop the run (no silent continue)."""


def _require_seam_qc_pass(
    qc: dict[str, Any],
    *,
    kind: str,
    loop_unit: Path | None = None,
) -> dict[str, Any]:
    """
    Hard gate: stream/silence QC plus first/last-frame loop check on the unit.
    Raises SeamCheckError instead of only setting ok_for_1080p=False.
    """
    reasons: list[str] = []
    if not qc.get("passed"):
        reasons.append(
            "Basis-QC fehlgeschlagen "
            f"(video={qc.get('has_video')} audio={qc.get('has_audio')} "
            f"duration={qc.get('duration_seconds')} "
            f"silence_events={qc.get('silence_events')})"
        )

    endpoint: dict[str, Any] | None = None
    if loop_unit is not None and Path(loop_unit).exists():
        work = Path(loop_unit).parent / "_seam_loop_endpoint_qc"
        endpoint = ffmpeg_ops.compare_loop_endpoints(Path(loop_unit), work_dir=work)
        qc["loop_endpoint"] = endpoint
        if not endpoint.get("passed"):
            reasons.append(str(endpoint.get("message") or "Loop-Endpunkt verletzt"))

    if reasons:
        qc["passed"] = False
        qc["ok_for_1080p"] = False
        qc["seam_hard_fail"] = True
        qc["seam_fail_reasons"] = reasons
        raise SeamCheckError(
            f"Seam-Check ({kind}) — Lauf gestoppt: " + " | ".join(reasons)
        )
    qc["seam_hard_fail"] = False
    return qc


def _first_existing(folder: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        p = folder / name
        if p.exists():
            return p
    return None


def discover_assets(run_dir: Path) -> dict[str, Path]:
    raw = run_dir / "raw"
    found: dict[str, Path] = {}
    scene = _first_existing(raw, REQUIRED_RAW["scene"])
    loop = _first_existing(raw, REQUIRED_RAW["loop"])
    if scene:
        found["scene"] = scene
    if loop:
        found["loop"] = loop
    # Collect all sfx_*.mp3 / ambient_*.mp3
    sfx_files = sorted(raw.glob("sfx_*.mp3")) + sorted(raw.glob("sfx_*.wav"))
    for i, p in enumerate(sfx_files):
        found[f"sfx_{i}"] = p
    music = _first_existing(
        raw,
        ("music_bed.wav", "music.wav", "music_bed.mp3", "music.mp3"),
    )
    if music:
        found["music"] = music
    thumb = _first_existing(raw, ("thumbnail.png", "thumbnail.jpg"))
    if thumb:
        found["thumbnail"] = thumb
    return found


def asset_gaps(assets: dict[str, Path]) -> list[str]:
    gaps: list[str] = []
    if "scene" not in assets:
        gaps.append("raw/scene_still.png (Higgsfield image)")
    if "loop" not in assets:
        gaps.append("raw/loop.mp4 (Higgsfield short video loop)")
    if not any(k.startswith("sfx_") for k in assets):
        gaps.append("raw/sfx_clip.wav oder raw/sfx_*.mp3 (Seedance-Tonspur / ambient beds)")
    return gaps


def write_generation_plan(run_dir: Path, theme: Theme, duration_minutes: int) -> Path:
    """Write prompts + model hints for the agent/MCP (no local API required)."""
    from .prompt_builder import prompts_for_generation

    prompts = prompts_for_generation(run_dir, theme)
    plan = {
        "topic": theme.title,
        "duration_minutes": duration_minutes,
        "steps": [
            {
                "id": "scene",
                "tool": "generate_image",
                "model": theme.image_model,
                "prompt": prompts["scene"],
                "prompt_file": "meta/scene_prompt.txt",
                "save_as": "raw/scene_still.png",
            },
            {
                "id": "loop",
                "tool": "generate_video",
                "model": theme.video_model,
                "http_model": "bytedance/seedance-2.5/image-to-video",
                "mode": "omni_reference",
                # Original recipe: same still as start AND end for a cleaner loop
                "start_image": "raw/scene_still.png",
                "end_image": "raw/scene_still.png",
                "medias_role": "start_image",
                "prompt": prompts["seedance"],
                "prompt_file": "meta/seedance_prompt.txt",
                "duration": theme.video_duration_seconds,
                # HTTP draft workflow: draft:true forces 480p preview (not a normal 720p gen)
                "draft": True,
                "resolution_draft": "480p",
                "resolution_preview_legacy": theme.video_resolution_preview,
                "resolution_full": theme.video_resolution_full,
                "finalize_http_model": "bytedance/seedance-2.5/finalize-draft",
                "generate_audio": True,
                "save_as": "raw/loop.mp4",
                "save_request_id_as": "meta/seedance_draft_request_id.txt",
            },
            {
                "id": "sfx",
                "tool": "extract_audio from raw/loop.mp4 (Seedance soundtrack)",
                "fallback": "optional local sample beds — no Epidemic",
                "save_as": "raw/sfx_clip.wav",
            },
            {
                "id": "music",
                "tool": "pipeline.music_gen (3min lavfi aevalsrc pad + afade)",
                "save_as": "raw/music_bed.wav",
                "seconds": MUSIC_SECONDS,
                "note": "Not proven seamless until music_seam_check / mix review",
            },
            {
                "id": "ffmpeg_preview",
                "tool": "ffmpeg 30s draft assembled FROM the ~5s loop (≥2× seam check)",
                "save_as": "preview/draft_30s.mp4",
                "note": "Distinct from the 5s Seedance raw clip",
            },
            {
                "id": "thumbnail",
                "tool": "Higgsfield image from scene reference (or local copy/ffmpeg until generate)",
                "prompt": prompts["thumbnail"],
                "prompt_file": "meta/thumbnail_prompt.txt",
                "save_as": "raw/thumbnail.png",
                "note": "Loop-Entscheidung: ohne Text; Parameter Start/Ende/Dauer/Ton separat",
            },
            {
                "id": "package_copy",
                "tool": "theme.title_de / theme.description_de via write_package_copy — not OpenRouter",
                "save_as": ["out/title.txt", "out/description.txt"],
            },
        ],
        "notes": [
            "Plan + optional HTTP-Worker (pipeline.higgsfield). MCP alone ≠ unattended run.",
            "For higgsfield_same_draft: draft:true (480p), store request_id, then finalize-draft at 1080p.",
            "Do not re-generate if raw files already exist with matching provenance — saves credits.",
            "Never publish to YouTube from this pipeline.",
        ],
        "execution": {
            "higgsfield_backend": True,
            "higgsfield_module": "pipeline.higgsfield",
            "cli": "sleep-video generate --run <dir>",
            "api": "POST /api/runs/{id}/generate",
            "openrouter_examples": True,
            "music_gen": True,
            "ffmpeg": True,
            "notes": [
                "MCP-Plan allein belegt keinen automatischen Lauf.",
                "Worker nutzt offizielle HTTP-API (submit/poll/download/finalize).",
            ],
        },
    }
    path = run_dir / "meta" / "generation_plan.json"
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def default_sfx_gains(theme: Theme) -> dict[str, float]:
    return {s.role: s.gain_db for s in theme.sfx}


def _music_version_path(run_dir: Path) -> Path:
    return run_dir / "raw" / "music_bed.version"


def ensure_music_bed(
    run_dir: Path,
    theme: Theme,
    *,
    topic: str,
    seed: str | None = None,
    force: bool = False,
) -> Path:
    """Create raw/music_bed.wav (3 min, loopable) + compact MP3 preview for the UI.

    Beds are unique per topic+seed (usually run_id). Version/fingerprint mismatch
    forces rebuild so old v4 “always the same” pads get replaced.
    """
    out = run_dir / "raw" / "music_bed.wav"
    preview = run_dir / "raw" / "music_preview.mp3"
    version_path = _music_version_path(run_dir)
    topic_s = topic or theme.title or ""
    seed_s = (seed or "").strip() or Path(run_dir).name
    wanted = music_fingerprint(topic_s, seed=seed_s)
    current = version_path.read_text(encoding="utf-8").strip() if version_path.exists() else ""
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


def _repeats_for_duration(
    clip_dur: float, target: float, xfade: float = FULL_XFADE_SECONDS
) -> int:
    if clip_dur <= xfade + 0.2:
        return max(DRAFT_MIN_REPEATS, int(math.ceil(target / max(clip_dur, 0.1))))
    # target ≈ clip*r - xfade*(r-1)
    r = (target - xfade) / (clip_dur - xfade)
    return max(DRAFT_MIN_REPEATS, int(math.ceil(r)))


def _draft_loop_unit(run_dir: Path, loop_clip: Path) -> tuple[Path, float]:
    """
    Keep a short loop unit (~5s) so the 30s draft can contain ≥2 visible seams.
    Longer Seedance clips are trimmed to the first DRAFT_LOOP_UNIT_SECONDS.
    """
    dur = ffmpeg_ops.media_duration(loop_clip)
    if dur <= DRAFT_LOOP_UNIT_SECONDS + 0.35:
        return loop_clip, dur
    unit = run_dir / "preview" / "draft_loop_unit.mp4"
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(loop_clip),
            "-t",
            f"{DRAFT_LOOP_UNIT_SECONDS:.3f}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-movflags",
            "+faststart",
            str(unit),
        ]
    )
    return unit, float(DRAFT_LOOP_UNIT_SECONDS)


def build_draft_30s(
    manifest: RunManifest,
    theme: Theme,
    *,
    music_gain_db: float | None = None,
) -> dict[str, Any]:
    """30s 480p draft with ≥2 visible xfade loop transitions (no 720p upscale)."""
    run_dir = Path(manifest.run_dir)
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError("Missing raw assets:\n- " + "\n- ".join(gaps))

    # Ensure music bed exists when theme enables it
    if bool((theme.music or {}).get("enabled", True)):
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    mix_cfg = theme.mix or {}
    wizard = (manifest.research or {}).get("wizard") or {}
    clip_gain = wizard.get("clip_gain_db")
    sources = collect_mix_sources(
        assets,
        theme,
        music_gain_db=music_gain_db,
        clip_gain_db=float(clip_gain) if clip_gain is not None else None,
    )
    loop_unit, unit_dur = _draft_loop_unit(run_dir, assets["loop"])
    xfade = DRAFT_XFADE_SECONDS
    repeats = _repeats_for_duration(unit_dur, DRAFT_SECONDS, xfade=xfade)
    seam_repeats = DRAFT_MIN_REPEATS  # exactly ≥2 seams for the Prüfvorschau
    bed_path = run_dir / "preview" / "draft_bed.wav"
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=bed_path,
        duration_seconds=DRAFT_SECONDS + 1.0,
        target_lufs=float(mix_cfg.get("target_lufs", -16)),
        true_peak_db=float(mix_cfg.get("true_peak_db", -1.5)),
    )
    draft_path = run_dir / "preview" / "draft_30s.mp4"
    # Always xfade-assemble at native Seedance draft resolution (480p).
    ffmpeg_ops.build_xfade_loop_preview(
        loop_clip=loop_unit,
        audio_bed=bed_path,
        out_path=draft_path,
        repeats=repeats,
        xfade_seconds=xfade,
        width=DRAFT_WIDTH,
        height=DRAFT_HEIGHT,
        transition="fade",
    )
    trimmed = run_dir / "preview" / "draft_30s_trim.mp4"
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(draft_path),
            "-t",
            f"{DRAFT_SECONDS:.3f}",
            "-c",
            "copy",
            str(trimmed),
        ]
    )
    trimmed.replace(draft_path)

    # Seam-Check: 3 Loops / 2 Übergänge — fadeblack = sichtbar + ohne Geisterbild-Doppelfläche
    seam_path = run_dir / "preview" / "draft_seam_check.mp4"
    seam_bed = run_dir / "preview" / "draft_seam_bed.wav"
    seam_xfade = SEAM_QC_XFADE_SECONDS
    seam_dur = unit_dur * seam_repeats - seam_xfade * (seam_repeats - 1) + 0.5
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=seam_bed,
        duration_seconds=seam_dur,
        target_lufs=float(mix_cfg.get("target_lufs", -16)),
        true_peak_db=float(mix_cfg.get("true_peak_db", -1.5)),
    )
    ffmpeg_ops.build_xfade_loop_preview(
        loop_clip=loop_unit,
        audio_bed=seam_bed,
        out_path=seam_path,
        repeats=seam_repeats,
        xfade_seconds=seam_xfade,
        width=DRAFT_WIDTH,
        height=DRAFT_HEIGHT,
        transition="fadeblack",
    )

    music_seam = None
    if "music" in assets:
        music_seam = run_dir / "preview" / "music_seam_check.wav"
        ffmpeg_ops.music_seam_preview(assets["music"], music_seam)

    qc = ffmpeg_ops.qc_preview(seam_path)
    qc["draft_width"] = DRAFT_WIDTH
    qc["draft_height"] = DRAFT_HEIGHT
    qc["xfade_seconds"] = xfade
    qc["loop_transitions"] = seam_repeats - 1
    qc["draft_repeats"] = repeats
    qc["draft_unit_seconds"] = unit_dur
    # Hard gate: draft seam must exist + QC + loop endpoints must pass
    qc["required_before_1080p"] = True
    if (seam_repeats - 1) < 1:
        qc["passed"] = False
    try:
        _require_seam_qc_pass(qc, kind="draft", loop_unit=loop_unit)
    except SeamCheckError:
        qc["ok_for_1080p"] = False
        qc_draft_path = run_dir / "meta" / "qc_draft.json"
        qc_draft_path.write_text(json.dumps(qc, indent=2) + "\n", encoding="utf-8")
        try:
            from . import db as loop_db

            loop_db.insert_qc(
                manifest.run_id,
                kind="draft",
                payload=qc,
                path="meta/qc_draft.json",
                ok_for_1080p=False,
            )
        except Exception:  # noqa: BLE001
            pass
        manifest.qc = qc
        save_manifest(manifest)
        raise
    qc["ok_for_1080p"] = True
    qc_draft_path = run_dir / "meta" / "qc_draft.json"
    qc_draft_path.write_text(json.dumps(qc, indent=2) + "\n", encoding="utf-8")
    try:
        from . import db as loop_db

        loop_db.insert_qc(
            manifest.run_id,
            kind="draft",
            payload=qc,
            path="meta/qc_draft.json",
            ok_for_1080p=bool(qc.get("ok_for_1080p")),
        )
    except Exception:  # noqa: BLE001
        pass
    shutil.copy2(draft_path, run_dir / "out" / "draft_30s.mp4")
    shutil.copy2(seam_path, run_dir / "out" / "draft_seam_check.mp4")

    manifest.assets = {k: str(v) for k, v in assets.items()}
    manifest.preview_path = str(seam_path)
    manifest.qc = qc
    manifest.stage = Stage.preview
    save_manifest(manifest)
    return {
        "draft": str(draft_path),
        "seam_check": str(seam_path),
        "music_seam_check": str(music_seam) if music_seam else None,
        "duration_target": DRAFT_SECONDS,
        "repeats": repeats,
        "qc": qc,
        "has_music": "music" in assets,
        "plays_twice": False,
        "loop_transitions": seam_repeats - 1,
        "width": DRAFT_WIDTH,
        "height": DRAFT_HEIGHT,
    }


def build_preview(manifest: RunManifest, theme: Theme) -> dict[str, Any]:
    """Back-compat: preview uses the 30s draft path (creator guide)."""
    wizard = (manifest.research or {}).get("wizard") or {}
    music_gain = wizard.get("music_gain_db")
    result = build_draft_30s(
        manifest,
        theme,
        music_gain_db=float(music_gain) if music_gain is not None else None,
    )
    run_dir = Path(manifest.run_dir)
    draft = run_dir / "preview" / "draft_30s.mp4"
    if draft.exists():
        shutil.copy2(draft, run_dir / "preview" / "preview.mp4")
        shutil.copy2(draft, run_dir / "out" / "preview.mp4")
    assets = discover_assets(run_dir)
    thumb_src = assets.get("thumbnail") or assets.get("scene")
    thumb_out = None
    if thumb_src:
        thumb_out = run_dir / "out" / "thumbnail.png"
        ffmpeg_ops.extract_thumbnail(thumb_src, thumb_out)
    # Reload after draft mutated manifest on disk
    from .manifest import load_manifest

    manifest = load_manifest(run_dir)
    manifest.title = theme.title_de
    manifest.description = theme.description_de
    write_package_copy(manifest, theme)
    save_manifest(manifest)
    return {
        "preview": str(run_dir / "preview" / "preview.mp4"),
        "draft": result["draft"],
        "seam_check": result.get("seam_check"),
        "music_seam_check": result.get("music_seam_check"),
        "plays_twice": False,
        "loop_transitions": result.get("loop_transitions"),
        "width": result.get("width"),
        "height": result.get("height"),
        "qc": result["qc"],
        "thumbnail": str(thumb_out) if thumb_out else None,
    }


def _scene_variation_units(
    run_dir: Path,
    *,
    primary_unit: Path,
    unit_dur: float,
) -> list[Path]:
    """
    Soft chapter variety from the *selected* still only (scene_still.png).

    Never pull unselected scene_option_*.png into the Langvideo — that injects
    Fremdbilder (other generations) mid-clip when the Seedance animation ends.
    """
    units: list[Path] = [primary_unit]
    raw = run_dir / "raw"
    still = raw / "scene_still.png"
    if not still.exists():
        return units
    out_dir = run_dir / "full"
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = max(2.0, min(float(unit_dur), float(DRAFT_LOOP_UNIT_SECONDS)))
    dest = out_dir / "kenburns_push_variant.mp4"
    if not dest.exists():
        ffmpeg_ops.ken_burns_from_still(
            still,
            dest,
            duration_seconds=dur,
            zoom_end=1.03,
            pan="center",
            crf=ENCODE_CRF,
            preset=ENCODE_PRESET,
        )
    if dest.exists() and dest.resolve() != primary_unit.resolve():
        units.append(dest)
    return units


def build_final_loop(
    manifest: RunManifest,
    theme: Theme,
    *,
    music_gain_db: float | None = None,
    finalize_mode: str = "higgsfield_same_draft",
) -> dict[str, Any]:
    """
    Short 1080p loop check — same soft xfade seams as the 480p draft.
    Creator: Seedance first+last frame loop, soft joins, separate continuous music.
    finalize_mode:
      - higgsfield_same_draft (default): Seedance finalize-draft → 1080p, then local mux
      - local_ffmpeg_1080p: FFmpeg scale/pad stretch of the 480p loop (fallback)
    """
    run_dir = Path(manifest.run_dir)
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError("Missing raw assets for final loop:\n- " + "\n- ".join(gaps))

    if bool((theme.music or {}).get("enabled", True)):
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    wizard = (manifest.research or {}).get("wizard") or {}
    gain = (
        music_gain_db
        if music_gain_db is not None
        else (
            float(wizard["music_gain_db"])
            if wizard.get("music_gain_db") is not None
            else None
        )
    )
    clip_gain = (
        float(wizard["clip_gain_db"])
        if wizard.get("clip_gain_db") is not None
        else None
    )
    sources = collect_mix_sources(
        assets, theme, music_gain_db=gain, clip_gain_db=clip_gain
    )

    # Durable native 1080 via finalize-draft (keeps raw/loop_1080p.mp4).
    from .higgsfield import ensure_native_1080_loop

    allow_fallback = bool(wizard.get("allow_ffmpeg_upscale", False))
    if not allow_fallback:
        # Gespeicherter local_ffmpeg nach stillem Fallback ist kein Opt-in.
        finalize_mode = "higgsfield_same_draft"
    elif finalize_mode == "local_ffmpeg_1080p":
        allow_fallback = True
    ensured = ensure_native_1080_loop(
        manifest,
        finalize_mode=finalize_mode,
        allow_ffmpeg_fallback=allow_fallback,
    )
    if finalize_mode == "higgsfield_same_draft" and not ensured.get("native"):
        raise RuntimeError(
            "Finalize lieferte kein natives 1080p — kein stiller FFmpeg-Upscale."
        )
    loop_src = Path(ensured["path"])
    used_mode = (
        "higgsfield_same_draft"
        if ensured.get("native")
        else str(ensured.get("finalize_mode") or "local_ffmpeg_1080p")
    )
    upscale_note = str(ensured.get("note") or "")
    if upscale_note and upscale_note not in (manifest.notes or []):
        manifest.notes.append(upscale_note)
    assets = discover_assets(run_dir)

    # Same short unit idea as draft → ≥2 visible soft seams in ~30s
    loop_unit, unit_dur = _draft_loop_unit(run_dir, loop_src)
    unit_video = run_dir / "preview" / "final_unit_1080p_video.mp4"
    source_was_sub_1080 = (not bool(ensured.get("native"))) or ffmpeg_ops.is_sub_1080_source(
        loop_unit
    )
    # Rebuild unit whenever source is newer than cached unit (stale upscale fix).
    rebuild_unit = True
    if unit_video.exists():
        try:
            rebuild_unit = unit_video.stat().st_mtime < loop_src.stat().st_mtime
        except OSError:
            rebuild_unit = True
    if rebuild_unit:
        ffmpeg_ops.encode_unit_1080p_video_only(
            loop_unit, unit_video, crf=ENCODE_CRF, preset=ENCODE_PRESET
        )
    unit_dur = ffmpeg_ops.media_duration(unit_video)
    if source_was_sub_1080:
        note = (
            "1080p unit from sub-1080 source (lanczos upscale) — "
            "prefer Higgsfield finalize-draft for native 1080p"
        )
        if note not in (manifest.notes or []):
            manifest.notes.append(note)
        if not upscale_note:
            upscale_note = note
    # Rescue near-static units with a subtle push-in (does not replace Seedance motion).
    if ffmpeg_ops.clip_looks_static(unit_video):
        pushed = run_dir / "preview" / "final_unit_1080p_push.mp4"
        ffmpeg_ops.apply_subtle_push_in(
            unit_video,
            pushed,
            zoom_end=1.03,
            crf=ENCODE_CRF,
            preset=ENCODE_PRESET,
        )
        unit_video = pushed
        unit_dur = ffmpeg_ops.media_duration(unit_video)
        manifest.notes.append("Ken-Burns push-in applied (static unit rescue)")

    xfade = FULL_XFADE_SECONDS
    repeats = _repeats_for_duration(unit_dur, DRAFT_SECONDS, xfade=xfade)
    seam_repeats = DRAFT_MIN_REPEATS

    bed_path = run_dir / "preview" / "final_loop_bed.wav"
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=bed_path,
        duration_seconds=DRAFT_SECONDS + 1.0,
        target_lufs=float(theme.mix.get("target_lufs", -16)),
        true_peak_db=float(theme.mix.get("true_peak_db", -1.5)),
    )

    # Soft xfade video (Creator: no hard cut) + separate continuous music bed
    video_xfade = run_dir / "preview" / "final_loop_1080p_video.mp4"
    ffmpeg_ops.build_xfade_repeated_video(
        loop_clip=unit_video,
        out_path=video_xfade,
        repeats=repeats,
        xfade_seconds=xfade,
        width=None,  # already 1080p unit
        height=None,
        transition="fade",
        crf=ENCODE_CRF,
        preset=ENCODE_PRESET,
    )
    out_path = run_dir / "preview" / "final_loop_1080p.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=video_xfade,
        audio=bed_path,
        out_path=out_path,
        duration_seconds=DRAFT_SECONDS,
    )
    trimmed = run_dir / "preview" / "final_loop_1080p_trim.mp4"
    ffmpeg_ops.run(
        [
            ffmpeg_ops.require_ffmpeg()[0],
            "-y",
            "-i",
            str(out_path),
            "-t",
            f"{DRAFT_SECONDS:.3f}",
            "-c",
            "copy",
            str(trimmed),
        ]
    )
    trimmed.replace(out_path)

    # Seam-Check like draft: fadeblack, ≥2 soft transitions (QC-visible)
    seam_xfade = SEAM_QC_XFADE_SECONDS
    seam_bed = run_dir / "preview" / "final_loop_seam_bed.wav"
    seam_dur = unit_dur * seam_repeats - seam_xfade * (seam_repeats - 1) + 0.5
    ffmpeg_ops.mix_ambient_audio(
        sources=sources,
        out_path=seam_bed,
        duration_seconds=seam_dur,
        target_lufs=float(theme.mix.get("target_lufs", -16)),
        true_peak_db=float(theme.mix.get("true_peak_db", -1.5)),
    )
    seam_video = run_dir / "preview" / "final_loop_seam_video.mp4"
    ffmpeg_ops.build_xfade_repeated_video(
        loop_clip=unit_video,
        out_path=seam_video,
        repeats=seam_repeats,
        xfade_seconds=seam_xfade,
        width=None,
        height=None,
        transition="fadeblack",
        crf=ENCODE_CRF,
        preset=ENCODE_PRESET,
    )
    seam = run_dir / "preview" / "final_loop_seam_check.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=seam_video,
        audio=seam_bed,
        out_path=seam,
        duration_seconds=seam_dur,
    )

    unit_mux = run_dir / "preview" / "final_unit_1080p.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=unit_video,
        audio=bed_path,
        out_path=unit_mux,
        duration_seconds=min(unit_dur, DRAFT_SECONDS),
    )
    shutil.copy2(out_path, run_dir / "out" / "final_loop_1080p.mp4")
    shutil.copy2(unit_mux, run_dir / "out" / "final_unit_1080p.mp4")
    shutil.copy2(seam, run_dir / "out" / "final_loop_seam_check.mp4")

    qc = ffmpeg_ops.qc_preview(seam)
    qc["loop_transitions"] = seam_repeats - 1
    qc["xfade_seconds"] = xfade
    loop_source = str(ensured.get("source") or "")
    qc["native_1080_source"] = (
        bool(ensured.get("native"))
        and loop_source != "ffmpeg_upscale"
        and not source_was_sub_1080
    )
    qc["loop_1080_source"] = loop_source or ensured.get("source")
    qc["extend_method"] = "xfade"
    qc["width"] = 1920
    qc["height"] = 1080
    qc["encode_crf"] = ENCODE_CRF
    qc["encode_preset"] = ENCODE_PRESET
    try:
        _require_seam_qc_pass(qc, kind="final_loop", loop_unit=unit_video)
    except SeamCheckError:
        (run_dir / "meta" / "qc_final_loop.json").write_text(
            json.dumps(qc, indent=2) + "\n", encoding="utf-8"
        )
        try:
            from . import db as loop_db

            loop_db.insert_qc(
                manifest.run_id,
                kind="final_loop",
                payload=qc,
                path="meta/qc_final_loop.json",
                ok_for_1080p=False,
            )
        except Exception:  # noqa: BLE001
            pass
        manifest.qc = qc
        save_manifest(manifest)
        raise
    (run_dir / "meta" / "qc_final_loop.json").write_text(
        json.dumps(qc, indent=2) + "\n", encoding="utf-8"
    )
    try:
        from . import db as loop_db

        loop_db.insert_qc(
            manifest.run_id,
            kind="final_loop",
            payload=qc,
            path="meta/qc_final_loop.json",
            ok_for_1080p=bool(qc.get("passed")),
        )
    except Exception:  # noqa: BLE001
        pass
    manifest.stage = Stage.preview
    save_manifest(manifest)
    return {
        "final_loop": str(out_path),
        "final_unit": str(unit_mux),
        "seam_check": str(seam),
        "finalize_mode": used_mode,
        "finalize_mode_requested": finalize_mode,
        "native_1080": bool(ensured.get("native")),
        "loop_1080_path": str(loop_src),
        "upscale": upscale_note,
        "qc": qc,
        "mix_preserved": True,
        "video_reencoded": "xfade_1080p",
        "extend_method": "xfade",
        "loop_transitions": seam_repeats - 1,
        "width": 1920,
        "height": 1080,
        "note": (
            "Creator: Seedance-Loop mit softem xfade (wie Kurzvorschau), "
            "Musik separat durchgehend unter dem Video. "
            + (upscale_note or "")
        ),
    }


def build_full(
    manifest: RunManifest,
    theme: Theme,
    minutes: int | None = None,
    on_progress: Any | None = None,
) -> dict[str, Any]:
    """
    Creator Langvideo: soft xfade Seedance-Loop, separate continuous music under video.
    Builds a 2–3 min soft-loop block, then extends with soft joins to 1.5–3h.
    Optional on_progress(percent: int, step: str) for UI job polling.
    """
    def _progress(percent: int, step: str) -> None:
        if on_progress is None:
            return
        try:
            on_progress(int(percent), str(step))
        except Exception:  # noqa: BLE001 — progress must never break render
            pass

    run_dir = Path(manifest.run_dir)
    _progress(5, "Assets prüfen")
    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    if gaps:
        raise FileNotFoundError("Missing raw assets for full render:\n- " + "\n- ".join(gaps))

    if bool((theme.music or {}).get("enabled", True)):
        _progress(15, "Musik-Bett sicherstellen (separat, durchgehend)")
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id
        )
        assets = discover_assets(run_dir)

    minutes = minutes or manifest.duration_minutes or int(
        theme.full.get("default_minutes", 60)
    )
    target_seconds = minutes * 60
    xfade = FULL_XFADE_SECONDS

    wizard = (manifest.research or {}).get("wizard") or {}
    music_gain = wizard.get("music_gain_db")
    clip_gain = wizard.get("clip_gain_db")
    sources = collect_mix_sources(
        assets,
        theme,
        music_gain_db=float(music_gain) if music_gain is not None else None,
        clip_gain_db=float(clip_gain) if clip_gain is not None else None,
    )

    def _minute_label(prefix: str, done_s: float, total_s: float) -> str:
        # Same rounding for both sides — avoids "181 von 182" when done==total
        total_m = max(1, int(round(float(total_s) / 60.0)))
        done_m = max(0, min(total_m, int(round(float(done_s) / 60.0))))
        return f"{prefix} · Minute {done_m} von {total_m}"

    # Continuous separate bed for the whole runtime (Ambient + Piano under video)
    bed_path = run_dir / "full" / "ambient_bed.wav"
    bed_ok = False
    if bed_path.exists():
        try:
            bed_ok = ffmpeg_ops.media_duration(bed_path) >= float(target_seconds) - 1.0
        except Exception:  # noqa: BLE001
            bed_ok = False
    if bed_ok:
        _progress(44, "Audio-Bett vorhanden — überspringen")
    else:
        _progress(
            30,
            _minute_label(
                "Audio-Mix (Ambiente + Musik)", 0.0, float(target_seconds)
            ),
        )

        def _audio_prog(done: float, total: float | None) -> None:
            tot = float(total or target_seconds)
            frac = min(1.0, max(0.0, done / max(1.0, tot)))
            pct = 30 + int(round(frac * 14))  # 30→44
            _progress(
                pct, _minute_label("Audio-Mix (Ambiente + Musik)", done, tot)
            )

        ffmpeg_ops.mix_ambient_audio(
            sources=sources,
            out_path=bed_path,
            duration_seconds=float(target_seconds),
            target_lufs=float(theme.mix.get("target_lufs", -16)),
            true_peak_db=float(theme.mix.get("true_peak_db", -1.5)),
            on_progress=_audio_prog,
        )

    _progress(45, "1080p-Loop-Einheit vorbereiten")
    unit = run_dir / "preview" / "final_unit_1080p_video.mp4"
    from .higgsfield import ensure_native_1080_loop

    finalize_mode = str(
        wizard.get("finalize_mode") or "higgsfield_same_draft"
    )
    allow_fallback = bool(wizard.get("allow_ffmpeg_upscale", False))
    if not allow_fallback:
        finalize_mode = "higgsfield_same_draft"
    elif finalize_mode == "local_ffmpeg_1080p":
        allow_fallback = True
    ensured = ensure_native_1080_loop(
        manifest,
        finalize_mode=finalize_mode,
        allow_ffmpeg_fallback=allow_fallback,
    )
    if finalize_mode == "higgsfield_same_draft" and not ensured.get("native"):
        raise RuntimeError(
            "Langvideo: Finalize lieferte kein natives 1080p — "
            "kein stiller FFmpeg-Upscale."
        )
    loop_src = Path(ensured["path"])
    if ensured.get("note") and str(ensured["note"]) not in (manifest.notes or []):
        manifest.notes.append(str(ensured["note"]))
    if not ensured.get("native"):
        note = (
            "Langvideo: loop_1080p nicht native — Finalize-Draft empfohlen "
            "(HIGGSFIELD_ALLOW_HTTP=1 + API-Key + gültige draft UUID)."
        )
        if note not in (manifest.notes or []):
            manifest.notes.append(note)

    loop_unit, _ = _draft_loop_unit(run_dir, loop_src)
    rebuild_unit = True
    if unit.exists():
        try:
            rebuild_unit = unit.stat().st_mtime < loop_src.stat().st_mtime
        except OSError:
            rebuild_unit = True
    if rebuild_unit:
        if ffmpeg_ops.is_sub_1080_source(loop_unit) and not ensured.get("native"):
            manifest.notes.append(
                "1080p unit via lanczos upscale (sub-1080 source)"
            )
        ffmpeg_ops.encode_unit_1080p_video_only(
            loop_unit, unit, crf=ENCODE_CRF, preset=ENCODE_PRESET
        )

    if unit.exists() and ffmpeg_ops.clip_looks_static(unit):
        pushed = run_dir / "preview" / "full_unit_1080p_push.mp4"
        ffmpeg_ops.apply_subtle_push_in(
            unit,
            pushed,
            zoom_end=1.03,
            crf=ENCODE_CRF,
            preset=ENCODE_PRESET,
        )
        shutil.copy2(pushed, unit)
        note = "Ken-Burns push-in on full unit (static rescue)"
        if note not in (manifest.notes or []):
            manifest.notes.append(note)

    unit_dur = ffmpeg_ops.media_duration(unit)
    # Scene variation: Ken Burns from alternate scene_option_*.png when present
    variation_units = _scene_variation_units(
        run_dir, primary_unit=unit, unit_dur=unit_dur
    )
    # Creator: ~2 min soft-loop block (independent of full minutes)
    block_target = float(CREATOR_BLOCK_SECONDS)
    block_repeats = _repeats_for_duration(unit_dur, block_target, xfade=xfade)
    block = run_dir / "full" / "creator_loop_block_1080p.mp4"
    block_ok = False
    if block.exists() and len(variation_units) <= 1:
        try:
            block_ok = ffmpeg_ops.media_duration(block) >= block_target * 0.85
        except Exception:  # noqa: BLE001
            block_ok = False
    if block_ok:
        _progress(74, "Creator-Loop-Block vorhanden — überspringen")
    else:
        _progress(60, "Creator-Loop-Block (xfade + Szenenvariation)")

        def _block_prog(done: float, total: float | None) -> None:
            tot = float(total or block_target)
            frac = min(1.0, max(0.0, done / max(1.0, tot)))
            pct = 60 + int(round(frac * 14))  # 60→74
            _progress(pct, _minute_label("Creator-Loop-Block", done, tot))

        if len(variation_units) > 1:
            playlist = [
                variation_units[i % len(variation_units)]
                for i in range(block_repeats)
            ]
            ffmpeg_ops.build_xfade_clip_sequence(
                playlist,
                block,
                xfade_seconds=xfade,
                transition="fade",
                crf=ENCODE_CRF,
                preset=ENCODE_PRESET,
                on_progress=_block_prog,
            )
            manifest.notes.append(
                f"Scene variation: {len(variation_units)} units × "
                f"{block_repeats} slots, xfade={xfade}s"
            )
        else:
            ffmpeg_ops.build_xfade_repeated_video(
                loop_clip=unit,
                out_path=block,
                repeats=block_repeats,
                xfade_seconds=xfade,
                width=None,  # already 1080p unit
                height=None,
                transition="fade",
                crf=ENCODE_CRF,
                preset=ENCODE_PRESET,
                on_progress=_block_prog,
            )
    block_dur = ffmpeg_ops.media_duration(block)
    # Creator: soft seams live INSIDE the 2–3 min block. Extending to 1.5–3h is
    # timeline duplication — stream-copy concat (seconds), not another xfade
    # re-encode of the whole Langvideo (was multi-hour).
    full_repeats = max(
        1, int(math.ceil(float(target_seconds) / max(block_dur, 0.1)))
    )

    _progress(
        75,
        _minute_label(
            "Langvideo erweitern (Kopie)", 0.0, float(target_seconds)
        ),
    )
    video_long = run_dir / "full" / f"full_{minutes}min_video_only.mp4"
    # Drop leftover slow xfade/chain temps from older runs
    for stale in (run_dir / "full").glob(f"full_{minutes}min_video_only_*.mp4"):
        stale.unlink(missing_ok=True)
    _progress(
        80,
        f"Langvideo erweitern — {full_repeats}× Block per Stream-Copy",
    )
    ffmpeg_ops.concat_stream_copy(block, video_long, times=full_repeats)
    _progress(
        87,
        _minute_label(
            "Langvideo erweitern",
            float(target_seconds),
            float(target_seconds),
        ),
    )

    _progress(88, "Final-Mix — Video + durchgehende Musik muxen")
    full_path = run_dir / "full" / f"full_{minutes}min_1080p.mp4"
    ffmpeg_ops.mux_video_copy_with_audio(
        video=video_long,
        audio=bed_path,
        out_path=full_path,
        duration_seconds=float(target_seconds),
    )

    _progress(95, "Titelbild + Ausgabe speichern")
    thumb_src = assets.get("thumbnail") or assets["scene"]
    thumb_out = run_dir / "out" / "thumbnail.png"
    ffmpeg_ops.extract_thumbnail(thumb_src, thumb_out)
    shutil.copy2(full_path, run_dir / "out" / full_path.name)

    manifest.full_path = str(full_path)
    manifest.duration_minutes = minutes
    manifest.stage = Stage.full
    write_package_copy(manifest, theme)
    save_manifest(manifest)
    _progress(100, "Langvideo fertig")
    return {
        "full": str(full_path),
        "minutes": minutes,
        "has_music": "music" in assets,
        "extend_method": "stream_copy_creator_block",
        "unit": str(unit),
        "creator_block": str(block),
        "block_seconds": block_dur,
        "video_reencode": False,
        "music_continuous_separate": True,
        "xfade_seconds": xfade,
        "creator_block_seconds": block_target,
        "encode_crf": ENCODE_CRF,
        "encode_preset": ENCODE_PRESET,
        "variation_units": len(variation_units),
        "native_1080": bool(ensured.get("native")),
        "loop_1080_source": ensured.get("source"),
        "loop_1080_path": str(loop_src),
    }
