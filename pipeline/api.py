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
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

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
from .assemble import write_generation_plan
from . import ffmpeg_ops
from .ffmpeg_ops import require_ffmpeg
from .job_progress import (
    apply_eta_to_job as _apply_eta_to_job,
    apply_section_etas as _apply_section_etas,
    clamp_progress_pct as _clamp_progress_pct,
    compute_job_eta as _compute_job_eta,
    default_progress_sections as _default_progress_sections,
    format_remaining_label as _format_remaining_label,
    normalize_progress_sections as _normalize_progress_sections,
    parse_iso_to_epoch as _parse_iso_to_epoch,
    step_base_label as _step_base_label,
    strip_minute_label as _strip_minute_label,
)
from .job_runtime import (
    JOBS,
    JOBS_LOCK as _JOBS_LOCK,
    JOBS_MAX as _JOBS_MAX,
    cancel_job as _cancel_job,
    job_kind_steps as _job_kind_steps,
    log_pipeline_step as _log_pipeline_step,
    now_iso as _job_now_iso,
    persist_job as _persist_job,
    pipeline_base_progress as _pipeline_base_progress,
    estimate_job_percent as _estimate_job_percent,
    set_job_progress as _set_job_progress,
    redact_error as _redact_error,
    spawn_full_job,
    spawn_run_job,
)
from .run_store import (
    RunNotFound,
    load_run as _load_run_model,
    run_dir as _run_dir_model,
    update_wizard as _update_wizard_model,
    wizard_bag as _wizard_bag_model,
)
from .audio_labels import (
    LABEL_KLAVIER_AMBIENTE,
    LABEL_SEED_AUDIO,
    LABEL_SEEDANCE_CLIP,
    ROLE_KLAVIER_AMBIENTE,
)
from .run_payload import (
    DEFAULT_AMBIENT_AUDIO_SOURCE,
    artifact_generators as _artifact_generators,
    build_run_payload as _run_payload,
    media_url as _media_url,
    read_loop_endpoint_qc as _read_loop_endpoint_qc,
    scene_options_with_notes as _scene_options_with_notes,
)
from .run_helpers import (
    ensure_thumbnail_after_clip as _ensure_thumbnail_after_clip,
    invalidate_downstream as _invalidate_downstream,
    normalize_ambient_source as _normalize_ambient_source,
    require_draft_qc_for_1080p as _require_draft_qc_for_1080p,
    seed_options as _seed_options,
)
from .step_workers import (
    approve_audio_draft_sync,
    create_run_finish,
    full_worker,
    generate_audio_sync,
    generate_higgsfield_sync,
    generate_loop_sync,
    generate_scenes_sync,
    make_draft_sync,
    make_final_loop_sync,
    regenerate_prompts_sync,
)
from .higgsfield import api_key as hf_api_key
from .higgsfield import configured as hf_configured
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
from .schemas import (
    AmbientAudioSourceBody,
    ApproveBody,
    AudioGenerateBody,
    ClipGainBody,
    CompleteNicheLookBody,
    CreateNicheBody,
    ExamplesGenerateBody,
    FULL_MINUTES_DEFAULT,
    GenerateBody,
    LookUpdate,
    LookVariantsBody,
    MusicGainBody,
    NicheCheckBody,
    PlatformPublishBody,
    PromptsUpdateBody,
    ResearchPreviewBody,
    ScenesGenerateBody,
    SelectBody,
    StartBody,
    YouTubePublishBody,
)
from .upload_defaults import (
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

_PLATFORM_TARGETS = ("instagram", "tiktok", "spotify", "shopify_media")


def _now() -> str:
    return _job_now_iso()


def _run_path(run_id: str) -> Path:
    """View adapter: Model ``RunNotFound`` → HTTP 404."""
    try:
        return _run_dir_model(run_id)
    except RunNotFound as exc:
        raise HTTPException(404, f"Run not found: {exc.run_id}") from exc


def _load(run_id: str) -> RunManifest:
    try:
        return _load_run_model(run_id)
    except RunNotFound as exc:
        raise HTTPException(404, f"Run not found: {exc.run_id}") from exc


def _wizard(manifest: RunManifest) -> dict[str, Any]:
    return _wizard_bag_model(manifest)


def _set_wizard(manifest: RunManifest, **kwargs: Any) -> None:
    _update_wizard_model(manifest, **kwargs)


def _spawn_run_job(kind: str, run_id: str, fn: Any) -> dict[str, Any]:
    """Route adapter: job_runtime stays free of run_payload and FastAPI."""
    return spawn_run_job(
        kind,
        run_id,
        fn,
        result_for_run=lambda rid: _run_payload(_load(rid)),
    )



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
                    "label": LABEL_KLAVIER_AMBIENTE,
                    "available": True,
                },
                {
                    "id": "seedance_clip",
                    "label": LABEL_SEEDANCE_CLIP,
                    "available": True,
                },
                {
                    "id": "higgsfield_seed_audio",
                    "label": LABEL_SEED_AUDIO,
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
        "role": ROLE_KLAVIER_AMBIENTE,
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
        return create_run_finish(
            run_dir.name,
            look=look,
            minutes=minutes,
            skip_research=skip_research,
            reuse_assets_from=reuse,
            job_id=job_id,
        )

    return _spawn_run_job("create_run", run_dir.name, work)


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
        return generate_scenes_sync(run_id, body, job_id=job_id)

    return _spawn_run_job("scenes_generate", run_id, work)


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
        return regenerate_prompts_sync(run_id, job_id=job_id)

    return _spawn_run_job("prompts_regenerate", run_id, work)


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
    from .ffmpeg_ops import ensure_image_aspect_16x9

    ensure_image_aspect_16x9(run_dir / "raw" / "scene_still.png")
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
        return generate_loop_sync(run_id)

    return _spawn_run_job("loop_generate", run_id, work)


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
        return generate_audio_sync(run_id, body)

    return _spawn_run_job("audio_generate", run_id, work)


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
        lambda job_id: approve_audio_draft_sync(
            run_id, scene_selected, saved_gain, job_id=job_id
        ),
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
    return _spawn_run_job("draft", run_id, lambda: make_draft_sync(run_id))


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
    return _spawn_run_job("final_loop", run_id, lambda: make_final_loop_sync(run_id))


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
        lambda: generate_higgsfield_sync(run_id, body),
    )


