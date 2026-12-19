"""HTTP API that drives the sleep-video CLI for the Loop wizard."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .access import access_status, load_project_env
from . import db as loop_db
from .llm import (
    DEFAULT_MODEL as OPENROUTER_DEFAULT_MODEL,
    complete_custom_niche_look,
    generate_look_examples,
    generate_look_variants_for_topic,
    openrouter_api_key,
    resolve_model,
)

load_project_env()
from .assemble import (
    build_draft_30s,
    build_final_loop,
    build_full,
    build_preview,
    discover_assets,
    ensure_music_bed,
    mix_mode_for_assets,
    write_generation_plan,
)
from . import ffmpeg_ops
from .ffmpeg_ops import require_ffmpeg
from .higgsfield import HiggsfieldError
from .higgsfield import api_key as hf_api_key
from .higgsfield import configured as hf_configured
from .higgsfield import generate_assets as hf_generate_assets
from .higgsfield import generate_scene_still as hf_generate_scene
from .higgsfield import generate_seedance_draft as hf_generate_loop
from .higgsfield import http_allowed as hf_http_allowed
from .higgsfield import last_transport as hf_last_transport
from .higgsfield import seed_audio_available as hf_seed_audio_available
from .higgsfield import transport_order as hf_transport_order
from .manifest import (
    ROOT,
    load_manifest,
    load_theme,
    new_run_dir,
    normalize_topic,
    save_manifest,
    slugify,
    write_package_copy,
)
from .models import RunManifest, Stage
from .prompt_builder import (
    apply_prompt_overrides,
    build_and_write,
    hard_rules_report,
    read_prompt_files,
)
from .provenance import (
    bind_approval,
    binding_still_valid,
    clear_bindings_from,
    draft_binding_paths,
    final_loop_binding_paths,
    write_provenance_sidecar,
)
from . import niches as niches_mod
from .wizard_config import (
    preferred_score_weights,
    step_floor,
    wizard_endpoint,
    wizard_field,
    wizard_get,
)
from .research import (
    clear_youtube_topic_cache,
    fetch_live_niche_scores,
    get_youtube_quota_status,
    research_preview,
    research_topic,
)
from .upload_defaults import (
    FULL_MINUTES_DEFAULT as _UPLOAD_MINUTES_DEFAULT,
    FULL_MINUTES_MAX,
    FULL_MINUTES_MIN,
    clamp_full_minutes,
    format_youtube_title,
    upload_decisions_defaults,
)

# Local Vite UI by default — override with LOOP_CORS_ORIGINS=comma,separated
# Coolify: set LOOP_PUBLIC_URL (and optionally LOOP_CORS_ORIGINS).
_CORS_DEFAULT = (
    "http://127.0.0.1:4317,http://localhost:4317,"
    "http://127.0.0.1:8787,http://localhost:8787"
)
_cors_env = (os.environ.get("LOOP_CORS_ORIGINS") or "").strip()
_public = (os.environ.get("LOOP_PUBLIC_URL") or "").strip().rstrip("/")
if _cors_env:
    _CORS_ORIGINS = [o.strip() for o in _cors_env.split(",") if o.strip()]
elif _public:
    _CORS_ORIGINS = [_public]
else:
    _CORS_ORIGINS = [o.strip() for o in _CORS_DEFAULT.split(",") if o.strip()]


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Apply schema + optional filesystem→DB backfill when DATABASE_URL is set."""
    try:
        if loop_db.configured():
            loop_db.ensure_schema()
            flag = (os.environ.get("LOOP_DB_MIGRATE_ON_START") or "1").strip().lower()
            if flag not in ("0", "false", "no", "off"):
                loop_db.migrate_filesystem_runs()
    except Exception:  # noqa: BLE001
        pass
    yield


app = FastAPI(title="Loop API", version="0.2.0", lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "HEAD", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)

FULL_MINUTES_DEFAULT = clamp_full_minutes(
    int(os.environ.get("SLEEP_VIDEO_FULL_MINUTES", str(_UPLOAD_MINUTES_DEFAULT)))
)
JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_JOBS_MAX = 64


def _require_draft_qc_for_1080p(manifest: RunManifest) -> dict[str, Any]:
    """
    Draft-Loop-QC must exist and pass before 1080p final-loop.
    Reads meta/qc_draft.json (written by build_draft_30s).
    """
    run_dir = Path(manifest.run_dir)
    qc_path = run_dir / "meta" / "qc_draft.json"
    wizard = _wizard(manifest)
    if wizard_get(wizard, "draftApproved") is not True and wizard_get(wizard, "previewApproved") is not True:
        raise HTTPException(
            400,
            "30s-Draft zuerst freigeben (Draft-QC) — erst dann 1080p.",
        )
    if not qc_path.is_file():
        raise HTTPException(
            400,
            "Draft-QC fehlt (meta/qc_draft.json). 30s-Draft erneut rendern und freigeben.",
        )
    try:
        qc = json.loads(qc_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Draft-QC unlesbar: {exc}") from exc
    ok = bool(qc.get("ok_for_1080p", qc.get("passed")))
    if not ok:
        raise HTTPException(
            400,
            "Draft-QC nicht bestanden — 1080p gesperrt. "
            f"Video={qc.get('has_video')} Audio={qc.get('has_audio')} "
            f"Silence={qc.get('silence_events')} Freeze={qc.get('freeze_events')}.",
        )
    return qc


def _redact_error(text: str) -> str:
    """Strip secret-looking tokens from job/API error strings (no secrets in client)."""
    s = text or ""
    s = re.sub(
        r"(?i)(api[_-]?key|token|secret|bearer|authorization)\s*[:=]\s*\S+",
        r"\1=[redacted]",
        s,
    )
    s = re.sub(r"(?i)sk-[A-Za-z0-9_-]{8,}", "sk-[redacted]", s)
    s = re.sub(r"(?i)Key\s+[A-Za-z0-9_-]+:[A-Za-z0-9_-]+", "Key [redacted]", s)
    return s


def _prune_jobs() -> None:
    """Drop oldest finished jobs when the in-memory map grows too large."""
    with _JOBS_LOCK:
        if len(JOBS) <= _JOBS_MAX:
            return
        finished = [
            (jid, j)
            for jid, j in JOBS.items()
            if j.get("status") in ("completed", "failed")
        ]
        finished.sort(key=lambda x: str(x[1].get("finished_at") or x[1].get("created_at") or ""))
        overflow = len(JOBS) - _JOBS_MAX
        for jid, _ in finished[: max(0, overflow)]:
            JOBS.pop(jid, None)


def _persist_job(job_id: str) -> None:
    """Mirror in-memory job row to Postgres (no-op without DATABASE_URL)."""
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        snapshot = dict(job) if job else None
    if snapshot:
        loop_db.upsert_job(snapshot)


def _clamp_progress_pct(value: float | int) -> float:
    """Progress percent 0–100 with one decimal place."""
    return round(max(0.0, min(100.0, float(value))), 1)


_MINUTE_LABEL_RE = re.compile(
    r"\s*·\s*Minute\s+\d+\s+von\s+\d+",
    flags=re.IGNORECASE,
)


def _strip_minute_label(step: str | None) -> str:
    """Remove fixed 'Minute X von Y' content labels — not wall-clock time."""
    return _MINUTE_LABEL_RE.sub("", str(step or "")).strip(" ·")


def _parse_iso_to_epoch(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _format_remaining_label(seconds: float | None) -> str:
    if seconds is None:
        return ""
    sec = max(0, int(round(float(seconds))))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"noch {h}:{m:02d}:{s:02d}"
    return f"noch {m}:{s:02d}"


def _compute_job_eta(
    *,
    started_at: Any,
    percent: float | int | None,
    now_epoch: float | None = None,
    min_percent: float = 1.0,
) -> dict[str, float | None]:
    """
    Real wall-clock estimate from elapsed / progress.
    remaining = elapsed * (100 - pct) / pct
    """
    started = _parse_iso_to_epoch(started_at)
    now = float(now_epoch if now_epoch is not None else datetime.now(timezone.utc).timestamp())
    if started is None or started > now:
        return {
            "elapsed_seconds": None,
            "eta_seconds": None,
            "eta_total_seconds": None,
        }
    elapsed = max(0.0, now - started)
    try:
        pct = float(percent) if percent is not None else 0.0
    except (TypeError, ValueError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))
    if pct < float(min_percent) or pct >= 100.0:
        return {
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": 0.0 if pct >= 100.0 else None,
            "eta_total_seconds": round(elapsed, 1) if pct >= 100.0 else None,
        }
    total = elapsed / (pct / 100.0)
    remaining = max(0.0, total - elapsed)
    return {
        "elapsed_seconds": round(elapsed, 1),
        "eta_seconds": round(remaining, 1),
        "eta_total_seconds": round(total, 1),
    }


_NOCH_LABEL_RE = re.compile(
    r"\s*·\s*noch\s+\d+:\d{2}(?::\d{2})?\s*$",
    flags=re.IGNORECASE,
)


def _step_base_label(job: dict[str, Any], step: str | None = None) -> str:
    """Stable step text without Minute-label or ticking 'noch …' suffix."""
    raw = step if step is not None else (
        job.get("progress_step_key")
        or job.get("progress_step")
        or job.get("step")
        or ""
    )
    base = _strip_minute_label(str(raw))
    return _NOCH_LABEL_RE.sub("", base).strip(" ·")


def _apply_eta_to_job(job: dict[str, Any], *, now_epoch: float | None = None) -> None:
    """Write elapsed/eta fields; rewrite step label with live remaining time."""
    started = job.get("started_at") or job.get("created_at")
    pct = job.get("progress_percent")
    if pct is None:
        pct = job.get("progress")
    eta = _compute_job_eta(started_at=started, percent=pct, now_epoch=now_epoch)
    job["elapsed_seconds"] = eta["elapsed_seconds"]
    job["eta_seconds"] = eta["eta_seconds"]
    job["eta_total_seconds"] = eta["eta_total_seconds"]
    base = _step_base_label(job)
    step_key = base
    prev_key = str(job.get("progress_step_key") or "")
    if step_key and step_key != prev_key:
        job["progress_step_key"] = step_key
        job["step_started_at"] = datetime.now(timezone.utc).isoformat()
    if base:
        rem_label = _format_remaining_label(eta["eta_seconds"])
        labeled = f"{base} · {rem_label}" if rem_label else base
        job["progress_step"] = labeled
        job["step"] = labeled


def _normalize_progress_sections(
    sections: dict[str, Any] | None,
) -> dict[str, float]:
    """Warteschlange / Upload / Metadaten — each with one decimal place."""
    src = sections if isinstance(sections, dict) else {}
    return {
        "warteschlange": _clamp_progress_pct(src.get("warteschlange", 0)),
        "upload": _clamp_progress_pct(src.get("upload", 0)),
        "metadaten": _clamp_progress_pct(src.get("metadaten", 0)),
    }


def _default_progress_sections(
    status: str,
    *,
    overall: float | int | None = None,
) -> dict[str, float]:
    """
    Section percents for job payload (instead of a single opaque number).
    overall is used only while status == running.
    """
    st = (status or "").strip().lower()
    if st == "queued":
        return _normalize_progress_sections(
            {"warteschlange": 8.0, "upload": 0.0, "metadaten": 0.0}
        )
    if st == "completed":
        return _normalize_progress_sections(
            {"warteschlange": 100.0, "upload": 100.0, "metadaten": 100.0}
        )
    if st == "failed":
        return _normalize_progress_sections(
            {"warteschlange": 100.0, "upload": 0.0, "metadaten": 0.0}
        )
    # running: queue done; map overall into upload then metadaten
    o = _clamp_progress_pct(overall if overall is not None else 45.0)
    if o <= 12.0:
        upload, meta = 0.0, 0.0
    elif o < 70.0:
        upload = _clamp_progress_pct(((o - 12.0) / 58.0) * 100.0)
        meta = 0.0
    elif o < 95.0:
        upload = 100.0
        meta = _clamp_progress_pct(((o - 70.0) / 25.0) * 100.0)
    else:
        upload, meta = 100.0, 100.0
    return _normalize_progress_sections(
        {"warteschlange": 100.0, "upload": upload, "metadaten": meta}
    )


def _set_job_progress(
    job_id: str,
    percent: float | int,
    *,
    step: str | None = None,
    sections: dict[str, Any] | None = None,
    log: bool = True,
) -> None:
    """Update job progress (0–100, one decimal) + section fields + live ETA."""
    pct = _clamp_progress_pct(percent)
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        status = str(job.get("status") or "running")
        if not job.get("started_at") and status == "running":
            job["started_at"] = _now()
        job["progress"] = pct
        job["progress_percent"] = pct
        if sections is not None:
            job["progress_sections"] = _normalize_progress_sections(sections)
        else:
            job["progress_sections"] = _default_progress_sections(
                status, overall=pct
            )
        if step:
            cleaned = _step_base_label(job, step) or str(step)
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
                        {"at": _now(), "text": cleaned, "status": "running"}
                    )
                    if len(lines) > 500:
                        del lines[:-500]
        _apply_eta_to_job(job)
    _persist_job(job_id)


def _append_job_log(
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
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        lines = job.setdefault("log_lines", [])
        if isinstance(lines, list):
            row: dict[str, Any] = {"at": _now(), "text": text, "status": st}
            if fn:
                row["function"] = fn
            lines.append(row)
            if len(lines) > 500:
                del lines[:-500]
        short = text if len(text) <= 160 else text[:157] + "…"
        job["progress_step"] = short
        job["step"] = short
    _persist_job(job_id)


def _read_loop_endpoint_qc(run_dir: Path) -> dict[str, Any] | None:
    path = Path(run_dir) / "meta" / "loop_endpoint_qc.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _log_pipeline_step(
    job_id: str | None,
    function: str,
    status: str,
    message: str,
) -> None:
    """
    Live-Log: one entry per pipeline step — function name + status + short message.
    status: running | ok (Erfolg) | warn (Warnung) | error (Error)
    """
    if not job_id:
        return
    fn = (function or "").strip() or "pipeline"
    msg = (message or "").strip() or "—"
    text = f"{fn} · {msg}"
    _append_job_log(job_id, text, status=status, function=fn)


def _job_kind_function(kind: str) -> str:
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


def _pipeline_base_progress(manifest: RunManifest) -> tuple[int, str]:
    """
    Coarse percent from finished pipeline gates before/during Langvideo.
    Scene → Audio → Loop/Final → Full mix.
    """
    wizard = _wizard(manifest)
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
_JOB_KIND_LABELS: dict[str, tuple[str, str, str]] = {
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
        "Higgsfield finalize-draft → preview/final_loop_1080p.mp4",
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


def _concrete_full_progress_step(step: str) -> str:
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


def _job_kind_steps(kind: str, status: str) -> tuple[float, str]:
    """Default percent + step label for a job kind/status (UI polling)."""
    queued_l, running_l, done_l = _JOB_KIND_LABELS.get(
        kind,
        ("In Warteschlange", "Läuft…", "Fertig"),
    )
    if status == "queued":
        return 8.0, queued_l
    if status == "running":
        return 45.0, running_l
    if status == "completed":
        return 100.0, done_l
    if status == "failed":
        return 0.0, "Fehlgeschlagen"
    return 5.0, status or "…"


def _spawn_run_job(kind: str, run_id: str, fn: Any) -> dict[str, Any]:
    """
    Run long work in a daemon thread; return immediately with a pollable job.
    Prevents browser/proxy 'Failed to fetch' on multi-minute Higgsfield/FFmpeg calls.
    """
    _prune_jobs()
    job_id = str(uuid.uuid4())
    pct, step = _job_kind_steps(kind, "queued")
    sections = _default_progress_sections("queued", overall=pct)
    with _JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": kind,
            "status": "queued",
            "created_at": _now(),
            "progress": pct,
            "progress_percent": pct,
            "progress_sections": sections,
            "progress_step": step,
            "step": step,
            "log_lines": [
                {"at": _now(), "text": step, "status": "running"},
            ],
        }
    _persist_job(job_id)

    def runner() -> None:
        run_pct, run_step = _job_kind_steps(kind, "running")
        run_sections = _default_progress_sections("running", overall=run_pct)
        fn_name = _job_kind_function(kind)
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = _now()
            JOBS[job_id]["progress"] = run_pct
            JOBS[job_id]["progress_percent"] = run_pct
            JOBS[job_id]["progress_sections"] = run_sections
            JOBS[job_id]["progress_step"] = run_step
            JOBS[job_id]["step"] = run_step
        _persist_job(job_id)
        _log_pipeline_step(job_id, fn_name, "running", run_step)
        try:
            # Prefer workers that accept job_id for full live-log streaming.
            try:
                payload = fn(job_id)
            except TypeError:
                payload = fn()
            # Prefer freshly loaded payload so disk side-effects are visible
            try:
                rid = (
                    payload.get("run_id")
                    if isinstance(payload, dict)
                    else None
                ) or run_id
                payload = _run_payload(_load(rid))
            except Exception:  # noqa: BLE001
                pass
            done_pct, done_step = _job_kind_steps(kind, "completed")
            done_sections = _default_progress_sections(
                "completed", overall=done_pct
            )
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = {"run": payload}
                JOBS[job_id]["progress"] = done_pct
                JOBS[job_id]["progress_percent"] = done_pct
                JOBS[job_id]["progress_sections"] = done_sections
                JOBS[job_id]["progress_step"] = done_step
                JOBS[job_id]["step"] = done_step
            _log_pipeline_step(job_id, fn_name, "ok", done_step)
        except HTTPException as exc:
            detail = exc.detail
            err = detail if isinstance(detail, str) else str(detail)
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = _redact_error(err)
                JOBS[job_id]["progress_sections"] = _default_progress_sections(
                    "failed", overall=JOBS[job_id].get("progress_percent")
                )
                JOBS[job_id]["progress_step"] = f"Fehler · {run_step}"
                JOBS[job_id]["step"] = JOBS[job_id]["progress_step"]
            _log_pipeline_step(
                job_id, fn_name, "error", _redact_error(err)
            )
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = _redact_error(str(exc))
                JOBS[job_id]["progress_sections"] = _default_progress_sections(
                    "failed", overall=JOBS[job_id].get("progress_percent")
                )
                JOBS[job_id]["progress_step"] = f"Fehler · {run_step}"
                JOBS[job_id]["step"] = JOBS[job_id]["progress_step"]
            _log_pipeline_step(
                job_id, fn_name, "error", _redact_error(str(exc))
            )
        with _JOBS_LOCK:
            JOBS[job_id]["finished_at"] = _now()
        _persist_job(job_id)

    threading.Thread(target=runner, daemon=True).start()
    with _JOBS_LOCK:
        job_view = dict(JOBS[job_id])
    return {"job": job_view, "run": _run_payload(_load(run_id))}

