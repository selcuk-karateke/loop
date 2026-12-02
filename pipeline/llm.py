"""OpenRouter chat-completions client for Loop example / prompt generation."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from .access import load_project_env, _PLACEHOLDERS

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-4o-mini"
CATEGORIES = ("Schlaf", "Affirmation", "Ambient", "Lofi", "Natur")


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
    from .manifest import slugify

    return (slugify(value) or "beispiel")[:48]


def _sanitize_json_control_chars(text: str) -> str:
    """
    LLM JSON often contains raw newlines/tabs inside strings (illegal in JSON).
    Flatten all control chars to spaces so json.loads can succeed.
    """
    return "".join(ch if ord(ch) >= 32 else " " for ch in text)


def _loads_json_lenient(content: str, *, prefer: str = "auto") -> Any:
    """
    Parse LLM JSON without raising. Strips fences, extracts array/object,
    sanitizes illegal control characters. Returns None on failure.
    """
    text = (content or "").strip()
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()

    candidates: list[str] = [text]
    if prefer in ("auto", "array"):
        start, end = text.find("["), text.rfind("]")
        if start >= 0 and end > start:
            candidates.append(text[start : end + 1])
    if prefer in ("auto", "object"):
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            candidates.append(text[start : end + 1])

    seen: set[str] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        for attempt in (cand, _sanitize_json_control_chars(cand)):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError:
                continue
    return None


def _parse_examples_json(content: str) -> list[dict[str, str]]:
    data = _loads_json_lenient(content, prefer="array")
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
        # Collapse accidental newlines from sanitized LLM output
        topic = re.sub(r"\s+", " ", topic).strip()
        look = re.sub(r"\s+", " ", look).strip()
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
    """Fresh topic/look examples via OpenRouter only — empty list on failure."""
    per_category = max(3, min(5, int(per_category)))

    if not openrouter_api_key():
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "examples": [],
            "error": "OPENROUTER_API_KEY fehlt",
            "note": "Keine Beispiele — OpenRouter nicht konfiguriert",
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
            "source": "openrouter",
            "model": result.get("model"),
            "examples": [],
            "error": result.get("error"),
            "status_code": result.get("status_code"),
            "note": "OpenRouter fehlgeschlagen — keine Beispiele",
        }

    examples = _parse_examples_json(result.get("content") or "")
    if len(examples) < 3:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "examples": [],
            "error": "LLM-Antwort nicht parsebar oder zu kurz",
            "note": "Parse-Fehler — keine Beispiele",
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


def generate_look_variants_for_topic(
    *,
    topic: str,
    count: int = 5,
    model: str | None = None,
) -> dict[str, Any]:
    """Look options for one topic — OpenRouter only, empty on failure."""
    topic = (topic or "").strip()
    count = max(3, min(8, int(count)))
    if not topic:
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "looks": [],
            "error": "Thema fehlt",
            "note": "Kein Thema — keine Look-Varianten",
        }

    if not openrouter_api_key():
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "looks": [],
            "error": "OPENROUTER_API_KEY fehlt",
            "note": "Keine Look-Varianten — OpenRouter nicht konfiguriert",
        }

    system = (
        "Du schlägst Bild-Looks für Loop-/Sleep-/Affirmation-Videos vor. "
        "Antworte NUR mit gültigem JSON-Array aus Strings, kein Markdown."
    )
    user = (
        f"Thema (fest): {topic!r}. "
        f"Erzeuge genau {count} unterschiedliche Look-Beschreibungen "
        "(je 1–2 Sätze: Licht, Farben, Setting, Stimmung). "
        "Kein Text im Bild, keine Personen, geeignet für KI-Bildgenerierung. "
        "Nur JSON-Array wie [\"Look A…\",\"Look B…\"]."
    )
    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        model=model,
        temperature=0.85,
        max_tokens=1200,
    )
    if not result["ok"]:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "looks": [],
            "error": result.get("error"),
            "note": "OpenRouter fehlgeschlagen — keine Looks",
        }

    looks: list[str] = []
    content = result.get("content") or ""
    data = _loads_json_lenient(content, prefer="array")
    if isinstance(data, list):
        for item in data:
            if isinstance(item, str) and item.strip():
                looks.append(re.sub(r"\s+", " ", item).strip())
            elif isinstance(item, dict) and item.get("look"):
                looks.append(re.sub(r"\s+", " ", str(item["look"])).strip())

    if len(looks) < 2:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "looks": [],
            "error": "LLM-Looks nicht parsebar",
            "note": "Parse-Fehler — keine Looks",
        }

    return {
        "ok": True,
        "source": "openrouter",
        "model": result.get("model"),
        "looks": looks[:count],
        "error": None,
        "note": f"{len(looks[:count])} Look-Varianten für „{topic}“",
        "usage": result.get("usage"),
    }


def generate_prompt_slots(
    *,
    topic: str = "",
    look: str = "",
    model: str | None = None,
) -> dict[str, Any]:
    """
    LLM invents / fills prompt slots. If topic/look empty, invents them too.
    No YAML / hardcoded scene content.
    """
    if not openrouter_api_key():
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "slots": {},
            "topic": topic,
            "look": look,
            "error": "OPENROUTER_API_KEY fehlt",
        }

    system = (
        "Du planst Loop-/Schlaf-/Affirmation-Videos. "
        "Antworte NUR mit einem JSON-Objekt (kein Markdown) mit Schlüsseln: "
        "topic, look, schauplatz, licht, motiv, perspektive, bewegte_elemente, geraeusche. "
        "Regeln: 16:9; Fensterregel warm innen / kalt außen; ein Ankerobjekt; "
        "keine Personen; Bewegung durchgehend sichtbar (kein Standbild); "
        "deutsche Schreibweise bei Affirmationstext (z.B. „Glaube an dich selbst“); "
        "geraeusche = nur weiches Ambient (Regenprasseln, sanftes Kamin-Knistern), "
        "niemals Holzhacken/Schläge/Impulsgeräusche."
    )
    user = (
        f"Gegebenes Thema (darf leer sein → erfinde eines): {topic!r}\n"
        f"Gegebener Look (darf leer sein → erfinde einen): {look!r}\n"
        "Fülle alle Slot-Werte kurz und konkret (DE)."
    )
    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        model=model,
        temperature=0.7,
        max_tokens=1200,
    )
    if not result.get("ok"):
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "slots": {},
            "topic": topic,
            "look": look,
            "error": result.get("error"),
        }

    content = result.get("content") or ""
    data = _loads_json_lenient(content, prefer="object")
    if data is None:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "slots": {},
            "topic": topic,
            "look": look,
            "error": "LLM-Slots nicht parsebar",
        }

    if not isinstance(data, dict):
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "slots": {},
            "topic": topic,
            "look": look,
            "error": "LLM-Slots kein Objekt",
        }

    out_topic = str(data.get("topic") or topic or "").strip()
    out_look = str(data.get("look") or look or "").strip()
    slots = {
        "thema": out_topic or "Loop-Video",
        "schauplatz": str(data.get("schauplatz") or "").strip(),
        "look": out_look,
        "licht": str(data.get("licht") or "").strip(),
        "motiv": str(data.get("motiv") or "").strip(),
        "perspektive": str(data.get("perspektive") or "").strip(),
        "bewegte_elemente": str(data.get("bewegte_elemente") or "").strip(),
        "geraeusche": str(data.get("geraeusche") or "").strip(),
        "zweck": "Schlaf- und Entspannungsvideo ohne Kommentar",
        "keywords": "sleep, ambient, loop",
    }
    missing = [k for k, v in slots.items() if k in {
        "schauplatz", "licht", "motiv", "perspektive", "bewegte_elemente", "geraeusche"
    } and not v]
    if missing:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "slots": slots,
            "topic": out_topic,
            "look": out_look,
            "error": f"Unvollständige Slots: {', '.join(missing)}",
        }

    return {
        "ok": True,
        "source": "openrouter",
        "model": result.get("model"),
        "slots": slots,
        "topic": out_topic,
        "look": out_look,
        "error": None,
        "usage": result.get("usage"),
    }
