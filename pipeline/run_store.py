"""Run filesystem + wizard bag access (Model layer).

MVC: no HTTPException here — callers (api View/Control) map errors to HTTP.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .manifest import ROOT, load_manifest
from .models import RunManifest


class RunNotFound(LookupError):
    """Raised when ``runs/<run_id>/`` does not exist."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        super().__init__(f"Run not found: {run_id}")


def run_dir(run_id: str) -> Path:
    path = ROOT / "runs" / run_id
    if not path.exists():
        raise RunNotFound(run_id)
    return path


def load_run(run_id: str) -> RunManifest:
    return load_manifest(run_dir(run_id))


def wizard_bag(manifest: RunManifest) -> dict[str, Any]:
    return (manifest.research or {}).get("wizard") or {}


def update_wizard(manifest: RunManifest, **kwargs: Any) -> None:
    research = dict(manifest.research or {})
    wizard = dict(research.get("wizard") or {})
    wizard.update(kwargs)
    research["wizard"] = wizard
    manifest.research = research
