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

# Verbindliche Creator-Regeln — müssen in jedem generierten Prompt-Text stehen.
CREATOR_SYSTEM_RULES = """\
Feste Creator-Regeln (verbindlich, nicht abschwächen):
1) Format immer 16:9.
2) Fensterregel: innen warm und geborgen, außen kälteres Wetter/Licht — klarer Kontrast warm innen / kalt außen.
3) Genau ein klares Ankerobjekt als zentrales Motiv (erkennbar auch klein).
4) Keine Personen / keine Menschen im Bild.
5) Starkes Still: ruhige, klare Komposition ohne Unruhe, starke Lesbarkeit des Motivs.
6) Startbild = Endbild (gleiche Komposition am Anfang und Ende der Animation).
7) Seedance zuerst als Draft 480p (draft:true); Finalisierung später 1080p.
8) Seedance liefert nur Umgebungston; Musik kommt separat und wird später gemischt.
9) Thumbnail: enger Ausschnitt, ruhigere/gedämpfte Farben, klares Anker-Fokus;
    Wärme ja ohne Neon; Text optional (wenn Text: 2–4 Wörter, gut lesbar).
10) Umgebungston: nur weiches, durchgehendes Ambient (Regenprasseln, sanftes Kamin-
    knistern). Verboten: Holzhacken, Schläge, Impulsgeräusche, Schritte, Stimmen,
    Türknallen, metallische Hits — gleichmäßiger Pegel ohne abrupte Transienten.
"""

# Hard markers — if missing after LLM/UI edit, append HARD_RULE_APPENDIX.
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

HARD_RULE_APPENDIX = (
    " [HARD RULES — nicht entfernen: 16:9; Fensterregel warm innen / kalt außen; "
    "genau ein Ankerobjekt; keine Personen/Menschen; starkes Still — ruhige, klare Komposition; "
    "Ton nur weiches Ambient (Regen/Knistern), kein Holzhacken/keine Schläge.]"
)

SOFT_AMBIENCE_AUDIO_RULE = (
    "Ton (verbindlich): nur weiche, durchgehende Umgebungsgeräusche — "
    "sanftes Regenprasseln und/oder leises, gleichmäßiges Kamin-Knistern, "
    "wie White-Noise-ähnlich und schlaftauglich. "
    "Verboten: Holzhacken, Axt-/Schlaggeräusche, knackende Hartholz-Impuls-Hits, "
    "Schritte, Stimmen, Türgeräusche, metallische Schläge, plötzliche Lautstärke-Spikes. "
    "Gleichmäßiger Pegel über die gesamte Dauer; keine abrupten Transienten."
)

SCENE_TEMPLATE = (
    "Erzeuge ein starkes Still in 16:9 für {thema}. "
    "Schauplatz: {schauplatz}. Look: {look}. "
    "Fensterregel (verbindlich): Innenraum warm und geborgen; außen kühleres Wetter "
    "oder kühleres Licht — klarer Kontrast warm innen / kalt außen. "
    "Tageszeit und Licht: {licht}. "
    "Genau ein Ankerobjekt (verbindlich): {motiv} — klar erkennbar, ruhige Komposition. "
    "Die Kamera zeigt {perspektive}. "
    "Starkes Still: ruhige, klare Komposition, starke Lesbarkeit des Motivs, keine Unruhe. "
    "Keine Personen, keine Menschen. Kein Text im Standbild."
)

SEEDANCE_TEMPLATE = (
    "Animiere die Szene in 16:9. Kamera fast fest — optional nur ein ultra-langsamer "
    "Push-in von höchstens ~3 % über die gesamte Clipdauer; kein Schwenk, kein Schnitt. "
    "Fensterregel bleibt: warm innen / kalt außen. "
    "Genau ein Ankerobjekt bleibt zentral und stabil. "
    "Starkes Still als Ausgang: ruhige Komposition, starke Lesbarkeit. "
    "Keine Personen, keine Menschen. "
    "Startbild = Endbild: dieselbe Komposition am Anfang und am Ende; "
    "die Szene kehrt fließend zur Ausgangskomposition zurück — "
    "geeignet für saubere Loop-Übergänge ohne Geisterbild. "
    "Erkennbare Bewegung ist Pflicht (kein Standbild): {bewegte_elemente} "
    "bewegen sich langsam, gleichmäßig und durchgehend über die gesamte Dauer "
    "(z. B. Flammen/Glut, Regentropfen am Glas, leichter Dampf, Blätter, Wellen). "
    "Perspektive, Ankerobjekt und Raumarchitektur bleiben stabil. "
    "Draft-Vorschau in 480p; Finalisierung später auf 1080p. "
    + SOFT_AMBIENCE_AUDIO_RULE
    + " Gewünschte Atmosphäre: {geraeusche}. "
    + "Keine Musik in Seedance — Musik kommt separat hinzu und wird später gemischt."
)

