"""Audio-approve + 30s draft worker (Control). Moved from api.py."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..assemble import build_draft_30s
from ..job_runtime import log_pipeline_step, set_job_progress
from ..manifest import load_manifest, load_theme, save_manifest
from ..run_helpers import (
    ensure_loop,
    extract_clip_audio_if_present,
    load_run_or_404,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def approve_audio_draft_sync(
    run_id: str,
    scene_selected: str,
    saved_gain: Any,
    job_id: str | None = None,
) -> dict[str, Any]:
    # Auto-render 30s draft after scene + audio are ready
    try:
        if job_id:
            set_job_progress(
                job_id,
                18.5,
                step="POST …/audio/approve · Loop prüfen",
                sections={
                    "warteschlange": 100.0,
                    "upload": 12.5,
                    "metadaten": 0.0,
                },
                log=False,
            )
            log_pipeline_step(
                job_id, "_ensure_loop", "running", "Loop prüfen"
            )
        manifest = load_run_or_404(run_id)
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        run_dir = Path(manifest.run_dir)
        ensure_loop(
            run_dir,
            manifest=manifest,
            theme=theme,
            allow_sample=bool(wizard_get(wizard_bag(manifest), "testMode")),
        )
        log_pipeline_step(
            job_id, "_ensure_loop", "ok", "loop.mp4 bereit"
        )
        if job_id:
            set_job_progress(
                job_id,
                42.5,
                step="POST …/audio/approve · Clip-Audio extrahieren",
                sections={
                    "warteschlange": 100.0,
                    "upload": 48.5,
                    "metadaten": 0.0,
                },
                log=False,
            )
            log_pipeline_step(
                job_id,
                "_extract_clip_audio_if_present",
                "running",
                "Clip-Tonspur extrahieren",
            )
        # Seedance tonspur must exist before assemble asset_gaps check.
        extracted = extract_clip_audio_if_present(run_dir)
        if extracted:
            log_pipeline_step(
                job_id,
                "_extract_clip_audio_if_present",
                "ok",
                "sfx_clip.wav geschrieben",
            )
        else:
            log_pipeline_step(
                job_id,
                "_extract_clip_audio_if_present",
                "warn",
                "keine Tonspur im Clip — Assemble ohne sfx_clip",
            )
        music_gain = float(
            saved_gain
            if saved_gain is not None
            else (theme.music or {}).get("gain_db", -18)
        )
        if job_id:
            set_job_progress(
                job_id,
                68.5,
                step="POST …/audio/approve · ffmpeg draft_30s",
                sections={
                    "warteschlange": 100.0,
                    "upload": 82.5,
                    "metadaten": 5.0,
                },
                log=False,
            )
            log_pipeline_step(
                job_id, "build_draft_30s", "running", "30s-Draft assemblieren"
            )
        result = build_draft_30s(manifest, theme, music_gain_db=music_gain)
        manifest = load_manifest(Path(manifest.run_dir))
        draft = Path(manifest.run_dir) / "preview" / "draft_30s.mp4"
        if draft.exists():
            shutil.copy2(draft, Path(manifest.run_dir) / "preview" / "preview.mp4")
        log_pipeline_step(
            job_id, "build_draft_30s", "ok", "draft_30s.mp4 fertig"
        )
        if job_id:
            set_job_progress(
                job_id,
                92.5,
                step="POST …/audio/approve · Draft-Metadaten schreiben",
                sections={
                    "warteschlange": 100.0,
                    "upload": 100.0,
                    "metadaten": 78.5,
                },
                log=False,
            )
            log_pipeline_step(
                job_id, "save_manifest", "running", "Draft-Metadaten schreiben"
            )
        set_wizard(
            manifest,
            step=5,
            draft_result=result,
            draft_error=None,
            audio_approved=True,
            music_gain_db=music_gain,
            scene_selected=scene_selected,
        )
        save_manifest(manifest)
        log_pipeline_step(
            job_id, "save_manifest", "ok", "audio freigegeben, Schritt 5"
        )
        if job_id:
            set_job_progress(
                job_id,
                98.5,
                step="POST …/audio/approve · Draft freigegeben",
                sections={
                    "warteschlange": 100.0,
                    "upload": 100.0,
                    "metadaten": 100.0,
                },
                log=False,
            )
    except Exception as exc:  # noqa: BLE001
        log_pipeline_step(
            job_id,
            "_approve_audio_draft_sync",
            "error",
            str(exc),
        )
        manifest = load_run_or_404(run_id)
        set_wizard(
            manifest,
            audio_approved=True,
            draft_error=str(exc),
            music_gain_db=saved_gain,
            scene_selected=scene_selected,
        )
        save_manifest(manifest)
        raise WorkerHttpError(
            500,
            f"Audio ok, 30s-Draft fehlgeschlagen: {exc}",
        ) from exc
    return build_run_payload(load_run_or_404(run_id))
