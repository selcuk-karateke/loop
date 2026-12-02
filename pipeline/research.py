"""YouTube research via Data API v3 (preferred) or HTML scrape (no key only)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen

from .access import load_project_env, project_root

_UNICODE_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}")
_YT_API = "https://www.googleapis.com/youtube/v3"
CACHE_DIR = project_root() / "cache" / "youtube"
_DEFAULT_CACHE_DAYS = 7


def _cache_ttl() -> timedelta:
    """TTL for YouTube search cache (default 7 days; env YOUTUBE_RESEARCH_CACHE_DAYS)."""
    load_project_env()
    raw = (os.environ.get("YOUTUBE_RESEARCH_CACHE_DAYS") or "").strip()
    try:
        days = float(raw) if raw else float(_DEFAULT_CACHE_DAYS)
    except ValueError:
        days = float(_DEFAULT_CACHE_DAYS)
    if days <= 0:
        days = float(_DEFAULT_CACHE_DAYS)
    return timedelta(days=days)


# Back-compat alias used by tests / callers that import CACHE_TTL
CACHE_TTL = timedelta(days=_DEFAULT_CACHE_DAYS)

# No fixed topic/content filter lists. HTML scrape only drops empty/tiny chrome crumbs.

# Last API probe/research error for the status bar (no secrets).
_LAST_YT_STATUS: dict[str, Any] = {
    "ok": None,
    "http_status": None,
    "error_code": None,
    "error_reason": None,
    "message": None,
    "checked_at": None,
}


def get_youtube_api_status() -> dict[str, Any]:
    """Public status snapshot for AccessBar — never includes API keys."""
    return dict(_LAST_YT_STATUS)


def _set_yt_status(
    *,
    ok: bool | None,
    http_status: int | None = None,
    error_code: str | None = None,
    error_reason: str | None = None,
    message: str | None = None,
) -> None:
    _LAST_YT_STATUS.update(
        {
            "ok": ok,
            "http_status": http_status,
            "error_code": error_code,
            "error_reason": error_reason,
            "message": message,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    )


def is_junk_title(title: str) -> bool:
    """Structural scrape noise only — no fixed content/topic blocklist."""
    low = title.strip().lower()
    if len(low) < 8:
        return True
    if low.endswith("...") and len(low) < 16:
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


def _youtube_api_key() -> str | None:
    load_project_env()
    for name in ("YOUTUBE_API_KEY", "YOUTUBE_DATA_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(name) or "").strip()
        if val and val.lower() not in {
            "dein-key-hier",
            "your-key-here",
            "changeme",
            "replace-me",
            "todo",
            "xxx",
        }:
            return val
    return None


def _http_json(url: str, *, timeout: float = 25.0) -> tuple[int, dict[str, Any]]:
    req = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "loop-pipeline/0.2 (+local research)",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"error": {"message": raw[:400] or str(exc)}}
        return int(exc.code), body


def _parse_api_error(status: int, body: dict[str, Any]) -> dict[str, str]:
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return {
            "error_code": str(status),
            "error_reason": "unknown",
            "message": f"YouTube API HTTP {status}",
        }
    errors = err.get("errors") or []
    reason = ""
    if errors and isinstance(errors[0], dict):
        reason = str(errors[0].get("reason") or "")
    # Prefer ErrorInfo.reason from details when present (e.g. ACCESS_DENIED)
    details = err.get("details") or []
    for d in details:
        if isinstance(d, dict) and d.get("reason"):
            reason = str(d.get("reason")) or reason
            break
    msg = str(err.get("message") or f"YouTube API HTTP {status}")
    status_name = str(err.get("status") or "")
    # Also catch nested quota reasons (errors[].reason / details)
    reasons = {reason}
    for e in errors:
        if isinstance(e, dict) and e.get("reason"):
            reasons.add(str(e["reason"]))
    for d in details:
        if isinstance(d, dict) and d.get("reason"):
            reasons.add(str(d["reason"]))

    if reasons & {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"}:
        msg = (
            "YouTube Data API: Tageskontingent für Suchanfragen aufgebraucht "
            "(Search Queries / day). Recherche heute pausieren — Produktion läuft "
            "ohne Recherche weiter. Quota setzt sich typischerweise nach Mitternacht "
            "Pacific Time zurück; optional neues Cloud-Projekt/Key oder Quota-Erhöhung."
        )
        reason = next(
            (r for r in reasons if "quota" in r.lower() or "limit" in r.lower()),
            "quotaExceeded",
        )
    elif status == 403 or reason in {
        "ACCESS_DENIED",
        "accessNotConfigured",
        "forbidden",
    }:
        msg = (
            f"{msg} — YouTube Data API v3 im Google-Cloud-Projekt aktivieren "
            f"(console.cloud.google.com → APIs & Services → Library → YouTube Data API v3) "
            f"und prüfen, ob der API-Key diese API erlaubt."
        )
    return {
        "error_code": status_name or str(status),
        "error_reason": reason or "forbidden",
        "message": msg,
    }


def probe_youtube_api() -> dict[str, Any]:
    """
    Lightweight connectivity check for the status bar.
    Does not print or return the API key.
    """
    key = _youtube_api_key()
    if not key:
        _set_yt_status(
            ok=None,
            message="Kein YOUTUBE_API_KEY in .env — Recherche nutzt HTML-Scrape oder Skip",
        )
        return get_youtube_api_status()

    params = urlencode(
        {
            "part": "snippet",
            "q": "test",
            "type": "video",
            "maxResults": 1,
            "key": key,
        }
    )
    status, body = _http_json(f"{_YT_API}/search?{params}")
    if 200 <= status < 300:
        _set_yt_status(ok=True, http_status=status, message="YouTube Data API erreichbar")
        return get_youtube_api_status()

    parsed = _parse_api_error(status, body)
    _set_yt_status(
        ok=False,
        http_status=status,
        error_code=parsed["error_code"],
        error_reason=parsed["error_reason"],
        message=parsed["message"],
    )
    return get_youtube_api_status()


def _cache_key(topic: str) -> str:
    normalized = (topic or "").strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _cache_path(topic: str) -> Path:
    return CACHE_DIR / f"{_cache_key(topic)}.json"


def _parse_iso(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_cache_age(age: timedelta) -> str:
    secs = int(age.total_seconds())
    if secs < 60:
        return f"{secs}s"
    mins = secs // 60
    if mins < 60:
        return f"{mins} Min"
    hours = mins // 60
    if hours < 48:
        return f"{hours} Std"
    days = hours // 24
    return f"{days} Tage"


def _decorate_cache_hit(
    payload: dict[str, Any],
    *,
    cached_at: datetime,
    expires_at: datetime | None,
    cache_origin: str,
) -> dict[str, Any]:
    """Mark a research payload as served from cache (no API call)."""
    now = datetime.now(timezone.utc)
    age = now - cached_at
    ttl = _cache_ttl()
    if expires_at is None:
        expires_at = cached_at + ttl
    out = dict(payload)
    out["from_cache"] = True
    out["cached_at"] = cached_at.isoformat()
    out["cache_expires_at"] = expires_at.isoformat()
    out["cache_age_seconds"] = int(age.total_seconds())
    out["cache_ttl_days"] = round(ttl.total_seconds() / 86400, 2)
    out["cache_origin"] = cache_origin  # "db" | "file"
    age_label = _format_cache_age(age)
    expires_label = expires_at.astimezone(timezone.utc).strftime("%Y-%m-%d")
    out["source"] = "youtube_cache"
    out["source_label"] = (
        f"Cache ({age_label} alt, gültig bis {expires_label}) — kein API-Aufruf"
    )
    notes = list(out.get("notes") or [])
    notes.append(
        f"Treffer aus Cache ({cache_origin}, TTL {out['cache_ttl_days']} Tage) — Quota gespart."
    )
    out["notes"] = notes
    out["fetched_at"] = now.isoformat()
    return out


def _read_youtube_cache_db(topic: str) -> dict[str, Any] | None:
    """Prefer Postgres youtube_research_cache when DATABASE_URL is set."""
    try:
        from . import db as loop_db
    except Exception:  # noqa: BLE001
        return None
    if not loop_db.configured():
        return None
    row = loop_db.get_youtube_research_cache(_cache_key(topic))
    if not row:
        return None
    result = row.get("result_json")
    if not isinstance(result, dict) or not result.get("ok"):
        return None
    if not (result.get("items") or row.get("items_json") or []):
        return None
    if not result.get("items") and row.get("items_json"):
        result = dict(result)
        result["items"] = row["items_json"]
    cached_at = _parse_iso(row.get("fetched_at")) or datetime.now(timezone.utc)
    expires_at = _parse_iso(row.get("expires_at"))
    return _decorate_cache_hit(
        result, cached_at=cached_at, expires_at=expires_at, cache_origin="db"
    )


def _read_youtube_cache_file(topic: str) -> dict[str, Any] | None:
    """Return file-cached research payload if present and younger than TTL."""
    path = _cache_path(topic)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    cached_at = _parse_iso(data.get("cached_at") or data.get("fetched_at"))
    if cached_at is None:
        return None
    expires_at = _parse_iso(data.get("expires_at"))
    ttl = _cache_ttl()
    if expires_at is None:
        expires_at = cached_at + ttl
    now = datetime.now(timezone.utc)
    if now > expires_at or (now - cached_at) > ttl:
        return None
    payload = data.get("result")
    if not isinstance(payload, dict) or not payload.get("ok"):
        return None
    if not (payload.get("items") or []):
        return None
    return _decorate_cache_hit(
        payload, cached_at=cached_at, expires_at=expires_at, cache_origin="file"
    )


def _read_youtube_cache(topic: str) -> dict[str, Any] | None:
    """DB first, then file cache under cache/youtube/<sha256>.json."""
    hit = _read_youtube_cache_db(topic)
    if hit is not None:
        return hit
    return _read_youtube_cache_file(topic)


def _write_youtube_cache(topic: str, result: dict[str, Any]) -> None:
    """Persist successful API research to file + Postgres (quota saver)."""
    if not result.get("ok") or not (result.get("items") or []):
        return
    now = datetime.now(timezone.utc)
    ttl = _cache_ttl()
    expires_at = now + ttl
    to_store = {
        k: v
        for k, v in result.items()
        if k
        not in {
            "from_cache",
            "cached_at",
            "cache_age_seconds",
            "cache_expires_at",
            "cache_ttl_days",
            "cache_origin",
        }
    }
    topic_s = (topic or "").strip()
    query = str(to_store.get("query") or topic_s)
    envelope = {
        "topic": topic_s,
        "query": query,
        "cached_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "ttl_days": round(ttl.total_seconds() / 86400, 2),
        "result": to_store,
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(topic)
    path.write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    try:
        from . import db as loop_db

        if loop_db.configured():
            loop_db.upsert_youtube_research_cache(
                topic_key=_cache_key(topic),
                topic=topic_s,
                query=query,
                source=str(to_store.get("source") or "youtube_data_api_v3"),
                items=list(to_store.get("items") or []),
                notes=list(to_store.get("notes") or []),
                result=to_store,
                fetched_at=now,
                expires_at=expires_at,
            )
    except Exception:  # noqa: BLE001
        pass


def _fetch_video_stats(key: str, video_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not video_ids:
        return {}
    params = urlencode(
        {
            "part": "statistics,snippet",
            "id": ",".join(video_ids),
            "key": key,
        }
    )
    status, body = _http_json(f"{_YT_API}/videos?{params}")
    if status != 200:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in body.get("items") or []:
        vid = item.get("id")
        if not vid:
            continue
        stats = item.get("statistics") or {}
        sn = item.get("snippet") or {}
        views_raw = stats.get("viewCount")
        try:
            views = int(views_raw) if views_raw is not None else None
        except (TypeError, ValueError):
            views = None
        out[str(vid)] = {
            "views": views,
            "uploaded": sn.get("publishedAt"),
            "channel": sn.get("channelTitle"),
            "title": sn.get("title"),
        }
    return out


def _research_via_api(topic: str, key: str) -> dict[str, Any]:
    query = (topic or "").strip()
    params = urlencode(
        {
            "part": "snippet",
            "q": query,
            "type": "video",
            "maxResults": 8,
            "key": key,
        }
    )
    search_url = f"{_YT_API}/search?{params}"
    result: dict[str, Any] = {
        "query": query,
        "url": search_url.split("&key=")[0] + "&key=***",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "items": [],
        "notes": [],
        "ok": False,
        "source": "youtube_data_api_v3",
        "source_label": "YouTube Data API v3 (search + videos.list)",
        "is_sample": False,
        "error_code": None,
        "error_reason": None,
        "error_message": None,
    }

    status, body = _http_json(search_url)
    if status != 200:
        parsed = _parse_api_error(status, body)
        result["notes"].append(parsed["message"])
        result["error_code"] = parsed["error_code"]
        result["error_reason"] = parsed["error_reason"]
        result["error_message"] = parsed["message"]
        result["source_label"] = f"YouTube Data API Fehler {status}"
        _set_yt_status(
            ok=False,
            http_status=status,
            error_code=parsed["error_code"],
            error_reason=parsed["error_reason"],
            message=parsed["message"],
        )
        # Do NOT fall back to HTML scrape when a key was configured
        return result

    search_items = body.get("items") or []
    video_ids: list[str] = []
    prelim: list[dict[str, Any]] = []
    for item in search_items:
        sn = item.get("snippet") or {}
        vid = (item.get("id") or {}).get("videoId")
        if not vid:
            continue
        video_ids.append(vid)
        prelim.append(
            {
                "video_id": vid,
                "title": sn.get("title") or "",
                "channel": sn.get("channelTitle"),
                "uploaded": sn.get("publishedAt"),
                "views": None,
                "is_sample": False,
            }
        )

    stats = _fetch_video_stats(key, video_ids)
    items: list[dict[str, Any]] = []
    for row in prelim:
        extra = stats.get(row["video_id"]) or {}
        items.append(
            {
                "title": extra.get("title") or row["title"],
                "channel": extra.get("channel") or row["channel"],
                "uploaded": extra.get("uploaded") or row["uploaded"],
                "views": extra.get("views"),
                "video_id": row["video_id"],
                "is_sample": False,
            }
        )

    result["items"] = items
    result["ok"] = True
    if not items:
        result["notes"].append("API ok, aber keine Videos gefunden.")
    else:
        result["notes"].append(
            f"{len(items)} Treffer via Data API (Titel, Kanal, Upload, Views)."
        )
    _set_yt_status(
        ok=True,
        http_status=200,
        message=f"YouTube Data API ok — {len(items)} Recherche-Treffer",
    )
    return result


def _research_via_html(topic: str) -> dict[str, Any]:
    """Fallback only when no API key is configured."""
    query = (topic or "").strip()
    url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    result: dict[str, Any] = {
        "query": query,
        "url": url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "items": [],
        "notes": [],
        "ok": False,
        "source": "youtube_html_scrape",
        "source_label": "YouTube-Suchseite (HTML-Scrape, kein API-Key)",
        "is_sample": False,
        "error_code": None,
        "error_reason": None,
        "error_message": None,
    }
    try:
        req = Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (compatible; loop-pipeline/0.2; +local)"
                )
            },
        )
        with urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        titles: list[str] = []
        marker = '"videoRenderer"'
        title_needle = '"title":{"runs":[{"text":"'
        pos = 0
        while len(titles) < 12:
            vr = html.find(marker, pos)
            if vr < 0:
                break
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

        result["items"] = [
            {
                "title": t,
                "channel": None,
                "views": None,
                "uploaded": None,
                "is_sample": False,
            }
            for t in titles
        ]
        result["ok"] = True
        if not titles:
            result["notes"].append(
                "No titles parsed from YouTube HTML — page markup may have changed."
            )
            result["is_sample"] = True
            result["source_label"] = "Keine Treffer — Beispieldaten nicht eingesetzt"
        result["notes"].append(
            "Kein YOUTUBE_API_KEY — HTML-Scrape ohne Views/Kanal."
        )
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        result["notes"].append(f"Research unavailable: {exc}")
        result["ok"] = False
        result["error_message"] = str(exc)
        result["source_label"] = "Recherche fehlgeschlagen (HTML-Scrape)"
    return result


def research_topic(
    topic: str,
    out_dir: Path,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """
    YouTube research for step 2.
    Hits Postgres + cache/youtube/<sha256>.json first (TTL 7d, env override)
    to save Search quota. force_refresh=True bypasses cache (intentional refresh).
    With YOUTUBE_API_KEY: Data API v3 search + videos.list (no HTML fallback on 403).
    Without key: optional HTML scrape (titles only).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    topic_s = (topic or "").strip()
    # Keep module-level alias in sync with env for importers/tests.
    global CACHE_TTL
    CACHE_TTL = _cache_ttl()

    if topic_s and not force_refresh:
        cached = _read_youtube_cache(topic_s)
        if cached is not None:
            _set_yt_status(
                ok=True,
                message=f"YouTube-Cache-Treffer — {len(cached.get('items') or [])} Videos",
            )
            (out_dir / "research.json").write_text(
                json.dumps(cached, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return cached

    key = _youtube_api_key()
    if key:
        result = _research_via_api(topic_s, key)
        if result.get("ok") and (result.get("items") or []):
            result["from_cache"] = False
            result["cache_expires_at"] = (
                datetime.now(timezone.utc) + _cache_ttl()
            ).isoformat()
            result["cache_ttl_days"] = round(_cache_ttl().total_seconds() / 86400, 2)
            result["cache_origin"] = None
            _write_youtube_cache(topic_s, result)
    else:
        result = _research_via_html(topic_s)
        result["from_cache"] = False
        result["cache_origin"] = None
        _set_yt_status(
            ok=None,
            message="Kein API-Key — HTML-Scrape oder Recherche übersprungen",
        )

    (out_dir / "research.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result
