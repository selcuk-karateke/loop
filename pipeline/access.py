"""Access / API-key presence checks (never expose secret values)."""

from __future__ import annotations

import os
from typing import Any

from .ffmpeg_ops import require_ffmpeg


# Env var names the pipeline may read. Values are never returned.
_ACCESS_DEFS: list[dict[str, Any]] = [
    {
        "id": "ffmpeg",
        "name": "FFmpeg",
        "kind": "tool",
        "required": True,
        "required_label": "Pflicht",
        "env": (),
        "detail": "Lokal für Mix, Draft, Seam-Check und Langvideo",
    },
    {
        "id": "higgsfield",
        "name": "Higgsfield",
        "kind": "api_key",
        "required": True,
        "required_label": "Pflicht",
        "env": ("HIGGSFIELD_API_KEY", "HF_API_KEY"),
        "detail": "Bild, Video-Loop, Finalize; ohne Key nur Beispieldaten",
    },
    {
        "id": "epidemic",
        "name": "Epidemic Sound",
        "kind": "api_key",
        "required": False,
        "required_label": "Optional",
        "env": ("EPIDEMIC_SOUND_API_KEY", "EPIDEMIC_API_KEY"),
        "detail": "Separate Umgebungsgeräusche; oft über Higgsfield MCP",
    },
    {
        "id": "youtube_data",
        "name": "YouTube Data API",
        "kind": "api_key",
        "required": False,
        "required_label": "Optional",
        "env": ("YOUTUBE_API_KEY", "YOUTUBE_DATA_API_KEY", "GOOGLE_API_KEY"),
        "detail": "Recherche mit Views; ohne Key nur HTML-Scrape oder Skip",
    },
]


def _env_set(names: tuple[str, ...]) -> bool:
    for name in names:
        val = os.environ.get(name)
        if val is not None and str(val).strip():
            return True
    return False


def _ffmpeg_ok() -> bool:
    try:
        require_ffmpeg()
        return True
    except Exception:  # noqa: BLE001
        return False


def access_status() -> dict[str, Any]:
    """Return which pipeline accesses are set — never include secret values."""
    items: list[dict[str, Any]] = []
    for spec in _ACCESS_DEFS:
        if spec["id"] == "ffmpeg":
            present = _ffmpeg_ok()
            env_checked: list[str] = []
        else:
            env_checked = list(spec["env"])
            present = _env_set(spec["env"])
        items.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "kind": spec["kind"],
                "required": bool(spec["required"]),
                "required_label": spec["required_label"],
                "set": present,
                "detail": spec["detail"],
                # Only names of env vars we look for — never values
                "env_vars": env_checked,
            }
        )
    missing = [i for i in items if not i["set"]]
    missing_required = [i for i in missing if i["required"]]
    return {
        "items": items,
        "missing": missing,
        "missing_required": missing_required,
        "all_required_set": len(missing_required) == 0,
        "all_set": len(missing) == 0,
    }
