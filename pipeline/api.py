"""HTTP API that drives the sleep-video CLI for the Loop wizard."""

from __future__ import annotations

import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .assemble import (
    build_draft_30s,
    build_full,
    build_preview,
    discover_assets,
    ensure_music_bed,
    write_generation_plan,
)
from .ffmpeg_ops import require_ffmpeg
from .manifest import (
    ROOT,
    load_manifest,
    load_theme,
    new_run_dir,
    save_manifest,
)
from .models import RunManifest, Stage
from .research import research_topic

app = FastAPI(title="Loop API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FULL_MINUTES_DEFAULT = int(os.environ.get("SLEEP_VIDEO_FULL_MINUTES", "180"))
JOBS: dict[str, dict[str, Any]] = {}
LOOK_EXAMPLES = [
    {
        "id": "schlaf-regen",
        "category": "Schlaf",
        "topic": "Regen & Kamin",
        "look": "Holzhütte, Kaminlicht, Regen am Fenster, ruhige Amber-Töne",
    },
    {
        "id": "affirmation-morgen",
        "category": "Affirmation",
        "topic": "Morgen-Affirmationen",
        "look": "Helles Softlicht, sanfte Pastelltöne, ruhige Textflächen, clean",
    },
    {
        "id": "ambient-weltraum",
        "category": "Ambient",
        "topic": "Weltraum Ambient",
        "look": "Tiefer Weltraum, langsame Sterne, kühle Blau-Schwarz-Palette",
    },
    {
        "id": "lofi-studie",
        "category": "Lofi",
        "topic": "Lofi Study Room",
        "look": "Schreibtisch bei Nacht, warmes Lampenlicht, Regenfenster, analog",
    },
    {
        "id": "natur-bach",
        "category": "Natur",
        "topic": "Bachlauf im Wald",
        "look": "Moosiger Wald, fließendes Wasser, weiches Tageslicht, Grün-Töne",
    },
]


class StartBody(BaseModel):
    topic: str = ""
    look: str = ""
    minutes: int = Field(default=FULL_MINUTES_DEFAULT, ge=1, le=600)
    theme_id: str | None = None
    reuse_assets_from: str | None = None
    skip_research: bool = False


class SelectBody(BaseModel):
    option_id: str


class ApproveBody(BaseModel):
    approved: bool
    music_gain_db: float | None = None


class MusicGainBody(BaseModel):
    music_gain_db: float = Field(default=-18.0, ge=-40.0, le=0.0)


class LookUpdate(BaseModel):
    topic: str
    look: str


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


def _media_url(run_id: str, rel: str) -> str:
    return f"/api/runs/{run_id}/files/{rel}"


@app.get("/api/health")
def health() -> dict[str, Any]:
    try:
        require_ffmpeg()
        ffmpeg_ok = True
    except Exception as exc:  # noqa: BLE001
        ffmpeg_ok = False
        return {"ok": False, "ffmpeg": False, "error": str(exc)}
    return {
        "ok": True,
        "ffmpeg": ffmpeg_ok,
        "full_minutes_default": FULL_MINUTES_DEFAULT,
        "examples": LOOK_EXAMPLES,
    }


@app.get("/api/examples")
def examples() -> dict[str, Any]:
    return {"examples": LOOK_EXAMPLES}


@app.post("/api/runs")
def create_run(body: StartBody) -> dict[str, Any]:
    if not body.topic.strip():
        raise HTTPException(400, "Thema fehlt")
    theme = load_theme(theme_id=body.theme_id, topic=body.topic)
    if body.look.strip():
        theme.scene_prompt = (
            f"{theme.scene_prompt.strip()} Look direction: {body.look.strip()}"
        )
        theme.video_prompt = (
            f"{theme.video_prompt.strip()} Look direction: {body.look.strip()}"
        )
        theme.description_de = (
            f"{theme.description_de.strip()}\nLook: {body.look.strip()}"
        )

    run_dir = new_run_dir(body.topic)
    manifest = RunManifest(
        run_id=run_dir.name,
        topic=body.topic,
        theme_id=theme.id,
        duration_minutes=body.minutes,
        stage=Stage.research,
        run_dir=str(run_dir),
        title=theme.title_de,
        description=theme.description_de,
    )
    _set_wizard(
        manifest,
        look=body.look,
        step=1,
        created_via="loop-ui",
        scene_options=[],
        audio_options=[],
        scene_selected=None,
        audio_approved=None,
        preview_approved=None,
        full_job_id=None,
    )
    write_generation_plan(run_dir, theme, body.minutes)

    if body.reuse_assets_from:
        src = Path(body.reuse_assets_from)
        if not src.is_absolute():
            src = ROOT / src
        raw = src / "raw"
        if raw.exists():
            for item in raw.iterdir():
                if item.is_file():
                    shutil.copy2(item, run_dir / "raw" / item.name)
            manifest.notes.append(f"reused assets from {src}")

    # Seed demo scene/audio options from existing raw or bundled web media
    _seed_options(manifest, theme)
    save_manifest(manifest)

    if not body.skip_research:
        research = research_topic(body.topic, run_dir / "meta")
        # preserve wizard
        wizard = _wizard(manifest)
        manifest.research = {**research, "wizard": wizard}
        save_manifest(manifest)

    return _run_payload(manifest)


def _seed_options(manifest: RunManifest, theme: Any) -> None:
    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    bundled = ROOT / "web" / "public" / "media"

    scene_file = raw / "scene_still.png"
    if not scene_file.exists() and (bundled / "scene.png").exists():
        shutil.copy2(bundled / "scene.png", scene_file)

    thumb = raw / "thumbnail.png"
    if scene_file.exists() and not thumb.exists():
        shutil.copy2(scene_file, thumb)

    # Ensure loop exists for later preview when reusing demo media
    loop = raw / "loop.mp4"
    if not loop.exists() and (bundled / "preview.mp4").exists():
        # preview is longer; still usable as a loop source for assembly
        shutil.copy2(bundled / "preview.mp4", loop)

    scenes = []
    if scene_file.exists():
        for i, label in enumerate(
            ["Warm Amber", "Cooler Night", "Closer Fire"], start=1
        ):
            opt_id = f"scene-{i}"
            dest = raw / f"scene_option_{i}.png"
            if not dest.exists():
                shutil.copy2(scene_file, dest)
            scenes.append(
                {
                    "id": opt_id,
                    "label": label,
                    "prompt": f"{theme.scene_prompt.strip()} Variant: {label}.",
                    "file": f"raw/scene_option_{i}.png",
                    "url": _media_url(manifest.run_id, f"raw/scene_option_{i}.png"),
                    "sample": True,
                }
            )

    audio = []
    sfx_map = [
        ("fireplace", "Kamin knistern", -2.0),
        ("rain", "Regen am Fenster", -6.0),
    ]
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
            }
        )

    music_path = raw / "music_bed.wav"
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    if music_path.exists():
        audio.append(
            {
                "id": "music-soft",
                "role": "music",
                "label": "Hintergrundmusik (3 Min, loopfähig)",
                "kind": "music",
                "gain_db": music_gain,
                "file": "raw/music_bed.wav",
                "url": _media_url(manifest.run_id, "raw/music_bed.wav"),
                "sample": False,
                "enabled_default": True,
                "note": "Lautstärke vor dem Einmischen einstellen.",
                "duration_seconds": 180,
            }
        )
    else:
        audio.append(
            {
                "id": "music-soft",
                "role": "music",
                "label": "Hintergrundmusik (3 Min, loopfähig)",
                "kind": "music",
                "gain_db": music_gain,
                "file": None,
                "url": None,
                "sample": True,
                "enabled_default": True,
                "note": "Noch nicht erzeugt — „Audio laden“ erzeugt die WAV lokal.",
            }
        )

    _set_wizard(manifest, scene_options=scenes, audio_options=audio)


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
                "generator": "Higgsfield Epidemic Sound / lokaler Seed",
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
    assets = {k: str(v) for k, v in discover_assets(run_dir).items()}
    wizard = _wizard(manifest)
    research = {
        k: v
        for k, v in (manifest.research or {}).items()
        if k != "wizard"
    }
    return {
        "run_id": manifest.run_id,
        "topic": manifest.topic,
        "theme_id": manifest.theme_id,
        "stage": manifest.stage.value,
        "duration_minutes": manifest.duration_minutes,
        "title": manifest.title,
        "description": manifest.description,
        "look": wizard.get("look", ""),
        "wizard": wizard,
        "research": research,
        "assets": assets,
        "preview_path": manifest.preview_path,
        "full_path": manifest.full_path,
        "qc": manifest.qc,
        "notes": manifest.notes,
        "generators": _artifact_generators(manifest, run_dir),
        "urls": {
            "preview": _media_url(manifest.run_id, "preview/preview.mp4")
            if (run_dir / "preview" / "preview.mp4").exists()
            else None,
            "draft": _media_url(manifest.run_id, "preview/draft_30s.mp4")
            if (run_dir / "preview" / "draft_30s.mp4").exists()
            else None,
            "music": _media_url(manifest.run_id, "raw/music_bed.wav")
            if (run_dir / "raw" / "music_bed.wav").exists()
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
            items.append(
                {
                    "run_id": man.run_id,
                    "topic": man.topic,
                    "stage": man.stage.value,
                    "updated_at": man.updated_at,
                }
            )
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


@app.get("/api/runs/latest/preferred")
def get_preferred_latest_run() -> dict[str, Any]:
    """Prefer a run that already has music_bed.wav and/or draft_30s.mp4."""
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

    def score(p: Path) -> tuple[int, float]:
        music = 1 if (p / "raw" / "music_bed.wav").exists() else 0
        draft = 1 if (p / "preview" / "draft_30s.mp4").exists() else 0
        return (music + draft, p.stat().st_mtime)

    best = max(candidates, key=score)
    return get_run(best.name)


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


@app.post("/api/runs/{run_id}/research")
def run_research(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    run_dir = Path(manifest.run_dir)
    research = research_topic(manifest.topic, run_dir / "meta")
    wizard = _wizard(manifest)
    wizard["step"] = max(int(wizard.get("step") or 1), 2)
    manifest.research = {**research, "wizard": wizard}
    manifest.stage = Stage.research
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/scenes/generate")
def generate_scenes(run_id: str) -> dict[str, Any]:
    """Prepare scene options. Uses local/sample stills when Higgsfield API is not wired."""
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    look = _wizard(manifest).get("look") or ""
    if look:
        theme.scene_prompt = f"{theme.scene_prompt.strip()} Look direction: {look}"
    _seed_options(manifest, theme)
    _set_wizard(manifest, step=3)
    manifest.stage = Stage.assets
    manifest.notes.append("scene options prepared (sample/local until Higgsfield API key is bound)")
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/scenes/select")
def select_scene(run_id: str, body: SelectBody) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    options = wizard.get("scene_options") or []
    match = next((o for o in options if o.get("id") == body.option_id), None)
    if not match:
        raise HTTPException(400, "Unknown scene option")
    run_dir = Path(manifest.run_dir)
    src = run_dir / match["file"]
    if not src.exists():
        raise HTTPException(400, "Scene file missing")
    shutil.copy2(src, run_dir / "raw" / "scene_still.png")
    shutil.copy2(src, run_dir / "raw" / "thumbnail.png")
    _set_wizard(manifest, scene_selected=body.option_id, step=3)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/generate")
def generate_audio(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    run_raw = Path(manifest.run_dir) / "raw"
    # If no ambience files, copy from previous demo run
    if not list(run_raw.glob("sfx_*.mp3")):
        # Optional local seed beds (no purchase). Skip silently if absent.
        seed_dirs = [
            ROOT / "web" / "public" / "media",
            ROOT / "seeds" / "audio",
        ]
        for seed in seed_dirs:
            for name in ("sfx_fireplace.mp3", "sfx_rain.mp3"):
                src = seed / name
                if src.exists():
                    shutil.copy2(src, run_raw / name)

    # Always ensure 3-minute loopable music WAV (local, no purchase)
    if bool((theme.music or {}).get("enabled", True)):
        ensure_music_bed(Path(manifest.run_dir), theme, topic=manifest.topic)

    _seed_options(manifest, theme)
    music_gain = float((theme.music or {}).get("gain_db", -18.0))
    _set_wizard(
        manifest,
        step=4,
        music_gain_db=_wizard(manifest).get("music_gain_db", music_gain),
    )
    manifest.notes.append(
        "audio: ambience + 3min music_bed.wav (procedural loopable pad)"
    )
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/gain")
def set_music_gain(run_id: str, body: MusicGainBody) -> dict[str, Any]:
    manifest = _load(run_id)
    _set_wizard(manifest, music_gain_db=body.music_gain_db)
    # Reflect gain on music option label data
    wizard = _wizard(manifest)
    opts = list(wizard.get("audio_options") or [])
    for opt in opts:
        if opt.get("kind") == "music":
            opt["gain_db"] = body.music_gain_db
    _set_wizard(manifest, audio_options=opts)
    save_manifest(manifest)
    return _run_payload(manifest)


@app.post("/api/runs/{run_id}/audio/approve")
def approve_audio(run_id: str, body: ApproveBody) -> dict[str, Any]:
    manifest = _load(run_id)
    gain = body.music_gain_db
    if gain is None:
        gain = _wizard(manifest).get("music_gain_db")
    if gain is not None:
        _set_wizard(manifest, music_gain_db=float(gain))
    if not body.approved:
        _set_wizard(manifest, audio_approved=False)
        save_manifest(manifest)
        return _run_payload(manifest)

    scene_selected = _wizard(manifest).get("scene_selected")
    saved_gain = _wizard(manifest).get("music_gain_db")
    _set_wizard(manifest, audio_approved=True, step=4)
    save_manifest(manifest)

    # Auto-render 30s draft after scene + audio are ready
    if scene_selected:
        try:
            theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
            _ensure_loop(Path(manifest.run_dir))
            music_gain = float(
                saved_gain
                if saved_gain is not None
                else (theme.music or {}).get("gain_db", -18)
            )
            result = build_draft_30s(manifest, theme, music_gain_db=music_gain)
            manifest = load_manifest(Path(manifest.run_dir))
            draft = Path(manifest.run_dir) / "preview" / "draft_30s.mp4"
            if draft.exists():
                shutil.copy2(draft, Path(manifest.run_dir) / "preview" / "preview.mp4")
            _set_wizard(
                manifest,
                step=5,
                draft_result=result,
                audio_approved=True,
                music_gain_db=music_gain,
                scene_selected=scene_selected,
            )
            save_manifest(manifest)
        except Exception as exc:  # noqa: BLE001
            manifest = _load(run_id)
            _set_wizard(
                manifest,
                audio_approved=True,
                draft_error=str(exc),
                music_gain_db=saved_gain,
                scene_selected=scene_selected,
            )
            save_manifest(manifest)
            raise HTTPException(500, f"Audio ok, Draft fehlgeschlagen: {exc}") from exc
    return _run_payload(_load(run_id))


def _ensure_loop(run_dir: Path) -> None:
    if (run_dir / "raw" / "loop.mp4").exists():
        return
    bundled = ROOT / "web" / "public" / "media" / "preview.mp4"
    if bundled.exists():
        shutil.copy2(bundled, run_dir / "raw" / "loop.mp4")
    else:
        raise FileNotFoundError("Kein Video-Loop in raw/loop.mp4")


@app.post("/api/runs/{run_id}/draft")
def make_draft(run_id: str) -> dict[str, Any]:
    """Explicit 30s draft render (also auto-triggered after audio approve)."""
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    if not wizard.get("scene_selected"):
        raise HTTPException(400, "Bitte zuerst eine Szene wählen")
    if wizard.get("audio_approved") is not True:
        raise HTTPException(400, "Bitte Audio zuerst mit Ja freigeben")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    try:
        _ensure_loop(Path(manifest.run_dir))
        result = build_draft_30s(
            manifest,
            theme,
            music_gain_db=float(wizard["music_gain_db"])
            if wizard.get("music_gain_db") is not None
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
    _set_wizard(
        manifest,
        preview_approved=body.approved,
        draft_approved=body.approved,
        step=6 if body.approved else 5,
    )
    save_manifest(manifest)
    return _run_payload(manifest)


def _full_worker(run_id: str, job_id: str, minutes: int) -> None:
    JOBS[job_id]["status"] = "running"
    JOBS[job_id]["started_at"] = _now()
    try:
        manifest = load_manifest(ROOT / "runs" / run_id)
        theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
        result = build_full(manifest, theme, minutes=minutes)
        JOBS[job_id]["status"] = "completed"
        JOBS[job_id]["result"] = result
        manifest = load_manifest(ROOT / "runs" / run_id)
        _set_wizard(manifest, step=7, full_job_id=job_id)
        save_manifest(manifest)
    except Exception as exc:  # noqa: BLE001
        JOBS[job_id]["status"] = "failed"
        JOBS[job_id]["error"] = str(exc)
    JOBS[job_id]["finished_at"] = _now()


@app.post("/api/runs/{run_id}/full")
def make_full(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    wizard = _wizard(manifest)
    if wizard.get("preview_approved") is not True:
        raise HTTPException(400, "Vorschau zuerst freigeben")
    minutes = manifest.duration_minutes or FULL_MINUTES_DEFAULT
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {
        "id": job_id,
        "run_id": run_id,
        "kind": "full",
        "status": "queued",
        "minutes": minutes,
        "created_at": _now(),
    }
    _set_wizard(manifest, full_job_id=job_id, step=6)
    save_manifest(manifest)
    thread = threading.Thread(
        target=_full_worker, args=(run_id, job_id, minutes), daemon=True
    )
    thread.start()
    return {"job": JOBS[job_id], "run": _run_payload(manifest)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/runs/{run_id}/output")
def get_output(run_id: str) -> dict[str, Any]:
    manifest = _load(run_id)
    out = Path(manifest.run_dir) / "out"
    files = []
    if out.exists():
        for p in sorted(out.iterdir()):
            if p.is_file():
                files.append(
                    {
                        "name": p.name,
                        "size": p.stat().st_size,
                        "url": _media_url(run_id, f"out/{p.name}"),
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
    return {
        "run_id": run_id,
        "title": title,
        "description": description,
        "files": files,
        "published": False,
        "note": "Nichts wird veröffentlicht. Dateien nur lokal im Ausgabeordner.",
    }


@app.get("/api/runs/{run_id}/files/{file_path:path}")
def get_file(run_id: str, file_path: str) -> FileResponse:
    run_dir = _run_path(run_id).resolve()
    target = (run_dir / file_path).resolve()
    if not str(target).startswith(str(run_dir)):
        raise HTTPException(400, "Invalid path")
    if not target.exists() or not target.is_file():
        # also allow full/ paths referenced by basename in out/
        raise HTTPException(404, "File not found")
    return FileResponse(target)


def main() -> None:
    import uvicorn

    port = int(
        os.environ.get(
            "LOOP_API_PORT",
            os.environ.get("SCHLAFVIDEO_API_PORT", os.environ.get("NACHTLOOP_API_PORT", "8787")),
        )
    )
    uvicorn.run(
        "pipeline.api:app",
        host="127.0.0.1",
        port=port,
        reload=False,
    )


if __name__ == "__main__":
    main()
