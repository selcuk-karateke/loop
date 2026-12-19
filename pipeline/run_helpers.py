"""Shared run helpers for step workers and thin api route adapters.

Helpers used by more than one worker, or by a worker and a route.
Single-worker logic stays in pipeline/step_workers/.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import ffmpeg_ops
from .higgsfield import configured as hf_configured
from .higgsfield import generate_seedance_draft as hf_generate_loop
from .higgsfield import seed_audio_available as hf_seed_audio_available
from .manifest import ROOT
from .models import RunManifest
from .provenance import clear_bindings_from
from .run_payload import (
    DEFAULT_AMBIENT_AUDIO_SOURCE,
    media_url,
    scene_option_notes_de,
)
from .run_store import (
    RunNotFound,
    load_run,
    update_wizard as set_wizard,
    wizard_bag,
)
from .wizard_config import wizard_get
from .worker_errors import WorkerHttpError

AMBIENT_AUDIO_SOURCES = ("ffmpeg_piano", "seedance_clip", "higgsfield_seed_audio")


def load_run_or_404(run_id: str) -> RunManifest:
    """Manifest load for workers. Missing run → WorkerHttpError 404."""
    try:
        return load_run(run_id)
    except RunNotFound as exc:
        raise WorkerHttpError(404, f"Run not found: {exc.run_id}") from exc


def purge_scene_dependent_media(run_dir: Path) -> None:
    """
    Drop video/audio/draft artefacts derived from a previous scene still.
    Prevents stale loop.mp4 / sfx_clip from surviving a scene re-pick.
    Also clears MCP loop inbox + draft request id so the next Seedance
    cannot reclaim the previous scene's video.
    Keeps music_bed (regenerated or gain-only on audio step).
    """
    raw = run_dir / "raw"
    preview = run_dir / "preview"
    meta = run_dir / "meta"
    inbox = meta / "mcp_inbox"
    for rel in (
        raw / "loop.mp4",
        raw / "loop_1080p.mp4",
        raw / "loop_draft.mp4",
        raw / "loop_draft_480p.mp4",
        raw / "sfx_clip.wav",
        raw / "sfx_clip.softened",
        preview / "draft_30s.mp4",
        preview / "preview.mp4",
        preview / "draft_seam_check.mp4",
        preview / "draft_bed.wav",
        preview / "final_loop_1080p.mp4",
        preview / "final_loop_seam_check.mp4",
        preview / "final_unit_1080p.mp4",
        preview / "final_unit_1080p_video.mp4",
        preview / "full_unit_1080p_push.mp4",
        preview / "final_unit_1080p_push.mp4",
        preview / "music_seam_check.wav",
        meta / "loop_1080p.json",
        meta / "seedance_finalize_request_id.txt",
        meta / "seedance_draft_request_id.txt",
        inbox / "loop.request.json",
        inbox / "loop.result.json",
    ):
        try:
            rel.unlink(missing_ok=True)
        except OSError:
            pass


def invalidate_downstream(
    manifest: RunManifest,
    *,
    from_scene: bool = False,
    from_audio: bool = False,
) -> None:
    """Clear dependent approvals when earlier inputs change (App + CLI share manifest)."""
    clears: dict[str, Any] = {}
    stages: list[str] = []
    if from_scene:
        clears.update(
            {
                "audio_approved": None,
                "preview_approved": None,
                "draft_approved": None,
                "loop_final_approved": None,
            }
        )
        stages.extend(["draft", "final_loop"])
        purge_scene_dependent_media(Path(manifest.run_dir))
    if from_audio:
        clears.update(
            {
                "preview_approved": None,
                "draft_approved": None,
                "loop_final_approved": None,
            }
        )
        stages.extend(["draft", "final_loop"])
    if clears:
        set_wizard(manifest, **clears)
    if stages:
        clear_bindings_from(manifest, stages)


def ensure_thumbnail_after_clip(run_dir: Path) -> Path | None:
    """
    After a successful Seedance clip: ensure Titelbild assets exist.

    Prefer Nano Banana ×3 (scene still reference). FFmpeg presets only if MCP
    fails entirely. Writes raw/thumb_variant_*.png, raw/thumbnail.png, out/.
    """
    raw = Path(run_dir) / "raw"
    out_dir = Path(run_dir) / "out"
    scene = raw / "scene_still.png"
    if not scene.exists():
        return None

    # Already have Banana (or other) variants — just sync canonical copies.
    v1 = raw / "thumb_variant_1.png"
    if v1.exists() and (raw / "thumb_variant_2.png").exists():
        thumb = raw / "thumbnail.png"
        shutil.copy2(v1, thumb)
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(thumb, out_dir / "thumbnail.png")
        return out_dir / "thumbnail.png"

    try:
        from .higgsfield import generate_thumbnail_variants
        from .manifest import load_manifest, load_theme

        manifest = load_manifest(run_dir)
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        generate_thumbnail_variants(manifest, theme, force=True, scene_path=scene)
        out_thumb = out_dir / "thumbnail.png"
        return out_thumb if out_thumb.exists() else None
    except Exception:  # noqa: BLE001 — FFmpeg fallback
        presets = (("warm", 1), ("contrast", 2), ("close", 3))
        for preset, i in presets:
            dest = raw / f"thumb_variant_{i}.png"
            try:
                ffmpeg_ops.make_thumbnail_variant(scene, dest, preset=preset)
            except Exception:  # noqa: BLE001
                if not dest.exists():
                    shutil.copy2(scene, dest)
        v1 = raw / "thumb_variant_1.png"
        thumb = raw / "thumbnail.png"
        src = v1 if v1.exists() else scene
        shutil.copy2(src, thumb)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_thumb = out_dir / "thumbnail.png"
        shutil.copy2(thumb, out_thumb)
        return out_thumb


def extract_clip_audio_if_present(run_dir: Path) -> bool:
    """
    If the Seedance/video draft already carries ambience, extract it before
    audio approval so step 4 can preview the real soundtrack.

    Always softens transients — Seedance often emits wood-chop spikes instead
    of gentle rain/fire crackle.
    """
    loop = run_dir / "raw" / "loop.mp4"
    if not loop.exists():
        return False
    if not ffmpeg_ops.has_audio_stream(loop):
        return False
    out = run_dir / "raw" / "sfx_clip.wav"
    ffmpeg_ops.extract_audio(loop, out, soften=True)
    # Bake equal-power wrap so Assemble acrossfade joins cleanly.
    ffmpeg_ops.make_loopable_audio_stem(out, out, crossfade_seconds=0.45)
    (run_dir / "raw" / "sfx_clip.softened").write_text("v1-loopable\n", encoding="utf-8")
    return True


def normalize_ambient_source(value: str | None) -> str:
    raw = (value or "").strip() or DEFAULT_AMBIENT_AUDIO_SOURCE
    if raw not in AMBIENT_AUDIO_SOURCES:
        raise WorkerHttpError(
            400,
            f"Unbekannte Ambiente-Quelle: {raw}. "
            f"Erlaubt: {', '.join(AMBIENT_AUDIO_SOURCES)}",
        )
    if raw == "higgsfield_seed_audio" and not hf_seed_audio_available():
        raise WorkerHttpError(
            503,
            "Higgsfield Seed Audio nicht verfügbar — MCP-Bearer fehlt oder "
            "Tool generate_audio nicht in MCP tools/list. Andere Quelle wählen.",
        )
    return raw


def ensure_loop_endpoints_for_assemble(
    run_dir: Path,
    *,
    manifest: RunManifest | None = None,
    theme: Any = None,
    allow_sample: bool = False,
    scene_id: str | None = None,
) -> None:
    """
    Before draft/final assemble: if first/last frame fail SSIM >= 0.65,
    quarantine the clip and regenerate Seedance until the gate passes.
    Test-mode samples are not regenerated here.
    """
    from .loop_endpoint import (
        assemble_loop_path,
        check_loop_endpoints,
        endpoint_failed,
        persist_loop_endpoint_qc,
        quarantine_rejected_loops,
    )

    path = assemble_loop_path(run_dir)
    if path is not None:
        qc = check_loop_endpoints(
            path, work_dir=run_dir / "meta" / "loop_endpoint_frames"
        )
        persist_loop_endpoint_qc(run_dir, qc)
        if not endpoint_failed(qc):
            return
        quarantine_rejected_loops(run_dir)
    if allow_sample:
        return
    ensure_loop(
        run_dir,
        manifest=manifest,
        theme=theme,
        allow_sample=False,
        force=True,
        scene_id=scene_id,
    )


def ensure_loop(
    run_dir: Path,
    *,
    manifest: RunManifest | None = None,
    theme: Any = None,
    allow_sample: bool = False,
    force: bool = False,
    scene_id: str | None = None,
) -> None:
    loop_path = run_dir / "raw" / "loop.mp4"
    if loop_path.exists() and not force:
        return
    if force and loop_path.exists():
        try:
            loop_path.unlink()
        except OSError:
            pass
    # Real path: Seedance when we have a scene + transport
    scene = run_dir / "raw" / "scene_still.png"
    if (
        manifest is not None
        and theme is not None
        and scene.exists()
        and hf_configured()
        and not allow_sample
    ):
        selected = (scene_id or "").strip() or str(
            wizard_get(wizard_bag(manifest), "sceneSelected") or ""
        ).strip()
        hf_generate_loop(
            manifest,
            theme,
            scene_path=scene,
            force=force,
            prefer_http=False,
            scene_id=selected or None,
        )
        if loop_path.exists():
            ensure_thumbnail_after_clip(run_dir)
            return
    if allow_sample:
        bundled = ROOT / "web" / "public" / "media" / "preview.mp4"
        if bundled.exists():
            shutil.copy2(bundled, loop_path)
            ensure_thumbnail_after_clip(run_dir)
            return
    raise FileNotFoundError(
        "Seedance-Videoloop fehlt (raw/loop.mp4). "
        "Meist MCP-Timeout oder Inbox ohne Result "
        "(meta/mcp_inbox/loop.request.json wartet auf loop.result.json) — "
        "kein reiner Codefehler. Unter „Verbindungen“ Higgsfield-MCP "
        "autorisieren, dann „Seedance-Clip erzeugen“ in Schritt 3; "
        "oder Testmodus für Sample-Loop nutzen."
    )


def require_draft_qc_for_1080p(manifest: RunManifest) -> dict[str, Any]:
    """
    Draft-Loop-QC must exist and pass before 1080p final-loop.
    Reads meta/qc_draft.json (written by build_draft_30s).
    """
    run_dir = Path(manifest.run_dir)
    qc_path = run_dir / "meta" / "qc_draft.json"
    wizard = wizard_bag(manifest)
    if wizard_get(wizard, "draftApproved") is not True and wizard_get(wizard, "previewApproved") is not True:
        raise WorkerHttpError(
            400,
            "30s-Draft zuerst freigeben (Draft-QC) — erst dann 1080p.",
        )
    if not qc_path.is_file():
        raise WorkerHttpError(
            400,
            "Draft-QC fehlt (meta/qc_draft.json). 30s-Draft erneut rendern und freigeben.",
        )
    try:
        qc = json.loads(qc_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise WorkerHttpError(400, f"Draft-QC unlesbar: {exc}") from exc
    ok = bool(qc.get("ok_for_1080p", qc.get("passed")))
    if not ok:
        raise WorkerHttpError(
            400,
            "Draft-QC nicht bestanden — 1080p gesperrt. "
            f"Video={qc.get('has_video')} Audio={qc.get('has_audio')} "
            f"Silence={qc.get('silence_events')} Freeze={qc.get('freeze_events')}.",
        )
    return qc


def seed_options(
    manifest: RunManifest, theme: Any, *, audio_only: bool = False
) -> None:
    """
    Build wizard options.
    Sample triple-copies only when test_mode or no real scene_options yet.
    audio_only=True refreshes audio list without touching scene cards.
    """
    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    bundled = ROOT / "web" / "public" / "media"
    wizard = wizard_bag(manifest)
    test_mode = bool(wizard_get(wizard, "testMode"))

    scene_file = raw / "scene_still.png"
    if (
        not scene_file.exists()
        and test_mode
        and (bundled / "scene.png").exists()
    ):
        shutil.copy2(bundled / "scene.png", scene_file)

    thumb = raw / "thumbnail.png"
    if scene_file.exists() and not thumb.exists():
        shutil.copy2(scene_file, thumb)

    if test_mode:
        loop = raw / "loop.mp4"
        if not loop.exists() and (bundled / "preview.mp4").exists():
            shutil.copy2(bundled / "preview.mp4", loop)

    existing_scenes = wizard_get(wizard, "sceneOptions") or []
    has_real_scenes = any(not o.get("is_sample") for o in existing_scenes)

    scenes = existing_scenes if (audio_only or has_real_scenes) else []
    if not audio_only and not has_real_scenes and test_mode and scene_file.exists():
        scenes = []
        import time as _time

        test_bust = int(_time.time())
        for i, label in enumerate(
            ["Warm Amber", "Cooler Night", "Closer Fire"], start=1
        ):
            opt_id = f"scene-{i}"
            dest = raw / f"scene_option_{i}.png"
            shutil.copy2(scene_file, dest)
            try:
                file_bust = int(dest.stat().st_mtime)
            except OSError:
                file_bust = test_bust
            scenes.append(
                {
                    "id": opt_id,
                    "label": f"TEST · {label}",
                    "prompt": f"{theme.scene_prompt.strip()} Variant: {label}.",
                    "notes_de": scene_option_notes_de(wizard),
                    "file": f"raw/scene_option_{i}.png",
                    "url": media_url(manifest.run_id, f"raw/scene_option_{i}.png"),
                    "sample": True,
                    "is_sample": True,
                    "cache_bust": file_bust,
                }
            )

    existing_thumbs = wizard_get(wizard, "thumbnailOptions") or []
    thumbs: list[dict[str, Any]] = (
        existing_thumbs if (audio_only or (existing_thumbs and has_real_scenes)) else []
    )
    if not audio_only and not thumbs and scene_file.exists():
        for i, label in enumerate(["A · warm", "B · kontrast", "C · nah"], start=1):
            dest = raw / f"thumb_variant_{i}.png"
            if not dest.exists():
                shutil.copy2(scene_file, dest)
            thumbs.append(
                {
                    "id": f"thumb-{i}",
                    "label": label,
                    "file": f"raw/thumb_variant_{i}.png",
                    "url": media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                    "is_sample": test_mode or not has_real_scenes,
                }
            )
    if thumbs:
        set_wizard(manifest, thumbnail_options=thumbs)

    audio = []
    sfx_map = [
        ("fireplace", "Kamin knistern", -2.0),
        ("rain", "Regen am Fenster", -6.0),
    ]
    audio_source = "separate"
    clip_sfx = raw / "sfx_clip.wav"
    if clip_sfx.exists():
        audio_source = "clip"
        clip_gain = float(wizard_get(wizard_bag(manifest), "clipGainDb", -3.0))
        audio.append(
            {
                "id": "sfx-clip",
                "role": "clip",
                "label": "Umgebungston aus Video-Clip (weich gefiltert)",
                "kind": "clip",
                "gain_db": clip_gain,
                "file": "raw/sfx_clip.wav",
                "url": media_url(manifest.run_id, "raw/sfx_clip.wav"),
                "sample": False,
                "is_sample": False,
                "note": (
                    "Seedance-Tonspur, weich gefiltert (weniger Schläge/Holzhacken) — "
                    "Regen/Kamin in einer Spur; nur Gesamtlautstärke vs. Musik."
                ),
            }
        )
    for role, label, gain in sfx_map:
        matches = list(raw.glob(f"sfx_{role}.*"))
        if not matches:
            continue
        p = matches[0]
        audio.append(
            {
                "id": f"sfx-{role}",
                "role": role,
                "label": label,
                "kind": "ambience",
                "gain_db": gain,
                "file": f"raw/{p.name}",
                "url": media_url(manifest.run_id, f"raw/{p.name}"),
                "sample": True,
                "is_sample": True,
            }
        )

    music_path = raw / "music_bed.wav"
    music_preview = raw / "music_preview.mp3"
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    from .audio_labels import LABEL_KLAVIER_AMBIENTE, LABEL_MUSIKSAMPLE, display_music_label
    from .music_gen import read_music_profile

    music_prof = read_music_profile(Path(manifest.run_dir))
    ambient_choice_for_label = str(
        wizard_get(wizard_bag(manifest), "ambientAudioSource") or DEFAULT_AMBIENT_AUDIO_SOURCE
    )
    music_label = display_music_label(
        str(music_prof.get("ui_label")) if music_prof and music_prof.get("ui_label") else "",
        piano=ambient_choice_for_label == "ffmpeg_piano",
    )
    if not music_label:
        music_label = (
            LABEL_KLAVIER_AMBIENTE
            if ambient_choice_for_label == "ffmpeg_piano"
            else LABEL_MUSIKSAMPLE
        )
    if music_path.exists():
        # Prefer compact MP3 for the browser player (full WAV is ~35 MB)
        play_rel = (
            "raw/music_preview.mp3"
            if music_preview.exists()
            else "raw/music_bed.wav"
        )
        ambient_choice = str(
            wizard_get(wizard_bag(manifest), "ambientAudioSource") or DEFAULT_AMBIENT_AUDIO_SOURCE
        )
        if ambient_choice == "ffmpeg_piano":
            note = (
                "Klavier-Ambiente — Kurzvorschau; volle WAV im Draft."
            )
            if music_prof:
                note = (
                    f"Klavier-Ambiente ({music_prof.get('label')}) — "
                    "Kurzvorschau; volle WAV im Draft."
                )
        else:
            note = (
                "Musiksample unter dem Umgebungston — "
                "Kurzvorschau; volle WAV im Draft."
            )
            if music_prof:
                note = (
                    f"Musiksample ({music_prof.get('label')}) · "
                    "szenentreu geloopt — Kurzvorschau; volle WAV im Draft."
                )
        audio.append(
            {
                "id": "music-soft",
                "role": "music",
                "label": (
                    f"Ambiente · {music_label}"
                    if ambient_choice == "ffmpeg_piano"
                    else music_label
                ),
                "kind": "music",
                "gain_db": music_gain,
                "file": "raw/music_bed.wav",
                "url": media_url(manifest.run_id, play_rel),
                "preview_url": media_url(manifest.run_id, play_rel),
                "full_url": media_url(manifest.run_id, "raw/music_bed.wav"),
                "sample": False,
                "enabled_default": True,
                "note": note,
                "profile": music_prof,
                "duration_seconds": 180,
            }
        )
    else:
        audio.append(
            {
                "id": "music-soft",
                "role": "music",
                "label": "Musiksample",
                "kind": "music",
                "gain_db": music_gain,
                "file": None,
                "url": None,
                "sample": True,
                "enabled_default": True,
                "note": (
                    "Musiksample unter dem Umgebungston (3 Min). "
                    "Noch nicht erzeugt — „Umgebungston erzeugen“ legt es an."
                ),
            }
        )

    if audio_only:
        set_wizard(
            manifest,
            audio_options=audio,
            audio_source=audio_source,
        )
        return

    any_sample = any(o.get("is_sample") for o in scenes + audio) or any(
        o.get("is_sample") for o in thumbs
    )
    set_wizard(
        manifest,
        scene_options=scenes,
        audio_options=audio,
        audio_source=audio_source,
        is_sample_run=test_mode or any_sample,
    )
