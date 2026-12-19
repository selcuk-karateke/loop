"""Job progress / ETA helpers — pure functions (no FastAPI).

Extracted from api.py (Split-Vertrag 18.12.2026, Schritt 1).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


def clamp_progress_pct(value: float | int) -> float:
    """Progress percent 0–100 with one decimal place."""
    return round(max(0.0, min(100.0, float(value))), 1)


_MINUTE_LABEL_RE = re.compile(
    r"\s*·\s*Minute\s+\d+\s+von\s+\d+",
    flags=re.IGNORECASE,
)

_NOCH_LABEL_RE = re.compile(
    r"\s*·\s*noch\s+\d+:\d{2}(?::\d{2})?\s*$",
    flags=re.IGNORECASE,
)


def strip_minute_label(step: str | None) -> str:
    """Remove fixed 'Minute X von Y' content labels — not wall-clock time."""
    return _MINUTE_LABEL_RE.sub("", str(step or "")).strip(" ·")


def parse_iso_to_epoch(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def format_remaining_label(seconds: float | None) -> str:
    if seconds is None:
        return ""
    sec = max(0, int(round(float(seconds))))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"noch {h}:{m:02d}:{s:02d}"
    return f"noch {m}:{s:02d}"


def compute_job_eta(
    *,
    started_at: Any,
    percent: float | int | None,
    now_epoch: float | None = None,
    min_percent: float = 1.0,
) -> dict[str, float | None]:
    """
    Real wall-clock estimate from elapsed / progress.
    remaining = elapsed * (100 - pct) / pct
    """
    started = parse_iso_to_epoch(started_at)
    now = float(
        now_epoch
        if now_epoch is not None
        else datetime.now(timezone.utc).timestamp()
    )
    if started is None or started > now:
        return {
            "elapsed_seconds": None,
            "eta_seconds": None,
            "eta_total_seconds": None,
        }
    elapsed = max(0.0, now - started)
    try:
        pct = float(percent) if percent is not None else 0.0
    except (TypeError, ValueError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))
    if pct < float(min_percent) or pct >= 100.0:
        return {
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": 0.0 if pct >= 100.0 else None,
            "eta_total_seconds": round(elapsed, 1) if pct >= 100.0 else None,
        }
    total = elapsed / (pct / 100.0)
    remaining = max(0.0, total - elapsed)
    return {
        "elapsed_seconds": round(elapsed, 1),
        "eta_seconds": round(remaining, 1),
        "eta_total_seconds": round(total, 1),
    }


def step_base_label(job: dict[str, Any], step: str | None = None) -> str:
    """Stable step text without Minute-label or ticking 'noch …' suffix."""
    raw = (
        step
        if step is not None
        else (
            job.get("progress_step_key")
            or job.get("progress_step")
            or job.get("step")
            or ""
        )
    )
    base = strip_minute_label(str(raw))
    return _NOCH_LABEL_RE.sub("", base).strip(" ·")


def apply_eta_to_job(job: dict[str, Any], *, now_epoch: float | None = None) -> None:
    """Write elapsed/eta fields; rewrite step label with live remaining time."""
    started = job.get("started_at") or job.get("created_at")
    pct = job.get("progress_percent")
    if pct is None:
        pct = job.get("progress")
    eta = compute_job_eta(started_at=started, percent=pct, now_epoch=now_epoch)
    job["elapsed_seconds"] = eta["elapsed_seconds"]
    override = job.get("eta_override_seconds")
    override_at = job.get("eta_override_at")
    if isinstance(override, (int, float)) and override >= 0:
        now = float(
            now_epoch
            if now_epoch is not None
            else datetime.now(timezone.utc).timestamp()
        )
        stamped = parse_iso_to_epoch(override_at) if override_at else None
        drifted = 0.0 if stamped is None else max(0.0, now - stamped)
        job["eta_seconds"] = round(max(0.0, float(override) - drifted), 1)
        elapsed = eta["elapsed_seconds"]
        if isinstance(elapsed, (int, float)):
            job["eta_total_seconds"] = round(float(elapsed) + float(job["eta_seconds"]), 1)
        else:
            job["eta_total_seconds"] = eta["eta_total_seconds"]
    else:
        job["eta_seconds"] = eta["eta_seconds"]
        job["eta_total_seconds"] = eta["eta_total_seconds"]
    base = step_base_label(job)
    step_key = base
    prev_key = str(job.get("progress_step_key") or "")
    if step_key and step_key != prev_key:
        job["progress_step_key"] = step_key
        job["step_started_at"] = datetime.now(timezone.utc).isoformat()
    if base:
        rem_label = format_remaining_label(eta["eta_seconds"])
        labeled = f"{base} · {rem_label}" if rem_label else base
        job["progress_step"] = labeled
        job["step"] = labeled
    apply_section_etas(job)


def _as_seconds(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


_SECTION_KEYS = ("warteschlange", "upload", "metadaten")


def section_etas_from_overall(
    sections: dict[str, Any] | None,
    *,
    elapsed_seconds: float | None,
    eta_seconds: float | None,
) -> dict[str, dict[str, float | None]]:
    """
    Split overall elapsed/remaining across sections in proportion to
    done vs. left percent. No per-section clock — coarse, not a precise timer.
    """
    norm = normalize_progress_sections(sections)
    done = [float(norm[key]) / 100.0 for key in _SECTION_KEYS]
    left = [max(0.0, 1.0 - part) for part in done]
    sum_done = sum(done)
    sum_left = sum(left)
    elapsed = None if elapsed_seconds is None else float(elapsed_seconds)
    remaining = None if eta_seconds is None else float(eta_seconds)
    out: dict[str, dict[str, float | None]] = {}
    for index, key in enumerate(_SECTION_KEYS):
        if elapsed is None:
            elapsed_i: float | None = None
        elif sum_done <= 0.0:
            elapsed_i = 0.0
        else:
            elapsed_i = round(elapsed * (done[index] / sum_done), 1)
        if left[index] <= 0.0:
            eta_i: float | None = 0.0
        elif remaining is None or remaining <= 0.0 or sum_left <= 0.0:
            eta_i = None
        else:
            eta_i = round(remaining * (left[index] / sum_left), 1)
        out[key] = {"eta_seconds": eta_i, "elapsed_seconds": elapsed_i}
    return out


def apply_section_etas(job: dict[str, Any]) -> None:
    """Write progress_section_etas from the job's overall elapsed/eta."""
    sections = job.get("progress_sections")
    job["progress_section_etas"] = section_etas_from_overall(
        sections if isinstance(sections, dict) else None,
        elapsed_seconds=_as_seconds(job.get("elapsed_seconds")),
        eta_seconds=_as_seconds(job.get("eta_seconds")),
    )


