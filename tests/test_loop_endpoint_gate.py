"""Seedance first/last frame: SSIM < 0.65 discards the clip and blocks assemble."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.assemble_common import SeamCheckError
from pipeline.higgsfield import HiggsfieldError, generate_seedance_draft
from pipeline.loop_endpoint import (
    LOOP_ENDPOINT_MAX_ATTEMPTS,
    quarantine_rejected_loops,
    require_assemble_loop_endpoints,
)
from pipeline.models import RunManifest, Theme


def _qc(*, passed: bool, severity: str, ssim: float) -> dict:
    return {
        "passed": passed,
        "warning": severity == "warn",
        "severity": severity,
        "ssim_all": ssim,
        "message": f"SSIM All={ssim:.4f}",
    }


def _run_with_loop(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    raw = run_dir / "raw"
    raw.mkdir(parents=True)
    (raw / "loop.mp4").write_bytes(b"bad-loop")
    (raw / "loop_1080p.mp4").write_bytes(b"bad-1080")
    return run_dir


def test_fail_quarantines_and_blocks_assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = _run_with_loop(tmp_path)

    def fake_compare(video, work_dir=None, **_kwargs):
        return _qc(passed=False, severity="fail", ssim=0.3572)

    monkeypatch.setattr(
        "pipeline.loop_endpoint.ffmpeg_ops.compare_loop_endpoints",
        fake_compare,
    )
    with pytest.raises(SeamCheckError, match="Clip verworfen"):
        require_assemble_loop_endpoints(run_dir)

    assert not (run_dir / "raw" / "loop.mp4").exists()
    assert not (run_dir / "raw" / "loop_1080p.mp4").exists()
    assert (run_dir / "meta" / "loop_endpoint_rejected_loop.mp4").exists()
    assert (run_dir / "meta" / "loop_endpoint_qc.json").is_file()


def test_warn_band_does_not_block_assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = _run_with_loop(tmp_path)

    def fake_compare(video, work_dir=None, **_kwargs):
        return _qc(passed=True, severity="warn", ssim=0.70)

    monkeypatch.setattr(
        "pipeline.loop_endpoint.ffmpeg_ops.compare_loop_endpoints",
        fake_compare,
    )
    qc = require_assemble_loop_endpoints(run_dir)
    assert qc["severity"] == "warn"
    assert (run_dir / "raw" / "loop.mp4").exists()


def test_assemble_entrypoints_gate_before_build() -> None:
    root = Path(__file__).resolve().parents[1] / "pipeline"
    for name in ("assemble_draft.py", "assemble_final.py", "assemble_full.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "require_assemble_loop_endpoints(run_dir)" in text
    full = (root / "assemble_full.py").read_text(encoding="utf-8")
    body = full.split("def build_full", 1)[1]
    gate = body.index("require_assemble_loop_endpoints(run_dir)")
    music = body.index("ensure_music_bed(")
    assert gate < music


def test_generate_retries_until_endpoints_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "raw").mkdir(parents=True)
    (run_dir / "meta").mkdir(parents=True)
    manifest = RunManifest(
        run_id="gate-test",
        topic="test",
        theme_id="ambient",
        duration_minutes=1,
        run_dir=str(run_dir),
    )
    theme = Theme(
        id="ambient",
        title="t",
        title_de="t",
        description_de="d",
        scene_prompt="s",
        video_prompt="v",
        thumbnail_prompt="th",
    )
    calls = {"n": 0}

    def fake_once(*_args, **_kwargs):
        calls["n"] += 1
        path = run_dir / "raw" / "loop.mp4"
        path.write_bytes(b"clip")
        return path

    def fake_report(_manifest, _video):
        if calls["n"] < 2:
            return _qc(passed=False, severity="fail", ssim=0.35)
        return _qc(passed=True, severity="ok", ssim=0.91)

    monkeypatch.setattr(
        "pipeline.higgsfield._generate_seedance_draft_once", fake_once
    )
    monkeypatch.setattr(
        "pipeline.higgsfield._report_loop_endpoint_warning", fake_report
    )

    out = generate_seedance_draft(manifest, theme, force=True)
    assert out.exists()
    assert calls["n"] == 2


def test_generate_discards_after_max_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "raw").mkdir(parents=True)
    (run_dir / "meta").mkdir(parents=True)
    manifest = RunManifest(
        run_id="gate-fail",
        topic="test",
        theme_id="ambient",
        duration_minutes=1,
        run_dir=str(run_dir),
    )
    theme = Theme(
        id="ambient",
        title="t",
        title_de="t",
        description_de="d",
        scene_prompt="s",
        video_prompt="v",
        thumbnail_prompt="th",
    )

    calls = {"n": 0}

    def fake_once(*_args, **_kwargs):
        calls["n"] += 1
        path = run_dir / "raw" / "loop.mp4"
        path.write_bytes(b"clip")
        return path

    monkeypatch.setattr(
        "pipeline.higgsfield._generate_seedance_draft_once", fake_once
    )
    monkeypatch.setattr(
        "pipeline.higgsfield._report_loop_endpoint_warning",
        lambda *_a, **_k: _qc(passed=False, severity="fail", ssim=0.35),
    )

    with pytest.raises(HiggsfieldError, match="einem Retry"):
        generate_seedance_draft(manifest, theme, force=True)

    assert calls["n"] == 2
    assert not (run_dir / "raw" / "loop.mp4").exists()
    assert (run_dir / "meta" / "loop_endpoint_rejected_loop.mp4").exists()
    assert LOOP_ENDPOINT_MAX_ATTEMPTS == 2


def test_quarantine_leaves_unrelated_raw(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    raw = run_dir / "raw"
    raw.mkdir(parents=True)
    (raw / "loop.mp4").write_bytes(b"x")
    (raw / "scene_still.png").write_bytes(b"still")
    moved = quarantine_rejected_loops(run_dir)
    assert moved == ["loop.mp4"]
    assert (raw / "scene_still.png").exists()
