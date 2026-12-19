"""Explicit 30s-draft worker (Control). Moved from api.py."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..assemble import build_draft_30s
from ..manifest import load_manifest, load_theme, save_manifest
from ..run_helpers import (
    ensure_loop,
    ensure_loop_endpoints_for_assemble,
    load_run_or_404,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def make_draft_sync(run_id: str) -> dict[str, Any]:
    manifest = load_run_or_404(run_id)
    wizard = wizard_bag(manifest)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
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
        result = build_draft_30s(
            manifest,
            theme,
            music_gain_db=float(wizard["music_gain_db"])
            if wizard_get(wizard, "musicGainDb") is not None
            else None,
        )
    except Exception as exc:  # noqa: BLE001
        raise WorkerHttpError(500, str(exc)) from exc
    manifest = load_manifest(Path(manifest.run_dir))
    draft = Path(manifest.run_dir) / "preview" / "draft_30s.mp4"
    if draft.exists():
        shutil.copy2(draft, Path(manifest.run_dir) / "preview" / "preview.mp4")
    set_wizard(manifest, step=5, draft_result=result)
    save_manifest(manifest)
    return build_run_payload(manifest)