class StartBody(BaseModel):
    topic: str = ""
    look: str = ""
    # Langvideo 60–180 min (Default 60 / 1 Hour)
    minutes: int = Field(
        default=FULL_MINUTES_DEFAULT, ge=FULL_MINUTES_MIN, le=FULL_MINUTES_MAX
    )
    theme_id: str | None = None
    # Catalog niche id from step 1 (persisted for reload hydrate)
    niche_id: str | None = None
    reuse_assets_from: str | None = None
    # Default: no auto-research on run start (topic already chosen in UI)
    skip_research: bool = True
    # Soft override when niche check warns (UI „Trotzdem starten“)
    allow_niche_warning: bool = False


class NicheCheckBody(BaseModel):
    topic: str = ""


class CreateNicheBody(BaseModel):
    """User-defined niche (persisted under data/custom_niches.json)."""

    id: str | None = None
    label_de: str = ""
    default_look: str = ""
    keywords: list[str] | None = None
    notes_de: str | None = None
    default_topic: str | None = None
    live_keyword: str | None = None


class CompleteNicheLookBody(BaseModel):
    """Stichworte → sauberer default_look (OpenRouter). Optional Name vorschlagen."""

    keywords: str = ""
    name: str = ""
    fill_name: bool = False
    model: str | None = None


class ResearchPreviewBody(BaseModel):
    topic: str = ""
    # Default False: 24h-Cache nutzen; force=true für frischen Pull
    force: bool = False


class ScenesGenerateBody(BaseModel):
    """test_mode=True → three labeled sample copies; never the default path."""
    test_mode: bool = False
    force: bool = True


class SelectBody(BaseModel):
    option_id: str


class ApproveBody(BaseModel):
    approved: bool
    music_gain_db: float | None = None


class MusicGainBody(BaseModel):
    # Default: piano/music under ambient (−18)
    music_gain_db: float = Field(default=-18.0, ge=-40.0, le=0.0)


class ClipGainBody(BaseModel):
    clip_gain_db: float = Field(default=-3.0, ge=-40.0, le=6.0)


AMBIENT_AUDIO_SOURCES = ("ffmpeg_piano", "seedance_clip", "higgsfield_seed_audio")
DEFAULT_AMBIENT_AUDIO_SOURCE = "ffmpeg_piano"


class AmbientAudioSourceBody(BaseModel):
    ambient_source: str = Field(default=DEFAULT_AMBIENT_AUDIO_SOURCE)


class AudioGenerateBody(BaseModel):
    ambient_source: str | None = None


class GenerateBody(BaseModel):
    force_scene: bool = False
    force_loop: bool = False
    finalize: bool = False


class PromptsUpdateBody(BaseModel):
    scene: str | None = None
    seedance: str | None = None
    thumbnail: str | None = None


class LookUpdate(BaseModel):
    topic: str
    look: str


class ExamplesGenerateBody(BaseModel):
    topic: str = ""
    model: str | None = None
    # UI fragt 1 Beispiel pro Kategorie; kurze Themen ohne Mindestlänge 3.
    per_category: int = Field(default=1, ge=1, le=5)


class LookVariantsBody(BaseModel):
    topic: str
    # UI fragt genau einen Look an (count=1). Mehrere Varianten bleiben möglich.
    count: int = Field(default=1, ge=1, le=8)
    model: str | None = None


class YouTubePublishBody(BaseModel):
    """Upload run video via OAuth videos.insert — requires explicit UI Freigabe."""
    privacy_status: str = Field(default="private")
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    category_id: str = "10"
    allow_low_quality: bool = False
    # Ja-Nein Freigabe from step 7 — without this, PublishPort refuses upload
    confirmed: bool = False


class PlatformPublishBody(BaseModel):
    """Generic publish body for Instagram / Spotify / Shopify."""
    confirmed: bool = False
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    allow_low_quality: bool = False
    caption: str | None = None


_PLATFORM_TARGETS = ("instagram", "spotify", "shopify_media")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_path(run_id: str) -> Path:
    path = ROOT / "runs" / run_id
    if not path.exists():
        raise HTTPException(404, f"Run not found: {run_id}")
    return path


def _load(run_id: str) -> RunManifest:
    return load_manifest(_run_path(run_id))


def _wizard(manifest: RunManifest) -> dict[str, Any]:
    return (manifest.research or {}).get("wizard") or {}


def _set_wizard(manifest: RunManifest, **kwargs: Any) -> None:
    research = dict(manifest.research or {})
    wizard = dict(research.get("wizard") or {})
    wizard.update(kwargs)
    research["wizard"] = wizard
    manifest.research = research


def _purge_scene_dependent_media(run_dir: Path) -> None:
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


