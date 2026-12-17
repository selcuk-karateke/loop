"""Fill Loop prompt templates from topic + look; persist per-run under meta/.

Creator-Regeln sind feste Struktur-Vorgaben in den drei Vorlagen.
Slot-Werte kommen von OpenRouter (kein YAML-/Theme-Prompt-Fallback).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import Theme

_PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")

# Neutrale Creator-Regeln — keine Szenen-Beispiele, keine festen Defaults.
CREATOR_SYSTEM_RULES = """\
Creator-Regeln (verbindlich, nicht abschwächen):
1) Format immer 16:9.
2) Schauplatz, Licht, Motiv, Bewegung und Ton müssen zueinander passen.
   Nichts erfinden, was der gewählte Schauplatz nicht trägt.
3) Fensterregel nur wenn die Szene selbst Innenraum plus Fenster/Außenblick ist:
   dann innen warm/geborgen, außen kühleres Wetter/Licht.
   Sonst Fensterregel weglassen — nicht unterstellen, dass es ein Fenster gibt.
4) Genau ein klares Ankerobjekt als zentrales Motiv (auch klein erkennbar).
5) Keine Personen / keine Menschen im Bild.
6) Starkes Still: ruhige, klare Komposition, starke Lesbarkeit, keine Unruhe.
7) Animation / geschlossener Loop (technisch verbindlich): Frame 0 und der
   letzte Frame müssen dieselbe Komposition, Kameraposition und Objektlage
   zeigen — der Clip muss nahtlos in sich selbst übergehen (Ende→Anfang ohne
   Sprung). Erkennbare, langsame, durchgehende Bewegung; Kamera fast fest;
   kein Schwenk, kein Schnitt.
8) Seedance zuerst Draft 480p; Finalisierung später 1080p.
9) Seedance liefert nur Umgebungston; Musik kommt separat und wird später gemischt.
10) Umgebungston: nur weiches, durchgehendes Ambient, abgeleitet aus dem Schauplatz.
    Verboten: Holzhacken, Schläge, Impulsgeräusche, Schritte, Stimmen,
    Türknallen, metallische Hits — gleichmäßiger Pegel, keine abrupten Transienten.
11) Thumbnail: enger Ausschnitt, gedämpfte Farben, klares Anker-Fokus;
    Wärme ohne Neon; Text optional (wenn Text: genau 2–4 Wörter, gut lesbar);
    sonst textfrei.
12) Keine Beispielmotive, keine Beispielbewegungen, keine Beispielgeräusche
    aus anderen Szenen übernehmen — alles aus Thema, Nische und Zielgruppe ableiten.
