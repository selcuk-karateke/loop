"""1080p final-loop worker (Control). Moved from api.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..assemble import build_final_loop
from ..manifest import load_manifest, load_theme, save_manifest
from ..run_helpers import (
    ensure_loop,
    ensure_loop_endpoints_for_assemble,
    load_run_or_404,
    require_draft_qc_for_1080p,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def make_final_loop_sync(run_id: str) -> dict[str, Any]:
    manifest = load_run_or_404(run_id)
    # Re-check inside job (approval/QC could change between POST and worker)
    require_draft_qc_for_1080p(manifest)
    wizard = wizard_bag(manifest)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    # Default: Higgsfield Seedance finalize-draft (1080p); FFmpeg stretch is fallback.
    mode = wizard_get(wizard, "finalizeMode") or "higgsfield_same_draft"
    if mode not in ("higgsfield_same_draft", "local_ffmpeg_1080p"):
        mode = "higgsfield_same_draft"
    try:
        ensure_loop(
            Path(manifest.run_dir),
            manifest=manifest,
            theme=theme,
            allow_sample=bool(wizard_get(wizard, "testMode")),
        )
        ensure_loop_endpoints_for_assemble(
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
        raise WorkerHttpError(500, str(exc)) from exc
    manifest = load_manifest(Path(manifest.run_dir))
    effective = str(result.get("finalize_mode") or mode)
    set_wizard(
        manifest,
        step=6,
        finalize_mode=effective,
        final_loop_result=result,
        loop_final_approved=None,
    )
    save_manifest(manifest)
    return build_run_payload(manifest)
