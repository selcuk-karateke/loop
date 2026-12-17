"""YouTube research via Data API v3 (preferred) or HTML scrape (fallback / no key)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .access import load_project_env, project_root

_UNICODE_ESCAPE_RE = re.compile(r"\\u[0-9a-fA-F]{4}")
_YT_API = "https://www.googleapis.com/youtube/v3"
CACHE_DIR = project_root() / "cache" / "youtube"
# Aggregated keyword cache (24h default) — plus per-topic files under CACHE_DIR.
SEARCH_INDEX_PATH = project_root() / "cache" / "youtube_search.json"
QUOTA_PATH = project_root() / "cache" / "youtube_quota.json"
_DEFAULT_CACHE_DAYS = 1.0  # 24 Stunden
_QUOTA_LOCK = threading.Lock()
_YT_DAILY_LIMIT_DEFAULT = 10_000
_COST_SEARCH_LIST = 100
_COST_VIDEOS_LIST = 1


def _cache_ttl() -> timedelta:
    """TTL for YouTube search cache (default 24h; env YOUTUBE_RESEARCH_CACHE_DAYS)."""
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


def _pacific_now() -> datetime:
    try:
        return datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:  # noqa: BLE001
        return datetime.now(timezone.utc)


def _quota_day_key(when: datetime | None = None) -> str:
    return (when or _pacific_now()).date().isoformat()


def _youtube_daily_limit() -> int:
    load_project_env()
    raw = (os.environ.get("YOUTUBE_API_DAILY_LIMIT") or "").strip()
    try:
        n = int(raw) if raw else _YT_DAILY_LIMIT_DEFAULT
    except ValueError:
        n = _YT_DAILY_LIMIT_DEFAULT
    return max(1, n)


def _read_quota_file() -> dict[str, Any]:
    if not QUOTA_PATH.is_file():
        return {}
    try:
        raw = json.loads(QUOTA_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_quota_file(data: dict[str, Any]) -> None:
    QUOTA_PATH.parent.mkdir(parents=True, exist_ok=True)
    QUOTA_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def record_youtube_quota_units(units: int, *, reason: str = "api") -> None:
    """Accumulate Data-API call markers for the Pacific calendar day (internal)."""
    if units <= 0:
        return
    day = _quota_day_key()
    with _QUOTA_LOCK:
        data = _read_quota_file()
        if data.get("day") != day:
            data = {
                "day": day,
                "used_units": 0,
                "calls": [],
                "limit": _youtube_daily_limit(),
                "exhausted_day": None,
            }
        data["used_units"] = int(data.get("used_units") or 0) + int(units)
        data["limit"] = _youtube_daily_limit()
        calls = list(data.get("calls") or [])
        calls.append(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "units": int(units),
                "reason": reason,
            }
        )
        data["calls"] = calls[-80:]
        _write_quota_file(data)


def mark_youtube_quota_exhausted() -> None:
    """Sticky flag for Pacific day — survives process restart until midnight PT."""
    day = _quota_day_key()
    with _QUOTA_LOCK:
        data = _read_quota_file()
        data["day"] = day
        data["exhausted_day"] = day
        data["exhausted_at"] = datetime.now(timezone.utc).isoformat()
        _write_quota_file(data)


def clear_youtube_quota_exhausted() -> None:
    with _QUOTA_LOCK:
        data = _read_quota_file()
        if data.get("exhausted_day"):
            data["exhausted_day"] = None
            _write_quota_file(data)


def _search_quota_exhausted_today() -> bool:
    """True when sticky Pacific-day flag says search.list already failed today."""
    day = _quota_day_key()
    with _QUOTA_LOCK:
        return _read_quota_file().get("exhausted_day") == day


def _is_quota_failure(
    *,
    error_code: str | None = None,
    error_reason: str | None = None,
    error_message: str | None = None,
) -> bool:
    blob = " ".join(
        str(x or "") for x in (error_code, error_reason, error_message)
    ).casefold()
    return any(
        tok in blob
        for tok in (
            "quotaexceeded",
            "dailylimitexceeded",
            "ratelimitexceeded",
            "quota",
            "rate limit",
            "ratelimit",
        )
    )


def get_youtube_quota_status() -> dict[str, Any]:
    """
    YouTube quota status for the UI.
    Combines sticky Pacific-day exhausted flag + local unit tracker
    (used_units / limit from cache/youtube_quota.json).
    """
    key_ok = bool(_youtube_api_key())
    last = get_youtube_api_status()
    day = _quota_day_key()
    limit = _youtube_daily_limit()
    used_units = 0
    call_count = 0
    with _QUOTA_LOCK:
        file_data = _read_quota_file()
        sticky = file_data.get("exhausted_day") == day
        if file_data.get("day") == day:
            used_units = int(file_data.get("used_units") or 0)
            calls = file_data.get("calls") or []
            call_count = len(calls) if isinstance(calls, list) else 0
            if file_data.get("limit"):
                try:
                    limit = max(1, int(file_data["limit"]))
                except (TypeError, ValueError):
                    pass
    remaining_units = max(0, limit - used_units)
    exhausted = sticky
    if last.get("ok") is False:
        exhausted = exhausted or _is_quota_failure(
            error_code=str(last.get("error_code") or ""),
            error_reason=str(last.get("error_reason") or ""),
            error_message=str(last.get("message") or ""),
        ) or int(last.get("http_status") or 0) == 429
    if last.get("ok") is True and not sticky:
        exhausted = False
    if used_units >= limit:
        exhausted = True
    if not key_ok:
        status = "no_key"
        message = "Kein API-Key — HTML-Scrape aktiv"
    elif exhausted:
        status = "exhausted"
        message = (
            f"Quota aufgebraucht ({used_units:,}/{limit:,} Units) — Fallback aktiv"
        )
    else:
        status = "available"
        message = (
            f"Quota: {remaining_units:,} von {limit:,} Units übrig "
            f"({used_units:,} verbraucht, Pacific-Tag {day})"
        )
    return {
        "ok": True,
        "status": status,
        "exhausted": exhausted,
        "available": status == "available",
        "message": message,
        "key_configured": key_ok,
        "http_status": last.get("http_status"),
        "error_reason": last.get("error_reason"),
        "checked_at": last.get("checked_at"),
        "day_pacific": day,
        "source": "local_tracker+api_status",
        "used_units": used_units,
        "limit": limit,
        "remaining_units": remaining_units,
        "call_count": call_count,
        "search_cost_units": _COST_SEARCH_LIST,
    }


# Back-compat name (tests / old imports)
def get_youtube_quota_estimate() -> dict[str, Any]:
    return get_youtube_quota_status()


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
    record_youtube_quota_units(_COST_SEARCH_LIST, reason="probe_search")
    if 200 <= status < 300:
        clear_youtube_quota_exhausted()
        _set_yt_status(ok=True, http_status=status, message="YouTube Data API erreichbar")
        return get_youtube_api_status()

    parsed = _parse_api_error(status, body)
    if _is_quota_failure(
        error_code=parsed.get("error_code"),
        error_reason=parsed.get("error_reason"),
        error_message=parsed.get("message"),
    ):
        mark_youtube_quota_exhausted()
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


def clear_youtube_topic_cache(topic: str) -> dict[str, Any]:
    """
    Remove file cache (+ search index entry) for one topic.
    DB row cleared when Postgres is reachable; file clear is authoritative.
    """
    topic_s = (topic or "").strip()
    if not topic_s:
        return {
            "ok": False,
            "cleared": False,
            "topic": topic_s,
            "message": "Thema fehlt",
        }
    key = _cache_key(topic_s)
    path = _cache_path(topic_s)
    removed_file = False
    if path.is_file():
        try:
            path.unlink()
            removed_file = True
        except OSError as exc:
            return {
                "ok": False,
                "cleared": False,
                "topic": topic_s,
                "cache_key": key,
                "message": f"Datei-Cache nicht löschbar: {exc}",
            }

    removed_index = False
    if SEARCH_INDEX_PATH.is_file():
        try:
            index = json.loads(SEARCH_INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(index, dict):
                entries = index.get("entries")
                if isinstance(entries, dict) and key in entries:
                    del entries[key]
                    index["entries"] = entries
                    index["updated_at"] = datetime.now(timezone.utc).isoformat()
                    SEARCH_INDEX_PATH.write_text(
                        json.dumps(index, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8",
                    )
                    removed_index = True
        except (OSError, json.JSONDecodeError, TypeError):
            pass

    # Preview scratch cache (same topic hash naming not used — wipe matching topic)
    preview_dir = project_root() / "cache" / "research_preview"
    removed_preview = False
    if preview_dir.is_dir():
        preview_research = preview_dir / "research.json"
        if preview_research.is_file():
            try:
                raw = json.loads(preview_research.read_text(encoding="utf-8"))
                q = str((raw or {}).get("query") or (raw or {}).get("topic") or "")
                if q.strip().lower() == topic_s.lower():
                    preview_research.unlink()
                    removed_preview = True
            except (OSError, json.JSONDecodeError, TypeError, AttributeError):
                pass

    removed_db = False
    try:
        from . import db as loop_db

        if loop_db.configured() and hasattr(loop_db, "delete_youtube_research_cache"):
            removed_db = bool(loop_db.delete_youtube_research_cache(key))
    except Exception:  # noqa: BLE001
        removed_db = False

    cleared = removed_file or removed_index or removed_preview or removed_db
    return {
        "ok": True,
        "cleared": cleared,
        "topic": topic_s,
        "cache_key": key,
        "removed_file": removed_file,
        "removed_index": removed_index,
        "removed_preview": removed_preview,
        "removed_db": removed_db,
        "message": (
            "Cache geleert — nächste Recherche trifft YouTube (force)."
            if cleared
            else "Kein Cache-Eintrag für dieses Thema."
        ),
    }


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


def _write_search_index(topic: str, envelope: dict[str, Any]) -> None:
    """Update cache/youtube_search.json keyed by topic hash (24h index)."""
    key = _cache_key(topic)
    SEARCH_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        index = (
            json.loads(SEARCH_INDEX_PATH.read_text(encoding="utf-8"))
            if SEARCH_INDEX_PATH.is_file()
            else {"entries": {}}
        )
    except (OSError, json.JSONDecodeError):
        index = {"entries": {}}
    if not isinstance(index, dict):
        index = {"entries": {}}
    entries = index.get("entries")
    if not isinstance(entries, dict):
        entries = {}
    entries[key] = {
        "topic": (topic or "").strip(),
        "cached_at": envelope.get("cached_at"),
        "expires_at": envelope.get("expires_at"),
        "ttl_days": envelope.get("ttl_days"),
        "query": envelope.get("query"),
        "item_count": len((envelope.get("result") or {}).get("items") or []),
        "source": (envelope.get("result") or {}).get("source"),
        "file": str(_cache_path(topic).relative_to(project_root())).replace("\\", "/"),
    }
    # Drop expired entries from the index (keep files; reader still TTL-checks)
    now = datetime.now(timezone.utc)
    pruned: dict[str, Any] = {}
    for k, row in entries.items():
        if not isinstance(row, dict):
            continue
        exp = _parse_iso(row.get("expires_at"))
        if exp and now > exp:
            continue
        pruned[k] = row
    index["entries"] = pruned
    index["updated_at"] = now.isoformat()
    SEARCH_INDEX_PATH.write_text(
        json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _write_youtube_cache(topic: str, result: dict[str, Any]) -> None:
    """Persist successful research to file + index + Postgres (quota saver)."""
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
            "trends_proxy",
            "volume_rank",
            "competition_score",
            "niche_recommendation",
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
        _write_search_index(topic_s, envelope)
    except OSError:
        pass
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


def _parse_int_stat(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _thumb_url(thumbnails: Any) -> str | None:
    if not isinstance(thumbnails, dict):
        return None
    for key in ("medium", "high", "standard", "maxres", "default"):
        node = thumbnails.get(key)
        if isinstance(node, dict) and node.get("url"):
            return str(node["url"])
    return None


def _description_snippet(text: Any, *, limit: int = 240) -> str | None:
    if text is None:
        return None
    cleaned = " ".join(str(text).split()).strip()
    if not cleaned:
        return None
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


# categoryId → title; filled on demand via videoCategories.list
_CATEGORY_TITLE_CACHE: dict[str, str] = {}


def _resolve_category_titles(key: str, category_ids: list[str]) -> dict[str, str]:
    wanted = [cid for cid in dict.fromkeys(category_ids) if cid]
    missing = [cid for cid in wanted if cid not in _CATEGORY_TITLE_CACHE]
    if missing:
        params = urlencode(
            {
                "part": "snippet",
                "id": ",".join(missing),
                "key": key,
            }
        )
        status, body = _http_json(f"{_YT_API}/videoCategories?{params}")
        # videoCategories.list = 1 unit
        record_youtube_quota_units(1, reason="video_categories_list")
        if status == 200:
            for item in body.get("items") or []:
                cid = str(item.get("id") or "").strip()
                title = ((item.get("snippet") or {}).get("title") or "").strip()
                if cid and title:
                    _CATEGORY_TITLE_CACHE[cid] = title
    return {
        cid: _CATEGORY_TITLE_CACHE[cid]
        for cid in wanted
        if cid in _CATEGORY_TITLE_CACHE
    }


def _enrich_items_with_video_stats(
    key: str, items: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], bool]:
    """
    Fill views/uploaded/duration/likes via videos.list (1 unit).
    Works after HTML scrape when search.list quota is exhausted but videos.list still works.
    Returns (items, enriched).
    """
    if not key or not items:
        return items, False
    video_ids = [
        str(row.get("video_id") or "").strip()
        for row in items
        if row.get("video_id")
    ]
    video_ids = [vid for vid in video_ids if vid]
    if not video_ids:
        return items, False
    # Skip if already fully enriched
    if all(
        row.get("views") is not None
        and row.get("duration")
        and row.get("uploaded")
        for row in items
        if row.get("video_id")
    ):
        return items, False
    stats = _fetch_video_stats(key, video_ids)
    if not stats:
        return items, False
    out: list[dict[str, Any]] = []
    hit = 0
    for row in items:
        vid = str(row.get("video_id") or "").strip()
        extra = stats.get(vid) if vid else None
        if not extra:
            out.append(row)
            continue
        hit += 1
        out.append(
            {
                **row,
                "title": extra.get("title") or row.get("title"),
                "channel": extra.get("channel") or row.get("channel"),
                "uploaded": extra.get("uploaded") or row.get("uploaded"),
                "views": extra.get("views")
                if extra.get("views") is not None
                else row.get("views"),
                "thumbnail": extra.get("thumbnail") or row.get("thumbnail"),
                "duration": extra.get("duration") or row.get("duration"),
                "description": extra.get("description")
                if extra.get("description") is not None
                else row.get("description"),
                "likes": extra.get("likes")
                if extra.get("likes") is not None
                else row.get("likes"),
                "comment_count": extra.get("comment_count")
                if extra.get("comment_count") is not None
                else row.get("comment_count"),
                "category": extra.get("category") or row.get("category"),
            }
        )
    return out, hit > 0


def _fetch_video_stats(key: str, video_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not video_ids:
        return {}
    params = urlencode(
        {
            "part": "statistics,snippet,contentDetails",
            "id": ",".join(video_ids),
            "key": key,
        }
    )
    status, body = _http_json(f"{_YT_API}/videos?{params}")
    record_youtube_quota_units(_COST_VIDEOS_LIST, reason="videos_list")
    if status != 200:
        return {}
    raw_rows: list[tuple[str, dict[str, Any], str | None]] = []
    category_ids: list[str] = []
    for item in body.get("items") or []:
        vid = item.get("id")
        if not vid:
            continue
        stats = item.get("statistics") or {}
        sn = item.get("snippet") or {}
        details = item.get("contentDetails") or {}
        category_id = sn.get("categoryId")
        category_id_s = str(category_id).strip() if category_id is not None else None
        if category_id_s:
            category_ids.append(category_id_s)
        raw_rows.append(
            (
                str(vid),
                {
                    "views": _parse_int_stat(stats.get("viewCount")),
                    "likes": _parse_int_stat(stats.get("likeCount")),
                    "comment_count": _parse_int_stat(stats.get("commentCount")),
                    "uploaded": sn.get("publishedAt"),
                    "channel": sn.get("channelTitle"),
                    "title": sn.get("title"),
                    "description": _description_snippet(sn.get("description")),
                    "thumbnail": _thumb_url(sn.get("thumbnails")),
                    "duration": details.get("duration"),
                    "category_id": category_id_s,
                },
                category_id_s,
            )
        )

    titles = _resolve_category_titles(key, category_ids)
    out: dict[str, dict[str, Any]] = {}
    for vid, row, category_id_s in raw_rows:
        row["category"] = titles.get(category_id_s) if category_id_s else None
        if row["category"] is None and category_id_s:
            row["category"] = category_id_s
        out[vid] = row
    return out


def _research_html_plus_stats(
    topic: str,
    key: str,
    *,
    api_error_message: str | None = None,
    skipped_search: bool = False,
) -> dict[str, Any]:
    """
    HTML scrape for up to 12 video ids, then one videos.list (1 unit) for metrics.
    Used when search.list is exhausted or known-bad for today — avoids burning 100 units.
    """
    query = (topic or "").strip()
    html = _research_via_html(query)
    items = list(html.get("items") or [])
    items, enriched = _enrich_items_with_video_stats(key, items) if items else ([], False)
    html["items"] = items
    notes = list(html.get("notes") or [])
    if skipped_search:
        notes.insert(
            0,
            "search.list heute bereits aufgebraucht — kein erneuter 100-Unit-Call; "
            "HTML-IDs + videos.list (1 Unit).",
        )
    elif api_error_message:
        notes.insert(
            0,
            "YouTube search.list-Quota aufgebraucht — Fallback: HTML-Scrape "
            "für Treffer-IDs.",
        )
        notes.append(api_error_message)
    if enriched:
        notes.insert(
            1 if (skipped_search or api_error_message) else 0,
            "Metriken per videos.list (1 Unit): Upload, Dauer, Views, Likes.",
        )
        html["source"] = "youtube_html_plus_videos_list"
        html["source_label"] = (
            "HTML-Treffer + videos.list (search.list übersprungen)"
        )
    else:
        notes.insert(
            1 if (skipped_search or api_error_message) else 0,
            "videos.list konnte Metriken nicht laden — Views/Dauer/Likes leer.",
        )
        html["source"] = "youtube_html_scrape_quota_fallback"
        html["source_label"] = (
            "HTML-Scrape (Quota-Fallback) — Metadaten eingeschränkt"
        )
    html["notes"] = notes
    html["ok"] = bool(items)
    html["quota_fallback"] = True
    html["stats_enriched"] = enriched
    html["search_skipped"] = skipped_search
    html["api_error_message"] = api_error_message
    html["error_message"] = None
    return html


def _research_via_api(topic: str, key: str) -> dict[str, Any]:
    query = (topic or "").strip()
    # Do not burn another search.list (100u) when today's search quota already failed.
    if _search_quota_exhausted_today():
        return _research_html_plus_stats(
            query, key, skipped_search=True
        )

    params = urlencode(
        {
            "part": "snippet",
            "q": query,
            "type": "video",
            "maxResults": 12,
            "order": "relevance",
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
    record_youtube_quota_units(_COST_SEARCH_LIST, reason="search_list")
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
        # Quota / rate-limit: fall back to HTML + videos.list (no second search).
        if _is_quota_failure(
            error_code=parsed.get("error_code"),
            error_reason=parsed.get("error_reason"),
            error_message=parsed.get("message"),
        ):
            mark_youtube_quota_exhausted()
            html = _research_html_plus_stats(
                query,
                key,
                api_error_message=parsed["message"],
                skipped_search=False,
            )
            if html.get("items"):
                html["error_code"] = parsed.get("error_code")
                html["error_reason"] = parsed.get("error_reason")
                return html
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
                "thumbnail": _thumb_url(sn.get("thumbnails")),
                "duration": None,
                "description": None,
                "likes": None,
                "comment_count": None,
                "category": None,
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
                "thumbnail": extra.get("thumbnail") or row.get("thumbnail"),
                "duration": extra.get("duration"),
                "description": extra.get("description"),
                "likes": extra.get("likes"),
                "comment_count": extra.get("comment_count"),
                "category": extra.get("category"),
                "is_sample": False,
            }
        )

    result["items"] = items
    result["ok"] = True
    if not items:
        result["notes"].append("API ok, aber keine Videos gefunden.")
    else:
        result["notes"].append(
            f"{len(items)} Treffer via Data API "
            "(Titel, Kanal, Upload, Views, Thumb, Dauer, Likes, Kommentare, Kategorie)."
        )
    clear_youtube_quota_exhausted()
    _set_yt_status(
        ok=True,
        http_status=200,
        message=f"YouTube Data API ok — {len(items)} Recherche-Treffer",
    )
    return result


def _research_via_html(topic: str) -> dict[str, Any]:
    """
    HTML scrape of YouTube search results.
    Used without API key, or as quota fallback (titles, video ids, thumbs).
    """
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
        "source_label": "YouTube-Suchseite (HTML-Scrape)",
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
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
            },
        )
        with urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_titles: set[str] = set()
        marker = '"videoRenderer"'
        title_needle = '"title":{"runs":[{"text":"'
        id_re = re.compile(r'"videoId":"([A-Za-z0-9_-]{6,})"')
        channel_needle = '"ownerText":{"runs":[{"text":"'
        pos = 0
        while len(items) < 12:
            vr = html.find(marker, pos)
            if vr < 0:
                break
            window = html[vr : vr + 12000]
            pos = vr + len(marker)
            title = ""
            ti = window.find(title_needle)
            if ti >= 0:
                start_t = ti + len(title_needle)
                end_t = window.find('"', start_t)
                if end_t > start_t:
                    title = decode_scraped_text(window[start_t:end_t])
            if not title or is_junk_title(title) or title in seen_titles:
                continue
            vid_m = id_re.search(window)
            video_id = vid_m.group(1) if vid_m else None
            if video_id and video_id in seen_ids:
                continue
            channel = None
            ci = window.find(channel_needle)
            if ci >= 0:
                start_c = ci + len(channel_needle)
                end_c = window.find('"', start_c)
                if end_c > start_c:
                    channel = decode_scraped_text(window[start_c:end_c]) or None
            thumb = (
                f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
                if video_id
                else None
            )
            seen_titles.add(title)
            if video_id:
                seen_ids.add(video_id)
            items.append(
                {
                    "title": title,
                    "channel": channel,
                    "views": None,
                    "uploaded": None,
                    "video_id": video_id,
                    "thumbnail": thumb,
                    "duration": None,
                    "description": None,
                    "likes": None,
                    "comment_count": None,
                    "category": None,
                    "is_sample": False,
                }
            )

        result["items"] = items
        result["ok"] = True
        if not items:
            result["notes"].append(
                "No titles parsed from YouTube HTML — page markup may have changed."
            )
            result["is_sample"] = True
            result["source_label"] = "Keine Treffer — Beispieldaten nicht eingesetzt"
        elif not _youtube_api_key():
            result["notes"].append(
                "Kein YOUTUBE_API_KEY — HTML-Scrape (Titel/Thumb/Kanal soweit parsebar)."
            )
        else:
            result["notes"].append(
                "HTML-Scrape — Views/Likes/Dauer nur mit Data API verfügbar."
            )
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        result["notes"].append(f"Research unavailable: {exc}")
        result["ok"] = False
        result["error_message"] = str(exc)
        result["source_label"] = "Recherche fehlgeschlagen (HTML-Scrape)"
    return result


# Google Trends interest is relative (0–100 inside one comparison), never absolute volume.
TRENDS_DISCLAIMER = (
    "Relativer Proxy, keine absoluten Volumen. "
    "Google Trends skaliert 0–100 innerhalb dieses Vergleichssets "
    "(Gewinner-Nischen + überhitzte Keywords), nicht als Suchvolumen."
)
TRENDS_TIMEFRAME = "today 3-m"
TRENDS_GEO = ""
TRENDS_GPROP = "youtube"
TRENDS_CACHE_DIR = project_root() / "cache" / "google_trends"
_TREND_KEYWORD_BY_NICHE = {
    "rain_fireplace": "rain fireplace",
    "cozy_jazz": "cozy jazz",
    "fantasy_worlds": "fantasy worlds",
}


def _trend_specs() -> list[dict[str, Any]]:
    """Winning niches plus overheated keywords — no frozen snapshot numbers."""
    from .niches import NICHE_CATALOG, OVERHEATED_TERMS

    specs: list[dict[str, Any]] = []
    for niche in NICHE_CATALOG:
        keyword = (
            _TREND_KEYWORD_BY_NICHE.get(str(niche.get("id")))
            or niche.get("live_keyword")
            or niche.get("label_en")
        )
        if not keyword:
            continue
        specs.append(
            {
                "keyword": str(keyword),
                "role": "niche",
                "niche_id": niche.get("id"),
                "label": niche.get("label_en") or keyword,
                "snapshot": None,
            }
        )
    for term in OVERHEATED_TERMS:
        specs.append(
            {
                "keyword": term,
                "role": "overheated",
                "niche_id": None,
                "label": term,
                "snapshot": None,
            }
        )
    return specs


def _score_items_growth(items: list[Any]) -> dict[str, Any] | None:
    """
    Growth 0–100 from upload recency in live SERP rows.
    Recent share (90d) + recent/overall avg-views ratio.
    """
    if not items:
        return None
    now = datetime.now(timezone.utc)
    recent_cut = now - timedelta(days=90)
    ages: list[float] = []
    recent_views: list[int] = []
    all_views: list[int] = []
    n_recent = 0
    for raw in items:
        if not isinstance(raw, dict):
            continue
        try:
            views = int(raw["views"]) if raw.get("views") is not None else None
        except (TypeError, ValueError, KeyError):
            views = None
        uploaded = _parse_iso(raw.get("uploaded"))
        if views is not None and views >= 0:
            all_views.append(views)
        if uploaded is None:
            continue
        age_days = max((now - uploaded).total_seconds() / 86400.0, 1.0)
        ages.append(age_days)
        if uploaded >= recent_cut:
            n_recent += 1
            if views is not None and views >= 0:
                recent_views.append(views)
    n = max(len(items), 1)
    recent_share = float(n_recent) / float(n)
    avg_all = (sum(all_views) / len(all_views)) if all_views else 0.0
    avg_recent = (sum(recent_views) / len(recent_views)) if recent_views else 0.0
    views_ratio = min(2.0, avg_recent / avg_all) if avg_all > 0 else (
        1.0 if avg_recent > 0 else 0.0
    )
    # 0–100: half recency, half relative recent strength
    raw = 100.0 * (0.55 * recent_share + 0.45 * (views_ratio / 2.0))
    score = max(0, min(100, int(round(raw))))
    return {
        "growth_0_100": score,
        "growth_label": (
            "steigend" if score >= 55 else "flach" if score >= 30 else "schwach"
        ),
        "recent_upload_share_90d": round(recent_share, 4),
        "recent_video_count_90d": int(n_recent),
    }


def _volume_0_100_from_metrics(
    metrics: dict[str, Any], *, peer_raw: list[float]
) -> int:
    """Normalize score_raw to 0–100 against peers in this live batch."""
    raw = float(metrics.get("score_raw") or 0.0)
    positives = [p for p in peer_raw if p > 0]
    if not positives:
        return 0
    lo = min(positives)
    hi = max(positives)
    if hi <= lo:
        return 50 if raw > 0 else 0
    return max(0, min(100, int(round(100.0 * (raw - lo) / (hi - lo)))))


def fetch_live_niche_scores(*, force_refresh: bool = True) -> dict[str, Any]:
    """
    Live YouTube evaluation for every catalog niche.
    Volume / competition / growth from real search + view counts.
    On quota exhaustion: stop further calls, return clear error — never
    fall back to frozen snapshot numbers from the catalog.
    """
    from .niches import NICHE_CATALOG

    key = _youtube_api_key()
    fetched_at = datetime.now(timezone.utc).isoformat()
    if not key:
        rows = []
        for niche in sorted(NICHE_CATALOG, key=lambda x: int(x["priority"])):
            rows.append(
                {
                    "id": niche["id"],
                    "label_de": niche["label_de"],
                    "label_en": niche["label_en"],
                    "live_keyword": niche.get("live_keyword")
                    or niche["default_topic"],
                    "available": False,
                    "live": False,
                    "volume_0_100": None,
                    "competition_0_100": None,
                    "competition_label": None,
                    "growth_0_100": None,
                    "growth_label": None,
                    "avg_views": None,
                    "video_count": None,
                    "error": "YOUTUBE_API_KEY fehlt",
                }
            )
        return {
            "ok": False,
            "live": False,
            "quota_exhausted": False,
            "error_message": (
                "YOUTUBE_API_KEY fehlt — keine Live-Bewertung möglich "
                "(keine Snapshot-Zahlen als Ersatz)."
            ),
            "fetched_at": fetched_at,
            "niches": rows,
            "absolute_volume": False,
            "note": (
                "Volumen/Konkurrenz/Wachstum nur aus Live-YouTube-Suche — "
                "keine festen Katalog-Zahlen."
            ),
        }

    drafts: list[dict[str, Any]] = []
    quota_exhausted = False
    quota_message: str | None = None
    live_ok_count = 0

    for niche in sorted(NICHE_CATALOG, key=lambda x: int(x["priority"])):
        kw = str(
            niche.get("live_keyword") or niche.get("default_topic") or ""
        ).strip()
        base = {
            "id": niche["id"],
            "label_de": niche["label_de"],
            "label_en": niche["label_en"],
            "live_keyword": kw,
            "available": False,
            "live": False,
            "volume_0_100": None,
            "competition_0_100": None,
            "competition_label": None,
            "growth_0_100": None,
            "growth_label": None,
            "avg_views": None,
            "median_views": None,
            "video_count": None,
            "views_sum": None,
            "score_raw": None,
            "error": None,
        }
        if quota_exhausted:
            base["error"] = quota_message or "YouTube-Quota aufgebraucht"
            drafts.append(base)
            continue

        # Live pull: force_refresh bypasses file cache for intentional refresh.
        # On failure we do NOT substitute catalog snapshots.
        if force_refresh:
            result = _research_via_api(kw, key)
            result["from_cache"] = False
        else:
            cached = _read_youtube_cache(kw)
            if cached and (cached.get("items") or []):
                result = cached
                result["from_cache"] = True
            else:
                result = _research_via_api(kw, key)
                result["from_cache"] = False
                if result.get("ok") and (result.get("items") or []):
                    result["cache_expires_at"] = (
                        datetime.now(timezone.utc) + _cache_ttl()
                    ).isoformat()
                    _write_youtube_cache(kw, result)

        err = str(result.get("error_message") or "").strip()
        reason = str(result.get("error_reason") or "").casefold()
        is_quota = (
            result.get("error_code") in {
                "quotaExceeded",
                "dailyLimitExceeded",
                "rateLimitExceeded",
            }
            or "quota" in reason
            or "quota" in err.casefold()
            or "rate limit" in err.casefold()
        )
        items = [i for i in (result.get("items") or []) if isinstance(i, dict)]
        if is_quota or (not items and err and "quota" in err.casefold()):
            quota_exhausted = True
            quota_message = (
                err
                or "YouTube Data API Tagesquota aufgebraucht (HTTP 429). "
                "Keine Snapshot-Zahlen als Ersatz."
            )
            base["error"] = quota_message
            drafts.append(base)
            continue

        if not items:
            base["error"] = err or "Keine YouTube-Treffer"
            drafts.append(base)
            continue

        metrics = _score_items_volume_rank(items)
        competition = _score_items_competition(items)
        growth = _score_items_growth(items)
        views: list[int] = []
        for row in items:
            try:
                if row.get("views") is not None:
                    views.append(int(row["views"]))
            except (TypeError, ValueError):
                continue
        avg_views = int(round(sum(views) / len(views))) if views else None
        median_views = None
        if views:
            ordered = sorted(views)
            mid = len(ordered) // 2
            median_views = (
                ordered[mid]
                if len(ordered) % 2
                else int(round((ordered[mid - 1] + ordered[mid]) / 2))
            )

        base.update(
            {
                "available": True,
                "live": not bool(result.get("from_cache")),
                "from_cache": bool(result.get("from_cache")),
                "avg_views": avg_views,
                "median_views": median_views,
                "video_count": len(items),
                "views_sum": (metrics or {}).get("views_sum"),
                "score_raw": (metrics or {}).get("score_raw"),
                "competition_0_100": (competition or {}).get("competition_0_100"),
                "competition_label": (competition or {}).get("competition_label"),
                "growth_0_100": (growth or {}).get("growth_0_100"),
                "growth_label": (growth or {}).get("growth_label"),
                "recent_upload_share_90d": (growth or {}).get(
                    "recent_upload_share_90d"
                ),
                "fetched_at": result.get("fetched_at"),
            }
        )
        if metrics:
            live_ok_count += 1
        drafts.append(base)

    peer_raw = [
        float(r["score_raw"])
        for r in drafts
        if r.get("available") and r.get("score_raw") is not None
    ]
    for row in drafts:
        if row.get("available") and row.get("score_raw") is not None:
            row["volume_0_100"] = _volume_0_100_from_metrics(
                {"score_raw": row["score_raw"]}, peer_raw=peer_raw
            )
            row["volume_label"] = (
                "hoch"
                if (row["volume_0_100"] or 0) >= 70
                else "mittel"
                if (row["volume_0_100"] or 0) >= 40
                else "niedrig"
            )

    error_message = None
    if quota_exhausted:
        error_message = quota_message
    elif live_ok_count == 0:
        error_message = (
            "Keine Live-Nischen-Scores verfügbar — "
            "keine festen Snapshot-Zahlen als Ersatz."
        )

    return {
        "ok": live_ok_count > 0 and not quota_exhausted,
        "live": live_ok_count > 0 and any(r.get("live") for r in drafts),
        "quota_exhausted": quota_exhausted,
        "error_message": error_message,
        "fetched_at": fetched_at,
        "niches": drafts,
        "scored_count": live_ok_count,
        "absolute_volume": False,
        "note": (
            "Volumen/Konkurrenz/Wachstum aus Live-YouTube-Suche (Views). "
            "Keine Katalog-Snapshots."
        ),
    }


def _trends_failure(message: str) -> dict[str, Any]:
    series = [
        {**spec, "latest": None, "latest_date": None, "points": []}
        for spec in _trend_specs()
    ]
    return {
        "ok": False,
        "proxy": True,
        "absolute_volume": False,
        "disclaimer": TRENDS_DISCLAIMER,
        "gprop": None,
        "timeframe": TRENDS_TIMEFRAME,
        "from_cache": False,
        "cache_origin": None,
        "error_message": message,
        "notes": [message],
        "series": series,
    }


def _points_by_keyword(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["keyword"]), []).append(
            {"date": str(row["date"])[:10], "interest": int(row["interest"])}
        )
    for pts in grouped.values():
        pts.sort(key=lambda p: p["date"])
    return grouped


def _trends_payload(
    points_by_kw: dict[str, list[dict[str, Any]]],
    *,
    gprop: str,
    from_cache: bool,
    cache_origin: str | None,
    fetched_at: str | None,
    expires_at: str | None,
    notes: list[str],
) -> dict[str, Any]:
    series: list[dict[str, Any]] = []
    for spec in _trend_specs():
        pts = points_by_kw.get(spec["keyword"]) or []
        latest = pts[-1] if pts else None
        series.append(
            {
                **spec,
                "latest": latest["interest"] if latest else None,
                "latest_date": latest["date"] if latest else None,
                "points": pts,
            }
        )
    return {
        "ok": any(s["points"] for s in series),
        "proxy": True,
        "absolute_volume": False,
        "disclaimer": TRENDS_DISCLAIMER,
        "gprop": gprop,
        "timeframe": TRENDS_TIMEFRAME,
        "geo": TRENDS_GEO or "worldwide",
        "from_cache": from_cache,
        "cache_origin": cache_origin,
        "fetched_at": fetched_at,
        "expires_at": expires_at,
        "notes": notes,
        "series": series,
        "error_message": None,
    }


def _trends_cache_path() -> Path:
    return TRENDS_CACHE_DIR / "proxy.json"


def _read_trends_cache_db() -> dict[str, Any] | None:
    try:
        from . import db as loop_db
    except Exception:  # noqa: BLE001
        return None
    if not loop_db.configured():
        return None
    keywords = [s["keyword"] for s in _trend_specs()]
    for gprop in (TRENDS_GPROP, ""):
        rows = loop_db.get_google_trends_proxy(
            keywords=keywords,
            gprop=gprop,
            geo=TRENDS_GEO,
            timeframe=TRENDS_TIMEFRAME,
        )
        if not rows:
            continue
        fetched = rows[0].get("fetched_at")
        expires = rows[0].get("expires_at")
        fetched_s = fetched.isoformat() if hasattr(fetched, "isoformat") else None
        expires_s = expires.isoformat() if hasattr(expires, "isoformat") else None
        return _trends_payload(
            _points_by_keyword(rows),
            gprop=gprop or "web",
            from_cache=True,
            cache_origin="db",
            fetched_at=fetched_s,
            expires_at=expires_s,
            notes=["Google-Trends-Proxy aus Postgres — kein neuer Abruf."],
        )
    return None


def _read_trends_cache_file() -> dict[str, Any] | None:
    path = _trends_cache_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    expires_at = _parse_iso(data.get("expires_at"))
    if expires_at is None or datetime.now(timezone.utc) > expires_at:
        return None
    series = data.get("series")
    if not isinstance(series, list):
        return None
    points: dict[str, list[dict[str, Any]]] = {}
    for row in series:
        if not isinstance(row, dict):
            continue
        pts = row.get("points") or []
        if isinstance(pts, list) and pts:
            points[str(row.get("keyword"))] = pts
    expected = {s["keyword"] for s in _trend_specs()}
    if not expected.issubset(points.keys()):
        return None
    return _trends_payload(
        points,
        gprop=str(data.get("gprop") or TRENDS_GPROP),
        from_cache=True,
        cache_origin="file",
        fetched_at=str(data.get("fetched_at") or ""),
        expires_at=expires_at.isoformat(),
        notes=["Google-Trends-Proxy aus Datei-Cache — kein neuer Abruf."],
    )


def _read_trends_cache() -> dict[str, Any] | None:
    hit = _read_trends_cache_db()
    if hit is not None and hit.get("ok"):
        return hit
    return _read_trends_cache_file()


def _write_trends_cache(payload: dict[str, Any]) -> None:
    if not payload.get("ok"):
        return
    now = datetime.now(timezone.utc)
    ttl = _cache_ttl()
    expires_at = now + ttl
    gprop = payload.get("gprop") or TRENDS_GPROP
    gprop_db = "" if gprop == "web" else str(gprop)
    points: list[dict[str, Any]] = []
    for series in payload.get("series") or []:
        keyword = series.get("keyword")
        for pt in series.get("points") or []:
            points.append(
                {
                    "keyword": keyword,
                    "date": str(pt.get("date"))[:10],
                    "interest": int(pt.get("interest") or 0),
                }
            )
    TRENDS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    envelope = {
        "fetched_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "gprop": gprop,
        "timeframe": TRENDS_TIMEFRAME,
        "disclaimer": TRENDS_DISCLAIMER,
        "series": payload.get("series") or [],
    }
    _trends_cache_path().write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    try:
        from . import db as loop_db

        if loop_db.configured():
            loop_db.replace_google_trends_proxy(
                points=points,
                keywords=[s["keyword"] for s in _trend_specs()],
                gprop=gprop_db,
                geo=TRENDS_GEO,
                timeframe=TRENDS_TIMEFRAME,
                fetched_at=now,
                expires_at=expires_at,
            )
    except Exception:  # noqa: BLE001
        pass
    payload["expires_at"] = expires_at.isoformat()
    payload["fetched_at"] = now.isoformat()


def _frame_to_points(df: Any, keywords: list[str]) -> dict[str, list[dict[str, Any]]]:
    if df is None or getattr(df, "empty", True):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for keyword in keywords:
        if keyword not in getattr(df, "columns", []):
            continue
        pts: list[dict[str, Any]] = []
        for ts, val in df[keyword].items():
            try:
                interest = float(val)
            except (TypeError, ValueError):
                continue
            date_s = ts.date().isoformat() if hasattr(ts, "date") else str(ts)[:10]
            pts.append({"date": date_s, "interest": interest})
        if pts:
            out[keyword] = pts
    return out


def _batch_has_signal(points: dict[str, list[dict[str, Any]]]) -> bool:
    return any(p["interest"] > 0 for pts in points.values() for p in pts)


def _fetch_trends_batch(keywords: list[str], gprop: str) -> dict[str, list[dict[str, Any]]]:
    """One pytrends compare (max 5 keywords). retries=0 avoids urllib3 Retry breakage."""
    from pytrends.request import TrendReq

    py = TrendReq(hl="en-US", tz=0, timeout=(10, 30), retries=0, backoff_factor=0)
    py.build_payload(
        keywords,
        timeframe=TRENDS_TIMEFRAME,
        geo=TRENDS_GEO,
        gprop=gprop,
    )
    return _frame_to_points(py.interest_over_time(), keywords)


def _scale_to_anchor(
    extra: dict[str, list[dict[str, Any]]],
    anchor: str,
    reference: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Put a second Trends batch on the same relative scale as the first."""
    ref = {p["date"]: float(p["interest"]) for p in reference}
    src = {p["date"]: float(p["interest"]) for p in extra.get(anchor, [])}
    ratios = [ref[d] / src[d] for d in src if src[d] > 0 and ref.get(d, 0) > 0]
    factor = sum(ratios) / len(ratios) if ratios else 1.0
    scaled: dict[str, list[dict[str, Any]]] = {}
    for keyword, pts in extra.items():
        if keyword == anchor:
            continue
        scaled[keyword] = [
            {"date": p["date"], "interest": float(p["interest"]) * factor} for p in pts
        ]
    return scaled