THUMBNAIL_TEMPLATE = (
    "Verwende das ausgewählte Szenenbild als Referenz. "
    "Behalte Motiv und Komposition bei — starkes Still, ruhige Komposition. "
    "Tight crop: Motiv groß und nah, wenig leerer Rand — enger Ausschnitt. "
    "Calmer colors: gedämpfte, ruhige Töne — Wärme ja, aber kein grelles Neon "
    "und keine harten Kontrast-Schreie (kein kaltes Studio-Licht im Vordergrund). "
    "Clear focus: genau ein Ankerobjekt ({motiv}) scharf und zentral lesbar, "
    "auch klein auf Mobile. "
    "Fensterregel sichtbar: warm innen / kalt außen. "
    "Ausgabe in 16:9. "
    "Text optional: wenn Text, dann genau 2–4 Wörter, gut lesbar, "
    "passend zum Thema „{thema}“; sonst textfrei mit ruhiger Wärme. "
    "Keine Personen, keine Menschen. "
    "Keine langen Sätze, keine Logos."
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


def missing_hard_rules(text: str) -> list[str]:
    """Return ids of hard Guru rules not present in the prompt text."""
    folded = _fold_rules(text)
    missing: list[str] = []
    for rule_id, needles in HARD_RULE_CHECKS:
        if not any(_fold_rules(n) in folded for n in needles):
            missing.append(rule_id)
    return missing


def hard_rules_report(prompts: dict[str, str]) -> dict[str, Any]:
    """Per-prompt missing-rule report for API/UI after edits."""
    out: dict[str, Any] = {}
    for key in PROMPT_FILES:
        if key not in prompts:
            continue
        miss = missing_hard_rules(str(prompts.get(key) or ""))
        out[key] = {
            "ok": not miss,
            "missing": miss,
        }
    out["ok"] = bool(out) and all(
        bool(out[k]["ok"]) for k in PROMPT_FILES if k in out
    )
    return out


def enforce_hard_rules(text: str) -> str:
    """
    Hart verdrahten: fehlende Fenster-/Anker-/Menschen-/16:9-/Still-Regeln
    werden als Appendix angehängt (auch nach UI-Edits).
    Idempotent: alter Appendix wird ersetzt, wenn Regeln weiter fehlen.
    """
    body = _norm(text)
    marker = HARD_RULE_APPENDIX.strip()
    if not body:
        return marker
    if not missing_hard_rules(body):
        return body
    if marker in body:
        body = body.replace(marker, "").rstrip()
    # Nach Entfernen erneut prüfen — ggf. nur Appendix reicht
    if not missing_hard_rules(body):
        return body
    return f"{body.rstrip()}{HARD_RULE_APPENDIX}"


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
) -> dict[str, Any]:
    """
    Build scene / seedance / thumbnail prompts via OpenRouter slots + templates.
    No theme-YAML prompt fallback. Empty topic/look → LLM invents them.
    """
    topic_s = _norm(topic)
    look_s = _norm(look)
    from .llm import generate_prompt_slots, sanitize_prompt_slot

    if not use_llm_slots:
        raise RuntimeError("Prompt-Bau ohne LLM ist deaktiviert (kein YAML-Fallback).")

    llm = generate_prompt_slots(topic=topic_s, look=look_s)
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

    prompts = {
        "scene": enforce_hard_rules(fill_template(SCENE_TEMPLATE, slots)),
        "seedance": enforce_hard_rules(fill_template(SEEDANCE_TEMPLATE, slots)),
        "thumbnail": enforce_hard_rules(fill_template(THUMBNAIL_TEMPLATE, slots)),
    }

    # Keep theme object in sync when prompts were empty placeholders
    if theme is not None:
        theme.scene_prompt = prompts["scene"]
        theme.video_prompt = prompts["seedance"]
        theme.thumbnail_prompt = prompts["thumbnail"]
        if not theme.title or theme.title in {"Loop", theme.id}:
            theme.title = topic_out
            theme.title_de = topic_out

    return {
        "source": "openrouter",
        "theme_id": theme.id if theme else None,
        "topic": topic_out,
        "look": look_out,
        "slots": slots,
        "prompts": prompts,
        "templates_used": True,
        "creator_rules_embedded": True,
        "hard_rules_enforced": True,
        "llm_slots": True,
        "llm_model": llm.get("model"),
        "llm_error": None,
        "notes": [
            "Slot-Werte und ggf. Thema/Look stammen von OpenRouter.",
            "Creator-Regeln hart verdrahtet "
            "(16:9, Fensterregel, 1 Anker, keine Menschen, starkes Still, "
            "Start=Ende, Draft 480p, Seedance-Ton + Musik separat, Thumbnail-Text 2–4 Wörter).",
            "Kein YAML-/Theme-Prompt-Fallback.",
        ],
    }


