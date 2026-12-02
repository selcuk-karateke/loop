"""Fill Loop prompt templates from topic + look; persist per-run under meta/.

Creator-Regeln (aus dem Creator-Ansatz) sind feste Vorgaben in den drei
Vorlagen — sie erscheinen immer in meta/*.txt und sind in Schritt 3 editierbar.
Slot-Werte (Schauplatz, Motiv, …) werden inferiert; optional per LLM verfeinert,
wobei CREATOR_SYSTEM_RULES als System-Vorgaben gelten.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Theme

# Verbindliche Creator-Regeln — müssen in jedem generierten Prompt-Text stehen.
CREATOR_SYSTEM_RULES = """\
Feste Creator-Regeln (verbindlich, nicht abschwächen):
1) Format immer 16:9.
2) Fensterregel: innen warm und geborgen, außen kälteres Wetter/Licht — klarer Kontrast warm innen / kalt außen.
3) Ein klares Ankerobjekt als zentrales Motiv (erkennbar auch klein).
4) Keine Personen im Bild.
5) Startbild = Endbild (gleiche Komposition am Anfang und Ende der Animation).
6) Seedance zuerst als Draft 480p (draft:true); Finalisierung später 1080p.
7) Seedance liefert nur Umgebungston; Musik kommt separat und wird später gemischt.
8) Thumbnail: kurzer Text (2–4 Wörter) im Bild, wie im Creator-Video.
"""

SCENE_TEMPLATE = (
    "Erzeuge ein Standbild in 16:9 für {thema}. "
    "Schauplatz: {schauplatz}. Look: {look}. "
    "Fensterregel (verbindlich): Innenraum warm und geborgen; außen kühleres Wetter "
    "oder kühleres Licht — klarer Kontrast warm innen / kalt außen. "
    "Tageszeit und Licht: {licht}. "
    "Ankerobjekt (verbindlich): {motiv} — klar erkennbar, ruhige Komposition. "
    "Wenn das Ankerobjekt Schrift zeigt: exakte deutsche Schreibweise "
    "(z. B. „Glaube an dich selbst“, niemals „glabe“ oder englisch „self“). "
    "Die Kamera zeigt {perspektive}. "
    "Keine Personen. Kein Text im Standbild (Text nur im Thumbnail)."
)

SEEDANCE_TEMPLATE = (
    "Animiere die Szene mit fester Kamera (kein Zoom, kein Schwenk). "
    "Startbild = Endbild: dieselbe Komposition am Anfang und am Ende; "
    "die Szene kehrt fließend zur Ausgangskomposition zurück — "
    "geeignet für saubere Loop-Übergänge ohne Geisterbild. "
    "Erkennbare Bewegung ist Pflicht (kein Standbild): nur {bewegte_elemente} "
    "bewegen sich langsam, gleichmäßig und durchgehend über die gesamte Dauer. "
    "Perspektive, Ankerobjekt und Raumarchitektur bleiben stabil. "
    "Draft-Vorschau: 480p mit draft:true; Finalisierung später auf 1080p. "
    "Ton: Seedance erzeugt nur die Umgebungsgeräusche ({geraeusche}) — "
    "gleichmäßiger Pegel, keine abrupten Geräusche, keine Stimmen. "
    "Keine Musik in Seedance — Musik kommt separat hinzu und wird später gemischt."
)

THUMBNAIL_TEMPLATE = (
    "Verwende das ausgewählte Szenenbild als Referenz. "
    "Behalte Motiv und Komposition bei. "
    "Hebe das Ankerobjekt ({motiv}) mit Licht und Kontrast hervor, "
    "damit es auch klein erkennbar ist. "
    "Ausgabe in 16:9. "
    "Kurzer Thumbnail-Text (2–4 Wörter) gut lesbar im Bild, "
    "passend zum Thema „{thema}“ — wie im Creator-Schlafvideo-Workflow. "
    "Keine langen Sätze, keine Logos außer dem kurzen Titeltext."
)

PROMPT_FILES = {
    "scene": "scene_prompt.txt",
    "seedance": "seedance_prompt.txt",
    "thumbnail": "thumbnail_prompt.txt",
}


def _norm(text: str | None) -> str:
    return (text or "").strip()


def _infer_slots(topic: str, look: str, theme: Theme | None = None) -> dict[str, str]:
    """Derive template placeholders from topic/look with cozy-sleep defaults."""
    topic_l = topic.lower()
    look_l = look.lower()
    blob = f"{topic_l} {look_l}"

    rainy = any(k in blob for k in ("regen", "rain", "storm", "niesel"))
    fire = any(k in blob for k in ("kamin", "fire", "fireplace", "feuer"))
    cabin = any(k in blob for k in ("cabin", "hütte", "huette", "lodge", "zimmer", "room"))
    night = any(k in blob for k in ("nacht", "night", "abend", "evening", "dunkel"))
    affirm = any(
        k in blob
        for k in (
            "affirm",
            "morgen",
            "morning",
            "meditation",
            "glaube",
            "believe",
            "selbst",
            "motivation",
        )
    )

    if rainy and fire:
        schauplatz = (
            "gemütliches Kabinen-Interieur mit großem Fenster, "
            "Regen draußen und warmem Kamin innen"
        )
        motiv = "Kaminfeuer und Regentropfen am Glas"
        bewegte_elemente = (
            "Regentropfen, die langsam am Fensterglas hinunterlaufen, "
            "und sanft flackerndes Kaminfeuer"
        )
        geraeusche = "Regen am Fenster, knisterndes Kaminfeuer"
    elif rainy:
        schauplatz = "ruhiger Innenraum mit großem Fenster und Regen draußen"
        motiv = "Regen am Fenster"
        bewegte_elemente = "Regentropfen am Glas, leichte Dampf- oder Lichtbewegung"
        geraeusche = "Regen am Fenster, leises Raumrauschen"
    elif fire:
        schauplatz = "warmer Innenraum mit Kamin und weichem Amberlicht"
        motiv = "Kaminfeuer"
        bewegte_elemente = "sanft flackernde Flammen und glühende Glut"
        geraeusche = "knisterndes Kaminfeuer"
    elif affirm:
        # Orientierung am Creator-Look / Nutzer-Referenz: warmes Zimmer,
        # großes Fenster, kühler nebliger Garten außen, Ankerobjekt zentral.
        schauplatz = (
            "gemütlicher Innenraum mit warmen hellen Wänden und einem großen "
            "breiten Fenster; Blick auf einen kühlen, nebligen Garten mit "
            "kahlen Bäumen — klarer Kontrast warm innen / kalt außen"
        )
        motiv = (
            "zentrales Ankerobjekt vor dem Fenster "
            "(Holztafel oder Ständer mit kurzem Affirmations-Motiv), klar lesbar"
        )
        bewegte_elemente = (
            "langsam ziehender Nebel und leichte Baumzweig-Bewegung draußen, "
            "sanft wanderndes Licht auf der Wand und dem Ankerobjekt innen — "
            "durchgehend sichtbar, kein eingefrorenes Standbild"
        )
        geraeusche = "leises Raumrauschen, sanfter Wind und Nebel draußen"
    else:
        schauplatz = (
            f"{topic or (theme.title_de if theme else 'ruhige Sleep-Szene')} — "
            "Innenraum mit Fenster, warm innen / kühler außen"
        )
        motiv = topic or "zentrale ruhige Anker-Szene"
        bewegte_elemente = "langsame, minimale Umgebungsbewegung"
        geraeusche = "dezente Umgebungsgeräusche passend zur Szene"

    if cabin and "Kabinen" not in schauplatz and "cabin" not in schauplatz.lower():
        schauplatz = f"cozy cabin / Hütte — {schauplatz}"

    # Licht folgt immer der Fensterregel (auch ohne Regen)
    if rainy or night:
        licht = (
            "Nacht oder Abend — innen warm und geborgen, "
            "außen kühles Wetter / Regen (Kontrast warm–kalt)"
        )
    elif affirm:
        licht = (
            "früher Morgen — innen warmes Softlicht, "
            "außen kühleres Tageslicht (Kontrast warm–kalt)"
        )
    else:
        licht = (
            "weiches Licht — Innenraum behaglich warm, "
            "Blick nach draußen kühler (Fensterregel warm–kalt)"
        )

    if look:
        look_slot = look
    elif theme and theme.id == "regen-kamin":
        look_slot = "cinematic cozy sleep ambience, photorealistic, warm amber"
    else:
        look_slot = "ruhig, fotorealistisch, cinematic sleep ambience"

    perspektive = "mittlere Weitwinkelaufnahme des Interieurs, stabile Horizontlinie"
    zweck = "Schlaf- und Entspannungsvideo ohne Kommentar"
    keywords = ", ".join(
        (theme.tags[:6] if theme and theme.tags else ["sleep", "ambient", "cozy"])
    )

    return {
        "thema": topic or (theme.title_de if theme else "Sleep Ambience"),
        "schauplatz": schauplatz,
        "look": look_slot,
        "licht": licht,
        "motiv": motiv,
        "perspektive": perspektive,
        "bewegte_elemente": bewegte_elemente,
        "geraeusche": geraeusche,
        "zweck": zweck,
        "keywords": keywords,
    }


def _refine_slots_with_llm(
    topic: str,
    look: str,
    base: dict[str, str],
) -> tuple[dict[str, str], dict[str, Any]]:
    """
    Optional: LLM fills/refines slot values while CREATOR_SYSTEM_RULES stay fixed
    in the templates. Falls back silently to base slots.
    """
    meta: dict[str, Any] = {"llm_slots": False, "llm_error": None}
    try:
        from .llm import chat_completion, openrouter_api_key
    except ImportError:
        return base, meta

    if not openrouter_api_key():
        return base, meta

    system = (
        CREATOR_SYSTEM_RULES
        + "\nDu füllst nur die Platzhalter-Werte für Prompt-Vorlagen. "
        "Antworte NUR mit gültigem JSON-Objekt, kein Markdown. "
        "Schlüssel: schauplatz, licht, motiv, perspektive, bewegte_elemente, geraeusche. "
        "Werte kurz (DE), passend zu Thema/Look, und sie müssen die Creator-Regeln stützen "
        "(Fensterregel, Ankerobjekt, keine Personen)."
    )
    user = (
        f"Thema: {topic!r}\nLook: {look!r}\n"
        f"Ausgangswerte: {json.dumps(base, ensure_ascii=False)}\n"
        "Gib verbesserte Slot-Werte als JSON zurück."
    )
    result = chat_completion(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.5,
        max_tokens=900,
    )
    if not result.get("ok"):
        meta["llm_error"] = result.get("error")
        return base, meta

    content = result.get("content") or ""
    try:
        start = content.find("{")
        end = content.rfind("}")
        if start < 0 or end <= start:
            raise json.JSONDecodeError("no object", content, 0)
        data = json.loads(content[start : end + 1])
    except json.JSONDecodeError as exc:
        meta["llm_error"] = f"parse: {exc}"
        return base, meta

    if not isinstance(data, dict):
        meta["llm_error"] = "not an object"
        return base, meta

    merged = dict(base)
    for key in (
        "schauplatz",
        "licht",
        "motiv",
        "perspektive",
        "bewegte_elemente",
        "geraeusche",
    ):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            merged[key] = val.strip()
    meta["llm_slots"] = True
    meta["model"] = result.get("model")
    return merged, meta


def fill_template(template: str, slots: dict[str, str]) -> str:
    class _Safe(dict):
        def __missing__(self, key: str) -> str:
            return "{" + key + "}"

    return template.format_map(_Safe(slots))


def build_prompts(
    *,
    topic: str | None,
    look: str | None,
    theme: Theme | None = None,
    use_llm_slots: bool = True,
) -> dict[str, Any]:
    """
    Build scene / seedance / thumbnail prompts.
    Fallback: empty topic+look → theme YAML prompts, with Creator-Regeln angehängt.
    """
    topic_s = _norm(topic)
    look_s = _norm(look)

    if not topic_s and not look_s and theme is not None:
        # Theme-Fallback: Creator-Regeln trotzdem sichtbar machen
        prompts = {
            "scene": _ensure_creator_rules(theme.scene_prompt.strip(), kind="scene"),
            "seedance": _ensure_creator_rules(
                theme.video_prompt.strip(), kind="seedance"
            ),
            "thumbnail": _ensure_creator_rules(
                theme.thumbnail_prompt.strip(), kind="thumbnail"
            ),
        }
        return {
            "source": "theme_fallback",
            "theme_id": theme.id,
            "slots": {},
            "prompts": prompts,
            "templates_used": False,
            "creator_rules_embedded": True,
            "notes": [
                "Theme-Prompts genutzt; Creator-Regeln (16:9, Fensterregel, Anker, "
                "keine Personen, Start=Ende, Draft 480p, Seedance-Ton + Musik separat, "
                "Thumbnail ohne Text) wurden angehängt.",
            ],
        }

    slots = _infer_slots(topic_s, look_s, theme)
    llm_meta: dict[str, Any] = {"llm_slots": False}
    if use_llm_slots:
        slots, llm_meta = _refine_slots_with_llm(topic_s, look_s, slots)

    prompts = {
        "scene": fill_template(SCENE_TEMPLATE, slots),
        "seedance": fill_template(SEEDANCE_TEMPLATE, slots),
        "thumbnail": fill_template(THUMBNAIL_TEMPLATE, slots),
    }
    return {
        "source": "builder",
        "theme_id": theme.id if theme else None,
        "slots": slots,
        "prompts": prompts,
        "templates_used": True,
        "creator_rules_embedded": True,
        "llm_slots": llm_meta.get("llm_slots"),
        "llm_model": llm_meta.get("model"),
        "llm_error": llm_meta.get("llm_error"),
        "notes": [
            "Creator-Regeln sind feste Textbestandteile der drei Vorlagen "
            "(16:9, Fensterregel warm innen/kalt außen, Ankerobjekt, keine Personen, "
            "Start=Ende, Draft 480p, Seedance-Ton + Musik separat, "
            "Thumbnail mit kurzem Text 2–4 Wörter).",
            "Slot-Werte stammen aus Heuristik"
            + (" + LLM-Verfeinerung." if llm_meta.get("llm_slots") else "."),
        ],
    }


def _ensure_creator_rules(text: str, *, kind: str) -> str:
    """Append missing Creator fixed phrases to theme-fallback prompts."""
    lower = text.lower()
    extras: list[str] = []
    if kind == "scene":
        if "16:9" not in lower and "16:9" not in text:
            extras.append("Format 16:9.")
        if "fensterregel" not in lower and "warm innen" not in lower:
            extras.append(
                "Fensterregel: innen warm und geborgen, außen kälteres Wetter/Licht."
            )
        if "anker" not in lower:
            extras.append("Ein klares Ankerobjekt als zentrales Motiv.")
        if "keine personen" not in lower and "no people" not in lower:
            extras.append("Keine Personen.")
        if "kein text" not in lower and "no text" not in lower:
            extras.append("Kein Text im Bild.")
    elif kind == "seedance":
        if "startbild" not in lower and "start" not in lower:
            extras.append("Startbild = Endbild; Szene kehrt zur Ausgangskomposition zurück.")
        if "480" not in lower and "draft" not in lower:
            extras.append("Draft-Vorschau 480p (draft:true); Final später 1080p.")
        if "musik" not in lower:
            extras.append(
                "Seedance nur Umgebungston; Musik kommt separat und wird später gemischt."
            )
    elif kind == "thumbnail":
        if "16:9" not in text:
            extras.append("Ausgabe 16:9.")
        if "2–4" not in text and "2-4" not in text and "kurzer" not in lower:
            extras.append("Kurzer Thumbnail-Text (2–4 Wörter) im Bild.")
    if not extras:
        return text
    return text.rstrip() + " " + " ".join(extras)


def write_prompt_files(run_dir: Path, built: dict[str, Any]) -> dict[str, str]:
    """Write meta/scene_prompt.txt, seedance_prompt.txt, thumbnail_prompt.txt + slots json."""
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    prompts = built.get("prompts") or {}
    paths: dict[str, str] = {}
    for key, filename in PROMPT_FILES.items():
        text = str(prompts.get(key) or "").strip() + "\n"
        path = meta / filename
        path.write_text(text, encoding="utf-8")
        paths[key] = str(path.relative_to(run_dir))
    sidecar = {
        "source": built.get("source"),
        "theme_id": built.get("theme_id"),
        "slots": built.get("slots") or {},
        "templates_used": built.get("templates_used"),
        "creator_rules_embedded": built.get("creator_rules_embedded"),
        "llm_slots": built.get("llm_slots"),
        "notes": built.get("notes") or [],
        "files": paths,
        "creator_system_rules": CREATOR_SYSTEM_RULES.strip(),
    }
    (meta / "prompts.json").write_text(
        json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return paths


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
    """Update individual prompt files from UI edits; refresh prompts.json lightly."""
    meta = Path(run_dir) / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    current = read_prompt_files(run_dir)
    for key in PROMPT_FILES:
        if key in overrides and overrides[key] is not None:
            current[key] = str(overrides[key]).strip()
    for key, filename in PROMPT_FILES.items():
        if key in current:
            (meta / filename).write_text(current[key] + "\n", encoding="utf-8")
    sidecar_path = meta / "prompts.json"
    sidecar: dict[str, Any] = {}
    if sidecar_path.exists():
        try:
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sidecar = {}
    sidecar["prompts_edited"] = True
    sidecar["files"] = {k: f"meta/{PROMPT_FILES[k]}" for k in current}
    sidecar_path.write_text(
        json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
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
    Prompts to send to Higgsfield: prefer meta/*.txt, else theme fallbacks.
    """
    files = read_prompt_files(run_dir)
    return {
        "scene": files.get("scene") or theme.scene_prompt.strip(),
        "seedance": files.get("seedance") or theme.video_prompt.strip(),
        "thumbnail": files.get("thumbnail") or theme.thumbnail_prompt.strip(),
    }
