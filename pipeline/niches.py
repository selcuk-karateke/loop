"""Nischen-Katalog für Sleep/Ambient — Struktur ohne feste Snapshot-Zahlen.

Bewertung (Volumen, Konkurrenz, Wachstum) kommt live aus YouTube-Suche
über research.fetch_live_niche_scores — nicht aus eingefrorenen Video-Zahlen.

Custom niches: persisted under data/custom_niches.json (survives reload).
Catalog NICHE_CATALOG stays fixed; custom entries are merged on list/get.
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

from .manifest import ROOT, normalize_topic, slugify

_CUSTOM_LOCK = threading.Lock()
CUSTOM_NICHES_PATH = ROOT / "data" / "custom_niches.json"
_CUSTOM_PRIORITY_BASE = 1000


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKC", (text or "").strip()).casefold()
    return (
        s.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def _normalize_niche_id(raw: str) -> str:
    """ASCII id: slugify + allow underscores already present."""
    s = (raw or "").strip()
    if not s:
        return ""
    # Prefer slugify; keep underscore segments from user input.
    s = s.replace("_", "-")
    out = slugify(s).replace("-", "_")
    return out.strip("_") or ""


# Struktur-Katalog (Labels + Keywords). Keine Volumen-/Konkurrenz-Zahlen,
# keine Bewertungs-Kategorien (Empfohlen/Vorsicht/Meiden).
NICHE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "rain_fireplace",
        "priority": 1,
        "label_de": "Regen + Kamin",
        "label_en": "Rain + Fireplace",
        "live_keyword": "rain fireplace sleep",
        "default_topic": "Regen am Fenster und Kaminfeuer zum Schlafen",
        "default_look": (
            "Warme Kabine innen, großes Fenster mit Regentropfen, "
            "Kaminfeuer, eine dampfende Tasse als Anker, keine Personen"
        ),
        "keywords": [
            "fireplace ambience",
            "rain sounds for sleeping",
            "rain on window",
            "autumn ambience",
            "regen kamin",
            "regen am fenster",
            "kaminfeuer",
            "cozy rain fireplace",
        ],
        "match_terms": [
            "rain",
            "regen",
            "fireplace",
            "kamin",
            "window",
            "fenster",
            "cozy",
            "autumn",
            "herbst",
        ],
        "notes_de": (
            "Konkrete Szene (Regen + Kamin) — Live-Volumen/Konkurrenz aus YouTube."
        ),
        "image_style": "photoreal",
    },
    {
        "id": "cozy_jazz",
        "priority": 2,
        "label_de": "Cozy Jazz",
        "label_en": "Cozy Jazz",
        "live_keyword": "cozy jazz rain",
        "default_topic": "Regnerisches Café mit warmem Jazz zum Entspannen",
        "default_look": (
            "Nächtliches Café im Regen, warme Laternen, Dampf aus der Tasse, "
            "Plattenspieler, kein Mensch im Bild"
        ),
        "keywords": [
            "cozy jazz",
            "rainy cafe jazz",
            "smooth jazz sleep",
            "café jazz regen",
            "lofi jazz rain",
        ],
        "match_terms": [
            "jazz",
            "cafe",
            "café",
            "kaffee",
            "vinyl",
            "platten",
            "smooth",
        ],
        "notes_de": (
            "Cozy Jazz / Café-Atmosphäre — Live-Bewertung aus YouTube-Suche."
        ),
        "image_style": "photoreal",
    },
    {
        "id": "fantasy_worlds",
        "priority": 3,
        "label_de": "Fantasy Worlds",
        "label_en": "Fantasy Worlds",
        "live_keyword": "fantasy sleep ambience",
        "default_topic": "Ruhige Nacht im Mittelalterdorf — Fantasy zum Schlafen",
        "default_look": (
            "Mittelalterliches Dorf bei Nacht, Laternen, Nebel, "
            "warmes Licht aus Tavernenfenstern, keine Personen"
        ),
        "keywords": [
            "fantasy music",
            "medieval village night",
            "fantasy sleep ambience",
            "mittelalter dorf nacht",
            "tavern ambience night",
        ],
        "match_terms": [
            "fantasy",
            "medieval",
            "mittelalter",
            "dorf",
            "village",
            "tavern",
            "laterne",
            "elf",
            "magic",
        ],
        "notes_de": (
            "Fantasy-/Weltflucht-Szene — Live-Bewertung aus YouTube-Suche."
        ),
        "image_style": "fantasy",
    },
    {
        "id": "white_noise",
        "priority": 10,
        "label_de": "White Noise",
        "label_en": "White Noise",
        "live_keyword": "white noise sleep",
        "default_topic": "White Noise zum Schlafen",
        "default_look": (
            "Abstraktes weiches Rauschen, dunkler Raum, kein Motiv-Fokus, "
            "keine Personen"
        ),
        "keywords": ["white noise", "weißes rauschen", "sleep white noise"],
        "match_terms": ["white noise", "weisses rauschen", "weißes rauschen"],
        "notes_de": "Oft hohe Konkurrenz — Live-Zahlen entscheiden, nicht Snapshot.",
        "image_style": "abstract",
    },
    {
        "id": "rain_sounds_generic",
        "priority": 11,
        "label_de": "Rain Sounds (generisch)",
        "label_en": "Rain Sounds",
        "live_keyword": "rain sounds",
        "default_topic": "Rain Sounds",
        "default_look": (
            "Generischer Regen ohne klaren Ort, flache Atmosphäre, keine Personen"
        ),
        "keywords": ["rain sounds", "regen geräusche"],
        "match_terms": ["rain sounds"],
        "notes_de": (
            "Generisches Keyword — Live-Vergleich mit Regen+Kamin empfohlen."
        ),
        "image_style": "photoreal",
    },
    {
        "id": "relaxing_jazz",
        "priority": 12,
        "label_de": "Relaxing Jazz",
        "label_en": "Relaxing Jazz",
        "live_keyword": "relaxing jazz",
        "default_topic": "Relaxing Jazz",
        "default_look": (
            "Generische Jazz-Szene ohne klaren Ort, flaches Licht, keine Personen"
        ),
        "keywords": ["relaxing jazz"],
        "match_terms": ["relaxing jazz"],
        "notes_de": "Oft überhitzt — Live-Konkurrenz prüfen.",
        "image_style": "photoreal",
    },
    {
        "id": "spaceship_ambience",
        "priority": 20,
        "label_de": "Spaceship Ambience",
        "label_en": "Spaceship Ambience",
        "live_keyword": "spaceship ambience",
        "default_topic": "Spaceship Ambience zum Schlafen",
        "default_look": (
            "Raumschiff-Kajüte, tiefes Motorbrummen, Sterne am Fenster, "
            "keine Personen"
        ),
        "keywords": ["spaceship ambience", "spaceship", "starship bunk"],
        "match_terms": ["spaceship ambience", "spaceship", "starship"],
        "notes_de": "Historisch oft schwach — Live-Volumen/Wachstum prüfen.",
        "image_style": "sci_fi",
    },
    {
        "id": "medieval_tavern_ambience",
        "priority": 21,
        "label_de": "Medieval Tavern Ambience",
        "label_en": "Medieval Tavern Ambience",
        "live_keyword": "medieval tavern ambience",
        "default_topic": "Medieval Tavern Ambience",
        "default_look": (
            "Mittelalterliche Taverne, Kamin, Holztische, Regen draußen, "
            "keine Personen"
        ),
        "keywords": ["medieval tavern ambience", "tavern ambience"],
        "match_terms": ["medieval tavern ambience", "medieval tavern"],
        "notes_de": (
            "Generische Tavern-Ambience — Live mit Fantasy Worlds vergleichen."
        ),
        "image_style": "fantasy",
    },
]

# Still-Prompt-Anhänge je Nischen-Stil (Bildpfad Nano Banana / Soul-Fallback).
IMAGE_STYLE_PROMPT: dict[str, str] = {
    "photoreal": (
        "STYLE (nischengebunden): real documentary photograph, natural optical lens, "
        "true materials and imperfect real-world lighting, subtle film grain, "
        "no illustration, no CGI, no 3D render, no plastic skin, no oversaturated HDR, "
        "no dreamy AI glow, no fake bokeh balls, no uncanny smoothness."
    ),
    "fantasy": (
        "STYLE (nischengebunden): painterly fantasy atmosphere, soft magical light, "
        "believable world-building, not photoreal travel photo."
    ),
    "abstract": (
        "STYLE (nischengebunden): abstract soft gradients and texture, minimal "
        "subject, atmospheric and non-literal, no sharp product photography."
    ),
    "sci_fi": (
        "STYLE (nischengebunden): quiet science-fiction interior, controlled panels "
        "and ambient glow, restrained practical lights, no cartoon."
    ),
    "stylized": (
        "STYLE (nischengebunden): intentional color grade and art direction, "
        "coherent look, not raw phone photo and not hyper-real CGI."
    ),
}


def resolve_image_style(
    *,
    niche_id: str | None = None,
    topic: str = "",
    look: str = "",
) -> str:
    """
    Nischen-gesteuerter Bildstil für Still-Prompts.

    Priority: niche.image_style → keyword/topic inference → photoreal.
    """
    niche = get_niche(niche_id) if niche_id else None
    if niche:
        explicit = str(niche.get("image_style") or "").strip().lower()
        if explicit in IMAGE_STYLE_PROMPT:
            return explicit
    blob = _fold(
        " ".join(
            [
                str(niche_id or ""),
                str((niche or {}).get("label_de") or ""),
                str((niche or {}).get("label_en") or ""),
                topic,
                look,
                " ".join(str(x) for x in ((niche or {}).get("match_terms") or [])),
            ]
        )
    )
    if any(k in blob for k in ("abstract", "white noise", "weisses rauschen", "rauschen")):
        return "abstract"
    if any(
        k in blob
        for k in ("fantasy", "medieval", "mittelalter", "elf", "magic", "tavern", "dorf")
    ):
        return "fantasy"
    if any(
        k in blob
        for k in ("spaceship", "starship", "sci-fi", "sci fi", "raumschiff", "cyber")
    ):
        return "sci_fi"
    if any(k in blob for k in ("anime", "illustration", "stylized", "cartoon")):
        return "stylized"
    return "photoreal"


def image_style_prompt_suffix(style: str) -> str:
    key = (style or "").strip().lower() or "photoreal"
    return IMAGE_STYLE_PROMPT.get(key) or IMAGE_STYLE_PROMPT["photoreal"]

OVERHEATED_TERMS = ["white noise", "rain sounds", "relaxing jazz"]
WEAK_TRAP_TERMS = [
    "spaceship ambience",
    "spaceship",
    "medieval tavern ambience",
]


def _catalog_ids() -> set[str]:
    return {str(n["id"]) for n in NICHE_CATALOG}


def _public_row(n: dict[str, Any], *, source: str) -> dict[str, Any]:
    return {
        "id": n["id"],
        "priority": int(n.get("priority") or _CUSTOM_PRIORITY_BASE),
        "label_de": n["label_de"],
        "label_en": n.get("label_en") or n["label_de"],
        "live_keyword": n.get("live_keyword") or n.get("default_topic") or n["label_de"],
        "default_topic": n.get("default_topic") or n["label_de"],
        "default_look": n.get("default_look") or "",
        "keywords": list(n.get("keywords") or []),
        "notes_de": n.get("notes_de") or "",
        "image_style": str(n.get("image_style") or "").strip() or None,
        "hint_volume": None,
        "hint_competition": None,
        "source": source,
        "custom": source == "custom",
    }


def _ensure_custom_store() -> Path:
    path = CUSTOM_NICHES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(
            json.dumps({"niches": []}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return path


def load_custom_niches() -> list[dict[str, Any]]:
    """Raw custom niche records from disk (empty list if missing/invalid)."""
    path = CUSTOM_NICHES_PATH
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("niches") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        nid = str(item.get("id") or "").strip()
        label = str(item.get("label_de") or "").strip()
        look = str(item.get("default_look") or "").strip()
        if not nid or not label or not look:
            continue
        out.append(dict(item))
    return out


def _write_custom_niches(niches: list[dict[str, Any]]) -> None:
    path = _ensure_custom_store()
    path.write_text(
        json.dumps({"niches": niches}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def get_niche(niche_id: str | None) -> dict[str, Any] | None:
    """Catalog or custom niche by id (public-shaped row), or None."""
    nid = (niche_id or "").strip()
    if not nid:
        return None
    for n in NICHE_CATALOG:
        if n["id"] == nid:
            return _public_row(n, source="catalog")
    for n in load_custom_niches():
        if str(n.get("id")) == nid:
            return _public_row(n, source="custom")
    return None


def create_custom_niche(
    *,
    niche_id: str | None = None,
    label_de: str,
    default_look: str,
    keywords: list[str] | None = None,
    notes_de: str | None = None,
    default_topic: str | None = None,
    live_keyword: str | None = None,
) -> dict[str, Any]:
    """
    Persist a user niche. Raises ValueError on validation / id conflict.
    Does not modify NICHE_CATALOG.
    """
    label = (label_de or "").strip()
    look = (default_look or "").strip()
    if not label:
        raise ValueError("label_de fehlt")
    if not look:
        raise ValueError("default_look fehlt")

    nid = _normalize_niche_id(niche_id or "") or _normalize_niche_id(label)
    if not nid:
        raise ValueError("id ungültig")
    if not re.fullmatch(r"[a-z0-9_]+", nid):
        raise ValueError("id darf nur a-z, 0-9 und _ enthalten")

    kw_raw = keywords if keywords is not None else []
    if not isinstance(kw_raw, list):
        raise ValueError("keywords muss eine Liste sein")
    kw = [str(k).strip() for k in kw_raw if str(k).strip()]
    notes = (notes_de or "").strip()
    topic = (default_topic or label).strip()
    live_kw = (live_keyword or topic).strip()

    with _CUSTOM_LOCK:
        if nid in _catalog_ids():
            raise ValueError(f"id „{nid}“ ist eine Katalog-Nische")
        existing = load_custom_niches()
        if any(str(n.get("id")) == nid for n in existing):
            raise ValueError(f"id „{nid}“ existiert bereits")
        priority = _CUSTOM_PRIORITY_BASE + len(existing)
        record = {
            "id": nid,
            "priority": priority,
            "label_de": label,
            "label_en": label,
            "live_keyword": live_kw,
            "default_topic": topic,
            "default_look": look,
            "keywords": kw,
            "match_terms": list(kw),
            "notes_de": notes,
            "custom": True,
        }
        existing.append(record)
        _write_custom_niches(existing)
        return _public_row(record, source="custom")


def delete_custom_niche(niche_id: str) -> dict[str, Any]:
    """
    Remove a custom niche from data/custom_niches.json.
    Raises ValueError if id missing, catalog-only, or not found among customs.
    """
    nid = (niche_id or "").strip()
    if not nid:
        raise ValueError("id fehlt")
    if nid in _catalog_ids():
        raise ValueError(f"Katalog-Nische „{nid}“ kann nicht gelöscht werden")
    with _CUSTOM_LOCK:
        existing = load_custom_niches()
        kept = [n for n in existing if str(n.get("id")) != nid]
        if len(kept) == len(existing):
            raise ValueError(f"Eigene Nische „{nid}“ nicht gefunden")
        _write_custom_niches(kept)
        return {"ok": True, "id": nid, "deleted": True}


def list_niches() -> list[dict[str, Any]]:
    """Public catalog + custom niches for UI — flat list, no category labels."""
    out: list[dict[str, Any]] = []
    for n in sorted(NICHE_CATALOG, key=lambda x: int(x["priority"])):
        out.append(_public_row(n, source="catalog"))
    for n in load_custom_niches():
        out.append(_public_row(n, source="custom"))
    out.sort(key=lambda x: (0 if not x.get("custom") else 1, int(x["priority"])))
    return out


def default_niche() -> dict[str, Any]:
    """Priority-1 catalog entry (Regen + Kamin) as structural default."""
    return sorted(NICHE_CATALOG, key=lambda x: int(x["priority"]))[0]


def _score_niche(topic_f: str, niche: dict[str, Any]) -> int:
    score = 0
    for term in niche.get("match_terms") or []:
        if _fold(term) in topic_f:
            score += 2
    for kw in niche.get("keywords") or []:
        kf = _fold(kw)
        if kf and kf in topic_f:
            score += 3
    return score


def check_niche(topic: str) -> dict[str, Any]:
    """
    Keyword-/Nischen-Check vor Run (Struktur-Match).
    Zahlen kommen nicht aus dem Katalog — Live-Scores separat.
    """
    topic_n = normalize_topic(topic)
    topic_f = _fold(topic_n)
    warnings: list[str] = []
    traps: list[str] = []

    for term in OVERHEATED_TERMS:
        tf = _fold(term)
        if tf and tf in topic_f:
            if term == "rain sounds":
                if (
                    "sleep" not in topic_f
                    and "kamin" not in topic_f
                    and "fireplace" not in topic_f
                ):
                    traps.append(term)
                    warnings.append(
                        f"„{term}“ ist generisch — lieber Regen+Kamin oder "
                        "„rain sounds for sleeping“ + Fireplace-Szene. "
                        "Live-Zahlen prüfen."
                    )
            else:
                traps.append(term)
                warnings.append(
                    f"„{term}“ oft überhitzt — anderes Keyword wählen und "
                    "Live-Konkurrenz prüfen."
                )

    for term in WEAK_TRAP_TERMS:
        tf = _fold(term)
        if tf and tf in topic_f:
            traps.append(term)
            warnings.append(
                f"„{term}“: oft schwaches Volumen — Live-Bewertung prüfen."
            )

    ranked = sorted(
        ((_score_niche(topic_f, n), n) for n in NICHE_CATALOG),
        key=lambda x: (-x[0], int(x[1]["priority"])),
    )
    best_score, best = ranked[0]
    matched = best if best_score > 0 else None
    fallback = default_niche()

    if matched is None:
        warnings.append(
            "Kein Katalog-Match — Default „Regen + Kamin“. "
            "Live-Bewertung vor dem Run prüfen."
        )

    ok = matched is not None and not traps
    pick = matched or fallback
    return {
        "ok": ok,
        "topic": topic_n,
        "matched_niche_id": matched["id"] if matched else None,
        "matched_label_de": matched["label_de"] if matched else None,
        "match_score": best_score if matched else 0,
        "recommended_niche_id": pick["id"],
        "recommended_label_de": pick["label_de"],
        "recommended_topic": pick["default_topic"],
        "recommended_look": pick["default_look"],
        "keywords_suggested": list(pick.get("keywords") or [])[:6],
        "warnings": warnings,
        "traps": traps,
        "source": "niche_catalog_v1",
    }
