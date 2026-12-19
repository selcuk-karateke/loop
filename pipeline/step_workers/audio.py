"""Ambient-audio worker (Control). Moved from api.py."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..assemble import ensure_music_bed
from ..higgsfield import (
    HiggsfieldError,
    McpUnavailable,
    generate_seed_audio,
    seed_audio_available,
)
from ..manifest import ROOT, load_theme, save_manifest
from ..run_helpers import (
    ensure_loop,
    extract_clip_audio_if_present,
    invalidate_downstream,
    load_run_or_404,
    normalize_ambient_source,
    seed_options,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def generate_audio_sync(
    run_id: str, body: Any = None
) -> dict[str, Any]:
    if body is None:
        body = type("_AmbientBody", (), {"ambient_source": None})()
    manifest = load_run_or_404(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    run_dir = Path(manifest.run_dir)
    run_raw = run_dir / "raw"
    test_mode = bool(wizard_get(wizard_bag(manifest), "testMode"))
    wizard = wizard_bag(manifest)
    ambient_source = normalize_ambient_source(
        body.ambient_source or wizard_get(wizard, "ambientAudioSource")
    )
    set_wizard(manifest, ambient_audio_source=ambient_source)

    clip_extracted = False
    has_separate = False

    if ambient_source == "seedance_clip":
        # Prefer extract from existing loop — do not regenerate audio separately.
        loop_path = run_raw / "loop.mp4"
        if not loop_path.exists():
            try:
                ensure_loop(
                    run_dir, manifest=manifest, theme=theme, allow_sample=test_mode
                )
            except HiggsfieldError as exc:
                msg = str(exc)
                code = 402 if "credit" in msg.lower() else 503
                hint = msg
                if "timeout" in msg.lower() or "mcp" in msg.lower():
                    hint = (
                        f"{msg} — MCP-Timeout/Inbox, kein reiner Codefehler. "
                        "Higgsfield unter Verbindungen autorisieren oder "
                        "meta/mcp_inbox/loop.result.json ablegen."
                    )
                raise WorkerHttpError(
                    code,
                    f"Seedance/Ambiente-Audio fehlgeschlagen: {hint} "
                    "Schritt bleibt offen.",
                ) from exc
            except FileNotFoundError as exc:
                raise WorkerHttpError(503, str(exc)) from exc
        clip_extracted = extract_clip_audio_if_present(run_dir)
        if not clip_extracted and test_mode:
            seed_dirs = [
                ROOT / "web" / "public" / "media",
                ROOT / "seeds" / "audio",
            ]
            for seed in seed_dirs:
                for name in ("sfx_fireplace.mp3", "sfx_rain.mp3"):
                    src = seed / name
                    if src.exists():
                        shutil.copy2(src, run_raw / name)
        if not clip_extracted and not (
            list(run_raw.glob("sfx_fireplace.*")) + list(run_raw.glob("sfx_rain.*"))
        ):
            raise WorkerHttpError(
                503,
                "Seedance-Clip hat keine nutzbare Tonspur — "
                "andere Ambiente-Quelle wählen oder Loop neu erzeugen.",
            )
        # Soft underlayer still useful with clip ambience
        if bool((theme.music or {}).get("enabled", True)):
            ensure_music_bed(
                run_dir,
                theme,
                topic=manifest.topic,
                seed=manifest.run_id,
                bed_kind="sample",
            )
        note = "audio: Seedance-Clip extrahiert + Musiksample darunter"

    elif ambient_source == "ffmpeg_piano":
        ensure_music_bed(
            run_dir,
            theme,
            topic=manifest.topic,
            seed=manifest.run_id,
            force=False,
            bed_kind="piano",
        )
        note = "audio: Klavier-Ambiente (music_gen / music_bed.profile.json)"

    else:  # higgsfield_seed_audio — MCP generate_audio / seed_audio
        if not seed_audio_available():
            raise WorkerHttpError(
                503,
                "Higgsfield Seed Audio nicht verfügbar — MCP-Bearer fehlt "
                "oder Tool generate_audio nicht geladen. "
                "Higgsfield-MCP autorisieren oder andere Ambiente-Quelle wählen.",
            )
        try:
            # Ensure MCP client initialize + tools before spend.
            generate_seed_audio(manifest, theme, force=True)
        except McpUnavailable as exc:
            raise WorkerHttpError(
                503,
                f"Seed Audio (MCP generate_audio) fehlgeschlagen: {exc}",
            ) from exc
        except HiggsfieldError as exc:
            msg = str(exc)
            code = 402 if "credit" in msg.lower() else 503
            raise WorkerHttpError(
                code,
                f"Seed Audio fehlgeschlagen: {msg}",
            ) from exc
        if bool((theme.music or {}).get("enabled", True)):
            ensure_music_bed(
                run_dir,
                theme,
                topic=manifest.topic,
                seed=manifest.run_id,
                bed_kind="sample",
            )
        note = "audio: Higgsfield Seed Audio + Musiksample darunter"

    # Refresh audio option list without wiping real scene options
    seed_options(manifest, theme, audio_only=True)
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    if ambient_source == "seedance_clip" and clip_extracted:
        audio_source = "clip"
    elif ambient_source == "ffmpeg_piano":
        audio_source = "piano"
    else:
        audio_source = "separate"
    invalidate_downstream(manifest, from_audio=True)
    set_wizard(
        manifest,
        step=4,
        music_gain_db=wizard_get(wizard_bag(manifest), "musicGainDb", music_gain),
        audio_source=audio_source,
        ambient_audio_source=ambient_source,
        audio_approved=None,
        is_sample_run=test_mode or bool(wizard_get(wizard_bag(manifest), "isSampleRun")),
    )
    manifest.notes.append(note)
    save_manifest(manifest)
    return build_run_payload(manifest)
