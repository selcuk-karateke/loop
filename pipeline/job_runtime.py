"""In-memory job map, progress/live-log, and job spawn (Control).

Extracted from api.py (Split-Vertrag 18.12.2026).
FastAPI-Routen bleiben in api.py. Spawn duck-typed HTTP-Fehler
(status_code + detail) und lädt Run-Payloads über ``result_for_run``.
"""

from __future__ import annotations

import contextvars
import math
import re
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import db as loop_db
from .job_progress import (
    apply_eta_to_job,
    clamp_progress_pct,
    default_progress_sections,
    normalize_progress_sections,
    step_base_label,
)
from .models import RunManifest
from .run_store import wizard_bag
from .wizard_config import wizard_get

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
JOBS_MAX = 64
# Per-job cancel flags (daemon workers poll via is_job_cancelled).
_JOB_CANCEL: dict[str, threading.Event] = {}
_ACTIVE_JOB_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "loop_active_job_id", default=None
)


def _active_job_id() -> str | None:
    """Job id of the current worker thread (if any)."""
    return _ACTIVE_JOB_ID.get()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact_error(text: str) -> str:
    """Strip secret-looking tokens from job/API error strings."""
    s = text or ""
    s = re.sub(
        r"(?i)(api[_-]?key|token|secret|bearer|authorization)\s*[:=]\s*\S+",
        r"\1=[redacted]",
        s,
    )
    s = re.sub(r"(?i)sk-[A-Za-z0-9_-]{8,}", "sk-[redacted]", s)
    s = re.sub(r"(?i)Key\s+[A-Za-z0-9_-]+:[A-Za-z0-9_-]+", "Key [redacted]", s)
    return s


def prune_jobs() -> None:
    """Drop oldest finished jobs when the in-memory map grows too large."""
    with JOBS_LOCK:
        if len(JOBS) <= JOBS_MAX:
            return
        finished = [
            (jid, j)
            for jid, j in JOBS.items()
            if j.get("status") in ("completed", "failed", "cancelled")
        ]
        finished.sort(
            key=lambda x: str(
                x[1].get("finished_at") or x[1].get("created_at") or ""
            )
        )
        overflow = len(JOBS) - JOBS_MAX
        for jid, _ in finished[: max(0, overflow)]:
            JOBS.pop(jid, None)
            _JOB_CANCEL.pop(jid, None)


def is_job_cancelled(job_id: str | None) -> bool:
    """True if the UI/API requested cancel for this in-memory job."""
    if not job_id:
        return False
    ev = _JOB_CANCEL.get(str(job_id))
    return bool(ev and ev.is_set())


class JobCancelled(Exception):
    """Raised inside a worker when the job was cancelled from the UI/API."""


def cancel_job(job_id: str) -> dict[str, Any] | None:
    """
    Mark a queued/running job cancelled and signal its worker.
    Returns the job snapshot, or None if unknown.
    """
    jid = str(job_id or "").strip()
    if not jid:
        return None
    ev = _JOB_CANCEL.get(jid)
    if ev is None:
        ev = threading.Event()
        _JOB_CANCEL[jid] = ev
    ev.set()
    with JOBS_LOCK:
        job = JOBS.get(jid)
        if not job:
            return None
        status = str(job.get("status") or "")
        if status in ("completed", "failed", "cancelled"):
            return dict(job)
        job["status"] = "cancelled"
        job["error"] = "Abgebrochen"
        job["finished_at"] = now_iso()
        job["progress_step"] = "Abgebrochen"
        job["step"] = "Abgebrochen"
        job["progress_sections"] = default_progress_sections(
            "failed", overall=job.get("progress_percent")
        )
        lines = job.setdefault("log_lines", [])
        if isinstance(lines, list):
            lines.append(
                {
                    "at": now_iso(),
                    "text": "Job abgebrochen",
                    "status": "error",
                }
            )
        snap = dict(job)
    persist_job(jid)
    return snap


