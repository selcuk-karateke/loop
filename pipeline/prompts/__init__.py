"""Per-language prompt packs for Loop (one JSON file per language)."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPTS_DIR = Path(__file__).resolve().parent
DEFAULT_LANG = "de"
SUPPORTED_LANGS = ("de", "en")


def resolve_prompt_lang(lang: str | None = None) -> str:
    raw = (lang or os.environ.get("LOOP_PROMPT_LANG") or DEFAULT_LANG).strip().lower()
    code = (raw.split("-", 1)[0] or DEFAULT_LANG)[:2]
    if code not in SUPPORTED_LANGS:
        return DEFAULT_LANG
    return code


@lru_cache(maxsize=8)
def load_prompt_pack(lang: str | None = None) -> dict[str, Any]:
    """Load ``prompts/<lang>.json``. Falls back to German if missing/invalid."""
    code = resolve_prompt_lang(lang)
    path = PROMPTS_DIR / f"{code}.json"
    if not path.is_file():
        path = PROMPTS_DIR / f"{DEFAULT_LANG}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Prompt pack must be a JSON object: {path}")
    return data


def clear_prompt_pack_cache() -> None:
    load_prompt_pack.cache_clear()
