"""Load shared wizard constants from config/wizard.json (same source as web)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _ROOT / "config" / "wizard.json"


@lru_cache(maxsize=1)
def load_wizard_config() -> dict[str, Any]:
    raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError(f"Invalid wizard config: {_CONFIG_PATH}")
    return raw


def wizard_field(name: str) -> str:
    fields = load_wizard_config().get("runFields") or {}
    key = fields.get(name)
    if not key:
        raise KeyError(f"wizard runFields missing: {name}")
    return str(key)


def wizard_endpoint(name: str) -> str:
    endpoints = load_wizard_config().get("endpoints") or {}
    path = endpoints.get(name)
    if not path:
        raise KeyError(f"wizard endpoints missing: {name}")
    return str(path)


def wizard_get(bag: dict[str, Any] | None, field_name: str, default: Any = None) -> Any:
    if not bag:
        return default
    return bag.get(wizard_field(field_name), default)


def step_floor(name: str) -> int:
    floors = load_wizard_config().get("stepFloors") or {}
    return int(floors.get(name) or 1)


def preferred_score_weights() -> dict[str, int]:
    raw = load_wizard_config().get("preferredScore") or {}
    return {
        "activeJobBonus": int(raw.get("activeJobBonus") or 3),
        "musicBonus": int(raw.get("musicBonus") or 1),
        "draftBonus": int(raw.get("draftBonus") or 1),
        "midStepBonus": int(raw.get("midStepBonus") or 1),
        "midStepMin": int(raw.get("midStepMin") or 3),
    }


def stage_ids() -> list[int]:
    stages = load_wizard_config().get("stages") or []
    return [int(s["id"]) for s in stages if isinstance(s, dict) and "id" in s]


def step_min() -> int:
    ids = stage_ids()
    return min(ids) if ids else 1


def step_max() -> int:
    ids = stage_ids()
    return max(ids) if ids else 7
