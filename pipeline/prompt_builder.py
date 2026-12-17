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

# Verbindliche Creator-Regeln — Fensterregel nur bei Innen-/Fenster-Setup.
CREATOR_SYSTEM_RULES = """\
Feste Creator-Regeln (verbindlich, nicht abschwächen):
1) Format immer 16:9.
2) Fensterregel nur wenn die Szene Innenraum + Fenster/Außenblick hat:
   innen warm und geborgen, außen kälteres Wetter/Licht — klarer Kontrast.
   Reine Außenlandschaften: Fensterregel weglassen.
3) Genau ein klares Ankerobjekt als zentrales Motiv (erkennbar auch klein).
4) Keine Personen / keine Menschen im Bild.
5) Starkes Still: ruhige, klare Komposition ohne Unruhe, starke Lesbarkeit des Motivs.
6) Startbild = Endbild (gleiche Komposition am Anfang und Ende der Animation).
7) Seedance zuerst als Draft 480p (draft:true); Finalisierung später 1080p.
8) Seedance liefert nur Umgebungston; Musik kommt separat und wird später gemischt.
9) Thumbnail: enger Ausschnitt, ruhigere/gedämpfte Farben, klares Anker-Fokus;
    Wärme ja ohne Neon; Text optional (wenn Text: 2–4 Wörter, gut lesbar).
10) Umgebungston: nur weiches, durchgehendes Ambient — aus der Szene abgeleitet
    (nicht feste Regen-/Kamin-Defaults). Verboten: Holzhacken, Schläge,
    Impulsgeräusche, Schritte, Stimmen, Türknallen, metallische Hits —
    gleichmäßiger Pegel ohne abrupte Transienten.
"""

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
    "abgeleitet aus der Szene — {geraeusche}; White-Noise-ähnlich und schlaftauglich. "
    "Verboten: Holzhacken, Axt-/Schlaggeräusche, knackende Hartholz-Impuls-Hits, "
    "Schritte, Stimmen, Türgeräusche, metallische Schläge, plötzliche Lautstärke-Spikes. "
    "Gleichmäßiger Pegel über die gesamte Dauer; keine abrupten Transienten."
)

