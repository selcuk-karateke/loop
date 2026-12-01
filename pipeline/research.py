from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen


def research_topic(topic: str, out_dir: Path) -> dict[str, Any]:
    """
    Lightweight YouTube research without API keys.
    Scrapes the public search results page for title snippets only.
    Missing view counts are skipped — production must work without research access.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    query = f"{topic} sleep sounds rain fireplace"
    url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    result: dict[str, Any] = {
        "query": query,
        "url": url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "items": [],
        "notes": [],
        "ok": False,
    }

    try:
        req = Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (compatible; sleep-video-pipeline/0.1; +local)"
                )
            },
        )
        with urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        # Extract ytInitialData videoRenderer titles when present
        titles: list[str] = []
        needle = '"title":{"runs":[{"text":"'
        start = 0
        while len(titles) < 12:
            i = html.find(needle, start)
            if i < 0:
                break
            j = html.find('"', i + len(needle))
            if j < 0:
                break
            title = html[i + len(needle) : j]
            low = title.lower()
            if title and title not in titles and (
                "sleep" in low
                or "rain" in low
                or "fire" in low
                or "kamin" in low
                or "regen" in low
                or "ambient" in low
            ):
                titles.append(title)
            start = j + 1
        # Fallback: any titles found
        if not titles:
            start = 0
            while len(titles) < 8:
                i = html.find(needle, start)
                if i < 0:
                    break
                j = html.find('"', i + len(needle))
                if j < 0:
                    break
                title = html[i + len(needle) : j]
                if title and len(title) > 8 and title not in titles:
                    titles.append(title)
                start = j + 1

        result["items"] = [{"title": t, "views": None, "uploaded": None} for t in titles]
        result["ok"] = True
        if not titles:
            result["notes"].append(
                "No titles parsed from YouTube HTML — page markup may have changed."
            )
        result["notes"].append("View counts skipped (no API key / vidIQ).")
    except Exception as exc:  # noqa: BLE001 — research is optional
        result["notes"].append(f"Research unavailable: {exc}")
        result["ok"] = False

    (out_dir / "research.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result