"""


def build_prompt_generation_system(
    *,
    niche_label: str = "",
    niche_notes: str = "",
    audience: str = "",
    avoid_notes: list[str] | None = None,
) -> str:
    """
    System-Prompt für Slot-/Prompt-Generierung: nur Regeln + Kontext + Negativliste.
    Keine vorgefertigten Szenen- oder Beispielsätze.
    """
    niche_label = (niche_label or "").strip()
    niche_notes = (niche_notes or "").strip()
    audience = (audience or "").strip() or "Menschen, die Entspannung oder Schlaf suchen"
    avoids = [str(n).strip() for n in (avoid_notes or []) if str(n).strip()]

    parts = [
        "Du planst Prompts für Loop-Ambient-/Schlafvideos.",
        "Antworte NUR mit einem JSON-Objekt (kein Markdown) mit Schlüsseln:",
        "topic, look, schauplatz, licht, motiv, perspektive, bewegte_elemente, geraeusche.",
        "Slot-Werte: kurze Phrasen auf Deutsch, OHNE abschließenden Punkt oder Auslassungspunkte",
        "(die Vorlagen setzen die Satzzeichen). bewegte_elemente als Nominalphrase, kein ganzer Satz.",
        "Erfinde alle Slot-Werte frei aus den Regeln und dem Kontext — keine Beispielmotive kopieren.",
        "",
        CREATOR_SYSTEM_RULES.strip(),
        "",
        "Kontext:",
        f"- Nische: {niche_label or '—'}",
        f"- Nischen-Hinweis: {niche_notes or '—'}",
        f"- Zielgruppe: {audience}",
        "",
        "YouTube-Recherche-Signale (falls im User-Prompt): nur Atmosphäre/Anker steuern,",
        "nie als Overlay-Text, keine neuen Schnitte; Frame 0 = letzter Frame "
        "(geschlossener Loop, Ende geht ohne Sprung in den Anfang).",
    ]
    if avoids:
        parts.append("")
        parts.append(
            "Negativliste aus dem letzten Prompt-Review — diese Fehler/Widersprüche vermeiden:"
        )
        for i, note in enumerate(avoids[:8], 1):
            parts.append(f"{i}) {note}")
    return "\n".join(parts).strip() + "\n"

# Indoor / window cues — Fensterregel only when these appear in slots/text.
_WINDOW_SETUP_MARKERS = (
    "fenster",
    "fensterscheibe",
    "innenraum",
    "zimmer",
    "stube",
    "kaminzimmer",
    "wohnzimmer",
    "schlafzimmer",
    "huette",
    "hütte",
    "cabin",
    "cottage",
    "drinnen",
    "am fenster",
    "durchs fenster",
    "behind glass",
    "window",
)

# Hard markers — if missing after LLM/UI edit, append appendix.
# fensterregel is conditional (see missing_hard_rules).
HARD_RULE_CHECKS: list[tuple[str, tuple[str, ...]]] = [
    ("16:9", ("16:9", "16/9", "widescreen")),
    (
        "fensterregel",
        ("fensterregel", "warm innen", "kalt außen", "innen warm", "außen kalt"),
    ),
    ("anker", ("ankerobjekt", "anker", "central motif", "ein klares anker")),
    (
        "keine_menschen",
        ("keine personen", "keine menschen", "no people", "no person", "nobody"),
    ),
    (
        "starkes_still",
        ("starkes still", "ruhige komposition", "starke lesbarkeit", "still composition"),
    ),
]

SOFT_AMBIENCE_AUDIO_RULE = (
    "Ton (verbindlich): nur weiche, durchgehende Umgebungsgeräusche, "
    "abgeleitet aus dem Schauplatz — {geraeusche}; gleichmäßig und schlaftauglich. "
    "Verboten: Holzhacken, Axt-/Schlaggeräusche, Impuls-Hits, Schritte, Stimmen, "
    "Türgeräusche, metallische Schläge, plötzliche Lautstärke-Spikes. "
    "Gleichmäßiger Pegel über die gesamte Dauer; keine abrupten Transienten."
)

# Appended when YouTube research signals exist (no text overlay, atmosphere only).
SEEDANCE_RESEARCH_APPENDIX = (
    " YouTube-Markt (Recherche): {research_hint} "
    "Atmosphäre, Anker und Bewegung so wählen, dass sie zu diesen Suchbegriffen passen — "
    "kein Text im Bild, keine neuen Schnitte; Frame 0 = letzter Frame "
    "(geschlossener Loop, Ende→Anfang ohne Sprung)."
)

PROMPT_FILES = {
    "scene": "scene_prompt.txt",
    "seedance": "seedance_prompt.txt",
    "thumbnail": "thumbnail_prompt.txt",
}


def _norm(text: str | None) -> str:
    return (text or "").strip()


def _fold_rules(text: str) -> str:
    return (
        (text or "")
        .casefold()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def _slot_blob(slots: dict[str, str], keys: tuple[str, ...] | None = None) -> str:
    use = keys or (
        "schauplatz",
        "motiv",
        "look",
        "perspektive",
        "thema",
    )
    return _fold_rules(" ".join(str(slots.get(k) or "") for k in use))


def detect_window_setup(slots: dict[str, str] | None = None, text: str | None = None) -> bool:
    """True only when scene is indoor / has a window looking outside."""
    blob = _slot_blob(slots or {})
    if text:
        blob = f"{blob} {_fold_rules(text)}".strip()
    return any(m in blob for m in _WINDOW_SETUP_MARKERS)


def hard_rule_appendix(*, window_setup: bool) -> str:
    fenster = (
        "Fensterregel warm innen / kalt außen; " if window_setup else ""
    )
    return (
        " [HARD RULES — nicht entfernen: 16:9; "
        f"{fenster}"
        "genau ein Ankerobjekt; keine Personen/Menschen; starkes Still — ruhige, klare Komposition; "
        "Ton nur weiches szenebezogenes Ambient, kein Holzhacken/keine Schläge.]"
    )


def scene_template(*, window_setup: bool) -> str:
    fenster = (
        "Fensterregel (verbindlich): Innenraum warm und geborgen; außen kühleres Wetter "
        "oder kühleres Licht — klarer Kontrast warm innen / kalt außen. "
        if window_setup
        else ""
    )
    return (
        "Erzeuge ein starkes Still in 16:9 für {thema}. "
        "Schauplatz: {schauplatz}. Look: {look}. "
        f"{fenster}"
        "Tageszeit und Licht: {licht}. "
        "Genau ein Ankerobjekt (verbindlich): {motiv} — klar erkennbar, ruhige Komposition. "
        "Die Kamera zeigt {perspektive}. "
        "Starkes Still: ruhige, klare Komposition, starke Lesbarkeit des Motivs, keine Unruhe. "
        "Keine Personen, keine Menschen. Kein Text im Standbild."
    )


def seedance_template(*, window_setup: bool) -> str:
    fenster = (
        "Fensterregel bleibt: warm innen / kalt außen. " if window_setup else ""
    )
    return (
        "Animiere die Szene in 16:9. Kamera fast fest — optional nur ein ultra-langsamer "
        "Push-in von höchstens ~3 % über die gesamte Clipdauer; kein Schwenk, kein Schnitt. "
        f"{fenster}"
        "Genau ein Ankerobjekt bleibt zentral und stabil. "
        "Starkes Still als Ausgang: ruhige Komposition, starke Lesbarkeit. "
        "Keine Personen, keine Menschen. "
        "TECHNISCHE LOOP-VORGABE (verbindlich, nicht abschwächen): "
        "Das Referenzbild ist zugleich Start- und Endbild. "
        "Frame 0 und der letzte Frame müssen dieselbe Komposition, Kameraposition, "
        "Perspektive und Objektlage zeigen (visuell austauschbar). "
        "Bewegung der Elemente ist zyklisch oder kehrt zur Startlage zurück, "
        "sodass der Clip als geschlossene Schleife ohne Sprung Ende→Anfang "
        "abspielbar ist — kein Geisterbild, kein Schnitt, kein Drift der Architektur. "
        "Erkennbare Bewegung ist Pflicht (kein Standbild): {bewegte_elemente} "
        "bewegen sich langsam, gleichmäßig und durchgehend über die gesamte Dauer "
        "(nur was der Schauplatz trägt — nichts Fremdes erzwingen). "
        "Perspektive, Ankerobjekt und Raumarchitektur bleiben stabil. "
        "Draft-Vorschau in 480p; Finalisierung später auf 1080p. "
        + SOFT_AMBIENCE_AUDIO_RULE
        + " Keine Musik in Seedance — Musik kommt separat hinzu und wird später gemischt."
    )


def thumbnail_template(*, window_setup: bool) -> str:
    fenster = (
        "Fensterregel sichtbar: warm innen / kalt außen. " if window_setup else ""
    )
    return (
        "Verwende das ausgewählte Szenenbild als Referenz. "
        "Behalte Motiv und Komposition bei — starkes Still, ruhige Komposition. "
        "Tight crop: Motiv groß und nah, wenig leerer Rand — enger Ausschnitt. "
        "Calmer colors: gedämpfte, ruhige Töne — Wärme ja, aber kein grelles Neon "
        "und keine harten Kontrast-Schreie (kein kaltes Studio-Licht im Vordergrund). "
        "Clear focus: genau ein Ankerobjekt ({motiv}) scharf und zentral lesbar, "
        "auch klein auf Mobile. "
        f"{fenster}"
        "Ausgabe in 16:9. "
        "Text optional: wenn Text, dann genau 2–4 Wörter, gut lesbar, "
        "passend zum Thema „{thema}“; sonst textfrei mit ruhiger Wärme. "
        "Keine Personen, keine Menschen. "
        "Keine langen Sätze, keine Logos."
    )


# Back-compat names for imports / docs (window-aware default = with fenster).
SCENE_TEMPLATE = scene_template(window_setup=True)
SEEDANCE_TEMPLATE = seedance_template(window_setup=True)
THUMBNAIL_TEMPLATE = thumbnail_template(window_setup=True)
HARD_RULE_APPENDIX = hard_rule_appendix(window_setup=True)


def _strip_unanchored_tokens(text: str, drop: tuple[str, ...]) -> str:
    """Remove whole-word-ish contradiction tokens; do not invent replacement scenes."""
    out = text or ""
    for token in drop:
        out = re.sub(
            rf"(?i)(^|[\s,/;+&\-]+|{re.escape(' und ')}){re.escape(token)}"
            rf"($|[\s,/;+&\-]+|{re.escape(' und ')})",
            lambda m: " " if m.group(1) and m.group(2) else (m.group(1) or m.group(2) or " "),
            out,
        )
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s*,\s*,+", ", ", out)
    out = re.sub(r"^\s*,\s*|\s*,\s*$", "", out)
    out = re.sub(r"(?i)^\s*und\s+|\s+und\s*$", "", out)
    return out.strip(" ,;/-")


def reconcile_slots_to_scene(slots: dict[str, str]) -> dict[str, str]:
    """
    Strip clear contradictions between Schauplatz and licht/bewegung/ton.
    Never injects replacement scene phrases (no fixed defaults).
    """
    out = dict(slots)
    scene = _slot_blob(out)
    licht = out.get("licht") or ""
    ger = out.get("geraeusche") or ""
    beweg = out.get("bewegte_elemente") or ""

    has_rain = any(x in scene for x in ("regen", "regentropfen", "niesel"))
    has_fire = any(
        x in scene for x in ("kamin", "feuer", "flamme", "glut", "fireplace")
    )
    has_clouds_in_scene = any(
        x in scene for x in ("wolke", "bewoelkt", "nebel", "nebelschwaden")
    )
    has_stars = any(
        x in scene for x in ("stern", "starfield", "starry", "milchstrasse")
    )
    clear_night = has_stars and not has_clouds_in_scene and not has_rain

    # Drop cloud/ray wording when the place itself has no clouds.
    if clear_night or (has_stars and not has_clouds_in_scene):
        licht_f = _fold_rules(licht)
        if "wolke" in licht_f or "lichtstrahl" in licht_f:
            cleaned = _strip_unanchored_tokens(
                licht,
                ("Wolken", "wolken", "Lichtstrahlen", "lichtstrahlen", "durch Wolken"),
            )
            if cleaned:
                out["licht"] = cleaned
        beweg_f = _fold_rules(beweg)
        if "wolke" in beweg_f:
            cleaned_b = _strip_unanchored_tokens(
                beweg, ("Wolken", "wolken", "Wolkenzug", "wolkenzug")
            )
            if cleaned_b:
                out["bewegte_elemente"] = cleaned_b

    # Drop audio that the place does not support — leave remaining LLM text as-is.
    ger_f = _fold_rules(ger)
    drop_audio: list[str] = []
    if not has_rain and "regen" in ger_f:
        drop_audio.extend(("Regen", "regen", "Regenprasseln", "regenprasseln"))
    if not has_fire and ("kamin" in ger_f or "knister" in ger_f):
        drop_audio.extend(
            (
                "Kamin",
                "kamin",
                "Kamin-Knistern",
                "Kamin knistern",
                "Knistern",
                "knistern",
            )
        )
    if drop_audio:
        cleaned_g = _strip_unanchored_tokens(ger, tuple(drop_audio))
        if cleaned_g:
            out["geraeusche"] = cleaned_g

    return out


def missing_hard_rules(
    text: str,
    *,
    window_setup: bool | None = None,
) -> list[str]:
    """Return ids of hard Guru rules not present in the prompt text."""
    folded = _fold_rules(text)
    if window_setup is None:
        window_setup = detect_window_setup(text=text)
    missing: list[str] = []
    for rule_id, needles in HARD_RULE_CHECKS:
        if rule_id == "fensterregel" and not window_setup:
            continue
        if not any(_fold_rules(n) in folded for n in needles):
            missing.append(rule_id)
    return missing


def hard_rules_report(
    prompts: dict[str, str],
    *,
    window_setup: bool | None = None,
) -> dict[str, Any]:
    """Per-prompt missing-rule report for API/UI after edits."""
    out: dict[str, Any] = {}
    for key in PROMPT_FILES:
        if key not in prompts:
            continue
        text = str(prompts.get(key) or "")
        win = (
            window_setup
            if window_setup is not None
            else detect_window_setup(text=text)
        )
        miss = missing_hard_rules(text, window_setup=win)
        out[key] = {
            "ok": not miss,
            "missing": miss,
        }
    out["ok"] = bool(out) and all(
        bool(out[k]["ok"]) for k in PROMPT_FILES if k in out
    )
    return out


def enforce_hard_rules(
    text: str,
    *,
    window_setup: bool | None = None,
) -> str:
    """
    Hart verdrahten: fehlende Anker-/Menschen-/16:9-/Still-Regeln
    (und Fensterregel nur bei Innen-/Fenster-Setup) als Appendix.
    Idempotent: alter Appendix wird ersetzt, wenn Regeln weiter fehlen.
    """
    body = _norm(text)
    win = (
        window_setup
        if window_setup is not None
        else detect_window_setup(text=body)
    )
    marker = hard_rule_appendix(window_setup=win).strip()
    # Strip any prior appendix variants so outdoor prompts do not keep Fensterregel.
    body = re.sub(
        r"\s*\[HARD RULES — nicht entfernen:[^\]]+\]\s*",
        " ",
        body,
    ).strip()
    if not body:
        return marker
    if not missing_hard_rules(body, window_setup=win):
        return body
    return f"{body.rstrip()} {marker}".rstrip()


def normalize_slots(slots: dict[str, str] | None) -> dict[str, str]:
    """Sanitize all slot values before template fill (no trailing sentence closers)."""
    from .llm import sanitize_prompt_slot

    return {
        str(k): sanitize_prompt_slot(str(v) if v is not None else "")
        for k, v in (slots or {}).items()
    }


def fill_template(template: str, slots: dict[str, str]) -> str:
    """
    Fill placeholders. Missing keys raise — never leave raw ``{slot}`` residue.
    Slot values are sanitized first so template punctuation does not double up.
    """
    clean = normalize_slots(slots)
    try:
        out = template.format_map(clean)
    except KeyError as exc:
        raise ValueError(f"Template-Platzhalter fehlt im Slot-Dict: {exc}") from exc
    leftover = _PLACEHOLDER_RE.findall(out)
    if leftover:
        raise ValueError(f"Unersetzte Platzhalter im Prompt: {', '.join(leftover)}")
    # Collapse accidental double sentence closers if a slot slipped through dirty.
    out = re.sub(r"\.{2,}", ".", out)
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


def build_prompts(
    *,
    topic: str | None,
    look: str | None,
    theme: Theme | None = None,
    use_llm_slots: bool = True,
    research: dict[str, Any] | None = None,
    niche_label: str = "",
    niche_notes: str = "",
    audience: str = "",
    avoid_notes: list[str] | None = None,
) -> dict[str, Any]:
    """
    Build scene / seedance / thumbnail prompts via OpenRouter slots + templates.
    Optional ``research`` (YouTube step-2 payload) steers Seedance + slot keywords.
    ``avoid_notes`` = filtered avoidance rules from the previous regenerate pass.
    No theme-YAML prompt fallback. Empty topic/look → LLM invents them.
    """
    topic_s = _norm(topic)
    look_s = _norm(look)
    from .llm import generate_prompt_slots, sanitize_prompt_slot
    from .research import extract_research_prompt_signals

    if not use_llm_slots:
        raise RuntimeError("Prompt-Bau ohne LLM ist deaktiviert (kein YAML-Fallback).")

    signals = extract_research_prompt_signals(research)
    llm = generate_prompt_slots(
        topic=topic_s,
        look=look_s,
        research_hints=signals if signals.get("ok") else None,
        niche_label=niche_label,
        niche_notes=niche_notes,
        audience=audience,
        avoid_notes=avoid_notes,
    )
    if not llm.get("ok"):
        raise RuntimeError(
            llm.get("error")
            or "OpenRouter konnte keine Prompt-Slots erzeugen (kein YAML-Fallback)."
        )

    slots = normalize_slots(dict(llm.get("slots") or {}))
    topic_out = (
        sanitize_prompt_slot(llm.get("topic"))
        or topic_s
        or slots.get("thema")
        or "Loop"
    )
    look_out = (
        sanitize_prompt_slot(llm.get("look")) or look_s or slots.get("look") or ""
    )
    slots["thema"] = topic_out
    slots["look"] = look_out
    if signals.get("keywords"):
        slots["keywords"] = ", ".join(str(k) for k in signals["keywords"][:10])

    slots = reconcile_slots_to_scene(slots)
    window_setup = detect_window_setup(slots)

    seedance = fill_template(seedance_template(window_setup=window_setup), slots)
    research_hint = str(signals.get("seedance_hint") or "").strip()
    if research_hint:
        seedance = (
            seedance.rstrip()
            + fill_template(
                SEEDANCE_RESEARCH_APPENDIX,
                {"research_hint": research_hint},
            )
        )

    prompts = {
        "scene": enforce_hard_rules(
            fill_template(scene_template(window_setup=window_setup), slots),
            window_setup=window_setup,
        ),
        "seedance": enforce_hard_rules(seedance, window_setup=window_setup),
        "thumbnail": enforce_hard_rules(
            fill_template(thumbnail_template(window_setup=window_setup), slots),
            window_setup=window_setup,
        ),
    }

    # Keep theme object in sync when prompts were empty placeholders
    if theme is not None:
        theme.scene_prompt = prompts["scene"]
        theme.video_prompt = prompts["seedance"]
        theme.thumbnail_prompt = prompts["thumbnail"]
        if signals.get("meta_keywords"):
            # Merge research keywords into theme tags for later publish autofix
            existing = list(theme.tags or [])
            seen = {t.casefold() for t in existing}
            for kw in signals["meta_keywords"]:
                k = str(kw).strip()
                if k and k.casefold() not in seen:
                    existing.append(k)
                    seen.add(k.casefold())
            theme.tags = existing[:20]
        if not theme.title or theme.title in {"Loop", theme.id}:
            theme.title = topic_out
            theme.title_de = topic_out

    notes = [
        "Slot-Werte und ggf. Thema/Look stammen von OpenRouter (frei aus Regeln).",
        "Creator-Regeln hart verdrahtet "
        "(16:9, 1 Anker, keine Menschen, starkes Still, Frame0=letzter Frame/Loop, Draft 480p, "
        "Seedance-Ton szenebezogen + Musik separat, Thumbnail-Text 2–4 Wörter"
        + ("; Fensterregel" if window_setup else "; keine Fensterregel")
        + ").",
        "Widersprüche in Licht/Ton/Bewegung nur gestrichen — keine Ersatz-Szenen injiziert.",
        "Kein YAML-/Theme-Prompt-Fallback.",
    ]
    if avoid_notes:
        notes.append(
            f"Negativliste aus letztem Review: {len(list(avoid_notes))} Hinweis(e)."
        )
    if signals.get("ok"):
        notes.append(
            "YouTube-Recherche steuert Seedance-Atmosphäre und Meta-Keywords "
            f"({len(signals.get('keywords') or [])} Keywords)."
        )
    else:
        notes.append("Keine Recherche-Signale — Prompt nur aus Thema/Look.")

    return {
        "source": "openrouter",
        "theme_id": theme.id if theme else None,
        "topic": topic_out,
        "look": look_out,
        "slots": slots,
        "window_setup": window_setup,
        "prompts": prompts,
        "research_signals": signals,
        "templates_used": True,
        "creator_rules_embedded": True,
        "hard_rules_enforced": True,
        "llm_slots": True,
        "llm_model": llm.get("model"),
        "llm_error": None,
        "notes": notes,
    }


def write_prompt_files(run_dir: Path, built: dict[str, Any]) -> dict[str, str]:
    """Write meta/scene_prompt.txt, seedance_prompt.txt, thumbnail_prompt.txt + slots json."""
    from .publish.youtube_metadata import apply_thumbnail_prompt_hints

    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    prompts = built.get("prompts") or {}
    window_setup = bool(
        built.get("window_setup")
        if "window_setup" in built
        else detect_window_setup(built.get("slots") or {})
    )
    built["window_setup"] = window_setup
    # Disk always stores enforced text (source of truth for later edits)
    enforced: dict[str, str] = {}
    paths: dict[str, str] = {}
    for key, filename in PROMPT_FILES.items():
        text = enforce_hard_rules(
            str(prompts.get(key) or ""), window_setup=window_setup
        )
        if key == "thumbnail" and text:
            text, _ = apply_thumbnail_prompt_hints(text)
            text = enforce_hard_rules(text, window_setup=window_setup)
        enforced[key] = text
        path = meta / filename
        path.write_text(text + "\n", encoding="utf-8")
        paths[key] = str(path.relative_to(run_dir))
    built["prompts"] = enforced
    sidecar = {
        "source": built.get("source"),
        "theme_id": built.get("theme_id"),
        "slots": built.get("slots") or {},
        "window_setup": window_setup,
        "research_signals": built.get("research_signals") or {},
        "templates_used": built.get("templates_used"),
        "creator_rules_embedded": built.get("creator_rules_embedded"),
        "hard_rules_enforced": True,
        "hard_rules": hard_rules_report(enforced, window_setup=window_setup),
        "llm_slots": built.get("llm_slots"),
        "notes": built.get("notes") or [],
        "files": paths,
        "creator_system_rules": CREATOR_SYSTEM_RULES.strip(),
        "generation_system_prompt": built.get("generation_system_prompt"),
        "avoid_notes": built.get("avoid_notes") or [],
        "niche_context": built.get("niche_context") or {},
    }
    (meta / "prompts.json").write_text(
        json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _persist_prompts_db(run_dir, enforced, sidecar.get("hard_rules"), paths)
    return paths


def _persist_prompts_db(
    run_dir: Path,
    prompts: dict[str, str],
    hard_rules: Any,
    files: dict[str, str],
) -> None:
    try:
        from . import db as loop_db
        from .manifest import load_manifest

        run_id = None
        try:
            run_id = load_manifest(run_dir).run_id
        except Exception:  # noqa: BLE001
            run_id = Path(run_dir).name
        if run_id:
            loop_db.upsert_prompts(
                run_id,
                prompts,
                hard_rules=hard_rules if isinstance(hard_rules, dict) else None,
                files=files,
            )
    except Exception:  # noqa: BLE001
        pass


def read_prompt_files(run_dir: Path) -> dict[str, str]:
    meta = Path(run_dir) / "meta"
    out: dict[str, str] = {}
    for key, filename in PROMPT_FILES.items():
        path = meta / filename
        if path.is_file():
            out[key] = path.read_text(encoding="utf-8").strip()
    return out


def apply_prompt_overrides(
    run_dir: Path,
    overrides: dict[str, str],
) -> dict[str, str]:
    """Update prompt files from UI edits; hard rules always re-enforced."""
    from .publish.youtube_metadata import apply_thumbnail_prompt_hints

    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    current = read_prompt_files(run_dir)
    window_setup = detect_window_setup(
        text=" ".join(str(overrides.get(k) or current.get(k) or "") for k in PROMPT_FILES)
    )
    for key in PROMPT_FILES:
        if key in overrides and overrides[key] is not None:
            current[key] = enforce_hard_rules(
                str(overrides[key]).strip(), window_setup=window_setup
            )
    for key, filename in PROMPT_FILES.items():
        if key in current:
            text = enforce_hard_rules(current[key], window_setup=window_setup)
            if key == "thumbnail" and text:
                text, _ = apply_thumbnail_prompt_hints(text)
                text = enforce_hard_rules(text, window_setup=window_setup)
            current[key] = text
            (meta / filename).write_text(current[key] + "\n", encoding="utf-8")
    sidecar_path = meta / "prompts.json"
    sidecar: dict[str, Any] = {}
    if sidecar_path.exists():
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sidecar = {}
    sidecar["prompts_edited"] = True
    sidecar["window_setup"] = window_setup
    sidecar["hard_rules_enforced"] = True
    sidecar["hard_rules"] = hard_rules_report(current, window_setup=window_setup)
    sidecar["creator_system_rules"] = CREATOR_SYSTEM_RULES.strip()
    sidecar["files"] = {k: f"meta/{PROMPT_FILES[k]}" for k in current}
    sidecar_path.write_text(
        json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _persist_prompts_db(
        run_dir,
        current,
        sidecar.get("hard_rules"),
        {k: f"meta/{PROMPT_FILES[k]}" for k in current},
    )
    return current


# Persisted after review — consumed on the *next* regenerate only.
# Never read raw meta/prompt_review.json into the generate system prompt.
PROMPT_AVOID_NOTES_FILE = "prompt_avoid_notes.json"

# Linguistic roles only — no scene names hardcoded.
_REVIEW_CONFIRM_RE = re.compile(
    r"(?i)\b("
    r"passt|passend|gut zu|stimmig|ist klar|sind klar|"
    r"was gut|passt gut|ist stimmig|zur .+ passt"
    r")\b"
)
_REVIEW_AVOID_RE = re.compile(
    r"(?i)\b("
    r"unpassend|widerspruch|widerspr[uü]che|fehlt|vermeid|"
    r"nicht typisch|verwirrung|sollte nicht|unklar|st[oö]ren|"
    r"einschr[aä]nk|nicht erw[aä]hn|k[oö]nnte .+ nicht|"
    r"fehler|vermeide|darf nicht|nicht vorkommen"
    r")\b"
)
_REVIEW_PROBLEM_CONJ_RE = re.compile(r"(?i)\b(aber|jedoch|allerdings|nur dass)\b")


def filter_review_notes_to_avoid_rules(
    notes: list[str] | None,
    *,
    verdict: str = "",
    passed: bool | None = None,
) -> list[str]:
    """
    Keep only avoidance-oriented review notes for the next generate pass.
    Drops pure Schauplatz-/Look-Bestätigungen (e.g. „X passt gut zu Y“).
    No scene-specific hardcoding.
    """
    raw: list[str] = []
    for n in notes or []:
        s = str(n).strip()
        if s:
            raw.append(s)
    v = (verdict or "").strip()
    if v and passed is False and _REVIEW_AVOID_RE.search(v):
        raw = [v, *raw]

    out: list[str] = []
    seen: set[str] = set()
    for text in raw:
        key = text.casefold()
        if key in seen:
            continue
        has_avoid = bool(_REVIEW_AVOID_RE.search(text))
        has_confirm = bool(_REVIEW_CONFIRM_RE.search(text))
        has_problem_conj = bool(_REVIEW_PROBLEM_CONJ_RE.search(text))
        # Pure confirmation — do not lock the next pass onto the current place.
        if has_confirm and not has_avoid and not has_problem_conj:
            continue
        # Affirmation without a concrete avoid signal.
        if has_confirm and has_problem_conj and not has_avoid:
            # „…passt, aber …“ without avoid keywords — still weak; keep only
            # the clause after aber/jedoch/allerdings when it looks negative.
            m = _REVIEW_PROBLEM_CONJ_RE.search(text)
            if m:
                tail = text[m.end() :].strip(" ,;—-")
                if tail and _REVIEW_AVOID_RE.search(tail):
                    text = tail[:1].upper() + tail[1:] if tail else text
                    has_avoid = True
                else:
                    continue
            else:
                continue
        if not has_avoid and not has_problem_conj:
            # Neutral description of the current scene — skip.
            continue
        if not has_avoid and has_problem_conj and not has_confirm:
            # Soft critique with aber/jedoch — keep as avoidance hint.
            pass
        elif not has_avoid:
            continue
        seen.add(text.casefold())
        out.append(text)
        if len(out) >= 8:
            break
    return out


def _load_previous_review_notes(run_dir: Path) -> list[str]:
    """
    Load filtered avoidance rules for generate.

    Reads only meta/prompt_avoid_notes.json (written after the previous review).
    Does **not** read meta/prompt_review.json — raw notes would re-lock the
    previous Schauplatz into the system prompt.
    """
    path = Path(run_dir) / "meta" / PROMPT_AVOID_NOTES_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, list):
        notes = data
    elif isinstance(data, dict):
        notes = data.get("avoid_notes") or data.get("notes") or []
    else:
        return []
    if not isinstance(notes, list):
        return []
    # Re-filter in case an older file was written unfiltered.
    return filter_review_notes_to_avoid_rules(
        [str(n).strip() for n in notes if str(n).strip()],
        passed=False,
    )


def _write_avoid_notes_for_next_pass(
    run_dir: Path,
    review: dict[str, Any] | None,
) -> list[str]:
    """After a fresh review: persist avoidance-only notes for the next regenerate."""
    review = review if isinstance(review, dict) else {}
    filtered = filter_review_notes_to_avoid_rules(
        list(review.get("notes") or [])
        if isinstance(review.get("notes"), list)
        else [],
        verdict=str(review.get("verdict") or ""),
        passed=bool(review.get("passed")) if "passed" in review else None,
    )
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    payload = {
        "avoid_notes": filtered,
        "source": "prompt_review_filtered",
        "passed": review.get("passed"),
        "verdict": review.get("verdict"),
    }
    (meta / PROMPT_AVOID_NOTES_FILE).write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return filtered


def _load_run_niche_context(run_dir: Path, research: dict[str, Any] | None) -> dict[str, str]:
    """Resolve niche label/notes/audience for the system prompt (no scene priming)."""
    niche_id = ""
    if isinstance(research, dict):
        wiz = research.get("wizard") if isinstance(research.get("wizard"), dict) else {}
        niche_id = str(wiz.get("niche_id") or research.get("niche_id") or "").strip()
    if not niche_id:
        # Fallback: wizard bag under research.json / prompts sidecar is enough for most runs.
        try:
            from .manifest import load_manifest
            from .wizard_config import wizard_get

            man = load_manifest(run_dir)
            research_bag = man.research if isinstance(man.research, dict) else {}
            wiz2 = research_bag.get("wizard") if isinstance(research_bag.get("wizard"), dict) else {}
            niche_id = str(
                wiz2.get("niche_id")
                or wizard_get(wiz2, "nicheId")
                or ""
            ).strip()
        except Exception:  # noqa: BLE001
            niche_id = ""
    label = ""
    notes = ""
    if niche_id:
        try:
            from . import niches as niches_mod

            niche = niches_mod.get_niche(niche_id) or {}
            label = str(niche.get("label_de") or niche.get("label_en") or niche_id)
            notes = str(niche.get("notes_de") or niche.get("notes") or "").strip()
        except Exception:  # noqa: BLE001
            label = niche_id
    return {
        "niche_id": niche_id,
        "niche_label": label,
        "niche_notes": notes,
        "audience": "Menschen, die Entspannung oder Schlaf suchen",
    }


def build_and_write(
    run_dir: Path,
    *,
    topic: str | None,
    look: str | None,
    theme: Theme | None,
    use_llm_slots: bool = True,
    research: dict[str, Any] | None = None,
    log: Any | None = None,
) -> dict[str, Any]:
    # Prefer explicit research; else load run meta/research.json or skipped empty.
    research_payload = research
    if research_payload is None:
        research_payload = _load_run_research(run_dir)

    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    log_path = meta / "prompt_pipeline_log.txt"
    log_chunks: list[str] = []

    def _log(message: str) -> None:
        text = str(message)
        log_chunks.append(text)
        if log is not None:
            try:
                log(text)
            except Exception:  # noqa: BLE001
                pass

    avoid_notes = _load_previous_review_notes(run_dir)
    niche_ctx = _load_run_niche_context(run_dir, research_payload)
    system_prompt = build_prompt_generation_system(
        niche_label=niche_ctx.get("niche_label") or "",
        niche_notes=niche_ctx.get("niche_notes") or "",
        audience=niche_ctx.get("audience") or "",
        avoid_notes=avoid_notes,
    )
    _log("Prompt-Pipeline: System-Prompt (neutral, ohne Beispielsätze):\n" + system_prompt)
    if avoid_notes:
        _log(
            "Prompt-Pipeline: Negativliste aus letztem Review — "
            + json.dumps(avoid_notes, ensure_ascii=False)
        )

    _log("Prompt-Pipeline: build_prompts starten…")
    built = build_prompts(
        topic=topic,
        look=look,
        theme=theme,
        use_llm_slots=use_llm_slots,
        research=research_payload,
        niche_label=niche_ctx.get("niche_label") or "",
        niche_notes=niche_ctx.get("niche_notes") or "",
        audience=niche_ctx.get("audience") or "",
        avoid_notes=avoid_notes,
    )
    built["generation_system_prompt"] = system_prompt
    built["avoid_notes"] = avoid_notes
    built["niche_context"] = niche_ctx
    _log(
        "Prompt-Pipeline: Slots erzeugt — "
        + json.dumps(built.get("slots") or {}, ensure_ascii=False)
    )
    for key in ("scene", "seedance", "thumbnail"):
        body = str((built.get("prompts") or {}).get(key) or "")
        _log(f"Prompt-Pipeline · fertiger {key}-Prompt (vollständig):\n{body}")

    paths = write_prompt_files(run_dir, built)
    built["files"] = paths
    # Persist research→prompt bridge for debug / package copy
    signals = built.get("research_signals") or {}
    (meta / "research_prompt_signals.json").write_text(
        json.dumps(signals, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Second-pass open quality review (no auto-fix) — UI shows notes before scenes.
    from .llm import review_generated_prompts

    _log("Prompt-Pipeline: KI-Prüfdurchgang starten…")
    review = review_generated_prompts(
        topic=str(built.get("topic") or topic or ""),
        look=str(built.get("look") or look or ""),
        slots=dict(built.get("slots") or {}),
        prompts=dict(built.get("prompts") or {}),
        log=_log,
    )
    built["prompt_review"] = review
    (meta / "prompt_review.json").write_text(
        json.dumps(
            {
                k: v
                for k, v in review.items()
                if k not in {"system_prompt", "user_payload", "raw"}
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    # Filtered avoidance rules for the *next* regenerate — not used in this pass.
    next_avoid = _write_avoid_notes_for_next_pass(run_dir, review)
    built["avoid_notes_for_next_pass"] = next_avoid
    _log(
        "Prompt-Pipeline: Vermeidungsregeln für nächsten Regenerieren-Pass — "
        + json.dumps(next_avoid, ensure_ascii=False)
    )
    # Full transcript on disk (Live-Log mirror) — never truncated.
    log_path.write_text("\n\n".join(log_chunks) + "\n", encoding="utf-8")
    built["prompt_pipeline_log"] = str(log_path.relative_to(run_dir))
    sidecar_path = meta / "prompts.json"
    if sidecar_path.is_file():
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sidecar = {}
        if isinstance(sidecar, dict):
            sidecar["prompt_review"] = {
                k: v
                for k, v in review.items()
                if k not in {"system_prompt", "user_payload", "raw"}
            }
            sidecar["prompt_pipeline_log"] = built["prompt_pipeline_log"]
            sidecar["avoid_notes"] = avoid_notes
            sidecar["avoid_notes_for_next_pass"] = next_avoid
            sidecar_path.write_text(
                json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
    _log("Prompt-Pipeline: fertig")
    return built


def _load_run_research(run_dir: Path) -> dict[str, Any] | None:
    path = Path(run_dir) / "meta" / "research.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def prompts_for_generation(run_dir: Path, theme: Theme) -> dict[str, str]:
    """
    Prompts for Higgsfield: meta/*.txt first, else theme fields already filled
    by build_prompts (OpenRouter). Never reads YAML.
    """
    files = read_prompt_files(run_dir)
    scene = (files.get("scene") or theme.scene_prompt or "").strip()
    seedance = (files.get("seedance") or theme.video_prompt or "").strip()
    thumbnail = (files.get("thumbnail") or theme.thumbnail_prompt or "").strip()
    if not scene or not seedance:
        built = build_prompts(
            topic=theme.title_de or theme.title,
            look="",
            theme=theme,
            use_llm_slots=True,
            research=_load_run_research(run_dir),
        )
        write_prompt_files(run_dir, built)
        prompts = built["prompts"]
        return {
            "scene": prompts["scene"],
            "seedance": prompts["seedance"],
            "thumbnail": prompts["thumbnail"],
        }
    window_setup = detect_window_setup(text=f"{scene} {seedance} {thumbnail}")
    out = {
        "scene": enforce_hard_rules(scene, window_setup=window_setup),
        "seedance": enforce_hard_rules(seedance, window_setup=window_setup),
        "thumbnail": enforce_hard_rules(
            thumbnail
            or fill_template(
                thumbnail_template(window_setup=window_setup),
                {
                    "thema": theme.title_de or theme.title,
                    "motiv": theme.title_de or theme.title,
                },
            ),
            window_setup=window_setup,
        ),
    }
    # Persist if enforcement changed disk content (manual strip / stale files)
    dirty = False
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    for key, filename in PROMPT_FILES.items():
        path = meta / filename
        prev = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
        if prev != out[key]:
            path.write_text(out[key] + "\n", encoding="utf-8")
            dirty = True
    if dirty:
        sidecar_path = meta / "prompts.json"
        sidecar: dict[str, Any] = {}
        if sidecar_path.exists():
            try:
                sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                sidecar = {}
        sidecar["hard_rules_enforced"] = True
        sidecar["window_setup"] = window_setup
        sidecar["hard_rules"] = hard_rules_report(out, window_setup=window_setup)
        sidecar["creator_system_rules"] = CREATOR_SYSTEM_RULES.strip()
        sidecar_path.write_text(
            json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return out
