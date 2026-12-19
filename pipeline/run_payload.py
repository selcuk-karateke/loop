"""Run JSON payloads for the wizard UI (View/DTO layer).

MVC: builds response dicts from Model (manifest/assets). No FastAPI types.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import niches as niches_mod
from .assemble import discover_assets, mix_mode_for_assets
from .higgsfield import configured as hf_configured
from .manifest import ROOT, load_theme
from .models import RunManifest
from .prompt_builder import hard_rules_report, read_prompt_files
from .run_store import wizard_bag
from .wizard_config import wizard_field, wizard_get

DEFAULT_AMBIENT_AUDIO_SOURCE = "ffmpeg_piano"


def media_url(run_id: str, rel: str) -> str:
    clean = str(rel or "").replace("\\", "/").lstrip("/")
    return f"/api/runs/{run_id}/files/{clean}"


def read_loop_endpoint_qc(run_dir: Path) -> dict[str, Any] | None:
    path = Path(run_dir) / "meta" / "loop_endpoint_qc.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def scene_option_notes_de(wizard: dict[str, Any]) -> str:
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


def scene_options_with_notes(wizard: dict[str, Any]) -> list[dict[str, Any]]:
    """Copy scene_options and fill missing notes_de for API responses (no regenerate)."""
    notes = scene_option_notes_de(wizard)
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


def artifact_generators(manifest: RunManifest, run_dir: Path) -> list[dict[str, str]]:
    """Compact provenance for UI: which tool produced which artifact."""
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    image_model = theme.image_model or "nano_banana_2_1"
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
        loop_note = "Higgsfield"
        if "bundled" in notes or (ROOT / "web" / "public" / "media" / "preview.mp4").exists():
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


def build_run_payload(
    manifest: RunManifest,
    *,
    ambient_audio_default: str = DEFAULT_AMBIENT_AUDIO_SOURCE,
) -> dict[str, Any]:
    """Full run JSON for wizard UI."""
    run_dir = Path(manifest.run_dir)
    discovered = discover_assets(run_dir)
    assets = {k: str(v) for k, v in discovered.items()}
    wizard_raw = wizard_bag(manifest)
    wizard = dict(wizard_raw)
    if not str(wizard_get(wizard, "notesDe") or "").strip():
        filled_notes = scene_option_notes_de(wizard_raw)
        if filled_notes:
            wizard["notes_de"] = filled_notes
    wizard["scene_options"] = scene_options_with_notes(wizard)
    research = {
        k: v for k, v in (manifest.research or {}).items() if k != "wizard"
    }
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
        "loop_endpoint_qc": read_loop_endpoint_qc(run_dir),
        "notes": manifest.notes,
        "generators": artifact_generators(manifest, run_dir),
        "urls": {
            "preview": media_url(manifest.run_id, "preview/preview.mp4")
            if (run_dir / "preview" / "preview.mp4").exists()
            else None,
            "draft": media_url(manifest.run_id, "preview/draft_30s.mp4")
            if (run_dir / "preview" / "draft_30s.mp4").exists()
            else None,
            "draft_seam": media_url(manifest.run_id, "preview/draft_seam_check.mp4")
            if (run_dir / "preview" / "draft_seam_check.mp4").exists()
            else None,
            "loop": media_url(manifest.run_id, "raw/loop.mp4")
            if (run_dir / "raw" / "loop.mp4").exists()
            else None,
            "music": media_url(manifest.run_id, "raw/music_bed.wav")
            if (run_dir / "raw" / "music_bed.wav").exists()
            else None,
            "music_seam": media_url(manifest.run_id, "preview/music_seam_check.wav")
            if (run_dir / "preview" / "music_seam_check.wav").exists()
            else None,
            "final_loop": media_url(manifest.run_id, "preview/final_loop_1080p.mp4")
            if (run_dir / "preview" / "final_loop_1080p.mp4").exists()
            else None,
            "final_loop_seam": media_url(
                manifest.run_id, "preview/final_loop_seam_check.mp4"
            )
            if (run_dir / "preview" / "final_loop_seam_check.mp4").exists()
            else None,
            "thumbnail": media_url(manifest.run_id, "out/thumbnail.png")
            if (run_dir / "out" / "thumbnail.png").exists()
            else (
                media_url(manifest.run_id, "raw/thumbnail.png")
                if (run_dir / "raw" / "thumbnail.png").exists()
                else None
            ),
            "full": (
                media_url(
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
            or ambient_audio_default,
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
