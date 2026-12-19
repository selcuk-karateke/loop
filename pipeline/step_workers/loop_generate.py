"""Seedance loop worker (Control). Moved from api.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..higgsfield import HiggsfieldError
from ..job_runtime import JOBS, JOBS_LOCK, log_pipeline_step, persist_job
from ..manifest import load_theme, save_manifest
from ..run_helpers import (
    ensure_loop,
    ensure_thumbnail_after_clip,
    load_run_or_404,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload, media_url
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def generate_loop_sync(run_id: str, job_id: str | None = None) -> dict[str, Any]:
    manifest = load_run_or_404(run_id)
    wizard = wizard_bag(manifest)
    scene_selected = wizard_get(wizard, "sceneSelected")
    if not scene_selected:
        raise WorkerHttpError(400, "Bitte zuerst eine Szene wählen")
    scene = Path(manifest.run_dir) / "raw" / "scene_still.png"
    if not scene.exists():
        raise WorkerHttpError(400, "scene_still.png fehlt — Szene erneut wählen")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    test_mode = bool(wizard_get(wizard, "testMode"))
    try:
        ensure_loop(
            Path(manifest.run_dir),
            manifest=manifest,
            theme=theme,
            allow_sample=test_mode,
            force=True,
            scene_id=str(scene_selected),
        )
    except HiggsfieldError as exc:
        msg = str(exc)
        code = 402 if "credit" in msg.lower() else 503
        raise WorkerHttpError(
            code,
            f"Seedance-Clip fehlgeschlagen: {msg}. Schritt bleibt offen.",
        ) from exc
    except FileNotFoundError as exc:
        raise WorkerHttpError(503, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise WorkerHttpError(500, str(exc)) from exc
    run_dir = Path(manifest.run_dir)
    # Fail is hard: clip must not stay as a successful draft.
    ep_path = run_dir / "meta" / "loop_endpoint_qc.json"
    if ep_path.exists():
        try:
            ep = json.loads(ep_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            ep = {}
        failed = bool(ep) and (
            not ep.get("passed") or ep.get("severity") == "fail"
        )
        soft = bool(ep) and not failed and (
            ep.get("warning") or ep.get("severity") == "warn"
        )
        if failed:
            from ..loop_endpoint import quarantine_rejected_loops

            quarantine_rejected_loops(run_dir)
            msg = str(ep.get("message") or "Loop-Endpunkt verletzt")
            log_pipeline_step(job_id, "compare_loop_endpoints", "error", msg)
            raise WorkerHttpError(
                422,
                f"{msg} Clip verworfen — Seedance-Clip neu erzeugen. "
                "Schritt bleibt offen.",
            )
        if soft:
            msg = str(ep.get("message") or "Loop-Endpunkt Warnung")
            log_pipeline_step(
                job_id, "compare_loop_endpoints", "warn", msg
            )
            if job_id:
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if job is not None:
                        warns = job.setdefault("warnings", [])
                        if isinstance(warns, list) and msg not in warns:
                            warns.append(msg)
                persist_job(job_id)
    thumb_out = ensure_thumbnail_after_clip(run_dir)
    manifest = load_run_or_404(run_id)
    if thumb_out and thumb_out.exists():
        from ..higgsfield import THUMBNAIL_OPTION_VARIANTS

        thumbs = []
        caption_path = run_dir / "meta" / "thumbnail_caption.txt"
        caption = (
            caption_path.read_text(encoding="utf-8").strip()
            if caption_path.is_file()
            else ""
        )
        for i, (label, _prefix, _seed) in enumerate(THUMBNAIL_OPTION_VARIANTS, start=1):
            dest = run_dir / "raw" / f"thumb_variant_{i}.png"
            if not dest.exists():
                continue
            try:
                bust = int(dest.stat().st_mtime)
            except OSError:
                bust = i
            thumbs.append(
                {
                    "id": f"thumb-{i}",
                    "label": label,
                    "file": f"raw/thumb_variant_{i}.png",
                    "url": media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                    "caption": caption or None,
                    "cache_bust": bust,
                    "is_sample": False,
                }
            )
        if thumbs:
            set_wizard(
                manifest,
                thumbnail_options=thumbs,
                thumbnail_selected=wizard_get(wizard_bag(manifest), "thumbnailSelected")
                or "thumb-1",
            )
        manifest.notes.append(f"thumbnail: {thumb_out.as_posix()}")
    set_wizard(manifest, step=3)
    manifest.notes.append("seedance: loop.mp4 aus gewählter Szene")
    save_manifest(manifest)
    return build_run_payload(manifest)
