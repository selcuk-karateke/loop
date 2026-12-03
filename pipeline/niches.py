"""Nischen-Katalog für Sleep/Ambient — Struktur ohne feste Snapshot-Zahlen.

Bewertung (Volumen, Konkurrenz, Wachstum) kommt live aus YouTube-Suche
über research.fetch_live_niche_scores — nicht aus eingefrorenen Video-Zahlen.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from .manifest import normalize_topic


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKC", (text or "").strip()).casefold()
    return (
        s.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


# Struktur-Katalog (Labels + Keywords). Keine Volumen-/Konkurrenz-Zahlen.
# tier: recommended | caution | avoid — organisatorisch; Live-Scores überschreiben die UI.
NICHE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "rain_fireplace",
        "priority": 1,
        "tier": "recommended",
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
    },
    {
        "id": "cozy_jazz",
        "priority": 2,
        "tier": "recommended",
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
    },
    {
        "id": "fantasy_worlds",
        "priority": 3,
        "tier": "recommended",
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
    },
    {
        "id": "white_noise",
        "priority": 10,
        "tier": "caution",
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
    },
    {
        "id": "rain_sounds_generic",
        "priority": 11,
        "tier": "caution",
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
    },
    {
        "id": "relaxing_jazz",
        "priority": 12,
        "tier": "caution",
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
    },
    {
        "id": "spaceship_ambience",
        "priority": 20,
        "tier": "avoid",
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
    },
    {
        "id": "medieval_tavern_ambience",
        "priority": 21,
        "tier": "avoid",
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
    },
]

OVERHEATED_TERMS = ["white noise", "rain sounds", "relaxing jazz"]
WEAK_TRAP_TERMS = [
    "spaceship ambience",
    "spaceship",
    "medieval tavern ambience",
]


def list_niches() -> list[dict[str, Any]]:
    """Public catalog for UI — no frozen volume/competition numbers."""
    out: list[dict[str, Any]] = []
    for n in sorted(NICHE_CATALOG, key=lambda x: int(x["priority"])):
        out.append(
            {
                "id": n["id"],
                "priority": n["priority"],
                "tier": n.get("tier") or "recommended",
                "label_de": n["label_de"],
                "label_en": n["label_en"],
                "live_keyword": n.get("live_keyword") or n["default_topic"],
                "default_topic": n["default_topic"],
                "default_look": n["default_look"],
                "keywords": list(n["keywords"]),
                "notes_de": n["notes_de"],
                # Explicitly null — UI must use live scores, never snapshots
                "hint_volume": None,
                "hint_competition": None,
            }
        )
    return out


def recommended_niches() -> list[dict[str, Any]]:
    return [n for n in list_niches() if n.get("tier") == "recommended"]


def _score_niche(topic_f: str, niche: dict[str, Any]) -> int:
    if (niche.get("tier") or "recommended") != "recommended":
        return 0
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
                    f"„{term}“ oft überhitzt — empfohlene Nische wählen und "
                    "Live-Konkurrenz prüfen."
                )

    for term in WEAK_TRAP_TERMS:
        tf = _fold(term)
        if tf and tf in topic_f:
            traps.append(term)
            warnings.append(
                f"„{term}“: oft schwaches Volumen — Live-Bewertung prüfen."
            )

    winners = [
        n for n in NICHE_CATALOG if (n.get("tier") or "recommended") == "recommended"
    ]
    ranked = sorted(
        ((_score_niche(topic_f, n), n) for n in winners),
        key=lambda x: (-x[0], int(x[1]["priority"])),
    )
    best_score, best = ranked[0]
    matched = best if best_score > 0 else None
    recommended = winners[0]

    if matched is None:
        warnings.append(
            "Keine empfohlene Nische erkannt — Default „Regen + Kamin“ empfohlen. "
            "Live-Bewertung vor dem Run prüfen."
        )

    ok = matched is not None and not traps
    return {
        "ok": ok,
        "topic": topic_n,
        "matched_niche_id": matched["id"] if matched else None,
        "matched_label_de": matched["label_de"] if matched else None,
        "match_score": best_score if matched else 0,
        "recommended_niche_id": recommended["id"],
        "recommended_label_de": recommended["label_de"],
        "recommended_topic": recommended["default_topic"],
        "recommended_look": recommended["default_look"],
        "keywords_suggested": list(
            (matched or recommended).get("keywords") or []
        )[:6],
        "warnings": warnings,
        "traps": traps,
        "source": "niche_catalog_v1",
    }
