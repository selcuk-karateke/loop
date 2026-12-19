"""Langvideo must not cut Ken-Burns stills into the Seedance loop."""

from pathlib import Path

import pytest

from pipeline.assemble_final import _scene_variation_units
from pipeline.ffmpeg_ops import FFmpegError, ken_burns_from_still


def test_langvideo_units_are_seedance_only(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    raw = run_dir / "raw"
    raw.mkdir(parents=True)
    (raw / "scene_still.png").write_bytes(b"still")
    unit = tmp_path / "final_unit_1080p_video.mp4"
    unit.write_bytes(b"seedance")

    units = _scene_variation_units(run_dir, primary_unit=unit, unit_dur=5.0)

    assert units == [unit]
    assert not (run_dir / "full" / "kenburns_push_variant.mp4").exists()


def test_ken_burns_from_still_is_disabled(tmp_path: Path) -> None:
    still = tmp_path / "scene_still.png"
    still.write_bytes(b"still")
    with pytest.raises(FFmpegError, match="deaktiviert"):
        ken_burns_from_still(still, tmp_path / "kenburns_push_variant.mp4")


def test_assemble_paths_do_not_push_in_or_ken_burns() -> None:
    root = Path(__file__).resolve().parents[1] / "pipeline"
    for name in ("assemble_final.py", "assemble_full.py", "assemble_draft.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "ken_burns_from_still" not in text
        assert "apply_subtle_push_in" not in text
        assert "kenburns_push_variant" not in text
