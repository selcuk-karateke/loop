from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .models import RunManifest, Stage, Theme

ROOT = Path(__file__).resolve().parents[1]
THEMES_DIR = ROOT / "themes"
RUNS_DIR = ROOT / "runs"


def slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"[äÄ]", "ae", s)
    s = re.sub(r"[öÖ]", "oe", s)
    s = re.sub(r"[üÜ]", "ue", s)
    s = re.sub(r"[ß]", "ss", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "run"


def load_theme(theme_id: str | None = None, topic: str | None = None) -> Theme:
    if theme_id:
        path = THEMES_DIR / f"{theme_id}.yaml"
        if not path.exists():
            raise FileNotFoundError(f"Theme not found: {path}")
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Theme.model_validate(data)

    # Match by topic keywords, else default regen-kamin
    topic_l = (topic or "").lower()
    if any(k in topic_l for k in ("regen", "kamin", "rain", "fire", "fireplace")) or not topic:
        return load_theme("regen-kamin")

    # Dynamic theme from topic text
    base = load_theme("regen-kamin")
    base.id = slugify(topic or "custom")
    base.title = topic or base.title
    base.title_de = topic or base.title_de
    base.description_de = (
        f"Ruhiger Sleep-Loop zum Thema „{topic}“. Sanfte Bewegung, "
        "keine Stimme, keine Schnitte — gemacht zum Durchschlafen."
    )
    base.scene_prompt = (
        f"Cinematic cozy sleep ambience scene about {topic}, photorealistic, "
        "16:9, warm soft lighting, no text, no people, calm atmosphere"
    )
    base.video_prompt = (
        f"Seamless looping sleep ambience video about {topic}, slow gentle motion, "
        "photorealistic cinematic, no cuts, no people, no text"
    )
    base.thumbnail_prompt = (
        f"YouTube thumbnail still for sleep video about {topic}, "
        "warm inviting mood, photorealistic, 16:9, no text overlay"
    )
    return base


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
