"""Create-run background worker (Control). Moved from api.py."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..assemble import write_generation_plan
from ..job_runtime import append_job_log
from ..manifest import ROOT, load_theme, save_manifest, slugify
from ..prompt_builder import build_and_write, hard_rules_report
from ..research import research_topic
from ..run_helpers import load_run_or_404, set_wizard, wizard_bag
from ..run_payload import build_run_payload
from ..worker_errors import WorkerHttpError


def create_run_finish(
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
    manifest = load_run_or_404(run_id)
    run_dir = Path(manifest.run_dir)
    topic = manifest.topic
    theme = load_theme(theme_id=manifest.theme_id, topic=topic)
    if look.strip():
        theme.description_de = (
            f"{theme.description_de.strip()}\nLook: {look.strip()}"
        )

    def _log(message: str) -> None:
        if job_id:
            append_job_log(job_id, message)

    # Research BEFORE prompts so Seedance/meta consume YouTube signals.
    if not skip_research:
        _log("Create-Run: Recherche vor Prompt-Bau…")
        research = research_topic(topic, run_dir / "meta")
        wizard = wizard_bag(manifest)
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
        manifest.research = {**research, "wizard": wizard_bag(manifest)}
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
        raise WorkerHttpError(503, str(exc)) from exc

    if built.get("topic"):
        topic = str(built["topic"])
        theme.title = topic
        theme.title_de = topic
        theme.id = slugify(topic)
        manifest.topic = topic
        manifest.theme_id = theme.id
        # Search-intent title can still be refined in write_package_copy;
        # seed with topic enriched by research keywords when available.
        from ..upload_defaults import format_youtube_title
        from ..research import extract_research_prompt_signals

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

    set_wizard(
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
    return build_run_payload(manifest)
