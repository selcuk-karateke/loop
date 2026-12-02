"""Fill Loop prompt templates from topic + look; persist per-run under meta/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Theme

SCENE_TEMPLATE = (
    "Erzeuge ein Standbild in 16:9 für {thema}. "
    "Schauplatz: {schauplatz}. Look: {look}. "
    "Tageszeit und Licht: {licht}. Das zentrale Motiv ist {motiv}. "
    "Die Kamera zeigt {perspektive}. "
    "Ruhige Komposition, keine Personen, kein Text."
)

SEEDANCE_TEMPLATE = (
    "Animiere die Szene mit fester Kamera. "
    "Nur {bewegte_elemente} bewegen sich langsam und gleichmäßig. "
    "Perspektive, Komposition und Licht bleiben stabil. "
    "Die Szene kehrt am Ende zur Ausgangskomposition zurück. "
    "Erzeuge dazu diese Umgebungsgeräusche: {geraeusche}. "
    "Gleichmäßiger Pegel, keine abrupten Geräusche, keine Stimmen, keine Musik."
)

THUMBNAIL_TEMPLATE = (
    "Verwende das ausgewählte Szenenbild als Referenz. "
    "Behalte Motiv und Komposition bei. "
    "Hebe {motiv} mit Licht und Kontrast hervor, damit es auch klein erkennbar ist. "
    "Ausgabe in 16:9, ohne Text oder zusätzliche Objekte."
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
    else:
        schauplatz = topic or (theme.title_de if theme else "ruhige Sleep-Szene")
        motiv = topic or "zentrale ruhige Szene"
        bewegte_elemente = "langsame, minimale Umgebungsbewegung"
        geraeusche = "dezente Umgebungsgeräusche passend zur Szene"

    if cabin and "Kabinen" not in schauplatz:
        schauplatz = f"cozy cabin / Hütte — {schauplatz}"

    # Fensterregel: warm innen / Wetter außen
    if rainy or night:
        licht = (
            "Nacht oder Abend — innen warm und geborgen, "
            "außen kühles Wetter / Regen (Kontrast warm–kalt)"
        )
    else:
        licht = "weiches, ruhiges Licht; Innenraum behaglich"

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
) -> dict[str, Any]:
    """
    Build scene / seedance / thumbnail prompts.
    Fallback: empty topic+look → theme YAML prompts as-is.
    """
    topic_s = _norm(topic)
    look_s = _norm(look)

    if not topic_s and not look_s and theme is not None:
        prompts = {
            "scene": theme.scene_prompt.strip(),
            "seedance": theme.video_prompt.strip(),
            "thumbnail": theme.thumbnail_prompt.strip(),
        }
        return {
            "source": "theme_fallback",
            "theme_id": theme.id,
            "slots": {},
            "prompts": prompts,
            "templates_used": False,
        }

    slots = _infer_slots(topic_s, look_s, theme)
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
        "notes": [
            "Start-/Endbild, Dauer, Auflösung, Ton an/aus sind Generierungsparameter — nicht Teil des Prompt-Texts.",
            "Musik kommt aus pipeline.music_gen (kein Claude-Prompt).",
        ],
    }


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
        "notes": built.get("notes") or [],
        "files": paths,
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
) -> dict[str, Any]:
    built = build_prompts(topic=topic, look=look, theme=theme)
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
