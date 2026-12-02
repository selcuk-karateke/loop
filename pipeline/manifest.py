from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .models import RunManifest, Stage, Theme

ROOT = Path(__file__).resolve().parents[1]
THEMES_DIR = ROOT / "themes"
RUNS_DIR = ROOT / "runs"

# Common topic typos / speech-to-text errors → correct German spelling (word tokens).
_TOPIC_WORD_FIXES = {
    "glabe": "glaube",
    "glaub": "glaube",
    "glauber": "glaube",
    "selbt": "selbst",
    "selbs": "selbst",
    "self": "selbst",  # English slip on Affirmation boards / topics
    "ueber": "über",
    "fuer": "für",
}


def normalize_topic(text: str) -> str:
    """
    Normalize free-topic strings before slugify / prompts.
    Fixes known misspellings (e.g. glabe→glaube) while keeping intended casing
    of the overall phrase via simple title-unaware token replace.
    """
    raw = unicodedata.normalize("NFKC", (text or "").strip())
    if not raw:
        return ""

    def fix_token(token: str) -> str:
        # Keep punctuation glued to words: "glabe," → "glaube,"
        m = re.match(r"^([^\w]*)(.*?)([^\w]*)$", token, flags=re.UNICODE)
        if not m:
            return token
        prefix, core, suffix = m.group(1), m.group(2), m.group(3)
        if not core:
            return token
        key = core.casefold()
        # ASCII-fold for lookup so "GLABE" / "Glabe" match
        key_ascii = (
            key.replace("ä", "ae")
            .replace("ö", "oe")
            .replace("ü", "ue")
            .replace("ß", "ss")
        )
        fixed = _TOPIC_WORD_FIXES.get(key) or _TOPIC_WORD_FIXES.get(key_ascii)
        if not fixed:
            return token
        # Preserve capitalization style of the original token
        if core.isupper():
            fixed_out = fixed.upper()
        elif core[:1].isupper():
            fixed_out = fixed[:1].upper() + fixed[1:]
        else:
            fixed_out = fixed
        return f"{prefix}{fixed_out}{suffix}"

    parts = re.split(r"(\s+)", raw)
    return "".join(fix_token(p) if not p.isspace() else p for p in parts)


def slugify(text: str) -> str:
    """ASCII slug with German transliteration; applies topic spelling fixes first."""
    s = normalize_topic(text).casefold().strip()
    # Prefer explicit German mappings before generic accents
    s = (
        s.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    # Strip remaining diacritics (é→e) without eating ASCII letters
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "run"


def _theme_from_yaml(theme_id: str) -> Theme | None:
    path = THEMES_DIR / f"{theme_id}.yaml"
    if not path.exists():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Theme.model_validate(data)


def _dynamic_theme(topic: str, *, theme_id: str | None = None) -> Theme:
    """Build a Theme for free-form topics when no YAML exists (never raise)."""
    base = _theme_from_yaml("regen-kamin")
    if base is None:
        raise FileNotFoundError("Default theme regen-kamin.yaml fehlt")
    topic = normalize_topic(topic or "")
    base.id = theme_id or slugify(topic or "custom")
    base.title = topic or base.title
    base.title_de = topic or base.title_de
    base.description_de = (
        f"Ruhiger Sleep-Loop zum Thema „{topic}“. Sanfte Bewegung, "
        "keine Stimme, keine Schnitte — gemacht zum Durchschlafen."
    )
    base.scene_prompt = (
        f"Cinematic cozy sleep ambience scene about {topic}, photorealistic, "
        "16:9, warm soft lighting, no people, calm atmosphere"
    )
    base.video_prompt = (
        f"Seamless looping sleep ambience video about {topic}, fixed camera, "
        "start frame equals end frame, continuous visible gentle motion "
        "(mist, light, foliage — never a frozen still), photorealistic cinematic, "
        "no cuts, no people, draft 480p"
    )
    # Creator guide: short text on thumbnail (2–4 words)
    short = (topic or "Sleep").strip()
    words = short.split()
    overlay = " ".join(words[:4]) if words else "Sleep"
    base.thumbnail_prompt = (
        f"YouTube thumbnail still for sleep video about {topic}, "
        f"warm inviting mood, photorealistic, 16:9, "
        f"short bold title text overlay reading exactly: {overlay!r}"
    )
    return base


def load_theme(theme_id: str | None = None, topic: str | None = None) -> Theme:
    """
    Load a theme YAML, or synthesize from topic.
    Never raise FileNotFoundError for dynamic theme_ids stored on free-topic runs.
    """
    if theme_id:
        found = _theme_from_yaml(theme_id)
        if found is not None:
            return found
        # Manifest stores slugified free topics (no YAML) — rebuild dynamically
        return _dynamic_theme(topic or theme_id.replace("-", " "), theme_id=theme_id)

    topic_l = (topic or "").lower()
    if any(k in topic_l for k in ("regen", "kamin", "rain", "fire", "fireplace")) or not topic:
        found = _theme_from_yaml("regen-kamin")
        if found is None:
            raise FileNotFoundError("Default theme regen-kamin.yaml fehlt")
        return found

    return _dynamic_theme(topic)


def new_run_dir(topic: str) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = f"{slugify(topic)}-{stamp}"
    path = RUNS_DIR / name
    for sub in ("raw", "preview", "full", "meta", "out"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def save_manifest(manifest: RunManifest) -> Path:
    manifest.touch()
    path = Path(manifest.run_dir) / "meta" / "manifest.json"
    path.write_text(
        manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return path


def load_manifest(run_dir: Path | str) -> RunManifest:
    path = Path(run_dir) / "meta" / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"No manifest at {path}")
    return RunManifest.model_validate_json(path.read_text(encoding="utf-8"))


def find_latest_run(topic: str | None = None) -> Path | None:
    if not RUNS_DIR.exists():
        return None
    runs = sorted(
        [p for p in RUNS_DIR.iterdir() if p.is_dir() and (p / "meta" / "manifest.json").exists()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not runs:
        # Also accept folders with raw assets but no manifest yet
        runs = sorted(
            [p for p in RUNS_DIR.iterdir() if p.is_dir() and p.name != ".gitkeep"],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    if topic:
        slug = slugify(topic)
        for r in runs:
            if slug in r.name:
                return r
    return runs[0] if runs else None


def write_package_copy(manifest: RunManifest, theme: Theme) -> None:
    out = Path(manifest.run_dir) / "out"
    out.mkdir(parents=True, exist_ok=True)
    title = manifest.title or theme.title_de
    description = manifest.description or theme.description_de
    (out / "title.txt").write_text(title + "\n", encoding="utf-8")
    (out / "description.txt").write_text(
        description
        + "\n\n"
        + "Tags: "
        + ", ".join(theme.tags)
        + "\n\n"
        + "Hinweis: Nicht automatisch veröffentlicht. Manuell prüfen und hochladen.\n",
        encoding="utf-8",
    )
    tags_path = out / "tags.txt"
    tags_path.write_text("\n".join(theme.tags) + "\n", encoding="utf-8")
