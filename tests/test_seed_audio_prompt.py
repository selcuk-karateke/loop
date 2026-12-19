"""Seed Audio prompts stay short — no look essay / path notes."""

from pathlib import Path

from pipeline.higgsfield import _seed_audio_prompt
from pipeline.models import RunManifest, Theme


def test_seed_audio_prompt_skips_look_and_notes(tmp_path: Path) -> None:
    run_dir = tmp_path
    (run_dir / "meta").mkdir(parents=True)
    (run_dir / "meta" / "prompts.json").write_text(
        '{"slots": {"schauplatz": "Ruhiger Garten", "geraeusche": "Sanfte Flote"}}',
        encoding="utf-8",
    )
    manifest = RunManifest(
        run_id="t",
        run_dir=str(run_dir),
        theme_id="ancient-flute-vibes",
        topic="Verborgene Floetenklaenge",
        duration_minutes=60,
        notes=[
            "thumbnail: A:/Repos/loop/runs/x/out/thumbnail.png",
            "seedance: loop.mp4",
        ],
    )
    theme = Theme(
        id="ancient-flute-vibes",
        title="Ancient Flute Vibes",
        title_de="Alte Floete",
        description_de="test",
        scene_prompt="garden",
        video_prompt="loop",
        thumbnail_prompt="thumb",
    )
    prompt = _seed_audio_prompt(manifest, theme, None)
    assert "thumbnail:" not in prompt
    assert "Look/atmosphere" not in prompt
    assert "soft continuous sleep ambient" in prompt.lower()
    assert "Garten" in prompt or "Flote" in prompt or "flute" in prompt.lower()
    assert len(prompt) < 360
