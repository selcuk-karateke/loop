"""Work-based ETA override must beat the linear percent estimate."""

from datetime import datetime

from pipeline.job_progress import apply_eta_to_job


def test_eta_override_counts_down() -> None:
    job = {
        "started_at": "2026-12-19T01:00:00+00:00",
        "progress_percent": 89.0,
        "progress_step": "Creator-Loop-Block · 106.5s / 120.0s",
        "eta_override_seconds": 180.0,
        "eta_override_at": "2026-12-19T01:16:00+00:00",
    }
    stamp = datetime.fromisoformat("2026-12-19T01:16:00+00:00").timestamp()
    apply_eta_to_job(job, now_epoch=stamp + 40.0)
    assert job["eta_seconds"] == 140.0
    assert "noch" in str(job.get("progress_step") or "")
