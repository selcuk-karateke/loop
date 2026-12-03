"""Empfohlene und weitere Nischen für Sleep/Ambient — Defaults vor dem Run.

Katalog: Top-Nischen (Rain+Fireplace / Cozy Jazz / Fantasy Worlds) plus
Vorsichts-/Fallen-Einträge (überhitzt oder schwach), damit die UI den
vollen Satz zeigt — nicht nur die drei Empfehlungen.
Zahlen sind Snapshot-Hinweise zum Abgleich, keine Live-API.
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


# Reihenfolge = UI-Default (Rain+Fireplace zuerst).
# tier: recommended | caution | avoid
NICHE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "rain_fireplace",
        "priority": 1,
        "tier": "recommended",
        "label_de": "Regen + Kamin",
        "label_en": "Rain + Fireplace",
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
        "avoid_generic": ["white noise", "relaxing jazz"],
        "notes_de": (
            "Sweet Spot: hohes Suchvolumen, relativ niedrige Konkurrenz, "
            "Herbst/Winter-Saison. Pure Klangatmosphäre verkauft den Klick."
        ),
        "hint_volume": "fireplace ~307k / rain-sleep ~242k / autumn ~436k (Snapshot)",
        "hint_competition": "niedrig–mittel (Snapshot ~19–24)",
    },
    {
        "id": "cozy_jazz",
        "priority": 2,
        "tier": "recommended",
        "label_de": "Cozy Jazz",
        "label_en": "Cozy Jazz",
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
        "avoid_generic": ["relaxing jazz"],
        "notes_de": (
            "Wachstum Cozy Jazz; warme Instrumentalmusik verkauft. "
            "Generisches „relaxing jazz“ meiden — überhitzt."
        ),
        "hint_volume": "cozy jazz ~514k (Snapshot)",
        "hint_competition": "mittel (Snapshot ~25)",
    },
    {
        "id": "fantasy_worlds",
        "priority": 3,
        "tier": "recommended",
        "label_de": "Fantasy Worlds",
        "label_en": "Fantasy Worlds",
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
        "avoid_generic": ["spaceship ambience", "medieval tavern ambience"],
        "notes_de": (
            "Weltflucht-Nische; Wachstum Fantasy Music. "
            "Generische Low-Volume-Keywords ohne Wachstum meiden."
        ),
        "hint_volume": "fantasy music ~371k (Snapshot)",
        "hint_competition": "mittel (Snapshot ~35)",
    },
    # --- Weitere Katalog-Einträge: überhitzt (Vorsicht) ---
    {
        "id": "white_noise",
        "priority": 10,
        "tier": "caution",
        "label_de": "White Noise",
        "label_en": "White Noise",
        "default_topic": "White Noise zum Schlafen",
        "default_look": (
            "Abstraktes weiches Rauschen, dunkler Raum, kein Motiv-Fokus, "
            "keine Personen"
        ),
        "keywords": ["white noise", "weißes rauschen", "sleep white noise"],
        "match_terms": ["white noise", "weisses rauschen", "weißes rauschen"],
        "avoid_generic": [],
        "notes_de": (
            "Überhitzt: sehr hohe Konkurrenz. Eher meiden — "
            "lieber konkrete Szene (Regen + Kamin)."
        ),
        "hint_volume": "hoch (überhitzt)",
        "hint_competition": "sehr hoch",
    },
    {
        "id": "rain_sounds_generic",
        "priority": 11,
        "tier": "caution",
        "label_de": "Rain Sounds (generisch)",
        "label_en": "Rain Sounds",
        "default_topic": "Rain Sounds",
        "default_look": (
            "Generischer Regen ohne klaren Ort, flache Atmosphäre, keine Personen"
        ),
        "keywords": ["rain sounds", "regen geräusche"],
        "match_terms": ["rain sounds"],
        "avoid_generic": [],
        "notes_de": (
            "Generisch/überhitzt ohne Sleep- oder Fireplace-Zusatz. "
            "Besser: „rain sounds for sleeping“ + Kamin-Szene."
        ),
        "hint_volume": "hoch (überhitzt)",
        "hint_competition": "hoch",
    },
    {
        "id": "relaxing_jazz",
        "priority": 12,
        "tier": "caution",
        "label_de": "Relaxing Jazz",
        "label_en": "Relaxing Jazz",
        "default_topic": "Relaxing Jazz",
        "default_look": (
            "Generische Jazz-Szene ohne klaren Ort, flaches Licht, keine Personen"
        ),
        "keywords": ["relaxing jazz"],
        "match_terms": ["relaxing jazz"],
        "avoid_generic": [],
        "notes_de": (
            "Überhitzt — generisches Keyword. Besser: Cozy Jazz / rainy cafe jazz."
        ),
        "hint_volume": "hoch (überhitzt)",
        "hint_competition": "sehr hoch",
    },
    # --- Schwache Fallen (niedrige Konkurrenz, schwaches Volumen) ---
    {
        "id": "spaceship_ambience",
        "priority": 20,
        "tier": "avoid",
        "label_de": "Spaceship Ambience",
        "label_en": "Spaceship Ambience",
        "default_topic": "Spaceship Ambience zum Schlafen",
        "default_look": (
            "Raumschiff-Kajüte, tiefes Motorbrummen, Sterne am Fenster, "
            "keine Personen"
        ),
        "keywords": ["spaceship ambience", "spaceship", "starship bunk"],
        "match_terms": ["spaceship ambience", "spaceship", "starship"],
        "avoid_generic": [],
        "notes_de": (
            "Schwache Falle: niedrige Konkurrenz, aber schwaches/fallendes Volumen — meiden."
        ),
        "hint_volume": "niedrig / fallend",
        "hint_competition": "niedrig",
    },
    {
        "id": "medieval_tavern_ambience",
        "priority": 21,
        "tier": "avoid",
        "label_de": "Medieval Tavern Ambience",
        "label_en": "Medieval Tavern Ambience",
        "default_topic": "Medieval Tavern Ambience",
        "default_look": (
            "Mittelalterliche Taverne, Kamin, Holztische, Regen draußen, "
            "keine Personen"
        ),
        "keywords": ["medieval tavern ambience", "tavern ambience"],
        "match_terms": ["medieval tavern ambience", "medieval tavern"],
        "avoid_generic": [],
        "notes_de": (
            "Schwache Falle: generische Tavern-Ambience ohne Wachstum — "
            "lieber Fantasy Worlds / mittelalterliches Dorf bei Nacht."
        ),
        "hint_volume": "niedrig / fallend",
        "hint_competition": "niedrig",
    },
]

# Canonical-Formen für Check + Research-Trends (aus caution/avoid-Einträgen).
OVERHEATED_TERMS = ["white noise", "rain sounds", "relaxing jazz"]
WEAK_TRAP_TERMS = [
    "spaceship ambience",
    "spaceship",
    "medieval tavern ambience",
]


def list_niches() -> list[dict[str, Any]]:
    """Public catalog for UI — recommended first, then caution/avoid."""
    out: list[dict[str, Any]] = []
    for n in sorted(NICHE_CATALOG, key=lambda x: int(x["priority"])):
        out.append(
            {
                "id": n["id"],
                "priority": n["priority"],
                "tier": n.get("tier") or "recommended",
                "label_de": n["label_de"],
                "label_en": n["label_en"],
                "default_topic": n["default_topic"],
                "default_look": n["default_look"],
                "keywords": list(n["keywords"]),
                "notes_de": n["notes_de"],
                "hint_volume": n.get("hint_volume"),
                "hint_competition": n.get("hint_competition"),
            }
        )
    return out


def recommended_niches() -> list[dict[str, Any]]:
    return [n for n in list_niches() if n.get("tier") == "recommended"]


def _score_niche(topic_f: str, niche: dict[str, Any]) -> int:
    # Nur Top-Nischen für positives Matching (caution/avoid zählen nicht als Treffer).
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
    Keyword-/Nischen-Check vor Run.
    ok=True wenn eine empfohlene Nische matched und keine Falle.
    Warnungen bei überhitzt/schwach; recommended = Rain+Fireplace wenn nichts matcht.
    """
    topic_n = normalize_topic(topic)
    topic_f = _fold(topic_n)
    warnings: list[str] = []
    traps: list[str] = []

    for term in OVERHEATED_TERMS:
        tf = _fold(term)
        if tf and tf in topic_f:
            # „rain sounds“ allein ohne sleep/fireplace → Warnung
            if term == "rain sounds":
                if (
                    "sleep" not in topic_f
                    and "kamin" not in topic_f
                    and "fireplace" not in topic_f
                ):
                    traps.append(term)
                    warnings.append(
                        f"„{term}“ ist generisch/überhitzt — lieber Regen+Kamin oder "
                        "„rain sounds for sleeping“ + Fireplace-Szene."
                    )
            else:
                traps.append(term)
                warnings.append(
                    f"„{term}“ gilt als überhitzt (hohe Konkurrenz) — "
                    "empfohlene Nische wählen."
                )

    for term in WEAK_TRAP_TERMS:
        tf = _fold(term)
        if tf and tf in topic_f:
            traps.append(term)
            warnings.append(
                f"„{term}“: niedrige Konkurrenz, aber schwaches/fallendes Volumen — meiden."
            )

    winners = [n for n in NICHE_CATALOG if (n.get("tier") or "recommended") == "recommended"]
    ranked = sorted(
        ((_score_niche(topic_f, n), n) for n in winners),
        key=lambda x: (-x[0], int(x[1]["priority"])),
    )
    best_score, best = ranked[0]
    matched = best if best_score > 0 else None
    recommended = winners[0]  # Rain+Fireplace first

    if matched is None:
        warnings.append(
            "Keine empfohlene Nische erkannt — Default „Regen + Kamin“ empfohlen "
            "(hohes Volumen, niedrigere Konkurrenz, Saison)."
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