# Appended when YouTube research signals exist (no text overlay, atmosphere only).
SEEDANCE_RESEARCH_APPENDIX = (
    " YouTube-Markt (Recherche): {research_hint} "
    "Atmosphäre, Anker und Bewegung so wählen, dass sie zu diesen Suchbegriffen passen — "
    "kein Text im Bild, keine neuen Schnitte, Startbild bleibt Endbild."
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
        "Startbild = Endbild: dieselbe Komposition am Anfang und am Ende; "
        "die Szene kehrt fließend zur Ausgangskomposition zurück — "
        "geeignet für saubere Loop-Übergänge ohne Geisterbild. "
        "Erkennbare Bewegung ist Pflicht (kein Standbild): {bewegte_elemente} "
        "bewegen sich langsam, gleichmäßig und durchgehend über die gesamte Dauer "
        "(nur szenenpassend — z. B. Wellen, Blätter, Dampf, Wolken oder Glut, nie erzwingen). "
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


def reconcile_slots_to_scene(slots: dict[str, str]) -> dict[str, str]:
    """
    Align licht / geraeusche / bewegte_elemente with schauplatz+motiv.
    Drops fixed Regen-/Kamin-/Wolken-Lichtstrahl-Defaults when the scene
    does not support them.
    """
    out = dict(slots)
    # Place/setting only — do not include licht/bewegung/audio (often the dirty defaults).
    scene = _slot_blob(out)
    licht = _fold_rules(out.get("licht") or "")
    ger = _fold_rules(out.get("geraeusche") or "")
    beweg = _fold_rules(out.get("bewegte_elemente") or "")

    has_rain = any(x in scene for x in ("regen", "regentropfen", "niesel"))
    has_fire = any(
        x in scene for x in ("kamin", "feuer", "flamme", "glut", "fireplace")
    )
    has_water = any(
        x in scene
        for x in ("see", "meer", "wasser", "welle", "kueste", "fluss", "lake", "ocean")
    )
    has_stars = any(
        x in scene for x in ("stern", "starfield", "starry", "milchstrasse")
    )
    has_clouds_in_scene = any(
        x in scene for x in ("wolke", "bewoelkt", "nebel", "nebelschwaden")
    )
    clear_night = has_stars and (
        "sternklar" in scene
        or "sterneklar" in scene
        or "klarer himmel" in scene
        or "clear night" in scene
        or (has_stars and not has_clouds_in_scene and not has_rain)
    )

    # Licht: no “rays through clouds” on a clear starry night
    if clear_night and not has_clouds_in_scene:
        if "wolke" in licht or "lichtstrahl" in licht:
            out["licht"] = "Klares Sternenlicht und sanftes Mondlicht"
    elif has_stars and not has_clouds_in_scene and ("wolke" in licht):
        out["licht"] = "Sanftes Sternenlicht und Mondschein"

    # Bewegung: no forced clouds on clear night; keep water motion
    if clear_night and not has_clouds_in_scene and "wolke" in beweg:
        if has_water:
            out["bewegte_elemente"] = (
                "Sanfte Wellen und schimmernde Sternenreflexe auf dem Wasser"
            )
        else:
            out["bewegte_elemente"] = "Zartes Sternenglitzern und leichter Nachthauch"

    # Motiv must be a concrete anchor — not an abstract mood label
    motiv_f = _fold_rules(out.get("motiv") or "")
    if any(
        x in motiv_f
        for x in ("atmosphaere", "stimmung", "nachtatmos", "entspannung")
    ) and not any(
        x in motiv_f
        for x in ("stern", "see", "wasser", "mond", "kamin", "fenster", "baum")
    ):
        if has_stars and has_water:
            out["motiv"] = "Sternenhimmel und stiller See"
        elif has_stars:
            out["motiv"] = "Sternenhimmel"
        elif has_water:
            out["motiv"] = "Stiller See"
        elif has_fire:
            out["motiv"] = "Kaminfeuer"

    # Audio: drop rain/fireplace unless the scene actually has them
    parts: list[str] = []
    if has_rain or "regen" in ger:
        if has_rain:
            parts.append("sanftes Regenprasseln")
    if has_fire or "kamin" in ger or "knister" in ger:
        if has_fire:
            parts.append("leises, gleichmäßiges Kamin-Knistern")
    if has_water:
        parts.append("leises Wasserplätschern")
    if has_stars or "wind" in scene or "nacht" in scene:
        if "wind" in ger or has_stars or not parts:
            parts.append("sanftes Windrauschen")
    # If LLM already had scene-fit phrases without rain/fire junk, prefer rebuild only when dirty
    dirty_audio = (not has_rain and "regen" in ger) or (
        not has_fire and ("kamin" in ger or "knister" in ger)
    )
    if dirty_audio:
        seen: set[str] = set()
        clean_parts: list[str] = []
        for p in parts:
            key = p.casefold()
            if key not in seen:
                seen.add(key)
                clean_parts.append(p)

        def _cap(phrase: str) -> str:
            phrase = phrase.strip()
            return phrase[:1].upper() + phrase[1:] if phrase else phrase

        if clean_parts:
            if len(clean_parts) == 1:
                out["geraeusche"] = _cap(clean_parts[0])
            else:
                out["geraeusche"] = _cap(clean_parts[0]) + " und " + " und ".join(
                    clean_parts[1:]
                )
        elif has_water:
            out["geraeusche"] = "Leises Wasserplätschern und sanftes Windrauschen"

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
) -> dict[str, Any]:
    """
    Build scene / seedance / thumbnail prompts via OpenRouter slots + templates.
    Optional ``research`` (YouTube step-2 payload) steers Seedance + slot keywords.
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
        "Slot-Werte und ggf. Thema/Look stammen von OpenRouter.",
        "Creator-Regeln hart verdrahtet "
        "(16:9, 1 Anker, keine Menschen, starkes Still, Start=Ende, Draft 480p, "
        "Seedance-Ton szenebezogen + Musik separat, Thumbnail-Text 2–4 Wörter"
        + ("; Fensterregel" if window_setup else "; keine Fensterregel — reine Außen-/Landschaftsszene")
        + ").",
        "Licht/Audio/Bewegung an Schauplatz angeglichen (keine festen Regen-/Kamin-Defaults).",
        "Kein YAML-/Theme-Prompt-Fallback.",
    ]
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


def build_and_write(
    run_dir: Path,
    *,
    topic: str | None,
    look: str | None,
    theme: Theme | None,
    use_llm_slots: bool = True,
    research: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # Prefer explicit research; else load run meta/research.json or skipped empty.
    research_payload = research
    if research_payload is None:
        research_payload = _load_run_research(run_dir)
    built = build_prompts(
        topic=topic,
        look=look,
        theme=theme,
        use_llm_slots=use_llm_slots,
        research=research_payload,
    )
    paths = write_prompt_files(run_dir, built)
    built["files"] = paths
    # Persist research→prompt bridge for debug / package copy
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    signals = built.get("research_signals") or {}
    (meta / "research_prompt_signals.json").write_text(
        json.dumps(signals, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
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
