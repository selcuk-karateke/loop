"""Combined Higgsfield scene+Seedance worker (Control). Moved from api.py."""

from __future__ import annotations

from typing import Any

from ..higgsfield import HiggsfieldError
from ..higgsfield import configured as hf_configured
from ..higgsfield import generate_assets as hf_generate_assets
from ..higgsfield import last_transport as hf_last_transport
from ..manifest import load_theme, save_manifest
from ..provenance import write_provenance_sidecar
from ..run_helpers import invalidate_downstream, load_run_or_404, set_wizard, wizard_bag
from ..run_payload import build_run_payload
from ..wizard_config import step_floor, wizard_get
from ..worker_errors import WorkerHttpError


def generate_higgsfield_sync(
    run_id: str, body: Any
) -> dict[str, Any]:
    """Sync Higgsfield worker body — MCP by default (no Open API USD)."""
    if not hf_configured():
        raise WorkerHttpError(
            503,
            "Higgsfield nicht nutzbar (MCP-Pfad). Schritt bleibt offen.",
        )
    manifest = load_run_or_404(run_id)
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
        raise WorkerHttpError(
            code,
            f"{msg}. Kein Open-API-Fallback. Schritt bleibt offen.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise WorkerHttpError(500, str(exc)) from exc
    if body.force_scene or body.force_loop:
        invalidate_downstream(manifest, from_scene=True)
    set_wizard(
        manifest,
        is_sample_run=False,
        test_mode=False,
        step=max(
            int(wizard_get(wizard_bag(manifest), "step", 1) or 1),
            step_floor("afterScenes"),
        ),
        higgsfield_transport=hf_last_transport(),
    )
    write_provenance_sidecar(manifest)
    save_manifest(manifest)
    return build_run_payload(manifest)