def write_prompt_files(run_dir: Path, built: dict[str, Any]) -> dict[str, str]:
    """Write meta/scene_prompt.txt, seedance_prompt.txt, thumbnail_prompt.txt + slots json."""
    from .publish.youtube_metadata import apply_thumbnail_prompt_hints

    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    prompts = built.get("prompts") or {}
    # Disk always stores enforced text (source of truth for later edits)
    enforced: dict[str, str] = {}
    paths: dict[str, str] = {}
    for key, filename in PROMPT_FILES.items():
        text = enforce_hard_rules(str(prompts.get(key) or ""))
        if key == "thumbnail" and text:
            text, _ = apply_thumbnail_prompt_hints(text)
            text = enforce_hard_rules(text)
        enforced[key] = text
        path = meta / filename
        path.write_text(text + "\n", encoding="utf-8")
        paths[key] = str(path.relative_to(run_dir))
    built["prompts"] = enforced
    sidecar = {
        "source": built.get("source"),
        "theme_id": built.get("theme_id"),
        "slots": built.get("slots") or {},
        "templates_used": built.get("templates_used"),
        "creator_rules_embedded": built.get("creator_rules_embedded"),
        "hard_rules_enforced": True,
        "hard_rules": hard_rules_report(enforced),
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
    for key in PROMPT_FILES:
        if key in overrides and overrides[key] is not None:
            current[key] = enforce_hard_rules(str(overrides[key]).strip())
    for key, filename in PROMPT_FILES.items():
        if key in current:
            text = enforce_hard_rules(current[key])
            if key == "thumbnail" and text:
                text, _ = apply_thumbnail_prompt_hints(text)
                text = enforce_hard_rules(text)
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
    sidecar["hard_rules_enforced"] = True
    sidecar["hard_rules"] = hard_rules_report(current)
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
) -> dict[str, Any]:
    built = build_prompts(
        topic=topic, look=look, theme=theme, use_llm_slots=use_llm_slots
    )
    paths = write_prompt_files(run_dir, built)
    built["files"] = paths
    return built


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
        )
        write_prompt_files(run_dir, built)
        prompts = built["prompts"]
        return {
            "scene": prompts["scene"],
            "seedance": prompts["seedance"],
            "thumbnail": prompts["thumbnail"],
        }
    out = {
        "scene": enforce_hard_rules(scene),
        "seedance": enforce_hard_rules(seedance),
        "thumbnail": enforce_hard_rules(
            thumbnail
            or fill_template(
                THUMBNAIL_TEMPLATE,
                {
                    "thema": theme.title_de or theme.title,
                    "motiv": theme.title_de or theme.title,
                },
            )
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
        sidecar["hard_rules"] = hard_rules_report(out)
        sidecar["creator_system_rules"] = CREATOR_SYSTEM_RULES.strip()
        sidecar_path.write_text(
            json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return out
