from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .audio_labels import ROLE_KLAVIER_AMBIENTE
from .models import RunManifest, Stage, Theme

ROOT = Path(__file__).resolve().parents[1]
# YAML under themes/ is documentation/examples only — never loaded at runtime.
THEMES_DIR = ROOT / "themes"
RUNS_DIR = ROOT / "runs"

# Common topic typos / speech-to-text errors → correct German spelling (word tokens).
_TOPIC_WORD_FIXES = {
    "glabe": "glaube",
    "glaub": "glaube",
    "glauber": "glaube",
    "selbt": "selbst",
    "selbs": "selbst",
    "self": "selbst",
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
        m = re.match(r"^([^\w]*)(.*?)([^\w]*)$", token, flags=re.UNICODE)
        if not m:
            return token
        prefix, core, suffix = m.group(1), m.group(2), m.group(3)
        if not core:
            return token
        key = core.casefold()
        key_ascii = (
            key.replace("ä", "ae")
            .replace("ö", "oe")
            .replace("ü", "ue")
            .replace("ß", "ss")
        )
        fixed = _TOPIC_WORD_FIXES.get(key) or _TOPIC_WORD_FIXES.get(key_ascii)
        if not fixed:
            return token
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
    s = (
        s.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "run"


def synthesize_theme(topic: str | None = None, *, theme_id: str | None = None) -> Theme:
    """
    Runtime theme from topic only — no YAML.
    Prompt texts stay empty here; prompt_builder + OpenRouter fill them.
    Technical defaults (models, mix, music) are pipeline infrastructure, not content.
    """
    topic_n = normalize_topic(topic or "") or "Loop"
    tid = theme_id or slugify(topic_n)
    return Theme(
        id=tid,
        title=topic_n,
        title_de=topic_n,
        description_de=(
            f"Loop-Video zum Thema „{topic_n}“. Sanfte Bewegung, "
            "keine Stimme, keine Schnitte."
        ),
        tags=[],
        scene_prompt="",
        video_prompt="",
        thumbnail_prompt="",
        image_model="nano_banana_2_1",
        video_model="seedance_2_5",
        video_duration_seconds=10,
        video_resolution_preview="480p",
        video_resolution_full="1080p",
        sfx=[],
        # Piano/music = feste zweite Ebene unter Ambient (leiser als Clip)
        music={
            "enabled": True,
            "gain_db": -18.0,
            "seconds": 180,
            "role": ROLE_KLAVIER_AMBIENTE,
            "layer": 2,
        },
        mix={
            "target_lufs": -16.0,
            "true_peak_db": -1.5,
            "music_vs_ambience_ratio": 0.35,
            "music_under_ambient_db": 6.0,
        },
        preview={"loops": 3, "show_transitions": 2, "draft_seconds": 30},
        full={"default_minutes": 60, "minutes_min": 60, "minutes_max": 180},
    )


def load_theme(theme_id: str | None = None, topic: str | None = None) -> Theme:
    """
    Always synthesize a runtime Theme from topic / theme_id.
    Never reads themes/*.yaml (examples only).
    """
    if topic:
        return synthesize_theme(topic, theme_id=theme_id or slugify(topic))
    if theme_id:
        # Reconstruct a readable topic from a stored slug
        return synthesize_theme(theme_id.replace("-", " "), theme_id=theme_id)
    return synthesize_theme("Loop", theme_id="loop")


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
    # Mirror metadata + storage paths into Postgres when DATABASE_URL is set
    try:
        from . import db as loop_db

        loop_db.upsert_run(manifest)
    except Exception:  # noqa: BLE001
        pass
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
    from .publish.youtube_metadata import autofix_youtube_metadata
    from .upload_defaults import format_youtube_description, format_youtube_title

    out = Path(manifest.run_dir) / "out"
    out.mkdir(parents=True, exist_ok=True)
    wizard = (manifest.research or {}).get("wizard") or {}
    look = str(wizard.get("look") or "").strip()
    topic = manifest.topic or theme.title_de
    # Avoid repeating the topic as scene_hint (duplicates pipe segments).
    scene_hint = look
    if not scene_hint:
        scene_hint = "Ruhige Szene"
    # Search-intent title (duration token). Refresh brand-old „Ohne Midroll“ leads.
    raw_title = (manifest.title or theme.title_de or "").strip()
    folded = raw_title.casefold()
    has_duration = any(
        tip in folded
        for tip in ("1 hour", "2 hours", "3 hours", "90 min", "stunde", " hours")
    )
    old_brand_lead = folded.startswith("ohne midroll") or (
        "ohne midroll" in folded and not has_duration
    )
    from .research import extract_research_prompt_signals

    research_payload = manifest.research if isinstance(manifest.research, dict) else {}
    # Prefer wizard-cached signals; fall back to extracting from research items.
    wizard_signals = wizard.get("research_signals")
    signals = (
        wizard_signals
        if isinstance(wizard_signals, dict) and wizard_signals.get("keywords")
        else extract_research_prompt_signals(research_payload)
    )
    research_kws = list(signals.get("meta_keywords") or signals.get("keywords") or [])

    if raw_title and has_duration and not old_brand_lead:
        title = raw_title
    else:
        title = format_youtube_title(
            topic=topic,
            scene_hint=scene_hint,
            purpose="Zum Schlafen",
            duration_minutes=manifest.duration_minutes,
            research_keywords=research_kws,
        )
        manifest.title = title
    description = format_youtube_description(
        topic=topic,
        base_description=manifest.description or theme.description_de,
        duration_minutes=manifest.duration_minutes,
    )
    tags = list(theme.tags or [])
    for extra in list(research_kws) + [
        "sleep sounds",
        "1 hour",
        "ohne midroll",
        "sleep",
        "ambient",
    ]:
        if extra not in {t.casefold() for t in tags}:
            tags.append(extra)
    fixed = autofix_youtube_metadata(
        title=title,
        description=description,
        tags=tags,
        topic=topic,
        duration_minutes=manifest.duration_minutes,
        keywords=research_kws,
    )
    title = str(fixed["title"])
    description = str(fixed["description"])
    tags = list(fixed["tags"])
    manifest.title = title
    if fixed.get("fixes"):
        manifest.notes = list(manifest.notes or [])
        note = "YouTube metadata autofix: " + ", ".join(fixed["fixes"])
        if note not in manifest.notes:
            manifest.notes.append(note)
    (out / "title.txt").write_text(title + "\n", encoding="utf-8")
    (out / "description.txt").write_text(
        description.strip()
        + ("\n\nTags: " + ", ".join(tags) if tags else "")
        + "\n",
        encoding="utf-8",
    )
    (out / "tags.txt").write_text("\n".join(tags) + "\n", encoding="utf-8")
    try:
        from . import db as loop_db

        upload = (manifest.decisions or {}).get("upload") or {}
        midroll = upload.get("midroll_seconds")
        video_rel = None
        if manifest.full_path:
            try:
                video_rel = str(
                    Path(manifest.full_path)
                    .resolve()
                    .relative_to(Path(manifest.run_dir).resolve())
                )
            except (OSError, ValueError):
                video_rel = str(manifest.full_path)
        thumb = out / "thumbnail.png"
        loop_db.upsert_upload_package(
            manifest.run_id,
            title=title,
            description=description,
            tags=tags,
            midroll_seconds=int(midroll) if midroll is not None else 0,
            privacy_status=str(upload.get("privacy_status") or "private"),
            video_rel=video_rel,
            thumbnail_rel="out/thumbnail.png" if thumb.exists() else None,
            warnings=[],
        )
    except Exception:  # noqa: BLE001
        pass
