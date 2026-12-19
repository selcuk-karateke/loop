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
    per_category = max(1, min(5, int(per_category)))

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
    if len(examples) < 1:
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


def niche_label_is_sensible(label: str) -> bool:
    """2–4 Wörter, keine Stichwortliste, kein zusammengeschriebener Müll."""
    text = re.sub(r"\s+", " ", (label or "").strip())
    if not text or any(ch in text for ch in ",;/|"):
        return False
    words = text.split(" ")
    if not (2 <= len(words) <= 4):
        return False
    if len(text) > 40:
        return False
    if re.search(r"[a-zäöüß][A-ZÄÖÜ]", text):
        return False
    return True


def fallback_niche_label(keywords: str) -> str:
    """Kurzer Name aus den Stichworten, falls das Modell keinen brauchbaren liefert."""
    raw = re.sub(r"\s+", " ", (keywords or "").strip())
    chunk = re.split(r"[,;|/]+", raw, maxsplit=1)[0].strip()
    words = [w for w in re.split(r"\s+", chunk) if w]
    picked = words[:4]
    if len(picked) < 2 and len(words) >= 2:
        picked = words[:2]
    if len(picked) < 2:
        picked = (picked + ["Ambiente", "Nische"])[:2]
    label = " ".join(picked).strip()
    return label[:40].strip() or "Eigene Nische"


