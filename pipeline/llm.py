"""OpenRouter chat-completions client for Loop example generation."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from .access import load_project_env, _PLACEHOLDERS

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Cheap, widely available default on OpenRouter
DEFAULT_MODEL = "openai/gpt-4o-mini"
CATEGORIES = ("Schlaf", "Affirmation", "Ambient", "Lofi", "Natur")

FALLBACK_EXAMPLES: list[dict[str, str]] = [
    {
        "id": "schlaf-regen",
        "category": "Schlaf",
        "topic": "Regen & Kamin",
        "look": "Holzhütte, Kaminlicht, Regen am Fenster, ruhige Amber-Töne",
    },
    {
        "id": "affirmation-morgen",
        "category": "Affirmation",
        "topic": "Morgen-Affirmationen",
        "look": "Helles Softlicht, sanfte Pastelltöne, ruhige Textflächen, clean",
    },
    {
        "id": "ambient-weltraum",
        "category": "Ambient",
        "topic": "Weltraum Ambient",
        "look": "Tiefer Weltraum, langsame Sterne, kühle Blau-Schwarz-Palette",
    },
    {
        "id": "lofi-studie",
        "category": "Lofi",
        "topic": "Lofi Study Room",
        "look": "Schreibtisch bei Nacht, warmes Lampenlicht, Regenfenster, analog",
    },
    {
        "id": "natur-bach",
        "category": "Natur",
        "topic": "Bachlauf im Wald",
        "look": "Moosiger Wald, fließendes Wasser, weiches Tageslicht, Grün-Töne",
    },
]


def openrouter_api_key() -> str | None:
    load_project_env()
    val = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def resolve_model(explicit: str | None = None) -> str:
    load_project_env()
    if explicit and explicit.strip():
        return explicit.strip()
    env_model = (os.environ.get("OPENROUTER_MODEL") or "").strip()
    return env_model or DEFAULT_MODEL


def chat_completion(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.8,
    max_tokens: int = 1200,
    timeout: float = 45.0,
) -> dict[str, Any]:
    """
    Call OpenRouter chat/completions.
    Returns {ok, model, content, error, status_code} — never includes the API key.
    """
    key = openrouter_api_key()
    if not key:
        return {
            "ok": False,
            "model": resolve_model(model),
            "content": None,
            "error": "OPENROUTER_API_KEY fehlt",
            "status_code": None,
        }
    use_model = resolve_model(model)
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://127.0.0.1:4317",
        "X-Title": "Loop Pipeline",
    }
    payload = {
        "model": use_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(OPENROUTER_URL, headers=headers, json=payload)
        status = resp.status_code
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text[:400]}
        if status >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            msg = (
                err.get("message")
                if isinstance(err, dict)
                else (resp.text[:300] or f"HTTP {status}")
            )
            return {
                "ok": False,
                "model": use_model,
                "content": None,
                "error": str(msg),
                "status_code": status,
            }
        choices = data.get("choices") or []
        content = None
        if choices:
            content = (choices[0].get("message") or {}).get("content")
        return {
            "ok": True,
            "model": use_model,
            "content": content,
            "error": None,
            "status_code": status,
            "usage": data.get("usage"),
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "model": use_model,
            "content": None,
            "error": f"{type(exc).__name__}: {exc}",
            "status_code": None,
        }


def _slug(value: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß\-]+", "-", value.strip().lower())
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:48] or "beispiel"


def _parse_examples_json(content: str) -> list[dict[str, str]]:
    text = (content or "").strip()
    if not text:
        return []
    # Strip markdown fences if present
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Try to find first JSON array
        start = text.find("[")
        end = text.rfind("]")
        if start >= 0 and end > start:
            data = json.loads(text[start : end + 1])
        else:
            return []
    if isinstance(data, dict) and "examples" in data:
        data = data["examples"]
    if not isinstance(data, list):
        return []
    out: list[dict[str, str]] = []
    for i, row in enumerate(data):
        if not isinstance(row, dict):
            continue
        category = str(row.get("category") or "").strip() or "Ambient"
        topic = str(row.get("topic") or "").strip()
        look = str(row.get("look") or "").strip()
        if not topic or not look:
            continue
        out.append(
            {
                "id": str(row.get("id") or f"{_slug(category)}-{_slug(topic)}-{i+1}"),
                "category": category,
                "topic": topic,
                "look": look,
            }
        )
    return out


def generate_look_examples(
    *,
    topic_hint: str = "",
    model: str | None = None,
    per_category: int = 1,
) -> dict[str, Any]:
    """
    Generate fresh topic/look examples for the five Loop categories.
    Falls back to FALLBACK_EXAMPLES when OpenRouter is unavailable.
    """
    per_category = max(3, min(5, int(per_category)))

    if not openrouter_api_key():
        return {
            "ok": True,
            "source": "fallback",
            "model": None,
            "examples": list(FALLBACK_EXAMPLES),
            "error": None,
            "note": "Kein OPENROUTER_API_KEY — feste Fallback-Beispiele",
        }

    hint = topic_hint.strip() or "Schlafvideos / Loop-Videos allgemein"
    system = (
        "Du hilfst bei Loop-Videos (Schlaf, Affirmation, Ambient, Lofi, Natur). "
        "Antworte NUR mit gültigem JSON-Array, kein Markdown, kein Kommentar."
    )
    user = (
        f"Erzeuge genau {per_category} frische Beispiel-Optionen PRO Kategorie "
        f"für die Kategorien: {', '.join(CATEGORIES)}. "
        f"Gesamt also {per_category * len(CATEGORIES)} Objekte. "
        f"Kontext/Thema des Nutzers: {hint!r}. "
        "Jedes Objekt: "
        '{"id":"slug","category":"Schlaf|Affirmation|Ambient|Lofi|Natur",'
        '"topic":"kurzer Titel DE/EN","look":"1 Satz Bildsprache/Licht/Farben"}. '
        "Variiere stark, keine Duplikate, realistisch für KI-Video-Loops."
    )
    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        model=model,
        temperature=0.9,
        max_tokens=2500,
    )
    if not result["ok"]:
        return {
            "ok": False,
            "source": "fallback",
            "model": result.get("model"),
            "examples": list(FALLBACK_EXAMPLES),
            "error": result.get("error"),
            "status_code": result.get("status_code"),
            "note": "OpenRouter fehlgeschlagen — Fallback-Beispiele",
        }

    examples = _parse_examples_json(result.get("content") or "")
    if len(examples) < 3:
        return {
            "ok": False,
            "source": "fallback",
            "model": result.get("model"),
            "examples": list(FALLBACK_EXAMPLES),
            "error": "LLM-Antwort nicht parsebar oder zu kurz",
            "note": "Parse-Fehler — Fallback-Beispiele",
        }

    return {
        "ok": True,
        "source": "openrouter",
        "model": result.get("model"),
        "examples": examples,
        "error": None,
        "note": f"{len(examples)} Beispiele via OpenRouter",
        "usage": result.get("usage"),
    }
