"""Prompt-regenerate worker (Control). Moved from api.py."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..assemble import write_generation_plan
from ..job_runtime import append_job_log
from ..manifest import load_theme, save_manifest
from ..prompt_builder import build_and_write, hard_rules_report
from ..run_helpers import load_run_or_404, set_wizard, wizard_bag
from ..run_payload import build_run_payload
from ..wizard_config import step_floor, wizard_get
from ..worker_errors import WorkerHttpError


def regenerate_prompts_sync(
    run_id: str, *, job_id: str | None = None
) -> dict[str, Any]:
    manifest = load_run_or_404(run_id)
    run_dir = Path(manifest.run_dir)
    look = str(wizard_get(wizard_bag(manifest), "look") or "")
    theme = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)

    def _log(message: str) -> None:
        if job_id:
            append_job_log(job_id, message)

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
        raise WorkerHttpError(503, str(exc)) from exc

    if built.get("topic"):
        topic = str(built["topic"])
        theme.title = topic
        theme.title_de = topic
        manifest.topic = topic
        from ..research import extract_research_prompt_signals
        from ..upload_defaults import format_youtube_title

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
    set_wizard(
        manifest,
        research_signals=built.get("research_signals") or {},
        prompts=built["prompts"],
        prompt_source=built.get("source"),
        prompt_slots=built.get("slots") or {},
        hard_rules=rules,
        prompt_review=built.get("prompt_review") or {},
        prompts_edited=False,
        step=max(
            int(wizard_get(wizard_bag(manifest), "step", 1) or 1),
            step_floor("afterScenes"),
        ),
    )
    save_manifest(manifest)
    payload = build_run_payload(manifest)
    payload["hard_rules"] = rules
    payload["prompt_review"] = built.get("prompt_review") or {}
    return payload
