from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

_UNICODE_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}")

# YouTube chrome / settings strings that appear next to title.runs in HTML
_JUNK_TITLES = {
    "search filters",
    "keyboard shortcuts",
    "subtitles and closed captions",
    "spherical videos",
    "transcript",
    "report history",
    "help",
    "send feedback",
    "settings",
    "restricted mode: off",
    "location",
    "about",
    "press",
    "copyright",
    "contact us",
    "creators",
    "advertise",
    "developers",
}


def is_junk_title(title: str) -> bool:
    low = title.strip().lower()
    if low in _JUNK_TITLES:
        return True
    if len(low) < 12:
        return True
    # Real video titles are rarely pure UI phrases without digits/spaces mix
    if low.endswith("...") and len(low) < 20:
        return True
    return False


def decode_scraped_text(value: str) -> str:
    """Turn YouTube JSON fragments like '\\u0026' into readable text ('&')."""
    if not value:
        return value
    try:
        return json.loads(f'"{value}"')
    except json.JSONDecodeError:
        def repl(match: re.Match[str]) -> str:
            try:
                return chr(int(match.group(0)[2:], 16))
            except ValueError:
                return match.group(0)

        return _UNICODE_ESCAPE_RE.sub(repl, value).replace(r"\/", "/")


def research_topic(topic: str, out_dir: Path) -> dict[str, Any]:
    """
    Lightweight YouTube research without API keys.
    Scrapes the public search results page for title snippets only.
    Missing view counts are skipped — production must work without research access.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    query = f"{topic} youtube loop video"
    url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    result: dict[str, Any] = {
        "query": query,
        "url": url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "items": [],
        "notes": [],
        "ok": False,
        "source": "youtube_html_scrape",
        "source_label": "YouTube-Suchseite (HTML-Scrape, ohne API-Key)",
        "is_sample": False,
    }

    try:
        req = Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (compatible; loop-pipeline/0.1; +local)"
                )
            },
        )
        with urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        # Prefer titles near videoRenderer markers; avoid catastrophic regex on huge HTML
        titles: list[str] = []
        marker = '"videoRenderer"'
        title_needle = '"title":{"runs":[{"text":"'
        pos = 0
        while len(titles) < 12:
            vr = html.find(marker, pos)
            if vr < 0:
                break
            # Search only in a bounded window after the renderer marker
            window = html[vr : vr + 8000]
            ti = window.find(title_needle)
            if ti >= 0:
                start_t = ti + len(title_needle)
                end_t = window.find('"', start_t)
                if end_t > start_t:
                    title = decode_scraped_text(window[start_t:end_t])
                    if title and not is_junk_title(title) and title not in titles:
                        titles.append(title)
            pos = vr + len(marker)

        if not titles:
            needle = '"title":{"runs":[{"text":"'
            start = 0
            while len(titles) < 12:
                i = html.find(needle, start)
                if i < 0:
                    break
                j = html.find('"', i + len(needle))
                if j < 0:
                    break
                title = decode_scraped_text(html[i + len(needle) : j])
                if title and not is_junk_title(title) and title not in titles:
                    titles.append(title)
                start = j + 1

        result["items"] = [
            {"title": t, "views": None, "uploaded": None, "is_sample": False}
            for t in titles
        ]
        result["ok"] = True
        if not titles:
            result["notes"].append(
                "No titles parsed from YouTube HTML — page markup may have changed."
            )
            result["is_sample"] = True
            result["source_label"] = "Keine Treffer — Beispieldaten nicht eingesetzt"
        result["notes"].append("View counts skipped (no API key / vidIQ).")
        result["notes"].append(
            "Quelle: öffentliches YouTube-Suchergebnis-HTML (kein Data-API-Key)."
        )
    except Exception as exc:  # noqa: BLE001 — research is optional
        result["notes"].append(f"Research unavailable: {exc}")
        result["ok"] = False
        result["is_sample"] = False
        result["source_label"] = "Recherche fehlgeschlagen (kein API-Key, HTML-Scrape)"

    (out_dir / "research.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result