def persist_job(job_id: str) -> None:
    """Mirror in-memory job row to Postgres (no-op without DATABASE_URL)."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        snapshot = dict(job) if job else None
    if snapshot:
        loop_db.upsert_job(snapshot)


def set_job_progress(
    job_id: str,
    percent: float | int,
    *,
    step: str | None = None,
    sections: dict[str, Any] | None = None,
    eta_seconds: float | None = None,
    log: bool = True,
) -> None:
    """Update job progress (0–100, one decimal) + section fields + live ETA."""
    pct = clamp_progress_pct(percent)
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        status = str(job.get("status") or "running")
        if not job.get("started_at") and status == "running":
            job["started_at"] = now_iso()
        job["progress"] = pct
        job["progress_percent"] = pct
        if eta_seconds is not None:
            job["eta_override_seconds"] = max(0.0, float(eta_seconds))
            job["eta_override_at"] = now_iso()
        elif step:
            # New step without a fresh work ETA → fall back to linear estimate.
            job.pop("eta_override_seconds", None)
            job.pop("eta_override_at", None)
        if sections is not None:
            job["progress_sections"] = normalize_progress_sections(sections)
        else:
            job["progress_sections"] = default_progress_sections(
                status, overall=pct
            )
        if step:
            cleaned = step_base_label(job, step) or str(step)
            prev_key = str(job.get("progress_step_key") or "")
            job["progress_step_key"] = cleaned
            job["progress_step"] = cleaned
            job["step"] = cleaned
            if cleaned and cleaned != prev_key:
                job["step_started_at"] = datetime.now(timezone.utc).isoformat()
            if log:
                lines = job.setdefault("log_lines", [])
                if isinstance(lines, list):
                    lines.append(
                        {"at": now_iso(), "text": cleaned, "status": "running"}
                    )
                    if len(lines) > 500:
                        del lines[:-500]
        apply_eta_to_job(job)
    persist_job(job_id)


def append_job_log(
    job_id: str,
    message: str,
    *,
    status: str = "running",
    function: str | None = None,
) -> None:
    """Append a full live-log line to a job (message never truncated)."""
    text = str(message)
    if not text:
        return
    st = str(status or "running").strip().lower()
    if st in {"success", "erfolg", "done", "completed"}:
        st = "ok"
    elif st in {"warning", "warnung"}:
        st = "warn"
    elif st in {"err", "failed", "fail", "fehler"}:
        st = "error"
    elif st not in {"running", "ok", "warn", "error"}:
        st = "running"
    fn = (function or "").strip() or None
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        lines = job.setdefault("log_lines", [])
        if isinstance(lines, list):
            row: dict[str, Any] = {"at": now_iso(), "text": text, "status": st}
            if fn:
                row["function"] = fn
            lines.append(row)
            if len(lines) > 500:
                del lines[:-500]
        short = text if len(text) <= 160 else text[:157] + "…"
        job["progress_step"] = short
        job["step"] = short
    persist_job(job_id)


def log_pipeline_step(
    job_id: str | None,
    function: str,
    status: str,
    message: str,
) -> None:
    """Live-Log: function name + status + short message."""
    if not job_id:
        return
    fn = (function or "").strip() or "pipeline"
    msg = (message or "").strip() or "—"
    text = f"{fn} · {msg}"
    append_job_log(job_id, text, status=status, function=fn)


def job_kind_function(kind: str) -> str:
    """Concrete worker/function name for Live-Log entries."""
    return {
        "create_run": "_create_run_finish",
        "scenes_generate": "generate_scenes",
        "loop_generate": "generate_seedance_draft",
        "prompts_regenerate": "regenerate_prompts",
        "audio_generate": "generate_audio",
        "audio_approve_draft": "_approve_audio_draft_sync",
        "draft": "build_draft_30s",
        "preview": "build_preview",
        "final_loop": "finalize_seedance_draft",
        "higgsfield_generate": "higgsfield_generate",
        "youtube_publish": "youtube_publish",
        "full": "build_full",
    }.get(kind, kind or "pipeline_job")


def pipeline_base_progress(manifest: RunManifest) -> tuple[int, str]:
    """
    Coarse percent from finished pipeline gates before/during Langvideo.
    Scene → Audio → Loop/Final → Full mix.
    """
    wizard = wizard_bag(manifest)
    run_dir = Path(manifest.run_dir)
    if wizard_get(wizard, "sceneSelected"):
        base, label = 20, "Szene fertig"
    else:
        return 5, "Szene ausstehend"
    if wizard_get(wizard, "audioApproved") is True:
        base, label = 40, "Audio fertig"
    else:
        return base, label
    has_loop = (run_dir / "raw" / "loop.mp4").exists() or (
        run_dir / "raw" / "loop_1080p.mp4"
    ).exists()
    has_final = (run_dir / "preview" / "final_loop_1080p.mp4").exists() or bool(
        wizard_get(wizard, "loopFinalApproved")
    )
    if has_loop or has_final:
        base, label = 55, "Loop fertig"
    else:
        return base, label
    if wizard_get(wizard, "loopFinalApproved") is True:
        base, label = 60, "Final-Loop freigegeben — Final-Mix vorbereiten"
    return base, label


# Coarse UI labels for async pipeline jobs (polled via GET /api/jobs/{id}).
# Each tuple: queued / running / completed — name the concrete call, not "starte an".
JOB_KIND_LABELS: dict[str, tuple[str, str, str]] = {
    "create_run": (
        "POST /api/runs · Warteschlange",
        "POST /api/runs · Theme + Wizard anlegen",
        "POST /api/runs · ok",
    ),
    "scenes_generate": (
        "POST …/scenes/generate · Warteschlange",
        "Higgsfield MCP generate_scene ×3 (soul, 720p)",
        "POST …/scenes/generate · ok",
    ),
    "loop_generate": (
        "POST …/loop/generate · Warteschlange",
        "Higgsfield MCP Seedance → raw/loop.mp4",
        "POST …/loop/generate · ok",
    ),
    "prompts_regenerate": (
        "POST …/prompts/regenerate · Warteschlange",
        "OpenRouter prompts regenerate",
        "POST …/prompts/regenerate · ok",
    ),
    "audio_generate": (
        "POST …/audio/generate · Warteschlange",
        "Ambiente-Audio erzeugen (ffmpeg / Seedance-Ton)",
        "POST …/audio/generate · ok",
    ),
    "audio_approve_draft": (
        "POST …/audio/approve · Warteschlange",
        "ffmpeg build_draft_30s → preview/draft_30s.mp4",
        "POST …/audio/approve · ok",
    ),
    "draft": (
        "POST …/draft · Warteschlange",
        "ffmpeg build_draft_30s → preview/draft_30s.mp4",
        "POST …/draft · ok",
    ),
    "preview": (
        "POST …/preview · Warteschlange",
        "ffmpeg build_preview → preview/preview.mp4",
        "POST …/preview · ok",
    ),
    "final_loop": (
        "POST …/final-loop · Warteschlange",
        "Seedance MCP finalize-draft → raw/loop_1080p.mp4",
        "POST …/final-loop · ok",
    ),
    "higgsfield_generate": (
        "POST …/higgsfield/generate · Warteschlange",
        "Higgsfield MCP (scene + Seedance)",
        "POST …/higgsfield/generate · ok",
    ),
    "youtube_publish": (
        "POST …/youtube/publish · Warteschlange",
        "YouTube Data API videos.insert",
        "POST …/youtube/publish · ok",
    ),
}


def concrete_full_progress_step(step: str) -> str:
    """Prefix Langvideo progress with the concrete tool/command family."""
    raw = (step or "").strip()
    if not raw:
        return "build_full"
    low = raw.lower()
    if raw.startswith("ffmpeg ") or raw.startswith("POST ") or raw.startswith("Higgsfield"):
        return raw
    if "asset" in low:
        return f"build_full discover_assets · {raw}"
    if "musik-bett" in low or "audio-bett" in low:
        return f"ffmpeg ensure_music_bed · {raw}"
    if "audio-mix" in low or "ambiente" in low:
        return f"ffmpeg mix_ambient_audio → full/ambient_bed.wav · {raw}"
    if "1080p-loop" in low or "loop-einheit" in low:
        return f"ffmpeg encode_unit_1080p · {raw}"
    if "creator-loop" in low or "xfade" in low or "szenenvariation" in low:
        return f"ffmpeg xfade/build_clip_sequence · {raw}"
    if "langvideo" in low or "final-mix" in low or "mux" in low or "concat" in low:
        return f"ffmpeg build_full mux · {raw}"
    return f"build_full · {raw}"


# Wizard has 7 steps — each job kind belongs to one band of overall %.
_WIZARD_STEPS = 7
_KIND_WIZARD_STEP: dict[str, int] = {
    "create_run": 1,
    "scenes_generate": 3,
    "prompts_regenerate": 3,
    "loop_generate": 3,
    "higgsfield_generate": 3,
    "audio_generate": 4,
    "audio_approve_draft": 4,
    "draft": 5,
    "preview": 5,
    "final_loop": 6,
    "full": 6,
    "youtube_publish": 7,
}
# Typical wall time used only to creep % inside the step band.
_KIND_TYPICAL_SECONDS: dict[str, float] = {
    "create_run": 25.0,
    "scenes_generate": 180.0,
    "prompts_regenerate": 40.0,
    "loop_generate": 600.0,
    "higgsfield_generate": 700.0,
    "audio_generate": 300.0,
    "audio_approve_draft": 60.0,
    "draft": 45.0,
    "preview": 60.0,
    # MCP finalize-draft wait is up to ~900s — 120s made UI freeze at ~84%.
    "final_loop": 900.0,
    "full": 900.0,
    "youtube_publish": 90.0,
}


def wizard_step_for_kind(kind: str) -> int:
    return int(_KIND_WIZARD_STEP.get(kind, 1))


def wizard_step_band(step: int) -> tuple[float, float]:
    n = float(_WIZARD_STEPS)
    s = max(1, min(_WIZARD_STEPS, int(step or 1)))
    lo = ((s - 1) / n) * 100.0
    hi = (s / n) * 100.0
    return lo, hi


def estimate_job_percent(
    kind: str,
    status: str,
    *,
    started_at: Any = None,
    now_epoch: float | None = None,
) -> float:
    """Approximate overall % from wizard step + elapsed time inside that band."""
    from .job_progress import parse_iso_to_epoch

    st = (status or "").strip().lower()
    if st == "completed":
        return 100.0
    if st in {"failed", "cancelled"}:
        return 0.0
    step = wizard_step_for_kind(kind)
    lo, hi = wizard_step_band(step)
    if st == "queued":
        return clamp_progress_pct(lo + 0.08 * (hi - lo))
    # running: creep from ~20% into the band toward just under the band end.
    # Exponential approach so long MCP waits keep ticking past "typical".
    start = lo + 0.20 * (hi - lo)
    cap = hi - 0.6
    started = parse_iso_to_epoch(started_at)
    now = float(
        now_epoch
        if now_epoch is not None
        else datetime.now(timezone.utc).timestamp()
    )
    elapsed = 0.0 if started is None else max(0.0, now - started)
    typical = float(_KIND_TYPICAL_SECONDS.get(kind, 120.0))
    scale = max(8.0, typical)
    frac = min(0.97, 1.0 - math.exp(-elapsed / scale))
    return clamp_progress_pct(start + (cap - start) * frac)


def job_kind_steps(kind: str, status: str) -> tuple[float, str]:
    """Default percent + step label for a job kind/status (UI polling)."""
    queued_l, running_l, done_l = JOB_KIND_LABELS.get(
        kind,
        ("In Warteschlange", "Läuft…", "Fertig"),
    )
    if status == "queued":
        return estimate_job_percent(kind, "queued"), queued_l
    if status == "running":
        return estimate_job_percent(kind, "running"), running_l
    if status == "completed":
        return 100.0, done_l
    if status == "failed":
        return 0.0, "Fehlgeschlagen"
    if status == "cancelled":
        return 0.0, "Abgebrochen"
    return 5.0, status or "…"


def _http_like_detail(exc: BaseException) -> str | None:
    """Detail text for HTTPException / WorkerHttpError without importing FastAPI."""
    status = getattr(exc, "status_code", None)
    detail = getattr(exc, "detail", None)
    if not isinstance(status, int) or detail is None:
        return None
    return detail if isinstance(detail, str) else str(detail)


def spawn_run_job(
    kind: str,
    run_id: str,
    fn: Any,
    *,
    result_for_run: Callable[[str], Any],
) -> dict[str, Any]:
    """
    Run long work in a daemon thread; return immediately with a pollable job.
    Prevents browser/proxy 'Failed to fetch' on multi-minute Higgsfield/FFmpeg calls.
    """
    prune_jobs()
    job_id = str(uuid.uuid4())
    pct, step = job_kind_steps(kind, "queued")
    sections = default_progress_sections("queued", overall=pct)
    _JOB_CANCEL[job_id] = threading.Event()
    with JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": kind,
            "status": "queued",
            "created_at": now_iso(),
            "progress": pct,
            "progress_percent": pct,
            "progress_sections": sections,
            "progress_step": step,
            "step": step,
            "log_lines": [
                {"at": now_iso(), "text": step, "status": "running"},
            ],
        }
    persist_job(job_id)

    def runner() -> None:
        run_pct, run_step = job_kind_steps(kind, "running")
        run_sections = default_progress_sections("running", overall=run_pct)
        fn_name = job_kind_function(kind)
        if is_job_cancelled(job_id):
            persist_job(job_id)
            return
        with JOBS_LOCK:
            if str(JOBS.get(job_id, {}).get("status") or "") == "cancelled":
                return
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = now_iso()
            JOBS[job_id]["progress"] = run_pct
            JOBS[job_id]["progress_percent"] = run_pct
            JOBS[job_id]["progress_sections"] = run_sections
            JOBS[job_id]["progress_step"] = run_step
            JOBS[job_id]["step"] = run_step
        persist_job(job_id)
        log_pipeline_step(job_id, fn_name, "running", run_step)
        token = _ACTIVE_JOB_ID.set(job_id)
        try:
            # Prefer workers that accept job_id for full live-log streaming.
            try:
                payload = fn(job_id)
            except TypeError:
                payload = fn()
            if is_job_cancelled(job_id):
                return
            # Prefer freshly loaded payload so disk side-effects are visible
            try:
                rid = (
                    payload.get("run_id")
                    if isinstance(payload, dict)
                    else None
                ) or run_id
                payload = result_for_run(rid)
            except Exception:  # noqa: BLE001
                pass
            done_pct, done_step = job_kind_steps(kind, "completed")
            done_sections = default_progress_sections(
                "completed", overall=done_pct
            )
            with JOBS_LOCK:
                if str(JOBS.get(job_id, {}).get("status") or "") == "cancelled":
                    return
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = {"run": payload}
                JOBS[job_id]["progress"] = done_pct
                JOBS[job_id]["progress_percent"] = done_pct
                JOBS[job_id]["progress_sections"] = done_sections
                JOBS[job_id]["progress_step"] = done_step
                JOBS[job_id]["step"] = done_step
            log_pipeline_step(job_id, fn_name, "ok", done_step)
        except JobCancelled:
            # cancel_job already set status/error
            log_pipeline_step(job_id, fn_name, "error", "Abgebrochen")
        except Exception as exc:  # noqa: BLE001
            if is_job_cancelled(job_id):
                log_pipeline_step(job_id, fn_name, "error", "Abgebrochen")
                return
            err = _http_like_detail(exc)
            if err is None:
                err = str(exc)
            with JOBS_LOCK:
                if str(JOBS.get(job_id, {}).get("status") or "") == "cancelled":
                    return
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = redact_error(err)
                JOBS[job_id]["progress_sections"] = default_progress_sections(
                    "failed", overall=JOBS[job_id].get("progress_percent")
                )
                JOBS[job_id]["progress_step"] = f"Fehler · {run_step}"
                JOBS[job_id]["step"] = JOBS[job_id]["progress_step"]
            log_pipeline_step(job_id, fn_name, "error", redact_error(err))
        finally:
            _ACTIVE_JOB_ID.reset(token)
        with JOBS_LOCK:
            if not JOBS.get(job_id, {}).get("finished_at"):
                JOBS[job_id]["finished_at"] = now_iso()
        persist_job(job_id)

    threading.Thread(target=runner, daemon=True).start()
    with JOBS_LOCK:
        job_view = dict(JOBS[job_id])
    return {"job": job_view, "run": result_for_run(run_id)}


def spawn_full_job(
    run_id: str,
    minutes: int,
    worker: Callable[[str, str, int], None],
    *,
    base_percent: float | int,
    base_label: str,
    before_start: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Queue the Langvideo job, run ``before_start(job_id)`` (manifest save), then
    start ``worker(run_id, job_id, minutes)``. Returns ``{"job": job_view}``.
    """
    job_id = str(uuid.uuid4())
    pct = clamp_progress_pct(base_percent)
    _JOB_CANCEL[job_id] = threading.Event()
    with JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": "full",
            "status": "queued",
            "minutes": minutes,
            "created_at": now_iso(),
            "progress": pct,
            "progress_percent": pct,
            "progress_sections": default_progress_sections(
                "queued", overall=pct
            ),
            "progress_step": base_label,
            "step": base_label,
        }
        job_view = dict(JOBS[job_id])
    persist_job(job_id)
    if before_start is not None:
        before_start(job_id)
    threading.Thread(
        target=worker, args=(run_id, job_id, minutes), daemon=True
    ).start()
    return {"job": job_view}