def _clamp_interest(
    points: dict[str, list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    peak = max(
        (float(p["interest"]) for pts in points.values() for p in pts),
        default=0.0,
    )
    if peak <= 0:
        peak = 1.0
    out: dict[str, list[dict[str, Any]]] = {}
    for keyword, pts in points.items():
        out[keyword] = [
            {
                "date": p["date"],
                "interest": max(0, min(100, int(round(float(p["interest"]) / peak * 100)))),
            }
            for p in pts
        ]
    return out


def _fetch_trends_live() -> dict[str, Any]:
    """
    Relative Google Trends interest for the three winning niches and the
    overheated keywords. YouTube property when the response has signal.
    """
    specs = _trend_specs()
    keywords = [s["keyword"] for s in specs]
    anchor = keywords[0]
    head = keywords[:5]
    tail = keywords[5:]
    notes = [
        "Google Trends ist ein relativer Proxy (0–100), kein absolutes Suchvolumen."
    ]
    gprop_used = TRENDS_GPROP
    try:
        first = _fetch_trends_batch(head, TRENDS_GPROP)
    except Exception as exc:  # noqa: BLE001
        first = {}
        notes.append(f"YouTube-Filter fehlgeschlagen ({exc}).")
    if not _batch_has_signal(first):
        first = _fetch_trends_batch(head, "")
        gprop_used = "web"
        notes.append("YouTube-Filter ohne Signal — Web-Suche als Proxy verwendet.")
    else:
        notes.append("YouTube-Filter (gprop=youtube).")

    merged = {kw: list(pts) for kw, pts in first.items()}
    if tail:
        second_kws = [anchor, *tail]
        try:
            second = _fetch_trends_batch(second_kws, "" if gprop_used == "web" else TRENDS_GPROP)
        except Exception as exc:  # noqa: BLE001
            second = {}
            notes.append(f"Zweiter Vergleich nicht geladen ({exc}).")
        if _batch_has_signal(second) and anchor in merged:
            merged.update(_scale_to_anchor(second, anchor, merged[anchor]))
        elif _batch_has_signal(second):
            for kw, pts in second.items():
                if kw != anchor:
                    merged[kw] = pts
    merged = _clamp_interest(merged)
    return _trends_payload(
        merged,
        gprop=gprop_used,
        from_cache=False,
        cache_origin=None,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        expires_at=None,
        notes=notes,
    )


def fetch_google_trends_proxy(*, force_refresh: bool = False) -> dict[str, Any]:
    """
    Relative Trends proxy (0–100) for Rain+Fireplace, Cozy Jazz, Fantasy Worlds,
    and overheated terms white noise / rain sounds / relaxing jazz.
    Cached 7 days in Postgres (google_trends_proxy) and cache/google_trends/proxy.json.
    """
    if not force_refresh:
        cached = _read_trends_cache()
        if cached is not None:
            return cached
    try:
        payload = _fetch_trends_live()
    except Exception as exc:  # noqa: BLE001
        return _trends_failure(str(exc))
    if payload.get("ok"):
        _write_trends_cache(payload)
        payload["from_cache"] = False
    elif not payload.get("error_message"):
        payload["error_message"] = "Google Trends lieferte keine Werte."
        payload["ok"] = False
    return payload


VOLUME_RANK_DISCLAIMER = (
    "Eigenes Ranking aus Cache-Daten, kein echtes Suchvolumen. "
    "Score = (Summe Aufrufe ÷ Anzahl Treffer) × mittleres Videoalter in Tagen "
    "— hohe Aufrufe, wenige Treffer, ältere Videos → höher; dann 0–100 relativ."
)
COMPETITION_DISCLAIMER = (
    "Konkurrenz-Score aus Cache-Daten, kein Live-API-Wert. "
    "Gini der Aufrufe, Kanal-/Videoanzahl und Anteil Treffer mit ≥100k Aufrufen "
    "(Proxy für große Kanäle — Abo-Zahlen liegen im Cache nicht vor). "
    "Hohe Konzentration auf wenige starke Treffer = hohe Konkurrenz."
)
# Views threshold as stand-in for „Kanal >100k Abos“ without channels.list.
_LARGE_CHANNEL_VIEWS_PROXY = 100_000


def _gini_coefficient(values: list[float]) -> float:
    """Gini 0–1 for non-negative values (0 = equal, 1 = max concentration)."""
    cleaned = [float(v) for v in values if v is not None and float(v) >= 0]
    n = len(cleaned)
    if n == 0:
        return 0.0
    if n == 1:
        return 0.0
    ordered = sorted(cleaned)
    total = sum(ordered)
    if total <= 0:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(ordered))
    return max(0.0, min(1.0, (2.0 * weighted) / (n * total) - (n + 1) / n))


def _competition_label(score_0_100: int) -> str:
    if score_0_100 >= 70:
        return "hoch"
    if score_0_100 >= 40:
        return "mittel"
    return "niedrig"


def _score_items_competition(items: list[Any]) -> dict[str, Any] | None:
    """
    Competition 0–100 from cached search rows only (no subscriber API).
    High view-Gini + many ≥100k-view hits + few unique channels → high score.
    """
    if not items:
        return None
    views_list: list[int] = []
    channels: list[str] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        ch = str(raw.get("channel") or "").strip()
        if ch:
            channels.append(ch.casefold())
        try:
            views = int(raw["views"]) if raw.get("views") is not None else None
        except (TypeError, ValueError, KeyError):
            views = None
        if views is not None and views >= 0:
            views_list.append(views)
    n_videos = len(items)
    if n_videos == 0 or not views_list:
        return None
    n_channels = len(set(channels)) if channels else 1
    gini = _gini_coefficient([float(v) for v in views_list])
    large_hits = sum(1 for v in views_list if v >= _LARGE_CHANNEL_VIEWS_PROXY)
    large_share = large_hits / float(n_videos)
    channel_conc = 1.0 - (float(n_channels) / float(n_videos))
    video_pressure = min(1.0, float(n_videos) / 8.0)
    raw = 100.0 * (
        0.40 * gini
        + 0.35 * large_share
        + 0.15 * max(0.0, channel_conc)
        + 0.10 * video_pressure
    )
    score_0_100 = max(0, min(100, int(round(raw))))
    return {
        "competition_0_100": score_0_100,
        "competition_label": _competition_label(score_0_100),
        "competition_gini": round(gini, 4),
        "competition_channel_count": int(n_channels),
        "competition_video_count": int(n_videos),
        "competition_large_share": round(large_share, 4),
    }


def _score_items_volume_rank(items: list[Any]) -> dict[str, Any] | None:
    """
    Relative volume signal from cached search rows only.
    (sum_views / n_results) * avg_age_days — evergreen + thin SERP boost.
    """
    if not items:
        return None
    now = datetime.now(timezone.utc)
    views_list: list[int] = []
    ages: list[float] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        views_raw = raw.get("views")
        try:
            views = int(views_raw) if views_raw is not None else None
        except (TypeError, ValueError):
            views = None
        if views is None or views < 0:
            continue
        views_list.append(views)
        uploaded = _parse_iso(raw.get("uploaded"))
        if uploaded is not None:
            ages.append(max((now - uploaded).total_seconds() / 86400.0, 1.0))
    if not views_list:
        return None
    n_results = max(len(items), 1)
    views_sum = int(sum(views_list))
    avg_age_days = float(sum(ages) / len(ages)) if ages else 30.0
    # Few results inflate avg views; older videos boost evergreen demand signal.
    score_raw = (views_sum / float(n_results)) * avg_age_days
    return {
        "views_sum": views_sum,
        "result_count": int(n_results),
        "avg_age_days": round(avg_age_days, 2),
        "score_raw": float(score_raw),
    }


def _lookup_topics_for_volume_keyword(spec: dict[str, Any]) -> list[str]:
    """Candidate cache keys for a niche/overheated keyword (exact + niche topics)."""
    from .niches import NICHE_CATALOG

    out: list[str] = []
    keyword = str(spec.get("keyword") or "").strip()
    if keyword:
        out.append(keyword)
    niche_id = spec.get("niche_id")
    if niche_id:
        for niche in NICHE_CATALOG:
            if niche.get("id") != niche_id:
                continue
            for cand in (
                niche.get("default_topic"),
                *(niche.get("keywords") or []),
            ):
                s = str(cand or "").strip()
                if s and s not in out:
                    out.append(s)
            break
    return out


def _fresh_cache_bundle(topic: str) -> dict[str, Any] | None:
    """Return items + meta from an existing fresh YouTube research cache (no API)."""
    topic_s = (topic or "").strip()
    if not topic_s:
        return None
    cached = _read_youtube_cache(topic_s)
    if cached is None:
        return None
    items = cached.get("items") or []
    if not items:
        return None
    return {
        "topic": topic_s,
        "query": str(cached.get("query") or topic_s),
        "items": items,
        "cached_at": cached.get("cached_at"),
        "expires_at": cached.get("cache_expires_at"),
    }


def compute_volume_ranking_from_cache(
    *,
    current_topic: str | None = None,
    current_items: list[Any] | None = None,
) -> dict[str, Any]:
    """
    Build per-keyword ranking only from fresh youtube research cache / in-hand items.
    Never calls the YouTube Data API.
    """
    specs = _trend_specs()
    scored: list[dict[str, Any]] = []
    notes: list[str] = [
        "Ranking nur aus vorhandenem YouTube-Suchcache — kein zusätzlicher API-Aufruf."
    ]

    current_s = (current_topic or "").strip()
    for spec in specs:
        bundle: dict[str, Any] | None = None
        # Prefer in-hand items when this keyword maps to the current research topic.
        for cand in _lookup_topics_for_volume_keyword(spec):
            if (
                current_s
                and current_items
                and cand.strip().lower() == current_s.lower()
            ):
                bundle = {
                    "topic": current_s,
                    "query": current_s,
                    "items": current_items,
                    "cached_at": None,
                    "expires_at": None,
                }
                break
            bundle = _fresh_cache_bundle(cand)
            if bundle is not None:
                break
        if bundle is None and current_s and current_items:
            # Soft match: current topic contains the keyword / niche label
            needle = str(spec.get("keyword") or "").casefold()
            label = str(spec.get("label") or "").casefold()
            cur_l = current_s.casefold()
            if (needle and needle in cur_l) or (label and label in cur_l):
                bundle = {
                    "topic": current_s,
                    "query": current_s,
                    "items": current_items,
                    "cached_at": None,
                    "expires_at": None,
                }
        if bundle is None:
            scored.append(
                {
                    **spec,
                    "score_0_100": None,
                    "score_raw": None,
                    "views_sum": None,
                    "result_count": None,
                    "avg_age_days": None,
                    "source_topic": None,
                    "available": False,
                }
            )
            continue
        item_rows = list(bundle["items"])
        metrics = _score_items_volume_rank(item_rows)
        competition = _score_items_competition(item_rows)
        if metrics is None:
            scored.append(
                {
                    **spec,
                    "score_0_100": None,
                    "score_raw": None,
                    "views_sum": None,
                    "result_count": None,
                    "avg_age_days": None,
                    "source_topic": bundle.get("topic"),
                    "available": False,
                    **(competition or {}),
                }
            )
            continue
        scored.append(
            {
                **spec,
                **metrics,
                **(competition or {}),
                "source_topic": bundle.get("topic"),
                "source_query": bundle.get("query"),
                "cache_fetched_at": bundle.get("cached_at"),
                "available": True,
            }
        )

    # Also rank the current research query itself when it has cache/in-hand items
    # and is not already represented as a niche keyword row.
    if current_s and current_items:
        already = {
            str(r.get("source_topic") or "").casefold()
            for r in scored
            if r.get("available")
        }
        if current_s.casefold() not in already:
            metrics = _score_items_volume_rank(list(current_items))
            competition = _score_items_competition(list(current_items))
            if metrics is not None:
                scored.append(
                    {
                        "keyword": current_s,
                        "role": "current",
                        "niche_id": None,
                        "label": current_s,
                        "snapshot": None,
                        **metrics,
                        **(competition or {}),
                        "source_topic": current_s,
                        "source_query": current_s,
                        "cache_fetched_at": None,
                        "available": True,
                    }
                )

    peak = max(
        (float(r["score_raw"]) for r in scored if r.get("available") and r.get("score_raw")),
        default=0.0,
    )
    if peak <= 0:
        peak = 1.0
    now = datetime.now(timezone.utc)
    expires_at = now + _cache_ttl()
    series: list[dict[str, Any]] = []
    for row in scored:
        if row.get("available") and row.get("score_raw") is not None:
            score_100 = max(
                0, min(100, int(round(float(row["score_raw"]) / peak * 100)))
            )
            row = {**row, "score_0_100": score_100}
            try:
                from . import db as loop_db

                if loop_db.configured():
                    cache_fetched = _parse_iso(row.get("cache_fetched_at"))
                    loop_db.upsert_youtube_volume_rank(
                        keyword=str(row["keyword"]),
                        score_raw=float(row["score_raw"]),
                        score_0_100=score_100,
                        views_sum=int(row["views_sum"] or 0),
                        result_count=int(row["result_count"] or 0),
                        avg_age_days=float(row["avg_age_days"] or 0),
                        source_topic=str(row.get("source_topic") or ""),
                        source_query=str(row.get("source_query") or ""),
                        cache_fetched_at=cache_fetched,
                        expires_at=expires_at,
                        competition_0_100=(
                            int(row["competition_0_100"])
                            if row.get("competition_0_100") is not None
                            else None
                        ),
                        competition_label=row.get("competition_label"),
                        competition_gini=(
                            float(row["competition_gini"])
                            if row.get("competition_gini") is not None
                            else None
                        ),
                        competition_channel_count=(
                            int(row["competition_channel_count"])
                            if row.get("competition_channel_count") is not None
                            else None
                        ),
                        competition_video_count=(
                            int(row["competition_video_count"])
                            if row.get("competition_video_count") is not None
                            else None
                        ),
                        competition_large_share=(
                            float(row["competition_large_share"])
                            if row.get("competition_large_share") is not None
                            else None
                        ),
                    )
            except Exception:  # noqa: BLE001
                pass
        series.append(row)

    available_n = sum(1 for r in series if r.get("available"))
    if available_n == 0:
        notes.append(
            "Kein frischer YouTube-Suchcache für die Ranking-Keywords — "
            "Ranking übersprungen (kein API-Aufruf)."
        )
    competition_series = [
        {
            "keyword": r.get("keyword"),
            "role": r.get("role"),
            "label": r.get("label"),
            "competition_0_100": r.get("competition_0_100"),
            "competition_label": r.get("competition_label"),
            "competition_gini": r.get("competition_gini"),
            "competition_channel_count": r.get("competition_channel_count"),
            "competition_video_count": r.get("competition_video_count"),
            "competition_large_share": r.get("competition_large_share"),
            "available": bool(
                r.get("available") and r.get("competition_0_100") is not None
            ),
        }
        for r in series
    ]
    recommendation = _pick_niche_recommendation(series)
    if recommendation:
        for i, row in enumerate(series):
            if row.get("keyword") == recommendation.get("keyword"):
                series[i] = {**row, "recommended": True}
                break
        for i, row in enumerate(competition_series):
            if row.get("keyword") == recommendation.get("keyword"):
                competition_series[i] = {**row, "recommended": True}
                break
        notes.append(
            f"Empfehlung: {recommendation.get('label')} "
            f"(Volumen {recommendation.get('score_0_100')}, "
            f"Konkurrenz {recommendation.get('competition_0_100')})."
        )
    return {
        "ok": available_n > 0,
        "proxy": True,
        "absolute_volume": False,
        "disclaimer": VOLUME_RANK_DISCLAIMER,
        "formula": "(sum_views / n_results) * avg_age_days → 0–100 relativ",
        "competition_disclaimer": COMPETITION_DISCLAIMER,
        "computed_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "notes": notes,
        "series": series,
        "competition_series": competition_series,
        "recommendation": recommendation,
    }


def _pick_niche_recommendation(series: list[dict[str, Any]]) -> dict[str, Any] | None:
    """
    Top niche when volume_rank > 50 and competition < 40.
    Among winners only; highest volume, then lowest competition.
    """
    candidates: list[dict[str, Any]] = []
    for row in series:
        if row.get("role") != "winner":
            continue
        if not row.get("available"):
            continue
        vol = row.get("score_0_100")
        comp = row.get("competition_0_100")
        if vol is None or comp is None:
            continue
        try:
            vol_i = int(vol)
            comp_i = int(comp)
        except (TypeError, ValueError):
            continue
        if vol_i > 50 and comp_i < 40:
            candidates.append(row)
    if not candidates:
        return None
    candidates.sort(
        key=lambda r: (-int(r["score_0_100"]), int(r["competition_0_100"]))
    )
    top = candidates[0]
    return {
        "keyword": top.get("keyword"),
        "label": top.get("label") or top.get("keyword"),
        "niche_id": top.get("niche_id"),
        "score_0_100": int(top["score_0_100"]),
        "competition_0_100": int(top["competition_0_100"]),
        "competition_label": top.get("competition_label"),
        "rule": "volume_rank > 50 und competition < 40",
        "text": f"Empfehlung: {top.get('label') or top.get('keyword')}",
    }


def _with_trends(result: dict[str, Any]) -> dict[str, Any]:
    out = dict(result)
    try:
        out["trends_proxy"] = fetch_google_trends_proxy()
    except Exception as exc:  # noqa: BLE001
        out["trends_proxy"] = _trends_failure(str(exc))
    try:
        items = out.get("items") if isinstance(out.get("items"), list) else None
        # Prefer scoring from in-hand research rows when they came from cache
        # or were just written to cache (no extra YouTube call).
        use_items = items if items else None
        if use_items and not out.get("from_cache") and out.get("source") == "youtube_html_scrape":
            # HTML scrape often has no views — ranking needs view counts from Data API cache.
            if not any(
                isinstance(it, dict) and it.get("views") is not None for it in use_items
            ):
                use_items = None
        volume_rank = compute_volume_ranking_from_cache(
            current_topic=str(out.get("query") or ""),
            current_items=use_items,
        )
        out["volume_rank"] = volume_rank
        out["competition_score"] = {
            "ok": any(r.get("available") for r in (volume_rank.get("competition_series") or [])),
            "proxy": True,
            "disclaimer": COMPETITION_DISCLAIMER,
            "series": volume_rank.get("competition_series") or [],
            "notes": [
                "Nur Cache-Daten — kein channels.list / kein zusätzlicher API-Aufruf."
            ],
        }
        out["niche_recommendation"] = volume_rank.get("recommendation")
    except Exception as exc:  # noqa: BLE001
        out["volume_rank"] = {
            "ok": False,
            "proxy": True,
            "absolute_volume": False,
            "disclaimer": VOLUME_RANK_DISCLAIMER,
            "error_message": str(exc),
            "notes": [str(exc)],
            "series": [],
            "competition_series": [],
            "recommendation": None,
        }
        out["competition_score"] = {
            "ok": False,
            "proxy": True,
            "disclaimer": COMPETITION_DISCLAIMER,
            "error_message": str(exc),
            "series": [],
        }
        out["niche_recommendation"] = None
    return out


def build_research_summary(result: dict[str, Any]) -> dict[str, Any]:
    """Compact creator-facing summary for pre-run topic decision."""
    items = [i for i in (result.get("items") or []) if isinstance(i, dict)]
    query = str(result.get("query") or "").strip()
    views: list[int] = []
    for row in items:
        try:
            if row.get("views") is not None:
                views.append(int(row["views"]))
        except (TypeError, ValueError):
            continue

    avg_views = int(round(sum(views) / len(views))) if views else None
    median_views: int | None = None
    if views:
        ordered = sorted(views)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            median_views = ordered[mid]
        else:
            median_views = int(round((ordered[mid - 1] + ordered[mid]) / 2))

    def _upload_key(row: dict[str, Any]) -> str:
        return str(row.get("uploaded") or "")

    newest = sorted(items, key=_upload_key, reverse=True)[:5]
    newest_uploads = [
        {
            "title": row.get("title"),
            "channel": row.get("channel"),
            "uploaded": row.get("uploaded"),
            "views": row.get("views"),
            "video_id": row.get("video_id"),
        }
        for row in newest
    ]

    competition = _score_items_competition(items) or {}
    trend_interest: int | None = None
    trend_keyword: str | None = None
    trends = result.get("trends_proxy") if isinstance(result.get("trends_proxy"), dict) else {}
    q_low = query.casefold()
    for series in trends.get("series") or []:
        if not isinstance(series, dict):
            continue
        kw = str(series.get("keyword") or "").strip()
        label = str(series.get("label") or "").strip()
        if not kw:
            continue
        if (
            kw.casefold() == q_low
            or (label and label.casefold() in q_low)
            or (kw.casefold() in q_low)
            or (q_low and q_low in kw.casefold())
        ):
            latest = series.get("latest")
            try:
                trend_interest = int(latest) if latest is not None else None
            except (TypeError, ValueError):
                trend_interest = None
            trend_keyword = kw
            break

    missing: list[str] = []
    err_msg = str(result.get("error_message") or "").strip()
    if err_msg:
        missing.append(err_msg)
    if not _youtube_api_key():
        missing.append(
            "YOUTUBE_API_KEY fehlt — HTML-Fallback ohne zuverlässige View-Zahlen"
        )
    if not views and items:
        missing.append("Keine View-Zahlen in den Treffern")
    if not items and not err_msg:
        missing.append("Keine YouTube-Treffer für dieses Keyword")
    if not trends.get("ok"):
        missing.append(
            "Google Trends (kostenlos via pytrends) nicht verfügbar — "
            "kein Suchvolumen-/Trendindikator"
            + (
                f": {trends.get('error_message')}"
                if trends.get("error_message")
                else ""
            )
        )
    elif trend_interest is None:
        missing.append(
            "Kein Trend-Match für dieses Keyword im Free-Trends-Set "
            "(nur relative Nischen-Keywords, kein absolutes Suchvolumen)"
        )

    return {
        "keyword": query,
        "video_count": len(items),
        "videos_with_views": len(views),
        "avg_views": avg_views,
        "median_views": median_views,
        "newest_uploads": newest_uploads,
        "competition_0_100": competition.get("competition_0_100"),
        "competition_label": competition.get("competition_label"),
        "competition_channel_count": competition.get("competition_channel_count"),
        "trend_interest_0_100": trend_interest,
        "trend_keyword": trend_keyword,
        "trend_source": "google_trends_pytrends" if trends.get("ok") else None,
        "absolute_volume": False,
        "live": not bool(result.get("from_cache")),
        "from_cache": bool(result.get("from_cache")),
        "source": result.get("source"),
        "source_label": result.get("source_label"),
        "ok": bool(result.get("ok")) and len(items) > 0,
        "missing": missing,
        "fetched_at": result.get("fetched_at"),
    }


_RESEARCH_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "your",
        "this",
        "that",
        "und",
        "oder",
        "mit",
        "für",
        "fuer",
        "zum",
        "zur",
        "von",
        "bei",
        "ohne",
        "eine",
        "einer",
        "einem",
        "video",
        "videos",
        "music",
        "hours",
        "hour",
        "min",
        "mins",
        "minutes",
        "stunde",
        "stunden",
        "loop",
        "official",
        "hd",
        "4k",
        "1080p",
    }
)