def complete_custom_niche_look(
    *,
    keywords: str,
    name: str = "",
    fill_name: bool = False,
    model: str | None = None,
) -> dict[str, Any]:
    """
    Expand freeform Stichworte into default_look + keywords + notes_de
    (and optional Name). OpenRouter only — empty look on failure.
    """
    keywords = re.sub(r"\s+", " ", (keywords or "").strip())
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not keywords:
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "look": "",
            "label_de": name or None,
            "keywords": [],
            "keywords_text": "",
            "notes_de": "",
            "error": "Stichworte fehlen",
            "note": "Kein Look — Stichworte leer",
        }

    if not openrouter_api_key():
        return {
            "ok": False,
            "source": "openrouter",
            "model": None,
            "look": "",
            "label_de": name or None,
            "keywords": [],
            "keywords_text": "",
            "notes_de": "",
            "error": "OPENROUTER_API_KEY fehlt",
            "note": "Kein Look — OpenRouter nicht konfiguriert",
        }

    want_name = bool(fill_name) or not name
    system = (
        "Du schreibst default_look-Texte für Loop-/Schlaf-/Ambient-Videos. "
        "Antworte NUR mit gültigem JSON-Objekt, kein Markdown."
    )
    name_rule = (
        ' Zusätzlich "label_de": kurzer deutscher Nischen-Name mit genau 2–4 Worten, '
        "passend zur Szene aus den Stichworten. Keine Stichwortliste, keine Fantasietitel "
        "ohne Bezug zu den Stichworten."
        if want_name
        else ' Ohne "label_de" (Name ist schon gesetzt).'
    )
    user = (
        f"Stichworte vom Nutzer: {keywords!r}. "
        + (
            f"Bestehender Name (nicht ändern): {name!r}. "
            if name and not want_name
            else ""
        )
        + "Schreibe daraus EINEN sauberen Look (1–2 Sätze DE): Szene, Licht, "
        "Farben/Stimmung, ein Ankerobjekt. Keine Personen im Bild. "
        "Behalte alle genannten Motive; formuliere flüssig, nicht als Stichwortliste. "
        "Zusätzlich: "
        '"keywords": Array aus 4–8 kurzen Such-Keywords (DE/EN mix ok, YouTube-tauglich), '
        'abgeleitet aus den Stichworten; '
        '"notes_de": eine kurze Notiz (max. ~12 Worte) als Kartenzusammenfassung des Looks. '
        'JSON: {"look":"…","keywords":["…"],"notes_de":"…"'
        + (',"label_de":"…"' if want_name else "")
        + "}."
        + name_rule
    )
    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        model=model,
        temperature=0.7,
        max_tokens=700,
    )
    if not result["ok"]:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "look": "",
            "label_de": name or None,
            "keywords": [],
            "keywords_text": "",
            "notes_de": "",
            "error": result.get("error"),
            "note": "OpenRouter fehlgeschlagen — kein Look",
        }

    content = result.get("content") or ""
    data = _loads_json_lenient(content, prefer="object")
    look_out = ""
    label_out: str | None = name or None
    keywords_out: list[str] = []
    notes_out = ""
    if isinstance(data, dict):
        look_out = re.sub(r"\s+", " ", str(data.get("look") or "").strip())
        if want_name:
            raw_label = re.sub(r"\s+", " ", str(data.get("label_de") or "").strip())
            if niche_label_is_sensible(raw_label):
                label_out = raw_label
            else:
                label_out = fallback_niche_label(keywords)
        raw_kws = data.get("keywords")
        if isinstance(raw_kws, list):
            for item in raw_kws:
                tok = re.sub(r"\s+", " ", str(item or "").strip())
                if tok and tok not in keywords_out:
                    keywords_out.append(tok)
        elif isinstance(raw_kws, str) and raw_kws.strip():
            for part in re.split(r"[,;|/]+", raw_kws):
                tok = re.sub(r"\s+", " ", part.strip())
                if tok and tok not in keywords_out:
                    keywords_out.append(tok)
        notes_out = re.sub(r"\s+", " ", str(data.get("notes_de") or "").strip())
    elif isinstance(data, str):
        look_out = re.sub(r"\s+", " ", data.strip())

    if not look_out:
        # Fallback: model answered with plain prose
        prose = re.sub(r"\s+", " ", content.strip())
        prose = re.sub(r"^```(?:json)?|```$", "", prose).strip()
        if prose and not prose.startswith("{"):
            look_out = prose[:400]

    # Fallback keywords: split original Stichworte if LLM omitted them
    if not keywords_out:
        for part in re.split(r"[,;|/]+|\s{2,}", keywords):
            tok = re.sub(r"\s+", " ", part.strip())
            if len(tok) >= 2 and tok not in keywords_out:
                keywords_out.append(tok)
            if len(keywords_out) >= 8:
                break
    keywords_out = keywords_out[:10]
    if not notes_out and look_out:
        # One-line card note from look lead
        notes_out = look_out.split(".")[0].strip()
        if len(notes_out) > 80:
            notes_out = notes_out[:77].rstrip() + "…"

    if want_name and not niche_label_is_sensible(label_out or ""):
        label_out = fallback_niche_label(keywords)

    if not look_out:
        return {
            "ok": False,
            "source": "openrouter",
            "model": result.get("model"),
            "look": "",
            "label_de": label_out,
            "keywords": [],
            "keywords_text": "",
            "notes_de": "",
            "error": "LLM-Look nicht parsebar",
            "note": "Parse-Fehler — kein Look",
        }

    keywords_text = ", ".join(keywords_out)
    return {
        "ok": True,
        "source": "openrouter",
        "model": result.get("model"),
        "look": look_out,
        "label_de": label_out,
        "keywords": keywords_out,
        "keywords_text": keywords_text,
        "notes_de": notes_out,
        "error": None,
        "note": "Look, Keywords und Notiz aus Stichworten vervollständigt",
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
    count = max(1, min(8, int(count)))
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

    if len(looks) < 1:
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


def sanitize_prompt_slot(value: str | None) -> str:
    """
    Normalize one LLM slot for template fill.

    Templates already supply sentence punctuation (e.g. '{look}.').
    Trailing periods / ellipses from the model would leave '..' or other
    technical residue in the finished prompt.
    """
    text = (value or "").strip()
    if not text:
        return ""
    # Strip wrapping quotes the model sometimes adds around phrases.
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'„“«»":
        text = text[1:-1].strip()
    # Collapse internal whitespace; keep mid-sentence periods.
    text = re.sub(r"\s+", " ", text).strip()
    # Drop trailing sentence closers — template owns the following punctuation.
    text = text.rstrip(" \t\r\n.…․⋯﹒。.!?;:，、")
    return text.strip()


def generate_prompt_slots(
    *,
    topic: str = "",
    look: str = "",
    model: str | None = None,
    research_hints: dict[str, Any] | None = None,
    niche_label: str = "",
    niche_notes: str = "",
    audience: str = "",
    avoid_notes: list[str] | None = None,
) -> dict[str, Any]:
    """
    LLM invents / fills prompt slots. If topic/look empty, invents them too.
    System prompt = neutral rules + niche/audience + review Negativliste (no scene examples).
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

    from .prompt_builder import build_prompt_generation_system

    hints = research_hints if isinstance(research_hints, dict) else {}
    hint_keywords = [
        str(k).strip() for k in (hints.get("keywords") or []) if str(k).strip()
    ][:8]
    hint_phrases = [
        str(p).strip() for p in (hints.get("title_phrases") or []) if str(p).strip()
    ][:4]
    competition = str(hints.get("competition_label") or "").strip()

    system = build_prompt_generation_system(
        niche_label=niche_label,
        niche_notes=niche_notes,
        audience=audience,
        avoid_notes=avoid_notes,
    )
    research_block = ""
    if hint_keywords or hint_phrases or competition:
        research_block = (
            "\nYouTube-Recherche (Atmosphäre/Anker, nicht als Overlay-Text):\n"
            f"- Keywords: {', '.join(hint_keywords) if hint_keywords else '—'}\n"
            f"- Titel-Begriffe: {'; '.join(hint_phrases) if hint_phrases else '—'}\n"
            f"- Wettbewerb: {competition or '—'}\n"
        )
    user = (
        f"Gegebenes Thema (darf leer sein → erfinde eines): {topic!r}\n"
        f"Gegebener Look (darf leer sein → erfinde einen): {look!r}\n"
        f"{research_block}"
        "Erzeuge alle Slot-Werte kurz und konkret (DE) frei aus den Regeln — ohne Endpunkt."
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

    out_topic = sanitize_prompt_slot(str(data.get("topic") or topic or ""))
    out_look = sanitize_prompt_slot(str(data.get("look") or look or ""))
    slots = {
        "thema": out_topic or "Loop-Video",
        "schauplatz": sanitize_prompt_slot(str(data.get("schauplatz") or "")),
        "look": out_look,
        "licht": sanitize_prompt_slot(str(data.get("licht") or "")),
        "motiv": sanitize_prompt_slot(str(data.get("motiv") or "")),
        "perspektive": sanitize_prompt_slot(str(data.get("perspektive") or "")),
        "bewegte_elemente": sanitize_prompt_slot(
            str(data.get("bewegte_elemente") or "")
        ),
        "geraeusche": sanitize_prompt_slot(str(data.get("geraeusche") or "")),
        "musik": sanitize_prompt_slot(str(data.get("musik") or "")),
        "zweck": "Schlaf- und Entspannungsvideo ohne Kommentar",
        "keywords": (
            ", ".join(hint_keywords)
            if hint_keywords
            else "sleep, ambient, loop"
        ),
    }
    missing = [k for k, v in slots.items() if k in {
        "schauplatz", "licht", "motiv", "perspektive", "bewegte_elemente", "geraeusche", "musik"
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
        "system_prompt": system,
    }


def review_generated_prompts(
    *,
    topic: str = "",
    look: str = "",
    slots: dict[str, str] | None = None,
    prompts: dict[str, str] | None = None,
    model: str | None = None,
    log: Any | None = None,
) -> dict[str, Any]:
    """
    Second-pass open quality review of filled prompt texts.
    No auto-fix — returns pass/fail + short notes for the UI.

    ``log(message: str)`` receives the FULL transcript (system, user payload,
    raw model reply, each note) for the Live-Log — nothing truncated.
    """
    prompts = prompts or {}
    slots = slots or {}

    def _log(message: str) -> None:
        if log is None:
            return
        try:
            log(str(message))
        except Exception:  # noqa: BLE001
            pass

    _log("Prompt-Review: Start — offene Qualitätsprüfung (keine Auto-Korrektur)")
    if not openrouter_api_key():
        err = "OPENROUTER_API_KEY fehlt"
        _log(f"Prompt-Review: Abbruch — {err}")
        return {
            "ok": False,
            "passed": False,
            "verdict": "Review nicht möglich",
            "notes": [err],
            "model": None,
            "error": err,
        }

    system = (
        "Du bist Qualitätsprüfer für Loop-Schlaf-/Ambient-Video-Prompts. "
        "Keine festen Checklisten-Regeln erzwingen — urteile offen und konkret. "
        "Prüfe: Passt der Text zu Thema und Motiv? Widersprüche zwischen "
        "Schauplatz, Licht, Bewegung, Ton und Look? Unpassende Defaults "
        "(z.B. Indoor-Fenster bei reiner Außenlandschaft, Kamin-Ton bei See)? "
        "Schwammige Anker („Atmosphäre“ statt konkretes Motiv)? "
        "Antwort NUR als JSON-Objekt (kein Markdown) mit Schlüsseln: "
        "passed (bool), verdict (kurzer DE-Satz), notes (Array kurzer DE-Sätze, "
        "max 6; leer wenn passed und nichts zu sagen). "
        "Kein Umschreiben der Prompts — nur Kontrollblick."
    )
    user = (
        f"Thema: {topic!r}\n"
        f"Look: {look!r}\n"
        f"Slots: {json.dumps(slots, ensure_ascii=False)}\n\n"
        f"=== scene ===\n{prompts.get('scene') or ''}\n\n"
        f"=== seedance ===\n{prompts.get('seedance') or ''}\n\n"
        f"=== thumbnail ===\n{prompts.get('thumbnail') or ''}\n"
    )
    use_model = resolve_model(model)
    _log(f"Prompt-Review: Modell = {use_model}")
    _log("Prompt-Review · System-Prompt an KI:\n" + system)
    _log("Prompt-Review · User-Payload an KI (vollständig):\n" + user)
    _log("Prompt-Review: warte auf OpenRouter-Antwort…")

    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        model=model,
        temperature=0.2,
        max_tokens=700,
        timeout=60.0,
    )
    if not result.get("ok"):
        err = str(result.get("error") or "OpenRouter-Fehler")
        _log(f"Prompt-Review: OpenRouter-Fehler — {err}")
        return {
            "ok": False,
            "passed": False,
            "verdict": "Review fehlgeschlagen",
            "notes": [err],
            "model": result.get("model"),
            "error": err,
        }

    raw_content = str(result.get("content") or "")
    _log(
        "Prompt-Review · Rohantwort der KI (vollständig):\n"
        + (raw_content if raw_content else "(leer)")
    )
    if result.get("usage"):
        _log(
            "Prompt-Review · Usage: "
            + json.dumps(result.get("usage"), ensure_ascii=False)
        )

    data = _loads_json_lenient(raw_content, prefer="object")
    if not isinstance(data, dict):
        _log("Prompt-Review: Parse fehlgeschlagen — Antwort kein JSON-Objekt")
        return {
            "ok": False,
            "passed": False,
            "verdict": "Review nicht parsebar",
            "notes": ["LLM-Antwort kein JSON-Objekt"],
            "model": result.get("model"),
            "error": "LLM-Review nicht parsebar",
            "raw": raw_content,
        }

    notes_raw = data.get("notes") or []
    notes: list[str] = []
    if isinstance(notes_raw, list):
        for n in notes_raw[:6]:
            s = str(n).strip()
            if s:
                notes.append(s)
    elif isinstance(notes_raw, str) and notes_raw.strip():
        notes.append(notes_raw.strip())

    passed = bool(data.get("passed"))
    verdict = str(data.get("verdict") or "").strip()
    if not verdict:
        verdict = "Bestanden" if passed else "Bemerkungen"

    _log(
        "Prompt-Review · Urteil: "
        + ("BESTANDEN" if passed else "BEMERKUNGEN")
        + f" — {verdict}"
    )
    if notes:
        for i, note in enumerate(notes, 1):
            _log(f"Prompt-Review · Prüfung/Hinweis {i}/{len(notes)}: {note}")
    else:
        _log("Prompt-Review · Keine Einzelhinweise")
    _log("Prompt-Review: Ende")

    return {
        "ok": True,
        "passed": passed,
        "verdict": verdict,
        "notes": notes,
        "model": result.get("model"),
        "error": None,
        "usage": result.get("usage"),
        "raw": raw_content,
        "system_prompt": system,
        "user_payload": user,
    }
