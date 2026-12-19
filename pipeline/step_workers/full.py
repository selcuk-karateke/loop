"""Langvideo worker (Control). Moved from api.py."""

from __future__ import annotations

from ..assemble import build_full
from ..job_progress import default_progress_sections
from ..job_runtime import (
    JOBS,
    JOBS_LOCK,
    concrete_full_progress_step,
    now_iso,
    persist_job,
    pipeline_base_progress,
    redact_error,
    set_job_progress,
)
from ..manifest import (
    ROOT,
    load_manifest,
    load_theme,
    save_manifest,
    write_package_copy,
)
from ..run_helpers import set_wizard


def full_worker(run_id: str, job_id: str, minutes: int) -> None:
    with JOBS_LOCK:
        JOBS[job_id]["status"] = "running"
        JOBS[job_id]["started_at"] = now_iso()
    persist_job(job_id)
    try:
        manifest = load_manifest(ROOT / "runs" / run_id)
        base_pct, base_label = pipeline_base_progress(manifest)
        set_job_progress(job_id, max(base_pct, 60), step=base_label)

        def on_progress(
            percent: float,
            step: str,
            eta_seconds: float | None = None,
        ) -> None:
            # Keep pipeline gates as floor; map build_full 0–100 into 60–99
            mapped = 60.0 + max(0.0, min(100.0, float(percent))) * 0.39
            set_job_progress(
                job_id,
                mapped,
                step=concrete_full_progress_step(step),
                eta_seconds=eta_seconds,
            )

        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        set_job_progress(
            job_id,
            65,
            step=concrete_full_progress_step(
                "Final-Mix — Musikbett (ffmpeg mix_ambient_audio)"
            ),
        )
        result = build_full(
            manifest, theme, minutes=minutes, on_progress=on_progress
        )
        set_job_progress(job_id, 100, step="POST …/full · ok — Langvideo fertig")
        with JOBS_LOCK:
            JOBS[job_id]["status"] = "completed"
            JOBS[job_id]["result"] = result
            JOBS[job_id]["progress"] = 100.0
            JOBS[job_id]["progress_percent"] = 100.0
            JOBS[job_id]["progress_sections"] = default_progress_sections(
                "completed", overall=100.0
            )
            JOBS[job_id]["progress_step"] = "POST …/full · ok — Langvideo fertig"
        manifest = load_manifest(ROOT / "runs" / run_id)
        # Ensure package copy (title/description from topic) after full
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        manifest.title = manifest.title or theme.title_de
        manifest.description = manifest.description or theme.description_de
        write_package_copy(manifest, theme)
        set_wizard(manifest, step=7, full_job_id=job_id)
        save_manifest(manifest)
    except Exception as exc:  # noqa: BLE001
        with JOBS_LOCK:
            JOBS[job_id]["status"] = "failed"
            JOBS[job_id]["error"] = redact_error(str(exc))
            if JOBS[job_id].get("progress") is None:
                JOBS[job_id]["progress"] = JOBS[job_id].get("progress_percent") or 0
    with JOBS_LOCK:
        JOBS[job_id]["finished_at"] = now_iso()
    persist_job(job_id)