def extract_research_prompt_signals(
    research: dict[str, Any] | None,
    *,
    max_keywords: int = 10,
    max_titles: int = 5,
) -> dict[str, Any]:
    """
    Turn YouTube research items into prompt/meta steering signals.

    Returns keywords, title phrases, competition label — empty-safe when
    research was skipped or had no hits.
    """
    payload = research if isinstance(research, dict) else {}
    if payload.get("skipped") and not (payload.get("items") or []):
        return {
            "ok": False,
            "keywords": [],
            "title_phrases": [],
            "top_titles": [],
            "competition_label": None,
            "competition_0_100": None,
            "query": str(payload.get("query") or "").strip(),
            "seedance_hint": "",
            "meta_keywords": [],
        }

    items = [i for i in (payload.get("items") or []) if isinstance(i, dict)]
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    if not summary and items:
        summary = build_research_summary(payload)

    def _view_key(row: dict[str, Any]) -> int:
        try:
            return int(row.get("views") or 0)
        except (TypeError, ValueError):
            return 0

    ranked = sorted(items, key=_view_key, reverse=True)
    top_titles: list[str] = []
    for row in ranked:
        title = re.sub(r"\s+", " ", str(row.get("title") or "").strip())
        if title and title not in top_titles:
            top_titles.append(title)
        if len(top_titles) >= max_titles:
            break

    token_counts: dict[str, int] = {}
    for title in top_titles:
        for tok in re.findall(r"[A-Za-zÄÖÜäöüß0-9]{3,}", title):
            low = tok.casefold()
            if low in _RESEARCH_STOPWORDS or low.isdigit():
                continue
            token_counts[low] = token_counts.get(low, 0) + 1

    # Prefer tokens that appear in multiple winning titles
    ranked_tokens = sorted(
        token_counts.items(), key=lambda kv: (kv[1], len(kv[0])), reverse=True
    )
    keywords: list[str] = []
    for low, _n in ranked_tokens:
        # Keep original casing from first matching title token when possible
        display = low
        for title in top_titles:
            for tok in re.findall(r"[A-Za-zÄÖÜäöüß0-9]{3,}", title):
                if tok.casefold() == low:
                    display = tok
                    break
            if display != low:
                break
        keywords.append(display)
        if len(keywords) >= max_keywords:
            break

    query = str(payload.get("query") or summary.get("keyword") or "").strip()
    if query and not any(query.casefold() == k.casefold() for k in keywords):
        keywords.insert(0, query)
        keywords = keywords[:max_keywords]

    # Short title phrases (first clause) for Seedance atmosphere hints
    title_phrases: list[str] = []
    for title in top_titles:
        clause = re.split(r"[|\-–—:]", title, maxsplit=1)[0].strip()
        clause = re.sub(r"\s+", " ", clause)
        if 3 <= len(clause) <= 48 and clause not in title_phrases:
            title_phrases.append(clause)
        if len(title_phrases) >= 4:
            break

    competition_label = summary.get("competition_label")
    competition_0_100 = summary.get("competition_0_100")
    parts: list[str] = []
    if keywords:
        parts.append("Keywords: " + ", ".join(keywords[:8]))
    if title_phrases:
        parts.append("erfolgreiche Titel-Begriffe: " + "; ".join(title_phrases[:3]))
    if competition_label:
        parts.append(f"Wettbewerb: {competition_label}")
    seedance_hint = ". ".join(parts)
    if seedance_hint and not seedance_hint.endswith("."):
        seedance_hint += "."

    return {
        "ok": bool(items),
        "keywords": keywords,
        "title_phrases": title_phrases,
        "top_titles": top_titles,
        "competition_label": competition_label,
        "competition_0_100": competition_0_100,
        "query": query,
        "seedance_hint": seedance_hint,
        "meta_keywords": keywords[:12],
    }