def normalize_progress_sections(
    sections: dict[str, Any] | None,
) -> dict[str, float]:
    """Warteschlange / Upload / Metadaten — each with one decimal place."""
    src = sections if isinstance(sections, dict) else {}
    return {
        "warteschlange": clamp_progress_pct(src.get("warteschlange", 0)),
        "upload": clamp_progress_pct(src.get("upload", 0)),
        "metadaten": clamp_progress_pct(src.get("metadaten", 0)),
    }


def default_progress_sections(
    status: str,
    *,
    overall: float | int | None = None,
) -> dict[str, float]:
    """
    Section percents for job payload (instead of a single opaque number).
    overall is used only while status == running.
    """
    st = (status or "").strip().lower()
    if st == "queued":
        return normalize_progress_sections(
            {"warteschlange": 8.0, "upload": 0.0, "metadaten": 0.0}
        )
    if st == "completed":
        return normalize_progress_sections(
            {"warteschlange": 100.0, "upload": 100.0, "metadaten": 100.0}
        )
    if st == "failed":
        return normalize_progress_sections(
            {"warteschlange": 100.0, "upload": 0.0, "metadaten": 0.0}
        )
    o = clamp_progress_pct(overall if overall is not None else 45.0)
    if o <= 12.0:
        upload, meta = 0.0, 0.0
    elif o < 70.0:
        upload = clamp_progress_pct(((o - 12.0) / 58.0) * 100.0)
        meta = 0.0
    elif o < 95.0:
        upload = 100.0
        meta = clamp_progress_pct(((o - 70.0) / 25.0) * 100.0)
    else:
        upload, meta = 100.0, 100.0
    return normalize_progress_sections(
        {"warteschlange": 100.0, "upload": upload, "metadaten": meta}
    )
