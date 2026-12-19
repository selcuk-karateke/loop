"""Scene-option worker (Control).

Nano Banana 2.1 ×3 variants at 4K via MCP. Niche-driven style suffix.
Outputs: raw/scene_option_1..3.png → copy first to scene_still.png.
Soul is not used.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..assemble import write_generation_plan
from ..higgsfield import (
    DEFAULT_IMAGE_MODEL,
    SCENE_OPTION_RESOLUTION,
    SCENE_OPTION_VARIANTS,
    HiggsfieldError,
)
from ..higgsfield import configured as hf_configured
from ..higgsfield import generate_scene_still as hf_generate_scene
from ..higgsfield import last_transport as hf_last_transport
from ..job_runtime import append_job_log
from ..manifest import load_theme, save_manifest
from ..models import Stage
from ..niches import image_style_prompt_suffix, resolve_image_style
from ..prompt_builder import build_and_write, hard_rules_report, read_prompt_files
from ..run_helpers import (
    invalidate_downstream,
    load_run_or_404,
    seed_options,
    set_wizard,
    wizard_bag,
)
from ..run_payload import build_run_payload, media_url, scene_option_notes_de
from ..wizard_config import wizard_get
from ..worker_errors import WorkerHttpError


def generate_scenes_sync(
    run_id: str,
    body: Any,
    *,
    job_id: str | None = None,
) -> dict[str, Any]:
    manifest = load_run_or_404(run_id)
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    look = wizard_get(wizard_bag(manifest), "look") or ""
    run_dir = Path(manifest.run_dir)
    existing = read_prompt_files(run_dir)
    wizard = wizard_bag(manifest)

    def _log(message: str) -> None:
        if job_id:
            append_job_log(job_id, message)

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
        set_wizard(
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
        set_wizard(manifest, prompts=existing)
    write_generation_plan(run_dir, theme, manifest.duration_minutes)

    if body.test_mode:
        set_wizard(manifest, test_mode=True, is_sample_run=True)
        seed_options(manifest, theme)
        set_wizard(manifest, step=3, test_mode=True, is_sample_run=True)
        manifest.stage = Stage.assets
        manifest.notes.append(
            "TESTMODUS: drei Sample-Kopien desselben Stills — kein Higgsfield"
        )
        save_manifest(manifest)
        return build_run_payload(manifest)

    if not hf_configured():
        raise WorkerHttpError(
            503,
            "Higgsfield nicht nutzbar. Default ist MCP (Plan-Credits). "
            "Optional: Testmodus für Sample-Kopien.",
        )

    niche_id = str(wizard_get(wizard, "nicheId") or "").strip() or None
    image_style = resolve_image_style(
        niche_id=niche_id, topic=manifest.topic or "", look=str(look or "")
    )
    style_suffix = image_style_prompt_suffix(image_style)
    # Scene cards: always Nano Banana 2.1 — never Soul (stale theme/API must not override).
    image_model = DEFAULT_IMAGE_MODEL
    theme.image_model = image_model

    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    stale_inbox = run_dir / "meta" / "mcp_inbox" / "scene.result.json"
    if stale_inbox.is_file():
        try:
            stale_inbox.unlink()
        except OSError:
            pass
    # Drop legacy banana/soul-only names from prior runs (options are 1..3).
    legacy_banana = raw / "scene_option_banana.png"
    if legacy_banana.is_file():
        try:
            legacy_banana.unlink()
        except OSError:
            pass

    scenes: list[dict[str, Any]] = []
    transport = "mcp"
    last_error: Exception | None = None
    scene_notes_de = scene_option_notes_de(wizard)

    import time as _time

    cache_bust = int(_time.time())
    _log(
        f"Szenen: {image_model} ×3 · style={image_style} · "
        f"res={SCENE_OPTION_RESOLUTION}"
    )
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
                prompt_suffix=style_suffix,
                resolution=SCENE_OPTION_RESOLUTION,
                seed=int(seed),
                inbox_key=inbox_key,
                model=image_model,
            )
            if scene_path.resolve() != dest.resolve():
                shutil.copy2(scene_path, dest)
            transport = hf_last_transport("scene") or transport
            prompt_text = (
                f"{prompt_lead}{theme.scene_prompt.strip()} {style_suffix}".strip()
            )
            try:
                file_bust = int(dest.stat().st_mtime)
            except OSError:
                file_bust = cache_bust
            scenes.append(
                {
                    "id": f"scene-{i}",
                    "label": (
                        f"{label} · banana ({transport}, "
                        f"{SCENE_OPTION_RESOLUTION}/{image_style})"
                    ),
                    "prompt": prompt_text,
                    "notes_de": scene_notes_de,
                    "file": f"raw/scene_option_{i}.png",
                    "url": media_url(manifest.run_id, f"raw/scene_option_{i}.png"),
                    "sample": False,
                    "is_sample": False,
                    "resolution": SCENE_OPTION_RESOLUTION,
                    "image_model": image_model,
                    "image_style": image_style,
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
                raise WorkerHttpError(
                    code,
                    f"Higgsfield-MCP fehlgeschlagen: {msg}. "
                    "Kein Soul-/Open-API-Fallback. Schritt bleibt offen.",
                ) from last_error
            raise WorkerHttpError(
                500,
                f"Higgsfield-Generierung fehlgeschlagen: {msg}. Schritt bleibt offen.",
            ) from last_error
        raise WorkerHttpError(
            503,
            f"Nur {len(scenes)}/3 Szenen-Optionen erzeugt ({msg}). "
            "Schritt bleibt offen — erneut „Option generieren“.",
        ) from last_error

    shutil.copy2(raw / "scene_option_1.png", raw / "scene_still.png")

    # Thumbnails are generated later via Banana (Titelbild erzeugen) — do not
    # seed fake warm/contrast/close copies of the scene still.
    invalidate_downstream(manifest, from_scene=True)
    set_wizard(
        manifest,
        scene_options=scenes,
        thumbnail_options=[],
        thumbnail_selected=None,
        scene_selected=None,
        step=3,
        test_mode=False,
        is_sample_run=False,
        image_model=image_model,
        image_style=image_style,
    )
    manifest.stage = Stage.assets
    manifest.notes.append(
        f"scene options ×3 via {image_model} "
        f"({SCENE_OPTION_RESOLUTION}, style={image_style})"
    )
    save_manifest(manifest)
    return build_run_payload(manifest)