@app.post("/api/runs/{run_id}/thumbnails/generate")
def generate_thumbnails(run_id: str) -> dict[str, Any]:
    """
    Titelbild-Varianten via Nano Banana 2.1 (Szenen-Still als Referenz).
    Nutzt meta/thumbnail_prompt; 2–4 Wörter aus Nische/Thema im Bild.
    FFmpeg warm/Kontrast/nah nur als Fallback wenn MCP scheitert.
    """
    from .higgsfield import HiggsfieldError, McpUnavailable, generate_thumbnail_variants

    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    try:
        thumbs = generate_thumbnail_variants(manifest, theme, force=True)
    except (HiggsfieldError, McpUnavailable, FileNotFoundError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            503, f"Titelbild-Generierung fehlgeschlagen: {exc}"
        ) from exc
    caption = ""
    if thumbs:
        caption = str(thumbs[0].get("caption") or "")
    _set_wizard(
        manifest,
        thumbnail_options=thumbs,
        thumbnail_selected="thumb-1",
        step=max(
            int(wizard_get(_wizard(manifest), "step", 1) or 1),
            step_floor("afterThumbnails"),
        ),
    )
    if caption:
        manifest.notes.append(f"thumbnail_caption: {caption}")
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
    base_pct, base_label = _pipeline_base_progress(manifest)

    def _remember_full_job(job_id: str) -> None:
        _set_wizard(manifest, full_job_id=job_id, step=6)
        save_manifest(manifest)

    spawned = spawn_full_job(
        run_id,
        minutes,
        full_worker,
        base_percent=base_pct,
        base_label=base_label,
        before_start=_remember_full_job,
    )
    return {"job": spawned["job"], "run": _run_payload(manifest)}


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

    # Percent from wizard-step band + elapsed — not the old stuck 45%.
    status = str(out.get("status") or "")
    kind = str(out.get("kind") or "")
    pct = out.get("progress_percent")
    if pct is None:
        pct = out.get("progress")
    kind_pct, kind_step = _job_kind_steps(kind, status)
    if status in {"queued", "running"}:
        est = _estimate_job_percent(
            kind,
            status,
            started_at=out.get("started_at") or out.get("created_at"),
        )
        stored = float(pct) if isinstance(pct, (int, float)) else None
        # Legacy default 45% or missing → use live estimate.
        # Langvideo keeps worker/pipeline percents (5–60 gates), except 45.
        legacy = stored is None or abs(stored - 45.0) < 0.05
        if kind == "full":
            use_estimate = legacy
            pct = est if use_estimate else stored
        elif legacy or stored <= kind_pct:
            use_estimate = True
            pct = est
        else:
            use_estimate = False
            pct = max(stored, est)
        step = out.get("progress_step") or out.get("step") or kind_step
        out["progress"] = _clamp_progress_pct(pct)
        out["progress_percent"] = out["progress"]
        out["progress_step"] = step
        if use_estimate:
            out["progress_sections"] = _default_progress_sections(
                status, overall=out["progress_percent"]
            )
    elif pct is None:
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
    _apply_section_etas(out)
    return out


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job_endpoint(job_id: str) -> dict[str, Any]:
    """Abort a queued/running in-memory job (UI Abbrechen)."""
    snap = _cancel_job(job_id)
    if snap is None:
        # Persist a cancelled row if only Postgres knows the id
        existing = loop_db.get_job(job_id)
        if not existing:
            raise HTTPException(404, "Job not found")
        existing["status"] = "cancelled"
        existing["error"] = "Abgebrochen"
        existing["finished_at"] = _job_now_iso()
        existing["progress_step"] = "Abgebrochen"
        existing["step"] = "Abgebrochen"
        loop_db.upsert_job(existing)
        return existing
    return snap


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
    tag_list = list(theme.tags or [])
    tags_file = run_dir / "out" / "tags.txt"
    if tags_file.is_file():
        from_file = [
            ln.strip()
            for ln in tags_file.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        if from_file:
            tag_list = from_file
    pkg = prepare_publish_package(
        run_dir,
        title=manifest.title or "",
        description=manifest.description or "",
        tags=tag_list,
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


def _publish_job_sections(
    job_id: str,
    percent: float,
    step: str,
    *,
    queue: float,
    upload: float,
    meta: float,
    log: bool = True,
) -> None:
    """Bump publish-job sections, refresh ETA, persist for polls."""
    _set_job_progress(
        job_id,
        percent,
        step=step,
        sections={
            "warteschlange": queue,
            "upload": upload,
            "metadaten": meta,
        },
        log=log,
    )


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
    _set_job_progress(
        job_id,
        8,
        step="YouTube · Warteschlange",
        sections=_default_progress_sections("queued"),
    )

    def work() -> dict[str, Any]:
        port = get_publish_port()
        _publish_job_sections(
            job_id,
            24,
            "YouTube · Warteschlange",
            queue=100,
            upload=0,
            meta=0,
            log=False,
        )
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
        _publish_job_sections(
            job_id,
            55,
            "YouTube · Upload",
            queue=100,
            upload=45,
            meta=0,
        )
        pub = port.publish(pkg)
        _publish_job_sections(
            job_id,
            88,
            "YouTube · Metadaten",
            queue=100,
            upload=100,
            meta=70,
        )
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

    def runner() -> None:
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = _now()
        _publish_job_sections(
            job_id,
            16,
            "YouTube · Warteschlange",
            queue=40,
            upload=0,
            meta=0,
            log=False,
        )
        try:
            payload = work()
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = payload
            _publish_job_sections(
                job_id,
                100,
                "YouTube · Fertig",
                queue=100,
                upload=100,
                meta=100,
            )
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
    from .publish.tiktok import tiktok_configured
    from .youtube_upload import has_refresh_token, oauth_configured

    return {
        "youtube": {
            "configured": oauth_configured(),
            "authorized": has_refresh_token(),
        },
        "instagram": {"configured": ig_configured(), "authorized": ig_configured()},
        "tiktok": {"configured": tiktok_configured(), "authorized": tiktok_configured()},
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
    for target in ("youtube", "instagram", "tiktok", "spotify", "shopify_media"):
        row = rows.get(target) or {}
        platforms.append(
            {
                "target": target,
                "label": {
                    "youtube": "YouTube",
                    "instagram": "Instagram",
                    "tiktok": "TikTok",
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
    Publish via PublishPort for instagram / tiktok / spotify / shopify_media.
    Requires prior Ja-Freigabe + confirmed=true. YouTube stays on /youtube/publish.
    Instagram + TikTok use a 9:16 vertical render (crop by default).
    """
    if target not in _PLATFORM_TARGETS:
        raise HTTPException(
            400,
            "Nur instagram|tiktok|spotify|shopify_media — YouTube weiter über /youtube/publish",
        )
    body = body or PlatformPublishBody()
    if not body.confirmed:
        raise HTTPException(400, "confirmed=true erforderlich (UI-Freigabe).")

    import os

    from .publish import CanonicalPublishPackage, get_publish_port
    from .publish.assets import resolve_publish_audio
    from .publish.vertical import ensure_vertical_9x16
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
        if target in ("instagram", "tiktok"):
            vmode = (
                (os.environ.get("LOOP_VERTICAL_MODE") or "crop").strip().lower()
                or "crop"
            )
            video_path, video_meta = ensure_vertical_9x16(
                run_dir,
                mode=vmode,
                allow_low_quality=bool(body.allow_low_quality),
            )
        elif target == "shopify_media":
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
    except Exception as exc:  # noqa: BLE001 — surface ffmpeg/resolve errors
        if target in ("instagram", "tiktok"):
            raise HTTPException(400, f"9:16-Export fehlgeschlagen: {exc}") from exc
        raise

    thumb = resolve_thumbnail(run_dir)
    package_id = f"pkg_{target}_{run_id}"
    idem = f"{target}:{run_id}:{(video_meta.get('rel') if video_meta else None) or (audio_path.name if audio_path else 'x')}"
    caption = (body.caption or "").strip()
    if target == "instagram" and not caption:
        caption = format_instagram_caption(
            topic=manifest.topic or title, base_description=description
        )
    if target == "tiktok" and not caption:
        caption = title[:2200]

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
    _set_job_progress(
        job_id,
        8,
        step=f"{target} · Warteschlange",
        sections=_default_progress_sections("queued"),
    )

    def work() -> dict[str, Any]:
        _publish_job_sections(
            job_id,
            24,
            f"{target} · Warteschlange",
            queue=100,
            upload=0,
            meta=0,
            log=False,
        )
        loop_db.upsert_publish_target(
            run_id, target, publish_status="publishing", package_id=package_id
        )
        _publish_job_sections(
            job_id,
            55,
            f"{target} · Upload",
            queue=100,
            upload=45,
            meta=0,
        )
        pub = get_publish_port().publish(pkg)
        _publish_job_sections(
            job_id,
            88,
            f"{target} · Metadaten",
            queue=100,
            upload=100,
            meta=70,
        )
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

    def runner() -> None:
        with _JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["started_at"] = _now()
        _publish_job_sections(
            job_id,
            16,
            f"{target} · Warteschlange",
            queue=40,
            upload=0,
            meta=0,
            log=False,
        )
        try:
            payload = work()
            with _JOBS_LOCK:
                JOBS[job_id]["status"] = "completed"
                JOBS[job_id]["result"] = payload
            _publish_job_sections(
                job_id,
                100,
                f"{target} · Fertig",
                queue=100,
                upload=100,
                meta=100,
            )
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