def research_topic(
    topic: str,
    out_dir: Path,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """
    YouTube research for step 2 / pre-run preview.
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

    # 24h-Cache: Treffer → keine neue API-Anfrage (force umgeht nur bei frischem Pull).
    if topic_s and not force_refresh:
        cached = _read_youtube_cache(topic_s)
        if cached is not None:
            _set_yt_status(
                ok=True,
                message=f"YouTube-Cache-Treffer — {len(cached.get('items') or [])} Videos",
            )
            cached = _with_trends(cached)
            cached["summary"] = build_research_summary(cached)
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
        elif force_refresh and topic_s and not (result.get("items") or []):
            # API leer/Quota ohne HTML-Items → letzten Cache nutzen
            cached = _read_youtube_cache(topic_s)
            if cached and (cached.get("items") or []):
                notes = list(cached.get("notes") or [])
                err = result.get("error_message") or result.get("api_error_message")
                if err:
                    notes.insert(
                        0,
                        f"Live-Abruf fehlgeschlagen ({err}) — Cache (≤24h) genutzt.",
                    )
                cached = dict(cached)
                cached["notes"] = notes
                if err:
                    cached["error_message"] = err
                cached["from_cache"] = True
                result = cached
    else:
        result = _research_via_html(topic_s)
        result["from_cache"] = False
        result["cache_origin"] = None
        if result.get("ok") and (result.get("items") or []):
            _write_youtube_cache(topic_s, result)
        _set_yt_status(
            ok=None,
            message="Kein API-Key — HTML-Scrape oder Recherche übersprungen",
        )

    result = _with_trends(result)
    result["summary"] = build_research_summary(result)
    (out_dir / "research.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result


def research_preview(
    topic: str,
    *,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """
    Live pre-run research without creating a run.
    Default force_refresh=True so creators see fresh YouTube data, not snapshots.
    If live pull fails (e.g. quota) and a fresh cache exists, return that cache
    clearly marked as non-live — never a silent snapshot.
    """
    out_dir = project_root() / "cache" / "research_preview"
    topic_s = (topic or "").strip()
    result = research_topic(
        topic_s, out_dir, force_refresh=bool(force_refresh)
    )
    live_error = result.get("error_message")
    used_cache_fallback = False
    if force_refresh and not (result.get("items") or []) and topic_s:
        cached = _read_youtube_cache(topic_s)
        if cached and (cached.get("items") or []):
            cached = _with_trends(cached)
            cached["summary"] = build_research_summary(cached)
            notes = list(cached.get("notes") or [])
            if live_error:
                notes.insert(
                    0,
                    f"Live-Abruf fehlgeschlagen ({live_error}) — "
                    "zeige letzten Cache, klar als nicht-live markiert.",
                )
            cached["notes"] = notes
            if live_error:
                cached["error_message"] = live_error
            result = cached
            used_cache_fallback = True

    summary = result.get("summary") or build_research_summary(result)
    if used_cache_fallback:
        summary = dict(summary)
        summary["live"] = False
        summary["from_cache"] = True
        miss = list(summary.get("missing") or [])
        if live_error and live_error not in miss:
            miss.insert(0, f"Live fehlgeschlagen: {live_error}")
        summary["missing"] = miss
        result["summary"] = summary

    return {
        "ok": bool(summary.get("ok") or result.get("ok")),
        "topic": topic_s,
        "summary": summary,
        "items": result.get("items") or [],
        "notes": result.get("notes") or [],
        "source": result.get("source"),
        "source_label": result.get("source_label"),
        "from_cache": bool(result.get("from_cache")),
        "fetched_at": result.get("fetched_at"),
        "error_message": result.get("error_message"),
        "live_attempted": bool(force_refresh),
        "cache_fallback": used_cache_fallback,
        "trends_proxy": {
            "ok": (result.get("trends_proxy") or {}).get("ok"),
            "disclaimer": (result.get("trends_proxy") or {}).get("disclaimer"),
            "error_message": (result.get("trends_proxy") or {}).get("error_message"),
            "absolute_volume": False,
        },
        "decision_hint": (
            "Thema nehmen und Run starten, oder anderes Keyword wählen."
        ),
    }