def _invalidate_downstream(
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
        _purge_scene_dependent_media(Path(manifest.run_dir))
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
        _set_wizard(manifest, **clears)
    if stages:
        clear_bindings_from(manifest, stages)


def _media_url(run_id: str, rel: str) -> str:
    return f"/api/runs/{run_id}/files/{rel}"


@app.get("/api/health")
def health() -> dict[str, Any]:
    # No YouTube search.list probe — only key/tool presence (quota-safe).
    access = access_status(probe_youtube=False)
    try:
        require_ffmpeg()
        ffmpeg_ok = True
        ffmpeg_error = None
    except Exception as exc:  # noqa: BLE001
        ffmpeg_ok = False
        ffmpeg_error = str(exc)
    return {
        "ok": ffmpeg_ok,
        "ffmpeg": ffmpeg_ok,
        "error": ffmpeg_error,
        "full_minutes_default": FULL_MINUTES_DEFAULT,
        "full_minutes_min": FULL_MINUTES_MIN,
        "full_minutes_max": FULL_MINUTES_MAX,
        "examples": [],
        "examples_source": "openrouter",
        "openrouter_configured": bool(openrouter_api_key()),
        "openrouter_default_model": OPENROUTER_DEFAULT_MODEL,
        "postgres": loop_db.status(),
        "higgsfield": {
            "configured": hf_configured(),
            "http_allowed": hf_http_allowed(),
            "transport_order": hf_transport_order(),
            "open_api_key_set": bool(hf_api_key()),
            "last_transport": hf_last_transport(),
            "seed_audio_available": hf_seed_audio_available(),
        },
        "ambient_audio_sources": {
            "default": DEFAULT_AMBIENT_AUDIO_SOURCE,
            "options": [
                {
                    "id": "ffmpeg_piano",
                    "label": "FFmpeg-Klavier (music_bed.profile.json)",
                    "available": True,
                },
                {
                    "id": "seedance_clip",
                    "label": "Seedance-Clip (Video-Tonspur)",
                    "available": True,
                },
                {
                    "id": "higgsfield_seed_audio",
                    "label": "Higgsfield Seed Audio",
                    "available": hf_seed_audio_available(),
                },
            ],
        },
        "access": access,
    }


@app.get("/api/access")
def get_access() -> dict[str, Any]:
    """Which keys/tools are set — never returns secret values. No YouTube search probe."""
    return access_status(probe_youtube=False)


@app.get("/api/examples")
def examples() -> dict[str, Any]:
    """No static list — use POST /api/examples/generate (OpenRouter)."""
    return {
        "examples": [],
        "source": "openrouter",
        "model": None,
        "ok": False,
        "error": "Beispiele nur via POST /api/examples/generate (OpenRouter)",
        "openrouter_configured": bool(openrouter_api_key()),
        "openrouter_default_model": OPENROUTER_DEFAULT_MODEL,
    }


@app.post("/api/examples/generate")
def examples_generate(body: ExamplesGenerateBody | None = None) -> dict[str, Any]:
    """Generate fresh topic/look examples via OpenRouter only."""
    body = body or ExamplesGenerateBody()
    try:
        result = generate_look_examples(
            topic_hint=body.topic,
            model=body.model,
            per_category=body.per_category,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "examples": [],
            "source": "openrouter",
            "model": resolve_model(body.model),
            "ok": False,
            "error": f"Beispiele fehlgeschlagen: {exc}",
            "note": "Parse-/API-Fehler — keine Beispiele",
            "openrouter_configured": bool(openrouter_api_key()),
            "openrouter_default_model": OPENROUTER_DEFAULT_MODEL,
        }
    return {
        "examples": result.get("examples") or [],
        "source": result.get("source") or "openrouter",
        "model": result.get("model") or resolve_model(body.model),
        "ok": bool(result.get("ok")),
        "error": result.get("error"),
        "note": result.get("note"),
        "openrouter_configured": bool(openrouter_api_key()),
        "openrouter_default_model": OPENROUTER_DEFAULT_MODEL,
    }


@app.post("/api/examples/looks")
def examples_looks(body: LookVariantsBody) -> dict[str, Any]:
    """Look-Varianten für ein festes Thema — OpenRouter only."""
    if not body.topic.strip():
        raise HTTPException(400, "Thema fehlt für Look-Varianten")
    result = generate_look_variants_for_topic(
        topic=body.topic,
        count=body.count,
        model=body.model,
    )
    return {
        "topic": body.topic.strip(),
        "looks": result.get("looks") or [],
        "source": result.get("source") or "openrouter",
        "model": result.get("model") or resolve_model(body.model),
        "ok": bool(result.get("ok")),
        "error": result.get("error"),
        "note": result.get("note"),
        "openrouter_configured": bool(openrouter_api_key()),
    }


@app.get("/api/niches")
def api_niches(live: bool = False, force: bool = False) -> dict[str, Any]:
    """
    Nischen-Katalog + Custom-Nischen.
    Mit live=true: Volumen/Konkurrenz/Wachstum aus YouTube-Suche (Katalog).
    Default live=false (nur Struktur). Keine festen Snapshot-Zahlen.
    Bei Quota: klarer Fehler, kein Fallback auf Katalog-Snapshots.
    """
    catalog = niches_mod.list_niches()
    custom_count = sum(1 for n in catalog if n.get("custom"))
    payload: dict[str, Any] = {
        "niches": catalog,
        "default_niche_id": "rain_fireplace",
        "catalog_count": len(catalog) - custom_count,
        "custom_count": custom_count,
        "note": (
            "Zahlen nur aus Live-YouTube-Suche (Views). "
            "Keine festen Snapshot-Zahlen aus dem Katalog. "
            "Custom-Nischen unter data/custom_niches.json."
        ),
        "live_scores": None,
    }
    if not live:
        return payload
    scores = fetch_live_niche_scores(force_refresh=bool(force))
    by_id = {row["id"]: row for row in (scores.get("niches") or [])}
    enriched: list[dict[str, Any]] = []
    for niche in catalog:
        row = dict(niche)
        live_row = by_id.get(niche["id"]) or {}
        # Custom niches are not in the live catalog scorer — leave live null/empty.
        if niche.get("custom") and not live_row:
            row["live"] = {
                "available": False,
                "live": False,
                "from_cache": False,
                "volume_0_100": None,
                "volume_label": None,
                "competition_0_100": None,
                "competition_label": None,
                "growth_0_100": None,
                "growth_label": None,
                "avg_views": None,
                "video_count": None,
                "live_keyword": niche.get("live_keyword"),
                "error": None,
            }
        else:
            row["live"] = {
                "available": bool(live_row.get("available")),
                "live": bool(live_row.get("live")),
                "from_cache": bool(live_row.get("from_cache")),
                "volume_0_100": live_row.get("volume_0_100"),
                "volume_label": live_row.get("volume_label"),
                "competition_0_100": live_row.get("competition_0_100"),
                "competition_label": live_row.get("competition_label"),
                "growth_0_100": live_row.get("growth_0_100"),
                "growth_label": live_row.get("growth_label"),
                "avg_views": live_row.get("avg_views"),
                "video_count": live_row.get("video_count"),
                "live_keyword": live_row.get("live_keyword")
                or niche.get("live_keyword"),
                "error": live_row.get("error"),
            }
        # Never surface frozen hints
        row["hint_volume"] = None
        row["hint_competition"] = None
        enriched.append(row)
    payload["niches"] = enriched
    payload["live_scores"] = {
        "ok": scores.get("ok"),
        "live": scores.get("live"),
        "quota_exhausted": scores.get("quota_exhausted"),
        "error_message": scores.get("error_message"),
        "fetched_at": scores.get("fetched_at"),
        "scored_count": scores.get("scored_count"),
        "note": scores.get("note"),
    }
    return payload


@app.post("/api/niches")
def api_create_niche(body: CreateNicheBody) -> dict[str, Any]:
    """Create a custom niche (JSON under data/custom_niches.json). Catalog unchanged."""
    try:
        niche = niches_mod.create_custom_niche(
            niche_id=body.id,
            label_de=body.label_de,
            default_look=body.default_look,
            keywords=body.keywords,
            notes_de=body.notes_de,
            default_topic=body.default_topic,
            live_keyword=body.live_keyword,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"niche": niche, "ok": True}


@app.post("/api/niches/complete-look")
def api_complete_niche_look(body: CompleteNicheLookBody) -> dict[str, Any]:
    """Stichworte im Custom-Nischen-Formular zu einem default_look erweitern."""
    keywords = str(body.keywords or "").strip()
    if not keywords:
        raise HTTPException(400, "Stichworte fehlen")
    result = complete_custom_niche_look(
        keywords=keywords,
        name=str(body.name or ""),
        fill_name=bool(body.fill_name),
        model=body.model,
    )
    return {
        "ok": bool(result.get("ok")),
        "look": result.get("look") or "",
        "label_de": result.get("label_de"),
        "keywords": list(result.get("keywords") or []),
        "keywords_text": str(result.get("keywords_text") or ""),
        "notes_de": str(result.get("notes_de") or ""),
        "source": result.get("source") or "openrouter",
        "model": result.get("model") or resolve_model(body.model),
        "error": result.get("error"),
        "note": result.get("note"),
        "openrouter_configured": bool(openrouter_api_key()),
    }


@app.delete("/api/niches/custom/{niche_id}")
def api_delete_custom_niche(niche_id: str) -> dict[str, Any]:
    """Eigene Nische aus data/custom_niches.json entfernen — Katalog bleibt unangetastet."""
    try:
        return niches_mod.delete_custom_niche(niche_id)
    except ValueError as exc:
        msg = str(exc)
        status = 404 if "nicht gefunden" in msg else 400
        raise HTTPException(status, msg) from exc


@app.post("/api/niches/check")
def api_niches_check(body: NicheCheckBody) -> dict[str, Any]:
    """Keyword-/Nischen-Check vor Run — matched empfohlene Nische oder empfiehlt Regen+Kamin."""
    topic = str(body.topic or "").strip()
    if not topic:
        raise HTTPException(400, "Thema fehlt")
    return niches_mod.check_niche(topic)


@app.get("/api/youtube/quota")
def api_youtube_quota() -> dict[str, Any]:
    """
    Quota-Status: sticky Exhausted-Flag + lokaler Unit-Zähler
    (used / limit / remaining) für die Wizard-Anzeige.
    """
    return get_youtube_quota_status()


@app.post("/api/research/preview")
def api_research_preview(body: ResearchPreviewBody) -> dict[str, Any]:
    """
    Live YouTube-Recherche vor Run-Start (kein Run nötig).
    force=false nutzt 24h-Cache; force=true zieht frisch (bei Quota: HTML/Cache).
    Trends: nur kostenloser Google-Trends-Proxy (pytrends) — kein bezahltes Volume-API.
    """
    topic = str(body.topic or "").strip()
    if not topic:
        raise HTTPException(400, "Thema fehlt")
    return research_preview(topic, force_refresh=bool(body.force))


def _create_run_finish(
    run_id: str,
    *,
    look: str,
    minutes: int,
    skip_research: bool,
    reuse_assets_from: str | None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """
    Background work for create_run: OpenRouter prompt build + optional research.
    Keeps the HTTP request short so the UI does not hit Failed to fetch.
    """
    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    topic = manifest.topic
    theme = load_theme(theme_id=manifest.theme_id, topic=topic)
    if look.strip():
        theme.description_de = (
            f"{theme.description_de.strip()}\nLook: {look.strip()}"
        )

    def _log(message: str) -> None:
        if job_id:
            _append_job_log(job_id, message)

    # Research BEFORE prompts so Seedance/meta consume YouTube signals.
    if not skip_research:
        _log("Create-Run: Recherche vor Prompt-Bau…")
        research = research_topic(topic, run_dir / "meta")
        wizard = _wizard(manifest)
        manifest.research = {**research, "wizard": wizard}
        _log(
            f"Create-Run: Recherche fertig — "
            f"{len(research.get('items') or [])} Treffer"
        )
    else:
        research = {
            "query": topic,
            "items": [],
            "ok": True,
            "skipped": True,
            "notes": [
                "Recherche übersprungen — optional in Schritt 2 nachholen. "
                "Themenwahl liegt vor der Recherche (App-Reihenfolge)."
            ],
            "source": "skipped",
            "source_label": "Übersprungen (optional)",
        }
        manifest.research = {**research, "wizard": _wizard(manifest)}
        _log("Create-Run: Recherche übersprungen")

    try:
        built = build_and_write(
            run_dir,
            topic=topic,
            look=look,
            theme=theme,
            research=manifest.research,
            log=_log,
        )
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

    if built.get("topic"):
        topic = str(built["topic"])
        theme.title = topic
        theme.title_de = topic
        theme.id = slugify(topic)
        manifest.topic = topic
        manifest.theme_id = theme.id
        # Search-intent title can still be refined in write_package_copy;
        # seed with topic enriched by research keywords when available.
        from .upload_defaults import format_youtube_title
        from .research import extract_research_prompt_signals

        signals = extract_research_prompt_signals(manifest.research)
        manifest.title = format_youtube_title(
            topic=topic,
            scene_hint=look,
            purpose="Zum Schlafen",
            duration_minutes=minutes,
            research_keywords=list(signals.get("meta_keywords") or []),
        )

    theme.scene_prompt = built["prompts"]["scene"]
    theme.video_prompt = built["prompts"]["seedance"]
    theme.thumbnail_prompt = built["prompts"]["thumbnail"]
    if built.get("research_signals", {}).get("meta_keywords"):
        theme.tags = list(theme.tags or [])
    manifest.description = theme.description_de
    manifest.duration_minutes = minutes

    _set_wizard(
        manifest,
        look=look,
        prompts=built["prompts"],
        prompt_source=built.get("source"),
        prompt_slots=built.get("slots") or {},
        research_signals=built.get("research_signals") or {},
        hard_rules=hard_rules_report(built["prompts"]),
        prompt_review=built.get("prompt_review") or {},
        step=1,
    )
    write_generation_plan(run_dir, theme, minutes)

    if reuse_assets_from:
        src = Path(reuse_assets_from)
        if not src.is_absolute():
            src = ROOT / src
        raw = src / "raw"
        if raw.exists():
            for item in raw.iterdir():
                if item.is_file():
                    shutil.copy2(item, run_dir / "raw" / item.name)
            manifest.notes.append(f"reused assets from {src}")

    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs")
def create_run(body: StartBody) -> dict[str, Any]:
    """
    Start a run as a background job (OpenRouter prompts can take minutes).
    Poll GET /api/jobs/{id} — avoids browser Failed to fetch on long create.
    """
    if not body.topic.strip():
        raise HTTPException(400, "Thema fehlt")
    topic = normalize_topic(body.topic)
    body.topic = topic

    niche_id = (body.niche_id or "").strip() or None
    resolved_niche = niches_mod.get_niche(niche_id) if niche_id else None
    if niche_id and resolved_niche is None:
        raise HTTPException(400, f"Unbekannte Nische: {niche_id}")
    # Custom + catalog: fill look from niche.default_look when client omits look.
    look = (body.look or "").strip()
    if not look and resolved_niche:
        look = str(resolved_niche.get("default_look") or "").strip()
    body.look = look
    niche_notes_de = (
        str(resolved_niche.get("notes_de") or "").strip() if resolved_niche else ""
    )

    # Nischen-Check nur speichern — blockiert create_run nicht mehr.
    niche_check = niches_mod.check_niche(topic)

    theme = load_theme(theme_id=body.theme_id, topic=topic)
    if look:
        theme.description_de = f"{theme.description_de.strip()}\nLook: {look}"

    run_dir = new_run_dir(topic)
    manifest = RunManifest(
        run_id=run_dir.name,
        topic=topic,
        theme_id=theme.id,
        duration_minutes=body.minutes,
        stage=Stage.research,
        run_dir=str(run_dir),
        title=theme.title_de,
        description=theme.description_de,
    )
    _set_wizard(
        manifest,
        look=look,
        notes_de=niche_notes_de,
        step=1,
        niche_id=niche_id,
        created_via="loop-ui",
        scene_options=[],
        audio_options=[],
        scene_selected=None,
        audio_approved=None,
        preview_approved=None,
        draft_approved=None,
        loop_final_approved=None,
        finalize_mode="higgsfield_same_draft",
        audio_source=None,
        ambient_audio_source=DEFAULT_AMBIENT_AUDIO_SOURCE,
        is_sample_run=False,
        allow_sample_export=False,
        full_job_id=None,
        prompts={},
        prompt_source="pending",
        prompt_slots={},
        test_mode=False,
    )
    # Thumb: Text optional 2–4 Wörter, Wärme hoch
    manifest.decisions["thumbnail_no_text"] = False
    manifest.decisions["thumbnail_text_optional"] = True
    manifest.decisions["thumbnail_warmth"] = "high"
    manifest.decisions.setdefault("notes", {})["thumbnail"] = (
        "Text optional (2–4 Wörter); Wärme hoch"
    )
    manifest.decisions["upload"] = upload_decisions_defaults()
    manifest.decisions["music_layer"] = {
        "role": "piano_under_ambient",
        "layer": 2,
        "default_gain_db": -18.0,
    }
    body.minutes = clamp_full_minutes(body.minutes)
    manifest.duration_minutes = body.minutes
    manifest.title = format_youtube_title(
        topic=topic,
        scene_hint=body.look,
        purpose="Zum Schlafen",
        duration_minutes=body.minutes,
    )
    niche_summary = {
        "ok": niche_check.get("ok"),
        "matched_niche_id": niche_check.get("matched_niche_id"),
        "matched_label_de": niche_check.get("matched_label_de"),
        "recommended_niche_id": niche_check.get("recommended_niche_id"),
        "warnings": niche_check.get("warnings") or [],
        "traps": niche_check.get("traps") or [],
        "source": niche_check.get("source"),
        "overridden": bool(not niche_check.get("ok")),
    }
    manifest.decisions["niche"] = niche_summary
    (run_dir / "meta" / "niche_check.json").write_text(
        json.dumps(niche_check, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest.research = {
        "query": topic,
        "items": [],
        "ok": True,
        "skipped": True,
        "notes": ["Prompt-Bau läuft im Hintergrund-Job…"],
        "source": "pending",
        "source_label": "Run wird vorbereitet",
        "wizard": _wizard(manifest),
    }
    save_manifest(manifest)

    look = body.look
    minutes = body.minutes
    skip_research = body.skip_research
    reuse = body.reuse_assets_from
    def work(job_id: str | None = None) -> dict[str, Any]:
        return _create_run_finish(
            run_dir.name,
            look=look,
            minutes=minutes,
            skip_research=skip_research,
            reuse_assets_from=reuse,
            job_id=job_id,
        )

    return _spawn_run_job("create_run", run_dir.name, work)


def _scene_option_notes_de(wizard: dict[str, Any]) -> str:
    """Short card note: wizard cache, else niche (complete-look / catalog notes_de)."""
    cached = str(wizard_get(wizard, "notesDe") or "").strip()
    if cached:
        return cached
    niche_id = str(wizard_get(wizard, "nicheId") or "").strip()
    if not niche_id:
        return ""
    niche = niches_mod.get_niche(niche_id)
    if not niche:
        return ""
    return str(niche.get(wizard_field("notesDe")) or "").strip()


def _scene_options_with_notes(wizard: dict[str, Any]) -> list[dict[str, Any]]:
    """Copy scene_options and fill missing notes_de for API responses (no regenerate)."""
    notes = _scene_option_notes_de(wizard)
    opts = wizard_get(wizard, "sceneOptions") or []
    if not isinstance(opts, list):
        return []
    out: list[dict[str, Any]] = []
    for opt in opts:
        if not isinstance(opt, dict):
            continue
        row = dict(opt)
        if notes and not str(row.get("notes_de") or "").strip():
            row["notes_de"] = notes
        out.append(row)
    return out


def _seed_options(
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
    wizard = _wizard(manifest)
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
                    "notes_de": _scene_option_notes_de(wizard),
                    "file": f"raw/scene_option_{i}.png",
                    "url": _media_url(manifest.run_id, f"raw/scene_option_{i}.png"),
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
                    "url": _media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                    "is_sample": test_mode or not has_real_scenes,
                }
            )
    if thumbs:
        _set_wizard(manifest, thumbnail_options=thumbs)

    audio = []
    sfx_map = [
        ("fireplace", "Kamin knistern", -2.0),
        ("rain", "Regen am Fenster", -6.0),
    ]
    audio_source = "separate"
    clip_sfx = raw / "sfx_clip.wav"
    if clip_sfx.exists():
        audio_source = "clip"
        clip_gain = float(wizard_get(_wizard(manifest), "clipGainDb", -3.0))
        audio.append(
            {
                "id": "sfx-clip",
                "role": "clip",
                "label": "Umgebungston aus Video-Clip (weich gefiltert)",
                "kind": "clip",
                "gain_db": clip_gain,
                "file": "raw/sfx_clip.wav",
                "url": _media_url(manifest.run_id, "raw/sfx_clip.wav"),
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
                "url": _media_url(manifest.run_id, f"raw/{p.name}"),
                "sample": True,
                "is_sample": True,
            }
        )

    music_path = raw / "music_bed.wav"
    music_preview = raw / "music_preview.mp3"
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    from .music_gen import read_music_profile

    music_prof = read_music_profile(Path(manifest.run_dir))
    music_label = (
        str(music_prof.get("ui_label"))
        if music_prof and music_prof.get("ui_label")
        else "Klavier-Layer"
    )
    if music_path.exists():
        # Prefer compact MP3 for the browser player (full WAV is ~35 MB)
        play_rel = (
            "raw/music_preview.mp3"
            if music_preview.exists()
            else "raw/music_bed.wav"
        )
        ambient_choice = str(
            wizard_get(_wizard(manifest), "ambientAudioSource") or DEFAULT_AMBIENT_AUDIO_SOURCE
        )
        if ambient_choice == "ffmpeg_piano":
            note = (
                "Ambiente = FFmpeg-Klavier (music_bed.profile.json) — "
                "Kurzvorschau; volle WAV im Draft."
            )
            if music_prof:
                note = (
                    f"Ambiente = FFmpeg-Klavier ({music_prof.get('label')}) — "
                    "Kurzvorschau; volle WAV im Draft."
                )
        else:
            note = (
                "Klavier-Layer: leiser gehaltener Akkord unter dem Ambiente — "
                "Kurzvorschau; volle WAV im Draft."
            )
            if music_prof:
                note = (
                    f"Klavier-Layer ({music_prof.get('label')}) · "
                    "pro Thema/Run anders — Kurzvorschau; volle WAV im Draft."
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
                "url": _media_url(manifest.run_id, play_rel),
                "preview_url": _media_url(manifest.run_id, play_rel),
                "full_url": _media_url(manifest.run_id, "raw/music_bed.wav"),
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
                "label": "Klavier-Layer",
                "kind": "music",
                "gain_db": music_gain,
                "file": None,
                "url": None,
                "sample": True,
                "enabled_default": True,
                "note": (
                    "Leiser Klavier-Akkord unter dem Ambiente (3 Min). "
                    "Noch nicht erzeugt — „Ambiente-Audio erzeugen“ legt ihn an."
                ),
            }
        )

    if audio_only:
        _set_wizard(
            manifest,
            audio_options=audio,
            audio_source=audio_source,
        )
        return

    any_sample = any(o.get("is_sample") for o in scenes + audio) or any(
        o.get("is_sample") for o in thumbs
    )
    _set_wizard(
        manifest,
        scene_options=scenes,
        audio_options=audio,
        audio_source=audio_source,
        is_sample_run=test_mode or any_sample,
    )


def _artifact_generators(manifest: RunManifest, run_dir: Path) -> list[dict[str, str]]:
    """Compact provenance for UI: which tool produced which artifact."""
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    image_model = theme.image_model or "soul_cinematic"
    video_model = theme.video_model or "seedance_2_5"
    notes = " ".join(manifest.notes or []).lower()
    sample_scene = "sample" in notes or "sample/local" in notes

    items: list[dict[str, str]] = []
    if (run_dir / "raw" / "scene_still.png").exists() or any(
        (run_dir / "raw").glob("scene_option_*.png")
    ):
        items.append(
            {
                "artifact": "Bild/Szene",
                "generator": (
                    f"Sample/lokal (Ziel: Higgsfield {image_model})"
                    if sample_scene
                    else f"Higgsfield ({image_model})"
                ),
            }
        )
    if (run_dir / "raw" / "loop.mp4").exists():
        # Bundled preview.mp4 may stand in until Seedance runs
        loop_note = "Higgsfield"
        if "bundled" in notes or (ROOT / "web" / "public" / "media" / "preview.mp4").exists():
            # Prefer explicit sample wording when scene notes say sample
            loop_note = (
                f"Sample/lokal oder Higgsfield ({video_model})"
                if sample_scene
                else f"Higgsfield ({video_model})"
            )
        items.append({"artifact": "Video-Loop", "generator": loop_note})
    if list((run_dir / "raw").glob("sfx_*.mp3")):
        items.append(
            {
                "artifact": "Umgebungston",
                "generator": "Seedance-Clip-Tonspur / lokaler Sample-Fallback",
            }
        )
    if (run_dir / "raw" / "music_bed.wav").exists():
        items.append(
            {
                "artifact": "Musik-WAV",
                "generator": "pipeline.music_gen (FFmpeg lavfi)",
            }
        )
    if (run_dir / "preview" / "draft_30s.mp4").exists() or (
        run_dir / "preview" / "preview.mp4"
    ).exists():
        items.append(
            {
                "artifact": "Draft/Schnitt",
                "generator": "FFmpeg (xfade, Mix, Loudnorm)",
            }
        )
    if manifest.full_path and Path(manifest.full_path).exists():
        items.append(
            {
                "artifact": "Langvideo",
                "generator": "FFmpeg (Loop-Concat, Mix, 1080p)",
            }
        )
    return items


def _run_payload(manifest: RunManifest) -> dict[str, Any]:
    run_dir = Path(manifest.run_dir)
    discovered = discover_assets(run_dir)
    assets = {k: str(v) for k, v in discovered.items()}
    wizard_raw = _wizard(manifest)
    # Response copy: fill notes_de on scene cards without requiring regenerate.
    wizard = dict(wizard_raw)
    if not str(wizard_get(wizard, "notesDe") or "").strip():
        filled_notes = _scene_option_notes_de(wizard_raw)
        if filled_notes:
            wizard["notes_de"] = filled_notes
    wizard["scene_options"] = _scene_options_with_notes(wizard)
    research = {
        k: v
        for k, v in (manifest.research or {}).items()
        if k != "wizard"
    }
    # Disk prompts win (hard-rules enforced); wizard fills gaps
    merged_prompts = {
        **(wizard_get(wizard, "prompts") or {}),
        **(read_prompt_files(run_dir) or {}),
    }
    return {
        "run_id": manifest.run_id,
        "topic": manifest.topic,
        "theme_id": manifest.theme_id,
        "stage": manifest.stage.value,
        "duration_minutes": manifest.duration_minutes,
        "title": manifest.title,
        "description": manifest.description,
        "look": wizard_get(wizard, "look", ""),
        "wizard": wizard,
        "research": research,
        "niche": (manifest.decisions or {}).get("niche"),
        "assets": assets,
        "preview_path": manifest.preview_path,
        "full_path": manifest.full_path,
        "qc": manifest.qc,
        "loop_endpoint_qc": _read_loop_endpoint_qc(run_dir),
        "notes": manifest.notes,
        "generators": _artifact_generators(manifest, run_dir),
        "urls": {
            "preview": _media_url(manifest.run_id, "preview/preview.mp4")
            if (run_dir / "preview" / "preview.mp4").exists()
            else None,
            "draft": _media_url(manifest.run_id, "preview/draft_30s.mp4")
            if (run_dir / "preview" / "draft_30s.mp4").exists()
            else None,
            "draft_seam": _media_url(manifest.run_id, "preview/draft_seam_check.mp4")
            if (run_dir / "preview" / "draft_seam_check.mp4").exists()
            else None,
            "loop": _media_url(manifest.run_id, "raw/loop.mp4")
            if (run_dir / "raw" / "loop.mp4").exists()
            else None,
            "music": _media_url(manifest.run_id, "raw/music_bed.wav")
            if (run_dir / "raw" / "music_bed.wav").exists()
            else None,
            "music_seam": _media_url(manifest.run_id, "preview/music_seam_check.wav")
            if (run_dir / "preview" / "music_seam_check.wav").exists()
            else None,
            "final_loop": _media_url(manifest.run_id, "preview/final_loop_1080p.mp4")
            if (run_dir / "preview" / "final_loop_1080p.mp4").exists()
            else None,
            "final_loop_seam": _media_url(
                manifest.run_id, "preview/final_loop_seam_check.mp4"
            )
            if (run_dir / "preview" / "final_loop_seam_check.mp4").exists()
            else None,
            "thumbnail": _media_url(manifest.run_id, "out/thumbnail.png")
            if (run_dir / "out" / "thumbnail.png").exists()
            else (
                _media_url(manifest.run_id, "raw/thumbnail.png")
                if (run_dir / "raw" / "thumbnail.png").exists()
                else None
            ),
            "full": (
                _media_url(
                    manifest.run_id,
                    str(Path(manifest.full_path).relative_to(run_dir)),
                )
                if manifest.full_path and Path(manifest.full_path).exists()
                else None
            ),
        },
        "mix_mode": mix_mode_for_assets(discovered),
        "provenance": [p.model_dump() for p in manifest.provenance],
        "approvals": [a.model_dump() for a in manifest.approvals],
        "decisions": manifest.decisions,
        "higgsfield_http": hf_configured(),
        "prompts": merged_prompts or None,
        "hard_rules": hard_rules_report(merged_prompts) if merged_prompts else None,
        "status": {
            "stage": manifest.stage.value,
            "scene_selected": wizard_get(wizard, "sceneSelected"),
            "audio_approved": wizard_get(wizard, "audioApproved"),
            "preview_approved": wizard_get(wizard, "previewApproved"),
            "draft_approved": wizard_get(wizard, "draftApproved"),
            "loop_final_approved": wizard_get(wizard, "loopFinalApproved"),
            "audio_source": wizard_get(wizard, "audioSource"),
            "ambient_audio_source": wizard_get(wizard, "ambientAudioSource")
            or DEFAULT_AMBIENT_AUDIO_SOURCE,
            "mix_mode": mix_mode_for_assets(discovered),
            "finalize_mode": wizard_get(wizard, "finalizeMode", "higgsfield_same_draft"),
            "is_sample_run": bool(wizard_get(wizard, "isSampleRun")),
            "allow_sample_export": bool(wizard_get(wizard, "allowSampleExport")),
            "clip_gain_db": wizard_get(wizard, "clipGainDb"),
            "music_gain_db": wizard_get(wizard, "musicGainDb"),
            "has_loop": (run_dir / "raw" / "loop.mp4").exists()
            or (run_dir / "raw" / "loop_1080p.mp4").exists(),
            "has_scene_still": (run_dir / "raw" / "scene_still.png").exists(),
        },
    }


def _run_list_item(man: RunManifest, path: Path) -> dict[str, Any]:
    wizard = _wizard(man)
    raw = path / "raw"
    job_id = wizard_get(wizard, "fullJobId")
    job_status = None
    if job_id:
        with _JOBS_LOCK:
            job = JOBS.get(str(job_id))
            if job:
                job_status = job.get("status")
        if job_status is None:
            stored = loop_db.get_job(str(job_id))
            if isinstance(stored, dict):
                job_status = stored.get("status")
    return {
        "run_id": man.run_id,
        "topic": man.topic,
        "stage": man.stage.value,
        "updated_at": man.updated_at,
        "step": int(wizard_get(wizard, "step", 1) or 1),
        "look": wizard_get(wizard, "look", "") or "",
        "duration_minutes": man.duration_minutes,
        "full_job_id": job_id,
        "full_job_status": job_status,
        "has_scene": (raw / "scene_still.png").exists()
        or any(raw.glob("scene_option_*.png")),
        "has_loop": (raw / "loop.mp4").exists() or (raw / "loop_1080p.mp4").exists(),
        "has_music": (raw / "music_bed.wav").exists(),
        "has_thumbnail": (raw / "thumbnail.png").exists()
        or (path / "out" / "thumbnail.png").exists()
        or any(raw.glob("thumb_variant_*.png")),
        "has_full": bool(man.full_path and Path(man.full_path).exists()),
    }


@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    runs_dir = ROOT / "runs"
    items = []
    if runs_dir.exists():
        for p in sorted(runs_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if not p.is_dir() or not (p / "meta" / "manifest.json").exists():
                continue
            man = load_manifest(p)
            items.append(_run_list_item(man, p))
    return {"runs": items}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    """Return run payload; refresh scene/audio options from files on disk."""
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    # Re-seed options so later visits still show music/draft media URLs
    _seed_options(manifest, theme)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.get(wizard_endpoint("preferredRun"))
def get_preferred_latest_run() -> dict[str, Any]:
    """Prefer an active Langvideo job, else a run with music/draft assets."""
    runs_dir = ROOT / "runs"
    if not runs_dir.exists():
        raise HTTPException(404, "Keine Runs")
    candidates = [
        p
        for p in sorted(runs_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
        if p.is_dir() and (p / "meta" / "manifest.json").exists()
    ]
    if not candidates:
        raise HTTPException(404, "Keine Runs")

    weights = preferred_score_weights()

    def score(p: Path) -> tuple[int, float]:
        man = load_manifest(p)
        wizard = _wizard(man)
        job_id = wizard_get(wizard, "fullJobId")
        active = 0
        if job_id:
            with _JOBS_LOCK:
                job = JOBS.get(str(job_id))
                if job and job.get("status") in {"queued", "running"}:
                    active = weights["activeJobBonus"]
        music = (
            weights["musicBonus"]
            if (p / "raw" / "music_bed.wav").exists()
            else 0
        )
        draft = (
            weights["draftBonus"]
            if (p / "preview" / "draft_30s.mp4").exists()
            else 0
        )
        step = int(wizard_get(wizard, "step", 1) or 1)
        mid = (
            weights["midStepBonus"]
            if step >= weights["midStepMin"]
            else 0
        )
        return (active + music + draft + mid, p.stat().st_mtime)

    best = max(candidates, key=score)
    try:
        return get_run(best.name)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — file/DB quirks on cold start
        raise HTTPException(404, f"Kein bevorzugter Run ({exc})") from exc


@app.patch("/api/runs/{run_id}/brief")
def update_brief(run_id: str, body: LookUpdate) -> dict[str, Any]:
    manifest = _load(run_id)
    manifest.topic = body.topic
    theme = load_theme(theme_id=manifest.theme_id, topic=body.topic)
    manifest.title = theme.title_de
    manifest.description = theme.description_de
    if body.look.strip():
        manifest.description = f"{theme.description_de}\nLook: {body.look.strip()}"
    _set_wizard(manifest, look=body.look, step=1)
    save_manifest(manifest)
    return _run_payload(manifest)


def _sse_pack(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _execute_run_research(
    run_id: str,
    *,
    force: bool = False,
    emit: Any | None = None,
) -> dict[str, Any]:
    """
    Shared research body. emit(step, message, **extra) is optional for SSE.
    Steps: cache → youtube/cache-hit → results → prompts → done.
    """

    def _emit(step: str, message: str, **extra: Any) -> None:
        if emit is None:
            return
        emit(step, message, **extra)

    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    topic_s = (manifest.topic or "").strip()

    _emit("cache", "Cache prüfen…")
    cached_peek = None
    if topic_s and not force:
        try:
            from .research import _read_youtube_cache

            cached_peek = _read_youtube_cache(topic_s)
        except Exception:  # noqa: BLE001
            cached_peek = None
    if (not force) and cached_peek and (cached_peek.get("items") or []):
        n_cache = len(cached_peek.get("items") or [])
        _emit(
            "cache",
            f"Cache-Treffer — {n_cache} Videos (kein API-Call)",
            from_cache=True,
            item_count=n_cache,
        )
    else:
        quota = get_youtube_quota_status()
        if force and quota.get("exhausted"):
            _emit(
                "youtube",
                "search.list heute aufgebraucht — HTML + videos.list (1 Unit)…",
                from_cache=False,
                search_skipped=True,
            )
        elif force:
            _emit(
                "youtube",
                "Force: search.list (100) + videos.list (1)…",
                from_cache=False,
                search_skipped=False,
            )
        else:
            _emit(
                "youtube",
                "YouTube-API abrufen…",
                from_cache=False,
                search_skipped=False,
            )

    research = research_topic(
        manifest.topic, run_dir / "meta", force_refresh=bool(force)
    )
    item_count = len(research.get("items") or [])
    from_cache = bool(research.get("from_cache"))
    source = str(research.get("source") or "")
    with_views = sum(
        1
        for row in (research.get("items") or [])
        if isinstance(row, dict) and row.get("views") is not None
    )
    if from_cache:
        results_msg = f"{item_count} Treffer aus Cache"
    elif "html" in source and with_views == 0:
        results_msg = f"{item_count} Treffer (HTML, ohne View-Metriken)"
    elif "html" in source:
        results_msg = f"{item_count} Treffer (HTML + videos.list, {with_views} mit Views)"
    else:
        results_msg = f"{item_count} Treffer von YouTube Data API"
    _emit(
        "results",
        results_msg,
        item_count=item_count,
        from_cache=from_cache,
        with_views=with_views,
        source=source or None,
        ok=bool(research.get("ok")),
    )

    wizard = _wizard(manifest)
    wizard["step"] = max(
        int(wizard_get(wizard, "step", 1) or 1),
        step_floor("afterResearch"),
    )
    manifest.research = {**research, "wizard": wizard}
    manifest.stage = Stage.research

    # Feed research into prompts unless the creator locked manual edits.
    if not wizard_get(wizard, "promptsEdited"):
        _emit("prompts", "Prompt-Rebuild…")
        look = str(wizard_get(wizard, "look") or "")
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        try:
            built = build_and_write(
                run_dir,
                topic=manifest.topic,
                look=look,
                theme=theme,
                research=manifest.research,
                log=lambda msg: _emit("prompt_review", str(msg)),
            )
            theme.scene_prompt = built["prompts"]["scene"]
            theme.video_prompt = built["prompts"]["seedance"]
            theme.thumbnail_prompt = built["prompts"]["thumbnail"]
            write_generation_plan(run_dir, theme, manifest.duration_minutes)
            from .research import extract_research_prompt_signals
            from .upload_defaults import format_youtube_title

            signals = extract_research_prompt_signals(manifest.research)
            if signals.get("meta_keywords"):
                manifest.title = format_youtube_title(
                    topic=manifest.topic,
                    scene_hint=look,
                    purpose="Zum Schlafen",
                    duration_minutes=manifest.duration_minutes,
                    research_keywords=list(signals["meta_keywords"]),
                )
            _set_wizard(
                manifest,
                prompts=built["prompts"],
                prompt_source=built.get("source"),
                prompt_slots=built.get("slots") or {},
                research_signals=built.get("research_signals") or {},
                hard_rules=hard_rules_report(built["prompts"]),
                prompt_review=built.get("prompt_review") or {},
                step=max(
                    int(wizard_get(wizard, "step", 1) or 1),
                    step_floor("afterResearch"),
                ),
            )
            review = built.get("prompt_review") or {}
            if review.get("ok") and not review.get("passed"):
                _emit(
                    "prompts",
                    f"Prompt-Review: {review.get('verdict') or 'Bemerkungen'}",
                    passed=False,
                    notes=review.get("notes") or [],
                )
            _emit("prompts", "Prompt-Rebuild fertig")
        except RuntimeError as exc:
            manifest.notes = list(manifest.notes or [])
            note = f"Recherche ok, Prompt-Rebuild fehlgeschlagen: {exc}"
            if note not in manifest.notes:
                manifest.notes.append(note)
            _emit("prompts", f"Prompt-Rebuild fehlgeschlagen: {exc}", ok=False)
    else:
        _emit("prompts", "Prompt-Rebuild übersprungen (manuell gesperrt)")

    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/research")
def run_research(
    run_id: str,
    force: bool = False,
    stream: bool = Query(
        False,
        description="SSE: progress events + final run payload (event: done)",
    ),
) -> Any:
    """
    Re-run YouTube research. force=true bypasses the search cache.
    stream=true → text/event-stream with progress lines for the Live-Log.
    """
    if not stream:
        return _execute_run_research(run_id, force=bool(force))

    def event_gen():  # noqa: ANN202
        q: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()

        def emit(step: str, message: str, **extra: Any) -> None:
            q.put(("progress", {"step": step, "message": message, **extra}))

        def worker() -> None:
            try:
                q.put(
                    (
                        "progress",
                        {"step": "start", "message": "Recherche starten…"},
                    )
                )
                payload = _execute_run_research(
                    run_id, force=bool(force), emit=emit
                )
                q.put(
                    (
                        "done",
                        {
                            "run": payload,
                            "item_count": len(
                                (payload.get("research") or {}).get("items")
                                or []
                            ),
                        },
                    )
                )
            except HTTPException as exc:
                q.put(
                    (
                        "error",
                        {
                            "message": str(exc.detail),
                            "status_code": exc.status_code,
                        },
                    )
                )
            except Exception as exc:  # noqa: BLE001
                q.put(("error", {"message": str(exc)}))
            finally:
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                break
            event, data = item
            yield _sse_pack(event, data)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/runs/{run_id}/research/cache/clear")
def clear_run_research_cache(run_id: str) -> dict[str, Any]:
    """Delete file/index cache for this run's topic — user controls when to cache."""
    manifest = _load(run_id)
    result = clear_youtube_topic_cache(manifest.topic)
    return {
        **result,
        "run_id": run_id,
    }


@app.post("/api/runs/{run_id}/scenes/generate")
def generate_scenes(
    run_id: str, body: ScenesGenerateBody | None = None
) -> dict[str, Any]:
    """
    Prepare scene options (async job — poll GET /api/jobs/{id}).
    Default: Higgsfield MCP (Plan-Credits) — kein Open-API-USD.
    test_mode=True: drei gekennzeichnete Sample-Kopien (kein HF).
    """
    body = body or ScenesGenerateBody()

    def work(job_id: str | None = None) -> dict[str, Any]:
        return _generate_scenes_sync(run_id, body, job_id=job_id)

    return _spawn_run_job("scenes_generate", run_id, work)


def _generate_scenes_sync(
    run_id: str,
    body: ScenesGenerateBody,
    *,
    job_id: str | None = None,
) -> dict[str, Any]:
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    look = wizard_get(_wizard(manifest), "look") or ""
    run_dir = Path(manifest.run_dir)
    existing = read_prompt_files(run_dir)
    wizard = _wizard(manifest)

    def _log(message: str) -> None:
        if job_id:
            _append_job_log(job_id, message)

    if not wizard_get(wizard, "promptsEdited") or not existing.get("scene"):
        built = build_and_write(
            run_dir,
            topic=manifest.topic,
            look=look,
            theme=theme,
            research=manifest.research,
            log=_log,
        )
        theme.scene_prompt = built["prompts"]["scene"]
        theme.video_prompt = built["prompts"]["seedance"]
        theme.thumbnail_prompt = built["prompts"]["thumbnail"]
        _set_wizard(
            manifest,
            prompts=built["prompts"],
            prompt_source=built.get("source"),
            prompt_slots=built.get("slots") or {},
            research_signals=built.get("research_signals") or {},
            hard_rules=hard_rules_report(built["prompts"]),
            prompt_review=built.get("prompt_review") or {},
        )
    else:
        theme.scene_prompt = existing.get("scene") or theme.scene_prompt
        theme.video_prompt = existing.get("seedance") or theme.video_prompt
        theme.thumbnail_prompt = existing.get("thumbnail") or theme.thumbnail_prompt
        _set_wizard(manifest, prompts=existing)
    write_generation_plan(run_dir, theme, manifest.duration_minutes)

    if body.test_mode:
        # test_mode must be set BEFORE _seed_options so sample triples are built
        _set_wizard(manifest, test_mode=True, is_sample_run=True)
        _seed_options(manifest, theme)
        _set_wizard(manifest, step=3, test_mode=True, is_sample_run=True)
        manifest.stage = Stage.assets
        manifest.notes.append(
            "TESTMODUS: drei Sample-Kopien desselben Stills — kein Higgsfield"
        )
        save_manifest(manifest)
        return _run_payload(manifest)

    # MCP by default — Open API Key is NOT required (and not used unless ALLOW_HTTP)
    if not hf_configured():
        raise HTTPException(
            503,
            "Higgsfield nicht nutzbar. Default ist MCP (Plan-Credits). "
            "Optional: Testmodus für Sample-Kopien.",
        )

    from .higgsfield import (
        SCENE_OPTION_RESOLUTION,
        SCENE_OPTION_VARIANTS,
    )

    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    # Drop stale shared inbox claim so option 2/3 cannot copy option 1's bytes.
    stale_inbox = run_dir / "meta" / "mcp_inbox" / "scene.result.json"
    if stale_inbox.is_file():
        try:
            stale_inbox.unlink()
        except OSError:
            pass

    scenes: list[dict[str, Any]] = []
    transport = "mcp"
    last_error: Exception | None = None
    scene_notes_de = _scene_option_notes_de(wizard)

    import time as _time

    cache_bust = int(_time.time())
    for i, (label, prompt_lead, seed) in enumerate(SCENE_OPTION_VARIANTS, start=1):
        dest = raw / f"scene_option_{i}.png"
        inbox_key = f"scene_option_{i}"
        try:
            scene_path = hf_generate_scene(
                manifest,
                theme,
                force=True,
                prefer_http=False,
                out_path=dest,
                prompt_prefix=prompt_lead,
                resolution=SCENE_OPTION_RESOLUTION,
                seed=int(seed),
                inbox_key=inbox_key,
            )
            if scene_path.resolve() != dest.resolve():
                shutil.copy2(scene_path, dest)
            transport = hf_last_transport("scene") or transport
            prompt_text = f"{prompt_lead}{theme.scene_prompt.strip()}".strip()
            # Per-file mtime preferred; batch time as fallback for UI cache-bust.
            try:
                file_bust = int(dest.stat().st_mtime)
            except OSError:
                file_bust = cache_bust
            scenes.append(
                {
                    "id": f"scene-{i}",
                    "label": f"{label} · soul ({transport}, {SCENE_OPTION_RESOLUTION})",
                    "prompt": prompt_text,
                    "notes_de": scene_notes_de,
                    "file": f"raw/scene_option_{i}.png",
                    "url": _media_url(manifest.run_id, f"raw/scene_option_{i}.png"),
                    "sample": False,
                    "is_sample": False,
                    "resolution": SCENE_OPTION_RESOLUTION,
                    "variant": label,
                    "seed": int(seed),
                    "inbox_key": inbox_key,
                    "cache_bust": file_bust,
                }
            )
        except HiggsfieldError as exc:
            last_error = exc
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            break

    if len(scenes) < 3:
        msg = str(last_error) if last_error else "unbekannt"
        if not scenes:
            code = (
                402
                if "not_enough_credits" in msg.lower() or "credit" in msg.lower()
                else 503
            )
            if isinstance(last_error, HiggsfieldError):
                raise HTTPException(
                    code,
                    f"Higgsfield-MCP fehlgeschlagen: {msg}. "
                    "Kein Open-API-Fallback (setzt keine API-USD). Schritt bleibt offen.",
                ) from last_error
            raise HTTPException(
                500,
                f"Higgsfield-Generierung fehlgeschlagen: {msg}. Schritt bleibt offen.",
            ) from last_error
        raise HTTPException(
            503,
            f"Nur {len(scenes)}/3 Szenen-Optionen erzeugt ({msg}). "
            "Schritt bleibt offen — erneut „Option generieren“.",
        ) from last_error

    # Canonical still for downstream = first option until user picks
    shutil.copy2(raw / "scene_option_1.png", raw / "scene_still.png")

    # Thumbnails from first real still (selection step refreshes from chosen scene)
    thumbs: list[dict[str, Any]] = []
    first = raw / "scene_option_1.png"
    for i, thumb_label in enumerate(["A · warm", "B · kontrast", "C · nah"], start=1):
        dest = raw / f"thumb_variant_{i}.png"
        shutil.copy2(first, dest)
        thumbs.append(
            {
                "id": f"thumb-{i}",
                "label": thumb_label,
                "file": f"raw/thumb_variant_{i}.png",
                "url": _media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                "is_sample": False,
            }
        )
    _invalidate_downstream(manifest, from_scene=True)
    _set_wizard(
        manifest,
        scene_options=scenes,
        thumbnail_options=thumbs,
        scene_selected=None,
        step=3,
        test_mode=False,
        is_sample_run=False,
    )
    manifest.stage = Stage.assets
    manifest.notes.append(
        f"scene options ×3 via Higgsfield ({SCENE_OPTION_RESOLUTION}, soul)"
    )
    save_manifest(manifest)
    return _run_payload(manifest)


@app.get("/api/runs/{run_id}/prompts")
def get_prompts(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    prompts = read_prompt_files(Path(manifest.run_dir))
    wizard = _wizard(manifest)
    merged = prompts or wizard_get(wizard, "prompts") or {}
    review = wizard_get(wizard, "promptReview") or {}
    return {
        "run_id": run_id,
        "prompts": merged,
        "source": wizard_get(wizard, "promptSource"),
        "slots": wizard_get(wizard, "promptSlots") or {},
        "edited": bool(wizard_get(wizard, "promptsEdited")),
        "hard_rules": hard_rules_report(
            {k: str(merged.get(k) or "") for k in ("scene", "seedance", "thumbnail")}
        ),
        "prompt_review": review if isinstance(review, dict) else {},
    }


@app.post("/api/runs/{run_id}/prompts/regenerate")
def regenerate_prompts(run_id: str) -> dict[str, Any]:
    """
    Rebuild scene / seedance / thumbnail prompts via the same OpenRouter
    build_and_write path used at run create — does not generate images.
    """

    def work(job_id: str | None = None) -> dict[str, Any]:
        return _regenerate_prompts_sync(run_id, job_id=job_id)

    return _spawn_run_job("prompts_regenerate", run_id, work)


def _regenerate_prompts_sync(
    run_id: str, *, job_id: str | None = None
) -> dict[str, Any]:
    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    look = str(wizard_get(_wizard(manifest), "look") or "")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)

    def _log(message: str) -> None:
        if job_id:
            _append_job_log(job_id, message)

    try:
        built = build_and_write(
            run_dir,
            topic=manifest.topic,
            look=look,
            theme=theme,
            research=manifest.research,
            log=_log,
        )
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

    if built.get("topic"):
        topic = str(built["topic"])
        theme.title = topic
        theme.title_de = topic
        manifest.topic = topic
        from .research import extract_research_prompt_signals
        from .upload_defaults import format_youtube_title

        signals = extract_research_prompt_signals(manifest.research)
        manifest.title = format_youtube_title(
            topic=topic,
            scene_hint=look,
            purpose="Zum Schlafen",
            duration_minutes=manifest.duration_minutes,
            research_keywords=list(signals.get("meta_keywords") or []),
        )

    theme.scene_prompt = built["prompts"]["scene"]
    theme.video_prompt = built["prompts"]["seedance"]
    theme.thumbnail_prompt = built["prompts"]["thumbnail"]
    write_generation_plan(run_dir, theme, manifest.duration_minutes)
    rules = hard_rules_report(built["prompts"])
    _set_wizard(
        manifest,
        research_signals=built.get("research_signals") or {},
        prompts=built["prompts"],
        prompt_source=built.get("source"),
        prompt_slots=built.get("slots") or {},
        hard_rules=rules,
        prompt_review=built.get("prompt_review") or {},
        prompts_edited=False,
        step=max(
            int(wizard_get(_wizard(manifest), "step", 1) or 1),
            step_floor("afterScenes"),
        ),
    )
    save_manifest(manifest)
    payload = _run_payload(manifest)
    payload["hard_rules"] = rules
    payload["prompt_review"] = built.get("prompt_review") or {}
    return payload


@app.put("/api/runs/{run_id}/prompts")
def update_prompts(run_id: str, body: PromptsUpdateBody) -> dict[str, Any]:
    """Edit prompts; hard Guru rules are re-enforced on save (manual edits too)."""
    manifest = _load(run_id)
    overrides = {
        k: v
        for k, v in {
            "scene": body.scene,
            "seedance": body.seedance,
            "thumbnail": body.thumbnail,
        }.items()
        if v is not None
    }
    if not overrides:
        raise HTTPException(400, "Keine Prompt-Änderungen")
    current = apply_prompt_overrides(Path(manifest.run_dir), overrides)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    theme.scene_prompt = current.get("scene") or theme.scene_prompt
    theme.video_prompt = current.get("seedance") or theme.video_prompt
    theme.thumbnail_prompt = current.get("thumbnail") or theme.thumbnail_prompt
    write_generation_plan(Path(manifest.run_dir), theme, manifest.duration_minutes)
    _invalidate_downstream(manifest, from_scene=True)
    rules = hard_rules_report(current)
    _set_wizard(
        manifest,
        prompts=current,
        prompts_edited=True,
        hard_rules=rules,
        step=max(
            int(wizard_get(_wizard(manifest), "step", 1) or 1),
            step_floor("afterScenes"),
        ),
    )
    save_manifest(manifest)
    payload = _run_payload(manifest)
    payload["hard_rules"] = rules
    return payload


@app.post("/api/runs/{run_id}/scenes/select")
def select_scene(run_id: str, body: SelectBody) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    options = wizard_get(wizard, "sceneOptions") or []
    match = next((o for o in options if o.get("id") == body.option_id), None)
    if not match:
        raise HTTPException(400, "Unknown scene option")
    run_dir = Path(manifest.run_dir)
    src = run_dir / match["file"]
    if not src.exists():
        raise HTTPException(400, "Scene file missing")
    prev_selected = str(wizard_get(wizard, "sceneSelected") or "").strip()
    same_scene = prev_selected == str(body.option_id).strip()
    shutil.copy2(src, run_dir / "raw" / "scene_still.png")
    # Titelbild-Varianten aus der gewählten Szene (nicht nur 1:1-Kopie)
    _ensure_thumbnail_after_clip(run_dir)
    # Drop stale Seedance/draft media only when the choice actually changes.
    # Re-clicking Cooler Night must not delete a just-generated loop.mp4.
    if not same_scene:
        _invalidate_downstream(manifest, from_scene=True)
    test_mode = bool(wizard_get(_wizard(manifest), "testMode"))
    if test_mode:
        bundled = ROOT / "web" / "public" / "media" / "preview.mp4"
        loop_out = run_dir / "raw" / "loop.mp4"
        if bundled.exists() and not loop_out.exists():
            shutil.copy2(bundled, loop_out)
    _set_wizard(manifest, scene_selected=body.option_id, step=3)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/loop/generate")
def generate_loop(run_id: str) -> dict[str, Any]:
    """
    Seedance draft from the selected scene still → raw/loop.mp4 (async job).
    Required before Audio when no loop exists (or after a scene re-pick).
    """

    def work() -> dict[str, Any]:
        return _generate_loop_sync(run_id)

    return _spawn_run_job("loop_generate", run_id, work)


def _ensure_thumbnail_after_clip(run_dir: Path) -> Path | None:
    """
    After a successful Seedance clip: ensure Titelbild assets exist.

    Writes raw/thumb_variant_*.png (ffmpeg presets), raw/thumbnail.png, and
    out/thumbnail.png so Upload/Output never land without a thumbnail.
    """
    raw = run_dir / "raw"
    out_dir = run_dir / "out"
    scene = raw / "scene_still.png"
    if not scene.exists():
        return None
    presets = (("warm", 1), ("contrast", 2), ("close", 3))
    for preset, i in presets:
        dest = raw / f"thumb_variant_{i}.png"
        try:
            ffmpeg_ops.make_thumbnail_variant(scene, dest, preset=preset)
        except Exception:  # noqa: BLE001 — still fall back to scene copy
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


def _generate_loop_sync(run_id: str, job_id: str | None = None) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    scene_selected = wizard_get(wizard, "sceneSelected")
    if not scene_selected:
        raise HTTPException(400, "Bitte zuerst eine Szene wählen")
    scene = Path(manifest.run_dir) / "raw" / "scene_still.png"
    if not scene.exists():
        raise HTTPException(400, "scene_still.png fehlt — Szene erneut wählen")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    test_mode = bool(wizard_get(wizard, "testMode"))
    try:
        _ensure_loop(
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
        raise HTTPException(
            code,
            f"Seedance-Clip fehlgeschlagen: {msg}. Schritt bleibt offen.",
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
    run_dir = Path(manifest.run_dir)
    # Surface Seedance loop-endpoint warning on this job (higgsfield also logs).
    ep_path = run_dir / "meta" / "loop_endpoint_qc.json"
    if ep_path.exists():
        try:
            ep = json.loads(ep_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            ep = {}
        if ep and not ep.get("passed"):
            msg = str(ep.get("message") or "Loop-Endpunkt verletzt")
            _log_pipeline_step(
                job_id, "compare_loop_endpoints", "warn", msg
            )
            if job_id:
                with _JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if job is not None:
                        warns = job.setdefault("warnings", [])
                        if isinstance(warns, list) and msg not in warns:
                            warns.append(msg)
                _persist_job(job_id)
    thumb_out = _ensure_thumbnail_after_clip(run_dir)
    manifest = _load(run_id)
    if thumb_out and thumb_out.exists():
        thumbs = []
        for i, label in enumerate(["A · warm", "B · kontrast", "C · nah"], start=1):
            dest = run_dir / "raw" / f"thumb_variant_{i}.png"
            if not dest.exists():
                continue
            thumbs.append(
                {
                    "id": f"thumb-{i}",
                    "label": label,
                    "file": f"raw/thumb_variant_{i}.png",
                    "url": _media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                    "is_sample": False,
                }
            )
        if thumbs:
            _set_wizard(
                manifest,
                thumbnail_options=thumbs,
                thumbnail_selected=wizard_get(_wizard(manifest), "thumbnailSelected")
                or "thumb-1",
            )
        manifest.notes.append(f"thumbnail: {thumb_out.as_posix()}")
    _set_wizard(manifest, step=3)
    manifest.notes.append("seedance: loop.mp4 aus gewählter Szene")
    save_manifest(manifest)
    return _run_payload(manifest)


def _extract_clip_audio_if_present(run_dir: Path) -> bool:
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
    (run_dir / "raw" / "sfx_clip.softened").write_text("v1\n", encoding="utf-8")
    return True


def _normalize_ambient_source(value: str | None) -> str:
    raw = (value or "").strip() or DEFAULT_AMBIENT_AUDIO_SOURCE
    if raw not in AMBIENT_AUDIO_SOURCES:
        raise HTTPException(
            400,
            f"Unbekannte Ambiente-Quelle: {raw}. "
            f"Erlaubt: {', '.join(AMBIENT_AUDIO_SOURCES)}",
        )
    if raw == "higgsfield_seed_audio" and not hf_seed_audio_available():
        raise HTTPException(
            503,
            "Higgsfield Seed Audio ist in dieser Loop-API noch nicht angebunden "
            "(MCP-Executor ohne seed_audio). Andere Quelle wählen.",
        )
    return raw


@app.post("/api/runs/{run_id}/audio/source")
def set_ambient_audio_source(
    run_id: str, body: AmbientAudioSourceBody
) -> dict[str, Any]:
    """Persist ambient source choice (ffmpeg_piano | seedance_clip | higgsfield_seed_audio)."""
    manifest = _load(run_id)
    source = _normalize_ambient_source(body.ambient_source)
    prev = wizard_get(_wizard(manifest), "ambientAudioSource")
    _set_wizard(manifest, ambient_audio_source=source, step=4)
    if prev is not None and str(prev) != source:
        _invalidate_downstream(manifest, from_audio=True)
        _set_wizard(manifest, audio_approved=None)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/generate")
def generate_audio(
    run_id: str, body: AudioGenerateBody | None = None
) -> dict[str, Any]:
    """Ambiente laut gewählter Quelle (async job — poll GET /api/jobs/{id})."""
    body = body or AudioGenerateBody()

    def work() -> dict[str, Any]:
        return _generate_audio_sync(run_id, body)

    return _spawn_run_job("audio_generate", run_id, work)


def _generate_audio_sync(
    run_id: str, body: AudioGenerateBody | None = None
) -> dict[str, Any]:
    body = body or AudioGenerateBody()
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    run_dir = Path(manifest.run_dir)
    run_raw = run_dir / "raw"
    test_mode = bool(wizard_get(_wizard(manifest), "testMode"))
    wizard = _wizard(manifest)
    ambient_source = _normalize_ambient_source(
        body.ambient_source or wizard_get(wizard, "ambientAudioSource")
    )
    _set_wizard(manifest, ambient_audio_source=ambient_source)

    clip_extracted = False
    has_separate = False

    if ambient_source == "seedance_clip":
        # Prefer extract from existing loop — do not regenerate audio separately.
        loop_path = run_raw / "loop.mp4"
        if not loop_path.exists():
            try:
                _ensure_loop(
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
                raise HTTPException(
                    code,
                    f"Seedance/Ambiente-Audio fehlgeschlagen: {hint} "
                    "Schritt bleibt offen.",
                ) from exc
            except FileNotFoundError as exc:
                raise HTTPException(503, str(exc)) from exc
        clip_extracted = _extract_clip_audio_if_present(run_dir)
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
            raise HTTPException(
                503,
                "Seedance-Clip hat keine nutzbare Tonspur — "
                "andere Ambiente-Quelle wählen oder Loop neu erzeugen.",
            )
        # Soft underlayer still useful with clip ambience
        if bool((theme.music or {}).get("enabled", True)):
            ensure_music_bed(
                run_dir, theme, topic=manifest.topic, seed=manifest.run_id
            )
        note = "audio: Seedance-Clip extrahiert + Piano-Layer darunter"

    elif ambient_source == "ffmpeg_piano":
        ensure_music_bed(
            run_dir, theme, topic=manifest.topic, seed=manifest.run_id, force=False
        )
        note = "audio: Ambiente = FFmpeg-Klavier (music_gen / music_bed.profile.json)"

    else:  # higgsfield_seed_audio — gated above
        raise HTTPException(
            503,
            "Higgsfield Seed Audio ist noch nicht angebunden.",
        )

    # Refresh audio option list without wiping real scene options
    _seed_options(manifest, theme, audio_only=True)
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    if ambient_source == "seedance_clip" and clip_extracted:
        audio_source = "clip"
    elif ambient_source == "ffmpeg_piano":
        audio_source = "piano"
    else:
        audio_source = "separate"
    _invalidate_downstream(manifest, from_audio=True)
    _set_wizard(
        manifest,
        step=4,
        music_gain_db=wizard_get(_wizard(manifest), "musicGainDb", music_gain),
        audio_source=audio_source,
        ambient_audio_source=ambient_source,
        audio_approved=None,
        is_sample_run=test_mode or bool(wizard_get(_wizard(manifest), "isSampleRun")),
    )
    manifest.notes.append(note)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/gain")
def set_music_gain(run_id: str, body: MusicGainBody) -> dict[str, Any]:
    manifest = _load(run_id)
    prev = wizard_get(_wizard(manifest), "musicGainDb")
    _set_wizard(manifest, music_gain_db=body.music_gain_db)
    # Reflect gain on music option label data
    wizard = _wizard(manifest)
    opts = list(wizard_get(wizard, "audioOptions") or [])
    for opt in opts:
        if opt.get("kind") == "music":
            opt["gain_db"] = body.music_gain_db
    _set_wizard(manifest, audio_options=opts)
    if prev is not None and float(prev) != float(body.music_gain_db):
        # Mix changed → draft / final-loop approvals no longer valid
        _invalidate_downstream(manifest, from_audio=True)
        _set_wizard(manifest, audio_approved=None)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/clip-gain")
def set_clip_gain(run_id: str, body: ClipGainBody) -> dict[str, Any]:
    """Gesamtlautstärke der kombinierten Seedance-Tonspur (kein getrennter Regen/Kamin)."""
    manifest = _load(run_id)
    prev = wizard_get(_wizard(manifest), "clipGainDb")
    _set_wizard(manifest, clip_gain_db=body.clip_gain_db)
    wizard = _wizard(manifest)
    opts = list(wizard_get(wizard, "audioOptions") or [])
    for opt in opts:
        if opt.get("kind") == "clip" or opt.get("id") == "clip":
            opt["gain_db"] = body.clip_gain_db
    _set_wizard(manifest, audio_options=opts)
    if prev is not None and float(prev) != float(body.clip_gain_db):
        _invalidate_downstream(manifest, from_audio=True)
        _set_wizard(manifest, audio_approved=None)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/approve")
def approve_audio(run_id: str, body: ApproveBody) -> dict[str, Any]:
    """Reject is sync; approve+draft is an async job (poll GET /api/jobs/{id})."""
    manifest = _load(run_id)
    gain = body.music_gain_db
    if gain is None:
        gain = wizard_get(_wizard(manifest), "musicGainDb")
    if gain is not None:
        _set_wizard(manifest, music_gain_db=float(gain))
    if not body.approved:
        # Nein → Schritt bleibt offen (fast, sync)
        _set_wizard(manifest, audio_approved=False, step=4)
        save_manifest(manifest)
        return _run_payload(manifest)

    scene_selected = wizard_get(_wizard(manifest), "sceneSelected")
    saved_gain = wizard_get(_wizard(manifest), "musicGainDb")
    _set_wizard(manifest, audio_approved=True, step=4)
    save_manifest(manifest)

    if not scene_selected:
        return _run_payload(_load(run_id))

    return _spawn_run_job(
        "audio_approve_draft",
        run_id,
        lambda job_id: _approve_audio_draft_sync(
            run_id, scene_selected, saved_gain, job_id=job_id
        ),
    )


def _approve_audio_draft_sync(
    run_id: str,
    scene_selected: str,
    saved_gain: Any,
    job_id: str | None = None,
) -> dict[str, Any]:
    # Auto-render 30s draft after scene + audio are ready
    try:
        if job_id:
            _set_job_progress(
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
            _log_pipeline_step(
                job_id, "_ensure_loop", "running", "Loop prüfen"
            )
        manifest = _load(run_id)
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        run_dir = Path(manifest.run_dir)
        _ensure_loop(
            run_dir,
            manifest=manifest,
            theme=theme,
            allow_sample=bool(wizard_get(_wizard(manifest), "testMode")),
        )
        _log_pipeline_step(
            job_id, "_ensure_loop", "ok", "loop.mp4 bereit"
        )
        if job_id:
            _set_job_progress(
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
            _log_pipeline_step(
                job_id,
                "_extract_clip_audio_if_present",
                "running",
                "Clip-Tonspur extrahieren",
            )
        # Seedance tonspur must exist before assemble asset_gaps check.
        extracted = _extract_clip_audio_if_present(run_dir)
        if extracted:
            _log_pipeline_step(
                job_id,
                "_extract_clip_audio_if_present",
                "ok",
                "sfx_clip.wav geschrieben",
            )
        else:
            _log_pipeline_step(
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
            _set_job_progress(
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
            _log_pipeline_step(
                job_id, "build_draft_30s", "running", "30s-Draft assemblieren"
            )
        result = build_draft_30s(manifest, theme, music_gain_db=music_gain)
        manifest = load_manifest(Path(manifest.run_dir))
        draft = Path(manifest.run_dir) / "preview" / "draft_30s.mp4"
        if draft.exists():
            shutil.copy2(draft, Path(manifest.run_dir) / "preview" / "preview.mp4")
        _log_pipeline_step(
            job_id, "build_draft_30s", "ok", "draft_30s.mp4 fertig"
        )
        if job_id:
            _set_job_progress(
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
            _log_pipeline_step(
                job_id, "save_manifest", "running", "Draft-Metadaten schreiben"
            )
        _set_wizard(
            manifest,
            step=5,
            draft_result=result,
            draft_error=None,
            audio_approved=True,
            music_gain_db=music_gain,
            scene_selected=scene_selected,
        )
        save_manifest(manifest)
        _log_pipeline_step(
            job_id, "save_manifest", "ok", "audio freigegeben, Schritt 5"
        )
        if job_id:
            _set_job_progress(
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
        _log_pipeline_step(
            job_id,
            "_approve_audio_draft_sync",
            "error",
            str(exc),
        )
        manifest = _load(run_id)
        _set_wizard(
            manifest,
            audio_approved=True,
            draft_error=str(exc),
            music_gain_db=saved_gain,
            scene_selected=scene_selected,
        )
        save_manifest(manifest)
        raise HTTPException(
            500,
            f"Audio ok, 30s-Draft fehlgeschlagen: {exc}",
        ) from exc
    return _run_payload(_load(run_id))


def _ensure_loop(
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
            wizard_get(_wizard(manifest), "sceneSelected") or ""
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
            _ensure_thumbnail_after_clip(run_dir)
            return
    if allow_sample:
        bundled = ROOT / "web" / "public" / "media" / "preview.mp4"
        if bundled.exists():
            shutil.copy2(bundled, loop_path)
            _ensure_thumbnail_after_clip(run_dir)
            return
    raise FileNotFoundError(
        "Seedance-Videoloop fehlt (raw/loop.mp4). "
        "Meist MCP-Timeout oder Inbox ohne Result "
        "(meta/mcp_inbox/loop.request.json wartet auf loop.result.json) — "
        "kein reiner Codefehler. Unter „Verbindungen“ Higgsfield-MCP "
        "autorisieren, dann „Seedance-Clip erzeugen“ in Schritt 3; "
        "oder Testmodus für Sample-Loop nutzen."
    )


@app.post("/api/runs/{run_id}/draft")
def make_draft(run_id: str) -> dict[str, Any]:
    """Explicit 30s draft render (async job — poll GET /api/jobs/{id})."""
    # Fast validation before spawning
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    if not wizard_get(wizard, "sceneSelected"):
        raise HTTPException(400, "Bitte zuerst eine Szene wählen")
    if wizard_get(wizard, "audioApproved") is not True:
        raise HTTPException(400, "Bitte Audio zuerst mit Ja freigeben")
    return _spawn_run_job("draft", run_id, lambda: _make_draft_sync(run_id))


def _make_draft_sync(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    try:
        _ensure_loop(
            Path(manifest.run_dir),
            manifest=manifest,
            theme=theme,
            allow_sample=bool(wizard_get(wizard, "testMode")),
        )
        result = build_draft_30s(
            manifest,
            theme,
            music_gain_db=float(wizard["music_gain_db"])
            if wizard_get(wizard, "musicGainDb") is not None
            else None,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
    manifest = load_manifest(Path(manifest.run_dir))
    draft = Path(manifest.run_dir) / "preview" / "draft_30s.mp4"
    if draft.exists():
        shutil.copy2(draft, Path(manifest.run_dir) / "preview" / "preview.mp4")
    _set_wizard(manifest, step=5, draft_result=result)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/preview")
def make_preview(run_id: str) -> dict[str, Any]:
    """CLI-compatible preview → same as 30s draft."""
    return make_draft(run_id)


@app.post("/api/runs/{run_id}/preview/approve")
def approve_preview(run_id: str, body: ApproveBody) -> dict[str, Any]:
    manifest = _load(run_id)
    if not body.approved:
        _set_wizard(
            manifest,
            preview_approved=False,
            draft_approved=False,
            step=5,
        )
        clear_bindings_from(manifest, ["draft", "final_loop"])
        save_manifest(manifest)
        return _run_payload(manifest)
    run_dir = Path(manifest.run_dir)
    draft = run_dir / "preview" / "draft_30s.mp4"
    if not draft.exists():
        raise HTTPException(400, "Kein Draft zum Freigeben — zuerst rendern")
    qc_path = run_dir / "meta" / "qc_draft.json"
    if not qc_path.is_file():
        raise HTTPException(
            400,
            "Draft-QC fehlt — Draft erneut rendern, bevor freigeben.",
        )
    try:
        qc = json.loads(qc_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"Draft-QC unlesbar: {exc}") from exc
    if not bool(qc.get("ok_for_1080p", qc.get("passed"))):
        raise HTTPException(
            400,
            "Draft-QC nicht bestanden — Freigabe für 1080p verweigert.",
        )
    manifest.qc = {**(manifest.qc or {}), **qc, "approved_for_1080p": True}
    bind_approval(
        manifest,
        stage="draft",
        paths=draft_binding_paths(run_dir),
        extra={"kind": "preview_approve"},
    )
    clear_bindings_from(manifest, ["final_loop"])
    _set_wizard(
        manifest,
        preview_approved=True,
        draft_approved=True,
        loop_final_approved=None,
        step=6,
    )
    write_provenance_sidecar(manifest)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/final-loop")
def make_final_loop(run_id: str) -> dict[str, Any]:
    """1080p final-loop (async job — poll GET /api/jobs/{id})."""
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    if wizard_get(wizard, "previewApproved") is not True:
        raise HTTPException(400, "30s-Draft zuerst freigeben")
    _require_draft_qc_for_1080p(manifest)
    return _spawn_run_job("final_loop", run_id, lambda: _make_final_loop_sync(run_id))


def _make_final_loop_sync(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    # Re-check inside job (approval/QC could change between POST and worker)
    _require_draft_qc_for_1080p(manifest)
    wizard = _wizard(manifest)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    # Default: Higgsfield Seedance finalize-draft (1080p). FFmpeg-Upscale nur Opt-in.
    mode = wizard_get(wizard, "finalizeMode") or "higgsfield_same_draft"
    if mode not in ("higgsfield_same_draft", "local_ffmpeg_1080p"):
        mode = "higgsfield_same_draft"
    if not bool(wizard.get("allow_ffmpeg_upscale")):
        mode = "higgsfield_same_draft"
    try:
        _ensure_loop(
            Path(manifest.run_dir),
            manifest=manifest,
            theme=theme,
            allow_sample=bool(wizard_get(wizard, "testMode")),
        )
        result = build_final_loop(
            manifest,
            theme,
            music_gain_db=float(wizard["music_gain_db"])
            if wizard_get(wizard, "musicGainDb") is not None
            else None,
            finalize_mode=mode,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
    manifest = load_manifest(Path(manifest.run_dir))
    effective = str(result.get("finalize_mode") or mode)
    if not bool(wizard.get("allow_ffmpeg_upscale")):
        effective = "higgsfield_same_draft"
    _set_wizard(
        manifest,
        step=6,
        finalize_mode=effective,
        final_loop_result=result,
        loop_final_approved=None,
    )
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/final-loop/approve")
def approve_final_loop(run_id: str, body: ApproveBody) -> dict[str, Any]:
    manifest = _load(run_id)
    if not body.approved:
        _set_wizard(manifest, loop_final_approved=False, step=6)
        clear_bindings_from(manifest, ["final_loop"])
        save_manifest(manifest)
        return _run_payload(manifest)
    run_dir = Path(manifest.run_dir)
    final = run_dir / "preview" / "final_loop_1080p.mp4"
    if not final.exists():
        raise HTTPException(400, "Zuerst Final-Loop rendern")
    bind_approval(
        manifest,
        stage="final_loop",
        paths=final_loop_binding_paths(run_dir),
        extra={"kind": "final_loop_approve", "requires_recheck_after_1080p": True},
    )
    _set_wizard(manifest, loop_final_approved=True, step=6)
    write_provenance_sidecar(manifest)
    save_manifest(manifest)
    return _run_payload(manifest)


def _generate_higgsfield_sync(
    run_id: str, body: GenerateBody
) -> dict[str, Any]:
    """Sync Higgsfield worker body — MCP by default (no Open API USD)."""
    if not hf_configured():
        raise HTTPException(
            503,
            "Higgsfield nicht nutzbar (MCP-Pfad). Schritt bleibt offen.",
        )
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    try:
        hf_generate_assets(
            manifest,
            theme,
            force_scene=body.force_scene,
            force_loop=body.force_loop,
            finalize=body.finalize,
            prefer_http=False,
        )
    except HiggsfieldError as exc:
        msg = str(exc)
        code = 402 if "credit" in msg.lower() else 503
        raise HTTPException(
            code,
            f"{msg}. Kein Open-API-Fallback. Schritt bleibt offen.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
    if body.force_scene or body.force_loop:
        _invalidate_downstream(manifest, from_scene=True)
    _set_wizard(
        manifest,
        is_sample_run=False,
        test_mode=False,
        step=max(
            int(wizard_get(_wizard(manifest), "step", 1) or 1),
            step_floor("afterScenes"),
        ),
        higgsfield_transport=hf_last_transport(),
    )
    write_provenance_sidecar(manifest)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/generate")
def generate_higgsfield(run_id: str, body: GenerateBody | None = None) -> dict[str, Any]:
    """Backend-Worker as async job — MCP Plan-Credits, not Open API USD."""
    body = body or GenerateBody()
    if not hf_configured():
        raise HTTPException(
            503,
            "Higgsfield nicht nutzbar (MCP-Pfad). Schritt bleibt offen.",
        )
    _load(run_id)  # 404 if unknown
    return _spawn_run_job(
        "higgsfield_generate",
        run_id,
        lambda: _generate_higgsfield_sync(run_id, body),
    )


@app.post("/api/runs/{run_id}/thumbnails/generate")
def generate_thumbnails(run_id: str) -> dict[str, Any]:
    """
    Titelbild-Varianten aus dem Szenenbild (lokal per ffmpeg):
    warm / Kontrast / nah — ohne Text-Overlay, visuell unterschiedlich.
    """
    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    scene = raw / "scene_still.png"
    if not scene.exists():
        for cand in sorted(raw.glob("scene_option_*.png")):
            scene = cand
            break
    if not scene.exists():
        raise HTTPException(
            400,
            "Kein Szenenbild — zuerst Szene erzeugen oder hochladen.",
        )
    variants = [
        ("A · warm", "warm"),
        ("B · Kontrast", "contrast"),
        ("C · nah", "close"),
    ]
    thumbs: list[dict[str, Any]] = []
    for i, (label, preset) in enumerate(variants, start=1):
        dest = raw / f"thumb_variant_{i}.png"
        ffmpeg_ops.make_thumbnail_variant(scene, dest, preset=preset)
        try:
            bust = int(dest.stat().st_mtime)
        except OSError:
            bust = i
        thumbs.append(
            {
                "id": f"thumb-{i}",
                "label": label,
                "file": f"raw/thumb_variant_{i}.png",
                "url": _media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                "preset": preset,
                "cache_bust": bust,
                "is_sample": False,
            }
        )
    # Default select first until creator picks
    shutil.copy2(raw / "thumb_variant_1.png", raw / "thumbnail.png")
    out_thumb = run_dir / "out" / "thumbnail.png"
    out_thumb.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(raw / "thumb_variant_1.png", out_thumb)
    _set_wizard(
        manifest,
        thumbnail_options=thumbs,
        thumbnail_selected="thumb-1",
        step=max(
            int(wizard_get(_wizard(manifest), "step", 1) or 1),
            step_floor("afterThumbnails"),
        ),
    )
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/thumbnails/select")
def select_thumbnail(run_id: str, body: SelectBody) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    options = wizard_get(wizard, "thumbnailOptions") or []
    match = next((o for o in options if o.get("id") == body.option_id), None)
    if not match:
        raise HTTPException(400, "Unknown thumbnail option")
    run_dir = Path(manifest.run_dir)
    src = run_dir / match["file"]
    if not src.exists():
        raise HTTPException(400, "Thumbnail file missing")
    shutil.copy2(src, run_dir / "raw" / "thumbnail.png")
    out_thumb = run_dir / "out" / "thumbnail.png"
    out_thumb.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, out_thumb)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    # Title/description from chosen topic (theme template)
    manifest.title = theme.title_de
    manifest.description = theme.description_de
    write_package_copy(manifest, theme)
    _set_wizard(manifest, thumbnail_selected=body.option_id, step=7)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/assets/upload")
async def upload_run_asset(
    run_id: str,
    kind: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """
    Eigene Daten nutzen: Szene / Loop / Musik / Thumbnail / SFX in den Run legen.
    kind: scene | loop | music | thumbnail | sfx
    """
    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    kind_norm = (kind or "").strip().lower()
    targets = {
        "scene": ("scene_still.png", {".png", ".jpg", ".jpeg", ".webp"}),
        "loop": ("loop.mp4", {".mp4", ".mov", ".webm"}),
        "music": ("music_bed.wav", {".wav", ".mp3", ".m4a", ".aac", ".flac"}),
        "thumbnail": ("thumbnail.png", {".png", ".jpg", ".jpeg", ".webp"}),
        "sfx": ("sfx_clip.wav", {".wav", ".mp3", ".m4a"}),
    }
    if kind_norm not in targets:
        raise HTTPException(
            400,
            "kind muss scene, loop, music, thumbnail oder sfx sein",
        )
    dest_name, allowed = targets[kind_norm]
    suffix = Path(file.filename or dest_name).suffix.lower() or Path(dest_name).suffix
    if suffix not in allowed:
        raise HTTPException(
            400,
            f"Dateityp {suffix or '(ohne)'} nicht erlaubt für {kind_norm}",
        )
    # Keep canonical names so discover_assets finds them
    if kind_norm == "music" and suffix != ".wav":
        dest_name = f"music_bed{suffix}"
    if kind_norm == "sfx" and suffix != ".wav":
        dest_name = f"sfx_clip{suffix}"
    if kind_norm == "loop" and suffix != ".mp4":
        dest_name = f"loop{suffix}"
    dest = raw / dest_name
    data = await file.read()
    if not data:
        raise HTTPException(400, "Leere Datei")
    dest.write_bytes(data)
    if kind_norm == "thumbnail":
        out_thumb = run_dir / "out" / "thumbnail.png"
        out_thumb.parent.mkdir(parents=True, exist_ok=True)
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            shutil.copy2(dest, raw / "thumbnail.png")
            shutil.copy2(dest, out_thumb)
            dest = raw / "thumbnail.png"
    if kind_norm == "scene":
        # Also seed option-1 so step 3 shows something
        opt = raw / "scene_option_1.png"
        if dest.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            shutil.copy2(dest, opt)
            if dest.name != "scene_still.png":
                shutil.copy2(dest, raw / "scene_still.png")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    _seed_options(manifest, theme)
    notes = list(manifest.notes or [])
    notes.append(f"upload:{kind_norm}:{dest.name}")
    manifest.notes = notes[-40:]
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/export/allow-sample")
def allow_sample_export(run_id: str, body: ApproveBody) -> dict[str, Any]:
    """Explicit opt-in to export when the run still uses sample/demo assets."""
    manifest = _load(run_id)
    _set_wizard(manifest, allow_sample_export=bool(body.approved))
    save_manifest(manifest)
    return _run_payload(manifest)


def _full_worker(run_id: str, job_id: str, minutes: int) -> None:
    with _JOBS_LOCK:
        JOBS[job_id]["status"] = "running"
        JOBS[job_id]["started_at"] = _now()
    _persist_job(job_id)
    try:
        manifest = load_manifest(ROOT / "runs" / run_id)
        base_pct, base_label = _pipeline_base_progress(manifest)
        _set_job_progress(job_id, max(base_pct, 60), step=base_label)

        def on_progress(percent: int, step: str) -> None:
            # Keep pipeline gates as floor; map build_full 0–100 into 60–99
            mapped = 60 + int(round(max(0, min(100, percent)) * 0.39))
            _set_job_progress(
                job_id, mapped, step=_concrete_full_progress_step(step)
            )

        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        _set_job_progress(
            job_id,
            65,
            step=_concrete_full_progress_step(
                "Final-Mix — Audio-Bett (ffmpeg mix_ambient_audio)"
            ),
        )
        result = build_full(
            manifest, theme, minutes=minutes, on_progress=on_progress
        )
        _set_job_progress(job_id, 100, step="POST …/full · ok — Langvideo fertig")
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "completed"
            JOBS[job_id]["result"] = result
            JOBS[job_id]["progress"] = 100.0
            JOBS[job_id]["progress_percent"] = 100.0
            JOBS[job_id]["progress_sections"] = _default_progress_sections(
                "completed", overall=100.0
            )
            JOBS[job_id]["progress_step"] = "POST …/full · ok — Langvideo fertig"
        manifest = load_manifest(ROOT / "runs" / run_id)
        # Ensure package copy (title/description from topic) after full
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        manifest.title = manifest.title or theme.title_de
        manifest.description = manifest.description or theme.description_de
        write_package_copy(manifest, theme)
        _set_wizard(manifest, step=7, full_job_id=job_id)
        save_manifest(manifest)
    except Exception as exc:  # noqa: BLE001
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "failed"
            JOBS[job_id]["error"] = _redact_error(str(exc))
            if JOBS[job_id].get("progress") is None:
                JOBS[job_id]["progress"] = JOBS[job_id].get("progress_percent") or 0
    with _JOBS_LOCK:
        JOBS[job_id]["finished_at"] = _now()
    _persist_job(job_id)


@app.post("/api/runs/{run_id}/full")
def make_full(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    if wizard_get(wizard, "previewApproved") is not True:
        raise HTTPException(400, "Vorschau zuerst freigeben")
    if wizard_get(wizard, "loopFinalApproved") is not True:
        raise HTTPException(
            400,
            "Final-Loop (1080p) zuerst prüfen und freigeben — erst dann Langvideo",
        )
    run_dir = Path(manifest.run_dir)
    # Must use the same path keys as bind_approval (draft / final_loop)
    ok_d, reasons_d = binding_still_valid(
        manifest,
        "draft",
        paths=draft_binding_paths(run_dir),
        music_gain_db=wizard_get(wizard, "musicGainDb"),
        clip_gain_db=wizard_get(wizard, "clipGainDb"),
    )
    ok_f, reasons_f = binding_still_valid(
        manifest,
        "final_loop",
        paths=final_loop_binding_paths(run_dir),
        music_gain_db=wizard_get(wizard, "musicGainDb"),
        clip_gain_db=wizard_get(wizard, "clipGainDb"),
    )
    if not ok_d or not ok_f:
        raise HTTPException(
            409,
            "Freigabe passt nicht mehr zum Stand: "
            + "; ".join(reasons_d + reasons_f),
        )
    minutes = manifest.duration_minutes or FULL_MINUTES_DEFAULT
    job_id = str(uuid.uuid4())
    base_pct, base_label = _pipeline_base_progress(manifest)
    base_pct_f = _clamp_progress_pct(base_pct)
    with _JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": "full",
            "status": "queued",
            "minutes": minutes,
            "created_at": _now(),
            "progress": base_pct_f,
            "progress_percent": base_pct_f,
            "progress_sections": _default_progress_sections(
                "queued", overall=base_pct_f
            ),
            "progress_step": base_label,
            "step": base_label,
        }
        job_view = dict(JOBS[job_id])
    _persist_job(job_id)
    _set_wizard(manifest, full_job_id=job_id, step=6)
    save_manifest(manifest)
    thread = threading.Thread(
        target=_full_worker, args=(run_id, job_id, minutes), daemon=True
    )
    thread.start()
    return {"job": job_view, "run": _run_payload(manifest)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        job = JOBS.get(job_id)
        out = dict(job) if job else None
    if out is None:
        # Survive API restarts when Postgres holds the job row
        out = loop_db.get_job(job_id)
        if out:
            with _JOBS_LOCK:
                JOBS.setdefault(job_id, dict(out))
    if not out:
        raise HTTPException(404, "Job not found")
    if isinstance(out.get("error"), str):
        out["error"] = _redact_error(out["error"])

    # Coarse fallback percent when workers did not write progress yet
    status = str(out.get("status") or "")
    kind = str(out.get("kind") or "")
    pct = out.get("progress_percent")
    if pct is None:
        pct = out.get("progress")
    if pct is None:
        kind_pct, kind_step = _job_kind_steps(kind, status)
        if status == "failed":
            pct = _clamp_progress_pct(out.get("progress") or 0)
            step = out.get("progress_step") or out.get("step") or kind_step
        else:
            pct = kind_pct
            step = out.get("progress_step") or out.get("step") or kind_step
        out["progress"] = pct
        out["progress_percent"] = pct
        out["progress_step"] = step
    else:
        pct = _clamp_progress_pct(pct)
        out["progress"] = pct
        out["progress_percent"] = pct
        if not out.get("progress_step"):
            _, kind_step = _job_kind_steps(kind, status)
            out["progress_step"] = out.get("step") or kind_step or status

    if not isinstance(out.get("progress_sections"), dict):
        out["progress_sections"] = _default_progress_sections(
            status, overall=out.get("progress_percent")
        )
    else:
        out["progress_sections"] = _normalize_progress_sections(
            out.get("progress_sections")
        )

    # For Langvideo: blend in pipeline gates from the run when progress is low
    if out.get("kind") == "full" and out.get("run_id") and status in {
        "queued",
        "running",
    }:
        try:
            manifest = _load(str(out["run_id"]))
            base_pct, base_label = _pipeline_base_progress(manifest)
            if float(out.get("progress_percent") or 0) < float(base_pct):
                out["progress"] = _clamp_progress_pct(base_pct)
                out["progress_percent"] = _clamp_progress_pct(base_pct)
                out["progress_step"] = base_label
                out["progress_sections"] = _default_progress_sections(
                    status, overall=out["progress_percent"]
                )
        except Exception:  # noqa: BLE001
            pass

    # Refresh wall-clock ETA on every poll so Restzeit keeps moving.
    if status in {"queued", "running"}:
        _apply_eta_to_job(out)
    elif status == "completed":
        out["eta_seconds"] = 0.0
        if out.get("elapsed_seconds") is None:
            eta = _compute_job_eta(
                started_at=out.get("started_at") or out.get("created_at"),
                percent=100,
            )
            out["elapsed_seconds"] = eta["elapsed_seconds"]
            out["eta_total_seconds"] = eta["eta_total_seconds"]
    return out


@app.get("/api/runs/{run_id}/output")
def get_output(run_id: str, allow_sample: bool = False) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    is_sample = bool(wizard_get(wizard, "isSampleRun"))
    allowed = bool(wizard_get(wizard, "allowSampleExport")) or allow_sample
    if is_sample and not allowed:
        raise HTTPException(
            403,
            "Beispieldaten-Run: Export nur nach bewusster Freigabe "
            "(POST /export/allow-sample oder allow_sample=1).",
        )
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    # Ensure title/description from topic exist even before full render
    if not manifest.title:
        manifest.title = theme.title_de
    if not manifest.description:
        manifest.description = theme.description_de
    write_package_copy(manifest, theme)
    # Default thumbnail from scene if none selected yet
    out = Path(manifest.run_dir) / "out"
    out.mkdir(parents=True, exist_ok=True)
    thumb_out = out / "thumbnail.png"
    if not thumb_out.exists():
        scene = Path(manifest.run_dir) / "raw" / "scene_still.png"
        raw_thumb = Path(manifest.run_dir) / "raw" / "thumbnail.png"
        src = raw_thumb if raw_thumb.exists() else scene
        if src.exists():
            shutil.copy2(src, thumb_out)
    files = []
    if out.exists():
        for p in sorted(out.iterdir()):
            if p.is_file():
                files.append(
                    {
                        "name": p.name,
                        "size": p.stat().st_size,
                        "url": _media_url(run_id, f"out/{p.name}"),
                        "is_sample": is_sample,
                    }
                )
    title = ""
    description = ""
    if (out / "title.txt").exists():
        title = (out / "title.txt").read_text(encoding="utf-8")
    if (out / "description.txt").exists():
        description = (out / "description.txt").read_text(encoding="utf-8")
    _set_wizard(manifest, step=7)
    save_manifest(manifest)
    note = (
        "Kein automatischer Upload. Unten die fertigen Dateien herunterladen — "
        "YouTube/Studio o. Ä. machst du selbst."
    )
    if is_sample:
        note = (
            "BEISPIELDATEN — bewusst als Testlauf exportiert. "
            + note
        )
    return {
        "run_id": run_id,
        "title": title,
        "description": description,
        "files": files,
        "published": False,
        "is_sample": is_sample,
        "thumbnail_options": wizard_get(wizard, "thumbnailOptions") or [],
        "thumbnail_selected": wizard_get(wizard, "thumbnailSelected"),
        "note": note,
    }


@app.get("/api/youtube/oauth/status")
def youtube_oauth_status() -> dict[str, Any]:
    from .youtube_upload import SETUP_HELP, oauth_status

    status = oauth_status()
    if not status.get("configured"):
        status["setup_help"] = SETUP_HELP
    return status


@app.post("/api/youtube/oauth/start")
@app.get("/api/youtube/oauth/start")
def youtube_oauth_start() -> dict[str, Any]:
    from .youtube_upload import SETUP_HELP, build_auth_url, oauth_configured

    if not oauth_configured():
        return {
            "ok": False,
            "auth_url": None,
            "error": "OAuth-Client fehlt",
            "setup_help": SETUP_HELP,
        }
    return build_auth_url()


@app.get("/api/youtube/oauth/callback")
def youtube_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    from .youtube_upload import exchange_code

    if error:
        body = (
            "<h1>YouTube-Autorisierung abgebrochen</h1>"
            f"<p>{error}</p>"
            "<p>Fenster schließen und in Loop erneut versuchen.</p>"
        )
        return HTMLResponse(body, status_code=400)
    if not code:
        return HTMLResponse("<h1>Kein code</h1>", status_code=400)
    result = exchange_code(code, state)
    if not result.get("ok"):
        msg = result.get("error") or "Unbekannter Fehler"
        help_txt = result.get("setup_help") or ""
        return HTMLResponse(
            f"<h1>Autorisierung fehlgeschlagen</h1><pre>{msg}\n\n{help_txt}</pre>",
            status_code=400,
        )
    # Close popup / send user back to the Vite UI
    html = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>YouTube verbunden</title></head>
<body style="font-family:system-ui;background:#111;color:#eee;padding:2rem">
  <h1>YouTube verbunden</h1>
  <p>Du kannst dieses Fenster schließen und in Loop auf
  „Auf YouTube veröffentlichen“ klicken.</p>
  <script>
    try { if (window.opener) window.opener.postMessage({type:'loop-youtube-oauth', ok:true}, '*'); } catch (e) {}
    setTimeout(function(){ window.location.href = 'http://127.0.0.1:4317/?youtube_oauth=ok'; }, 800);
  </script>
</body></html>"""
    return HTMLResponse(html)


@app.post("/api/youtube/oauth/disconnect")
def youtube_oauth_disconnect() -> dict[str, Any]:
    from .youtube_upload import clear_tokens, oauth_status

    clear_tokens()
    return {"ok": True, "status": oauth_status()}


# ── Higgsfield MCP OAuth (Plan-Credits bearer for direct MCP HTTP) ───────────


@app.get("/api/higgsfield/oauth/status")
def higgsfield_oauth_status() -> dict[str, Any]:
    from .higgsfield_mcp_oauth import oauth_status

    return oauth_status()


@app.post("/api/higgsfield/oauth/start")
@app.get("/api/higgsfield/oauth/start")
def higgsfield_oauth_start() -> dict[str, Any]:
    """Start MCP OAuth (dynamic client registration + PKCE). Open auth_url in browser."""
    from .higgsfield_mcp_oauth import build_auth_url

    return build_auth_url()


@app.get("/api/higgsfield/oauth/callback")
def higgsfield_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    from .higgsfield_mcp_oauth import exchange_code

    if error:
        body = (
            "<h1>Higgsfield-MCP-Autorisierung abgebrochen</h1>"
            f"<p>{error}</p>"
            "<p>Fenster schließen und erneut POST /api/higgsfield/oauth/start.</p>"
        )
        return HTMLResponse(body, status_code=400)
    if not code:
        return HTMLResponse("<h1>Kein code</h1>", status_code=400)
    result = exchange_code(code, state)
    if not result.get("ok"):
        msg = result.get("error") or "Unbekannter Fehler"
        return HTMLResponse(
            f"<h1>Autorisierung fehlgeschlagen</h1><pre>{msg}</pre>",
            status_code=400,
        )
    html = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>Higgsfield MCP verbunden</title></head>
<body style="font-family:system-ui;background:#111;color:#eee;padding:2rem">
  <h1>Higgsfield MCP verbunden</h1>
  <p>Access-Token liegt als <code>HIGGSFIELD_MCP_BEARER</code> in der Env
  und unter <code>cache/higgsfield_mcp_oauth/tokens.json</code>.</p>
  <p>Dieses Fenster schließen — die Pipeline nutzt den Token in
  <code>_invoke_mcp</code> automatisch.</p>
  <script>
    try { if (window.opener) window.opener.postMessage({type:'loop-higgsfield-mcp-oauth', ok:true}, '*'); } catch (e) {}
    setTimeout(function(){ window.location.href = 'http://127.0.0.1:4317/?higgsfield_oauth=ok'; }, 800);
  </script>
</body></html>"""
    return HTMLResponse(html)


@app.post("/api/higgsfield/oauth/refresh")
def higgsfield_oauth_refresh() -> dict[str, Any]:
    from .higgsfield_mcp_oauth import oauth_status, refresh_access_token

    result = refresh_access_token()
    return {**result, "status": oauth_status()}


@app.post("/api/higgsfield/oauth/disconnect")
def higgsfield_oauth_disconnect() -> dict[str, Any]:
    from .higgsfield_mcp_oauth import clear_tokens, oauth_status

    clear_tokens()
    return {"ok": True, "status": oauth_status()}


@app.get("/api/runs/{run_id}/youtube/prepare")
def youtube_prepare(
    run_id: str, allow_low_quality: bool = False
) -> dict[str, Any]:
    """Preview what would be uploaded: video quality, metadata, thumbnail, warnings."""
    from .youtube_upload import prepare_publish_package

    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    write_package_copy(manifest, theme)
    run_dir = Path(manifest.run_dir)
    pkg = prepare_publish_package(
        run_dir,
        title=manifest.title or "",
        description=manifest.description or "",
        tags=list(theme.tags or []),
        allow_low_quality=allow_low_quality,
        topic=manifest.topic or theme.title_de or "",
        duration_minutes=manifest.duration_minutes,
    )
    if pkg.get("thumbnail_rel"):
        pkg["thumbnail_url"] = _media_url(run_id, pkg["thumbnail_rel"])
    if pkg.get("video_rel"):
        pkg["video_url"] = _media_url(run_id, pkg["video_rel"])
    for c in pkg.get("candidates") or []:
        rel = c.get("rel")
        if rel:
            c["url"] = _media_url(run_id, rel)
    pkg["run_id"] = run_id
    loop_db.upsert_upload_package(
        run_id,
        title=str(pkg.get("title") or ""),
        description=str(pkg.get("description") or ""),
        tags=list(pkg.get("tags") or []),
        midroll_seconds=0,
        privacy_status=str(pkg.get("privacy_status_default") or "private"),
        video_rel=pkg.get("video_rel"),
        thumbnail_rel=pkg.get("thumbnail_rel"),
        warnings=list(pkg.get("warnings") or []),
    )
    return pkg


@app.post("/api/runs/{run_id}/youtube/publish")
def youtube_publish(
    run_id: str, body: YouTubePublishBody | None = None
) -> dict[str, Any]:
    """
    Upload via PublishPort → YouTube adapter (resumable videos.insert).
    Requires OAuth + explicit UI Freigabe (confirmed=true). Never auto-publishes.
    Default privacy: private. Draft only with allow_low_quality.
    """
    from .publish import CanonicalPublishPackage, get_publish_port
    from .publish.youtube_metadata import autofix_youtube_metadata
    from .youtube_upload import (
        SETUP_HELP,
        clean_youtube_description,
        has_refresh_token,
        oauth_configured,
        resolve_publish_video,
        resolve_thumbnail,
    )

    body = body or YouTubePublishBody()
    if not body.confirmed:
        raise HTTPException(
            400,
            "Explizite Freigabe fehlt — in der UI zuerst „Ja“ zum Upload bestätigen.",
        )
    if not oauth_configured():
        raise HTTPException(
            503,
            "YouTube-OAuth nicht konfiguriert. "
            + SETUP_HELP.replace("\n", " "),
        )
    if not has_refresh_token():
        raise HTTPException(
            401,
            "Google-Konto noch nicht verbunden — zuerst „Mit YouTube verbinden“.",
        )

    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    wizard = _wizard(manifest)
    if not wizard_get(wizard, "youtubePublishApproved"):
        raise HTTPException(
            400,
            "Upload-Freigabe nicht gesetzt — Ja/Nein in Schritt 7 bestätigen.",
        )

    try:
        video_path, video_meta = resolve_publish_video(
            run_dir, allow_low_quality=bool(body.allow_low_quality)
        )
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc)) from exc

    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    write_package_copy(manifest, theme)
    out = run_dir / "out"
    title = (body.title or "").strip()
    description = (body.description or "").strip()
    if not title and (out / "title.txt").exists():
        title = (out / "title.txt").read_text(encoding="utf-8").strip()
    if not description and (out / "description.txt").exists():
        description = (out / "description.txt").read_text(encoding="utf-8")
    if not title:
        title = manifest.title or manifest.topic or "Loop Video"
    if not description:
        description = manifest.description or ""
    description = clean_youtube_description(description)

    if body.tags is not None:
        tags = [t.strip() for t in body.tags if t and str(t).strip()][:15]
    else:
        tags = list(theme.tags or [])[:15]
        if (out / "tags.txt").exists() and not tags:
            tags = [
                ln.strip()
                for ln in (out / "tags.txt").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ][:15]

    fixed = autofix_youtube_metadata(
        title=title,
        description=description,
        tags=tags,
        topic=manifest.topic or theme.title_de or "",
        duration_minutes=manifest.duration_minutes,
    )
    title = str(fixed["title"])
    description = clean_youtube_description(str(fixed["description"]))
    tags = list(fixed["tags"])[:15]

    thumb = resolve_thumbnail(run_dir)
    privacy = body.privacy_status or "private"
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"
    category_id = body.category_id or "10"
    package_id = f"pkg_yt_{run_id}"
    idempotency_key = f"youtube:{run_id}:{video_meta.get('rel') or video_path.name}"

    pkg = CanonicalPublishPackage(
        id=package_id,
        target="youtube",
        title=title,
        description=description,
        tags=tags,
        video_path=str(video_path),
        thumbnail_path=str(thumb) if thumb else None,
        privacy_status=privacy,
        category_id=category_id,
        allow_low_quality=bool(body.allow_low_quality),
        idempotency_key=idempotency_key,
        run_id=run_id,
        status="queued",
        confirmed=True,
        existing_video_id=wizard_get(wizard, "youtubeVideoId"),
        existing_url=wizard_get(wizard, "youtubeUrl"),
        meta={
            "run_dir": str(run_dir),
            "quality": video_meta.get("quality"),
            "video_rel": video_meta.get("rel"),
        },
    )

    loop_db.upsert_upload_package(
        run_id,
        title=title,
        description=description,
        tags=tags,
        midroll_seconds=0,
        privacy_status=privacy,
        video_rel=video_meta.get("rel"),
        thumbnail_rel=(
            str(thumb.resolve().relative_to(run_dir.resolve())) if thumb else None
        ),
        publish_status="queued",
        publish_target="youtube",
        publish_package_id=package_id,
        idempotency_key=idempotency_key,
    )

    def work() -> dict[str, Any]:
        port = get_publish_port()
        loop_db.upsert_upload_package(
            run_id,
            title=title,
            description=description,
            tags=tags,
            privacy_status=privacy,
            publish_status="publishing",
            publish_target="youtube",
            publish_package_id=package_id,
            idempotency_key=idempotency_key,
        )
        pub = port.publish(pkg)
        raw = (pub.platform_refs.raw if pub.platform_refs else None) or {}
        result: dict[str, Any] = {
            "ok": pub.ok,
            "video_id": pub.platform_refs.external_id if pub.platform_refs else None,
            "url": pub.platform_refs.url if pub.platform_refs else None,
            "studio_url": (
                pub.platform_refs.studio_url if pub.platform_refs else None
            ),
            "privacy_status": raw.get("privacy_status") or privacy,
            "title": raw.get("title") or title,
            "description": raw.get("description") or description,
            "tags": raw.get("tags") or tags,
            "thumbnail_set": (
                pub.platform_refs.thumbnail_set if pub.platform_refs else None
            ),
            "thumbnail_error": raw.get("thumbnail_error"),
            "quality": raw.get("quality") or video_meta.get("quality"),
            "file_name": raw.get("file_name"),
            "source_quality": video_meta.get("quality"),
            "publish": pub.to_dict(),
            "warnings": list(pub.warnings),
        }
        m = _load(run_id)
        if pub.ok:
            _set_wizard(
                m,
                youtube_publish=result,
                youtube_video_id=result.get("video_id"),
                youtube_url=result.get("url"),
            )
            note = (
                f"YouTube upload: {result.get('url')} "
                f"({result.get('privacy_status')}, {result.get('quality')})"
            )
            if result.get("thumbnail_set") is False:
                note += (
                    f" · Thumbnail fehlgeschlagen: {result.get('thumbnail_error')}"
                )
            m.notes.append(note)
            save_manifest(m)
            loop_db.upsert_upload_package(
                run_id,
                title=title,
                description=description,
                tags=tags,
                midroll_seconds=0,
                privacy_status=privacy,
                video_rel=video_meta.get("rel"),
                thumbnail_rel=(
                    str(thumb.resolve().relative_to(run_dir.resolve()))
                    if thumb
                    else None
                ),
                youtube_video_id=result.get("video_id"),
                youtube_url=result.get("url"),
                privacy_applied=result.get("privacy_status") or privacy,
                uploaded_at=_now(),
                publish_status="published",
                publish_target="youtube",
                publish_package_id=package_id,
                publish_error=None,
                idempotency_key=idempotency_key,
            )
            return {"run": _run_payload(m), "youtube": result}

        err = pub.error.to_dict() if pub.error else {
            "code": "INTERNAL",
            "message": "Publish fehlgeschlagen",
        }
        loop_db.upsert_upload_package(
            run_id,
            title=title,
            description=description,
            tags=tags,
            privacy_status=privacy,
            publish_status="failed",
            publish_target="youtube",
            publish_package_id=package_id,
            publish_error=err,
            idempotency_key=idempotency_key,
        )
        raise RuntimeError(err.get("message") or "YouTube-Publish fehlgeschlagen")

    job_id = str(uuid.uuid4())
    with _JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": "youtube_publish",
            "status": "queued",
            "created_at": _now(),
            "video": video_meta.get("name"),
            "quality": video_meta.get("quality"),
        }
    _persist_job(job_id)

    def runner() -> None:
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = _now()
        _persist_job(job_id)
        try:
            payload = work()
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = payload
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = _redact_error(str(exc))
        with _JOBS_LOCK:
            JOBS[job_id]["finished_at"] = _now()
        _persist_job(job_id)

    threading.Thread(target=runner, daemon=True).start()
    with _JOBS_LOCK:
        job_view = dict(JOBS[job_id])
    return {
        "job": job_view,
        "run": _run_payload(manifest),
        "preview": {
            "title": title,
            "file": video_meta.get("name"),
            "quality": video_meta.get("quality"),
        },
    }


@app.post("/api/runs/{run_id}/youtube/approve")
def youtube_approve_publish(
    run_id: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Ja/Nein Freigabe for YouTube upload (no network upload here)."""
    body = body or {}
    approved = bool(body.get("approved"))
    manifest = _load(run_id)
    _set_wizard(
        manifest,
        youtube_publish_approved=approved,
        youtube_publish_approved_at=_now() if approved else None,
    )
    save_manifest(manifest)
    loop_db.upsert_upload_package(
        run_id,
        publish_status="validated" if approved else "draft",
        publish_target="youtube",
    )
    loop_db.upsert_publish_target(
        run_id,
        "youtube",
        approved=approved,
        publish_status="validated" if approved else "draft",
    )
    return _run_payload(manifest)


def _platform_config_status() -> dict[str, Any]:
    from .publish.instagram import ig_configured
    from .publish.shopify import shopify_configured
    from .publish.spotify import spotify_publish_configured
    from .youtube_upload import has_refresh_token, oauth_configured

    return {
        "youtube": {
            "configured": oauth_configured(),
            "authorized": has_refresh_token(),
        },
        "instagram": {"configured": ig_configured(), "authorized": ig_configured()},
        "spotify": {
            "configured": spotify_publish_configured(),
            "authorized": spotify_publish_configured(),
        },
        "shopify_media": {
            "configured": shopify_configured(),
            "authorized": shopify_configured(),
        },
    }


@app.get("/api/runs/{run_id}/publish/status")
def publish_status(run_id: str) -> dict[str, Any]:
    """Per-platform publish status for step 7 UI."""
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    rows = {r["target"]: r for r in loop_db.list_publish_targets(run_id)}
    # Mirror YouTube wizard flags into the map if DB row missing
    if "youtube" not in rows and wizard_get(wizard, "youtubePublishApproved"):
        rows["youtube"] = {
            "target": "youtube",
            "approved": True,
            "publish_status": (
                "published" if wizard_get(wizard, "youtubeVideoId") else "validated"
            ),
            "external_id": wizard_get(wizard, "youtubeVideoId"),
            "external_url": wizard_get(wizard, "youtubeUrl"),
        }
    platforms = []
    cfg = _platform_config_status()
    for target in ("youtube", "instagram", "spotify", "shopify_media"):
        row = rows.get(target) or {}
        platforms.append(
            {
                "target": target,
                "label": {
                    "youtube": "YouTube",
                    "instagram": "Instagram",
                    "spotify": "Spotify",
                    "shopify_media": "Shopify",
                }[target],
                "approved": bool(row.get("approved")),
                "publish_status": row.get("publish_status") or "draft",
                "external_id": row.get("external_id"),
                "external_url": row.get("external_url"),
                "error": row.get("error_json"),
                "configured": bool((cfg.get(target) or {}).get("configured")),
                "authorized": bool((cfg.get(target) or {}).get("authorized")),
            }
        )
    return {"run_id": run_id, "platforms": platforms, "config": cfg}


@app.post("/api/runs/{run_id}/publish/{target}/approve")
def publish_approve_platform(
    run_id: str, target: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Ja/Nein Freigabe for a non-YouTube platform (or youtube via same shape)."""
    if target not in ("youtube", *_PLATFORM_TARGETS):
        raise HTTPException(400, f"Unbekanntes Target: {target}")
    body = body or {}
    approved = bool(body.get("approved"))
    manifest = _load(run_id)
    if target == "youtube":
        _set_wizard(
            manifest,
            youtube_publish_approved=approved,
            youtube_publish_approved_at=_now() if approved else None,
        )
        save_manifest(manifest)
    else:
        key = f"{target}_publish_approved".replace("shopify_media", "shopify")
        _set_wizard(manifest, **{key: approved})
        save_manifest(manifest)
    loop_db.upsert_publish_target(
        run_id,
        target,
        approved=approved,
        publish_status="validated" if approved else "draft",
        clear_error=True,
    )
    return publish_status(run_id)


@app.post("/api/runs/{run_id}/publish/{target}")
def publish_platform(
    run_id: str, target: str, body: PlatformPublishBody | None = None
) -> dict[str, Any]:
    """
    Publish via PublishPort for instagram / spotify / shopify_media.
    Requires prior Ja-Freigabe + confirmed=true. YouTube stays on /youtube/publish.
    """
    if target not in _PLATFORM_TARGETS:
        raise HTTPException(
            400,
            "Nur instagram|spotify|shopify_media — YouTube weiter über /youtube/publish",
        )
    body = body or PlatformPublishBody()
    if not body.confirmed:
        raise HTTPException(400, "confirmed=true erforderlich (UI-Freigabe).")

    from .publish import CanonicalPublishPackage, get_publish_port
    from .publish.assets import resolve_publish_audio
    from .upload_defaults import format_instagram_caption
    from .youtube_upload import (
        clean_youtube_description,
        resolve_publish_video,
        resolve_thumbnail,
    )

    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    rows = {r["target"]: r for r in loop_db.list_publish_targets(run_id)}
    row = rows.get(target) or {}
    if not row.get("approved"):
        raise HTTPException(
            400, f"Freigabe fehlt für {target} — zuerst Ja in Schritt 7."
        )

    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    write_package_copy(manifest, theme)
    out = run_dir / "out"
    title = (body.title or "").strip()
    description = (body.description or "").strip()
    if not title and (out / "title.txt").exists():
        title = (out / "title.txt").read_text(encoding="utf-8").strip()
    if not description and (out / "description.txt").exists():
        description = (out / "description.txt").read_text(encoding="utf-8")
    if not title:
        title = manifest.title or manifest.topic or "Loop"
    if not description:
        description = manifest.description or ""
    description = clean_youtube_description(description)
    tags = body.tags
    if tags is None:
        tags = list(theme.tags or [])[:15]

    video_path: Path | None = None
    video_meta: dict[str, Any] = {}
    audio_path: Path | None = None
    try:
        if target in ("instagram", "shopify_media"):
            video_path, video_meta = resolve_publish_video(
                run_dir, allow_low_quality=bool(body.allow_low_quality)
            )
        if target == "spotify":
            audio_path = resolve_publish_audio(run_dir)
            if audio_path is None:
                raise FileNotFoundError(
                    "Keine Audio-Datei im Render-Ordner (music_bed.wav)."
                )
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc)) from exc

    thumb = resolve_thumbnail(run_dir)
    package_id = f"pkg_{target}_{run_id}"
    idem = f"{target}:{run_id}:{(video_meta.get('rel') if video_meta else None) or (audio_path.name if audio_path else 'x')}"
    caption = (body.caption or "").strip()
    if target == "instagram" and not caption:
        caption = format_instagram_caption(
            topic=manifest.topic or title, base_description=description
        )

    pkg = CanonicalPublishPackage(
        id=package_id,
        target=target,  # type: ignore[arg-type]
        title=title,
        description=description,
        tags=list(tags or []),
        video_path=str(video_path) if video_path else "",
        audio_path=str(audio_path) if audio_path else None,
        thumbnail_path=str(thumb) if thumb else None,
        caption=caption or None,
        allow_low_quality=bool(body.allow_low_quality),
        idempotency_key=idem,
        run_id=run_id,
        status="queued",
        confirmed=True,
        existing_video_id=row.get("external_id"),
        existing_url=row.get("external_url"),
        meta={
            "run_dir": str(run_dir),
            "topic": manifest.topic,
            "quality": video_meta.get("quality"),
        },
    )

    loop_db.upsert_publish_target(
        run_id,
        target,
        approved=True,
        publish_status="queued",
        package_id=package_id,
        idempotency_key=idem,
        clear_error=True,
    )

    def work() -> dict[str, Any]:
        loop_db.upsert_publish_target(
            run_id, target, publish_status="publishing", package_id=package_id
        )
        pub = get_publish_port().publish(pkg)
        if pub.ok and pub.platform_refs:
            loop_db.upsert_publish_target(
                run_id,
                target,
                publish_status="published",
                package_id=package_id,
                external_id=pub.platform_refs.external_id,
                external_url=pub.platform_refs.url,
                clear_error=True,
                idempotency_key=idem,
            )
            m = _load(run_id)
            m.notes.append(
                f"{target} publish: {pub.platform_refs.url or pub.platform_refs.external_id}"
            )
            save_manifest(m)
            return {
                "run": _run_payload(m),
                "publish": pub.to_dict(),
                "status": publish_status(run_id),
            }
        err = pub.error.to_dict() if pub.error else {
            "code": "INTERNAL",
            "message": "Publish fehlgeschlagen",
        }
        loop_db.upsert_publish_target(
            run_id,
            target,
            publish_status="failed",
            package_id=package_id,
            error=err,
            idempotency_key=idem,
        )
        raise RuntimeError(err.get("message") or f"{target} publish failed")

    job_id = str(uuid.uuid4())
    with _JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "run_id": run_id,
            "kind": f"{target}_publish",
            "status": "queued",
            "created_at": _now(),
            "target": target,
        }
    _persist_job(job_id)

    def runner() -> None:
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = _now()
        _persist_job(job_id)
        try:
            payload = work()
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = payload
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "failed"
                JOBS[job_id]["error"] = _redact_error(str(exc))
        with _JOBS_LOCK:
            JOBS[job_id]["finished_at"] = _now()
        _persist_job(job_id)

    threading.Thread(target=runner, daemon=True).start()
    with _JOBS_LOCK:
        job_view = dict(JOBS[job_id])
    return {
        "job": job_view,
        "run": _run_payload(manifest),
        "status": publish_status(run_id),
    }

def _media_type_for(path: Path) -> str | None:
    ext = path.suffix.lower()
    return {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".json": "application/json",
        ".txt": "text/plain; charset=utf-8",
    }.get(ext)


@app.api_route(
    "/api/runs/{run_id}/files/{file_path:path}",
    methods=["GET", "HEAD"],
)
def get_file(run_id: str, file_path: str) -> FileResponse:
    """Serve run artifacts. HEAD is required — browsers probe media with it."""
    run_dir = _run_path(run_id).resolve()
    target = (run_dir / file_path).resolve()
    if not str(target).startswith(str(run_dir)):
        raise HTTPException(400, "Invalid path")
    if not target.exists() or not target.is_file():
        raise HTTPException(404, "File not found")
    media_type = _media_type_for(target)
    return FileResponse(
        target,
        media_type=media_type,
        filename=target.name,
        content_disposition_type="inline",
    )


# Client paths that should receive index.html (SPA shell).
# Loop has no react-router deep links today — only "/". Extend when routes appear.
_SPA_CLIENT_ROUTES: frozenset[str] = frozenset({""})


def _is_spa_client_route(full_path: str) -> bool:
    """True only for known UI paths — never for probe/scanner/file-looking URLs.

    Exact match only: do not strip slashes (``////`` must not collapse to root).
    """
    return full_path in _SPA_CLIENT_ROUTES


def _resolve_spa_fallback(full_path: str, dist: Path) -> str | Path:
    """Decide SPA catch-all outcome.

    Returns:
      Path — existing file under dist to serve
      \"index\" — known SPA client route → index.html
      \"missing\" — 404 (probes, unknown paths, path escape)
    """
    if full_path.startswith("api") or full_path in {"docs", "openapi.json", "redoc"}:
        return "missing"
    candidate = (dist / full_path).resolve()
    try:
        candidate.relative_to(dist.resolve())
    except ValueError:
        return "missing"
    if candidate.is_file():
        return candidate
    if _is_spa_client_route(full_path):
        return "index"
    return "missing"


def _mount_web_ui() -> None:
    """Serve Vite production build (Coolify / single-container)."""
    raw = (os.environ.get("LOOP_WEB_DIST") or "").strip()
    dist = Path(raw) if raw else (ROOT / "web" / "dist")
    if not dist.is_dir() or not (dist / "index.html").is_file():
        return
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="web_assets")
    index = dist / "index.html"

    @app.get("/")
    def spa_index() -> FileResponse:
        return FileResponse(index)

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str) -> FileResponse:
        # API + docs stay on their own routes (registered earlier).
        decision = _resolve_spa_fallback(full_path, dist)
        if decision == "missing":
            raise HTTPException(404, "Not found")
        if decision == "index":
            return FileResponse(index)
        return FileResponse(decision)


_mount_web_ui()


def main() -> None:
    import uvicorn

    port = int(
        os.environ.get(
            "LOOP_API_PORT",
            os.environ.get("SCHLAFVIDEO_API_PORT", os.environ.get("NACHTLOOP_API_PORT", "8787")),
        )
    )
    host = (os.environ.get("LOOP_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    uvicorn.run(
        "pipeline.api:app",
        host=host,
        port=port,
        reload=False,
    )


if __name__ == "__main__":
    main()
