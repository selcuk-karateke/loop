"""Scene-true music bed from a Higgsfield Epidemic Sound sample.

The FFmpeg sine pad stays available as Tonquelle ``ffmpeg_piano``.
Other ambience sources use one catalog sample, looped to the music-bed length.
No silent fallback to the pad.
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from .assemble_common import MUSIC_SECONDS
from .ffmpeg_ops import audio_acrossfade_loop, make_loopable_audio_stem, media_duration, require_ffmpeg, run
from .higgsfield import (
    MCP_URL,
    McpHttpClient,
    McpUnavailable,
    _URL_RE,
    _tool_result_text,
    mcp_bearer,
)
from .music_gen import generate_music_preview_mp3

SAMPLE_BED_VERSION = "sample-2"
_MIN_SAMPLE_SECONDS = 12.0


class MusicSampleError(RuntimeError):
    """Scene sample missing or download failed."""


def _manifest_context(run_dir: Path) -> dict[str, str]:
    topic = ""
    niche = ""
    slots: dict[str, Any] = {}
    manifest_path = Path(run_dir) / "meta" / "manifest.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            topic = str(data.get("topic") or "")
            niche = str(data.get("theme_id") or "")
    prompts_path = Path(run_dir) / "meta" / "prompts.json"
    if prompts_path.is_file():
        try:
            pdata = json.loads(prompts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pdata = {}
        if isinstance(pdata, dict) and isinstance(pdata.get("slots"), dict):
            slots = pdata["slots"]
    return {
        "topic": topic,
        "niche": niche.replace("-", " "),
        "schauplatz": str(slots.get("schauplatz") or ""),
        "motiv": str(slots.get("motiv") or ""),
        "musik": str(slots.get("musik") or ""),
        # Alte Runs ohne Slot musik: geraeusche nur als Fallback.
        "geraeusche": str(slots.get("geraeusche") or ""),
        "keywords": str(slots.get("keywords") or ""),
    }


def scene_music_query(
    *,
    topic: str = "",
    niche: str = "",
    schauplatz: str = "",
    motiv: str = "",
    musik: str = "",
    geraeusche: str = "",
    keywords: str = "",
    theme_query: str = "",
) -> str:
    """Catalog query for the music sample. Slot musik wins; geraeusche only if musik is empty."""
    music_slot = musik.strip() or geraeusche.strip()
    parts = [
        theme_query.strip(),
        niche.strip(),
        topic.strip(),
        schauplatz.strip(),
        motiv.strip(),
        music_slot,
        keywords.strip(),
        "soft instrumental melody loop sleep no drums no vocals",
    ]
    text = " ".join(p for p in parts if p)
    return re.sub(r"\s+", " ", text).strip()[:500]


def score_sample_candidate(item: dict[str, Any], query: str) -> float:
    """Higher is a better scene-true musical bed. Negative means reject."""
    title = str(item.get("title") or "").lower()
    try:
        dur = float(item.get("duration_seconds") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    if dur < _MIN_SAMPLE_SECONDS:
        return -100.0
    score = 0.0
    if "melody" in title or "loop" in title:
        score += 5.0
    if "note" in title and "melody" not in title:
        score -= 4.0
    if "accent" in title or "logo" in title:
        score -= 2.0
    q = query.lower()
    wants_flute = any(tok in q for tok in ("flute", "flöte", "floete", "shakuhachi"))
    if wants_flute:
        if any(tok in title for tok in ("flute", "shakuhachi", "bamboo")):
            score += 6.0
        else:
            score -= 8.0
    if 18.0 <= dur <= 45.0:
        score += 2.0
    tokens = {
        tok
        for tok in re.findall(r"[a-zA-ZäöüÄÖÜß]{4,}", query.lower())
        if tok
        not in {
            "soft",
            "instrumental",
            "melody",
            "loop",
            "sleep",
            "drums",
            "vocals",
            "with",
            "from",
        }
    }
    for tok in tokens:
        if tok in title:
            score += 1.5
    return score


def pick_sample_candidate(
    items: list[dict[str, Any]], query: str
) -> dict[str, Any]:
    ranked = sorted(
        (item for item in items if isinstance(item, dict)),
        key=lambda item: score_sample_candidate(item, query),
        reverse=True,
    )
    if not ranked or score_sample_candidate(ranked[0], query) < 0:
        raise MusicSampleError(
            "Kein szenentreues Musiksample im Katalog — Suche ohne brauchbaren Treffer."
        )
    return ranked[0]


def _parse_json_blob(text: str) -> Any:
    """MCP text often repeats the same JSON on a second line."""
    raw = (text or "").strip()
    if not raw:
        return None
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    start = raw.find("{")
    end = raw.find("}", start)
    if start >= 0 and end > start:
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None


def _https_url(text: str) -> str | None:
    data = _parse_json_blob(text)
    if isinstance(data, dict):
        for key in ("url", "download_url", "preview_url", "mp3_url"):
            val = data.get(key)
            if isinstance(val, str) and val.startswith("https://"):
                return val
    first = (text or "").splitlines()[0] if text else ""
    for match in _URL_RE.finditer(first or text or ""):
        return match.group(0).rstrip(").,;\"'")
    return None


def _mcp_client() -> McpHttpClient:
    bearer = mcp_bearer()
    if not bearer:
        raise MusicSampleError(
            "Higgsfield MCP nicht autorisiert — Sample-Suche braucht den MCP-Bearer."
        )
    client = McpHttpClient(MCP_URL, bearer=bearer)
    client.initialize()
    return client


def search_scene_samples(query: str, *, limit: int = 20) -> list[dict[str, Any]]:
    client = _mcp_client()
    try:
        result = client.call_tool(
            "search_sound_effects",
            {"query": query, "limit": limit},
            timeout=60.0,
        )
    except McpUnavailable as exc:
        raise MusicSampleError(f"Sample-Suche fehlgeschlagen: {exc}") from exc
    data = _parse_json_blob(_tool_result_text(result))
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise MusicSampleError("Sample-Suche ohne Treffer.")
    return [item for item in items if isinstance(item, dict)]


def download_scene_sample(sound_effect_id: str, dest: Path) -> Path:
    """Download one catalog track for this video. Preview URLs are not used."""
    client = _mcp_client()
    try:
        result = client.call_tool(
            "download_sound_effect",
            {"sound_effect_id": sound_effect_id, "quality": "high"},
            timeout=60.0,
        )
    except McpUnavailable as exc:
        raise MusicSampleError(f"Sample-Download fehlgeschlagen: {exc}") from exc
    url = _https_url(_tool_result_text(result))
    if not url:
        raise MusicSampleError("Sample-Download ohne URL.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)
    if not dest.is_file() or dest.stat().st_size < 1000:
        raise MusicSampleError("Sample-Download leer.")
    return dest


def sample_fingerprint(sound_effect_id: str) -> str:
    return f"{SAMPLE_BED_VERSION}:{sound_effect_id}"


def build_sample_music_bed(
    run_dir: Path,
    *,
    topic: str = "",
    theme_query: str = "",
) -> dict[str, Any]:
    """Search, download, loop to MUSIC_SECONDS, write bed + profile."""
    run_dir = Path(run_dir)
    ctx = _manifest_context(run_dir)
    query = scene_music_query(
        topic=topic or ctx["topic"],
        niche=ctx["niche"],
        schauplatz=ctx["schauplatz"],
        motiv=ctx["motiv"],
        musik=ctx["musik"],
        geraeusche=ctx["geraeusche"],
        keywords=ctx["keywords"],
        theme_query=theme_query,
    )
    chosen = pick_sample_candidate(search_scene_samples(query), query)
    sid = str(chosen.get("id") or "")
    title = str(chosen.get("title") or sid)
    if not sid.startswith("epidemic_sound:"):
        raise MusicSampleError("Sample-Treffer ohne Katalog-ID.")

    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    src_mp3 = raw / "music_sample.mp3"
    download_scene_sample(sid, src_mp3)

    ffmpeg, _ = require_ffmpeg()
    src_wav = raw / "music_sample.wav"
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(src_mp3),
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(src_wav),
        ]
    )
    loopable = raw / "music_sample_loop.wav"
    make_loopable_audio_stem(src_wav, loopable, crossfade_seconds=0.6)
    out = raw / "music_bed.wav"
    audio_acrossfade_loop(
        loopable,
        out,
        duration_seconds=MUSIC_SECONDS,
        crossfade_seconds=0.8,
    )
    # atrim at MUSIC_SECONDS lands mid-phrase → end≠start RMS.
    # Equal-power wrap on the full bed (same as piano path / music_seam_check).
    make_loopable_audio_stem(out, out, crossfade_seconds=1.0)
    preview = raw / "music_preview.mp3"
    if preview.exists():
        preview.unlink()
    generate_music_preview_mp3(out, preview)

    source_seconds = float(chosen.get("duration_seconds") or media_duration(src_wav))
    profile = {
        "generator": "epidemic_sample",
        "version": SAMPLE_BED_VERSION,
        "sound_effect_id": sid,
        "title": title,
        "query": query,
        "source_seconds": source_seconds,
        "looped_seconds": MUSIC_SECONDS,
        "label": title,
        "ui_label": f"Musiksample · {title}",
        "fingerprint": sample_fingerprint(sid),
        "loopable": True,
    }
    (raw / "music_bed.profile.json").write_text(
        json.dumps(profile, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return profile
