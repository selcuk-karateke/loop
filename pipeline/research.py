from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

_UNICODE_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}")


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
            title = decode_scraped_text(html[i + len(needle) : j])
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

