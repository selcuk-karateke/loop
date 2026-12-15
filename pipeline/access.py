"""Access / API-key presence checks (never expose secret values)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .ffmpeg_ops import require_ffmpeg

# Placeholder values from .env templates — not counted as a real key.
_PLACEHOLDERS = frozenset(
    {
        "",
        "dein-key-hier",
        "your-key-here",
        "changeme",
        "replace-me",
        "TODO",
        "xxx",
    }
)


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_project_env(*, override: bool = False) -> Path | None:
    """
    Load repo-root `.env` into os.environ (no values logged).
    Returns the path if the file exists.
    """
    env_path = project_root() / ".env"
    if not env_path.is_file():
        return None
    try:
        from dotenv import load_dotenv
    except ImportError:
        # Minimal fallback without python-dotenv
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if not key:
                continue
            if override or key not in os.environ:
                os.environ[key] = value
        return env_path
    load_dotenv(env_path, override=override)
    return env_path


# Load once on import so CLI/API see keys immediately
load_project_env()


# Env var names the pipeline may read. Values are never returned.
_ACCESS_DEFS: list[dict[str, Any]] = [
    {
        "id": "ffmpeg",
        "name": "FFmpeg",
        "kind": "tool",
        "required": True,
        "required_label": "Pflicht",
        "env": (),
        "detail": "Lokal für Mix, Draft, Seam-Check und Langvideo",
    },
    {
        "id": "higgsfield",
        "name": "Higgsfield MCP",
        "kind": "mcp",
        "required": True,
        "required_label": "Pflicht",
        # Open API Key is NOT required — MCP uses Plan credits via Cursor inbox
        "env": (),
        "detail": (
            "Soul/Seedance über MCP (Plan-Credits). "
            "Open API Key nur mit HIGGSFIELD_ALLOW_HTTP=1 (USD-Wallet)"
        ),
    },
    {
        "id": "youtube_data",
        "name": "YouTube Data API",
        "kind": "api_key",
        "required": False,
        "required_label": "Optional",
        "env": ("YOUTUBE_API_KEY", "YOUTUBE_DATA_API_KEY", "GOOGLE_API_KEY"),
        "detail": "Recherche mit Views; ohne Key nur HTML-Scrape oder Skip",
    },
    {
        "id": "youtube_oauth",
        "name": "YouTube Upload (OAuth)",
        "kind": "oauth",
        "required": False,
        "required_label": "Optional",
        "env": ("YOUTUBE_OAUTH_CLIENT_ID", "YOUTUBE_OAUTH_CLIENT_SECRET"),
        "detail": (
            "videos.insert mit Scope youtube.upload — getrennt vom Recherche-API-Key. "
            "Ohne Client: Publish-Button zeigt Setup-Hinweis."
        ),
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "kind": "api_key",
        "required": False,
        "required_label": "Optional",
        "env": ("OPENROUTER_API_KEY",),
        "detail": "LLM für frische Themen-/Look-Beispiele; ohne Key feste Fallbacks",
    },
    {
        "id": "postgres",
        "name": "Postgres",
        "kind": "database",
        "required": False,
        "required_label": "Optional",
        "env": ("DATABASE_URL",),
        "detail": (
            "Metadaten (Runs, Jobs, Prompts, QC, Upload-Pfade) — "
            "Blobs bleiben im Dateisystem; ohne URL nur Dateien"
        ),
    },
]


def _env_set(names: tuple[str, ...]) -> bool:
    for name in names:
        val = os.environ.get(name)
        if val is None:
            continue
        cleaned = str(val).strip()
        if cleaned and cleaned.lower() not in {p.lower() for p in _PLACEHOLDERS}:
            return True
    return False


def _ffmpeg_ok() -> bool:
    try:
        require_ffmpeg()
        return True
    except Exception:  # noqa: BLE001
        return False


def access_status(*, probe_youtube: bool = False) -> dict[str, Any]:
    """
    Return which pipeline accesses are set — never include secret values.
    Default: no YouTube search.list probe (quota). Pass probe_youtube=True
    only for an intentional live check.
    """
    load_project_env()
    items: list[dict[str, Any]] = []
    for spec in _ACCESS_DEFS:
        if spec["id"] == "ffmpeg":
            present = _ffmpeg_ok()
            env_checked: list[str] = []
        elif spec["id"] == "higgsfield":
            from .higgsfield import configured as hf_configured
            from .higgsfield import http_allowed as hf_http_allowed
            from .higgsfield import transport_order as hf_transport_order

            present = bool(hf_configured())
            env_checked = ["HIGGSFIELD_ALLOW_HTTP", "HIGGSFIELD_API_KEY"]
            detail = (
                f"MCP-first ({','.join(hf_transport_order())})"
                + (
                    " · HTTP opt-in aktiv"
                    if hf_http_allowed()
                    else " · Open API aus (keine API-USD)"
                )
            )
            items.append(
                {
                    "id": spec["id"],
                    "name": spec["name"],
                    "kind": spec["kind"],
                    "required": bool(spec["required"]),
                    "required_label": spec["required_label"],
                    "set": present,
                    "detail": detail,
                    "env_vars": env_checked,
                    "api_ok": True if present else False,
                }
            )
            continue
        else:
            env_checked = list(spec["env"])
            present = _env_set(spec["env"])
        items.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "kind": spec["kind"],
                "required": bool(spec["required"]),
                "required_label": spec["required_label"],
                "set": present,
                "detail": spec["detail"],
                # Only names of env vars we look for — never values
                "env_vars": env_checked,
            }
        )

    youtube_api: dict[str, Any] | None = None
    yt_item = next((i for i in items if i["id"] == "youtube_data"), None)
    if probe_youtube and yt_item and yt_item["set"]:
        # Import lazily to avoid circular import at module load
        from .research import probe_youtube_api

        youtube_api = probe_youtube_api()
        if youtube_api.get("ok") is False:
            yt_item["detail"] = (
                f"Key gesetzt, API-Aufruf fehlgeschlagen "
                f"(HTTP {youtube_api.get('http_status')}: "
                f"{youtube_api.get('error_reason') or youtube_api.get('error_code')})"
            )
            yt_item["api_ok"] = False
            yt_item["api_error"] = youtube_api.get("message")
        elif youtube_api.get("ok") is True:
            yt_item["api_ok"] = True
            yt_item["detail"] = "YouTube Data API v3 erreichbar"
        else:
            yt_item["api_ok"] = None
    elif yt_item:
        yt_item["api_ok"] = None

    postgres_status: dict[str, Any] | None = None
    pg_item = next((i for i in items if i["id"] == "postgres"), None)
    if pg_item and pg_item["set"]:
        from . import db as loop_db

        postgres_status = loop_db.status()
        if postgres_status.get("ok"):
            pg_item["detail"] = "DATABASE_URL erreichbar — Metadaten werden gespiegelt"
            pg_item["api_ok"] = True
        else:
            pg_item["api_ok"] = False
            pg_item["api_error"] = postgres_status.get("error")
            pg_item["detail"] = (
                f"DATABASE_URL gesetzt, Verbindung fehlgeschlagen: "
                f"{postgres_status.get('error')}"
            )
    elif pg_item:
        pg_item["api_ok"] = None

    youtube_oauth: dict[str, Any] | None = None
    yt_oauth_item = next((i for i in items if i["id"] == "youtube_oauth"), None)
    if yt_oauth_item:
        from .youtube_upload import oauth_status as yt_oauth_status

        youtube_oauth = yt_oauth_status()
        if not youtube_oauth.get("configured"):
            yt_oauth_item["set"] = False
            yt_oauth_item["detail"] = (
                "OAuth-Client fehlt (YOUTUBE_OAUTH_CLIENT_ID / "
                "YOUTUBE_OAUTH_CLIENT_SECRET) — Publish zeigt Setup-Hinweis"
            )
        elif youtube_oauth.get("authorized"):
            yt_oauth_item["set"] = True
            yt_oauth_item["detail"] = (
                "OAuth konfiguriert und Google-Konto verbunden "
                f"(Redirect: {youtube_oauth.get('redirect_uri')})"
            )
        else:
            yt_oauth_item["set"] = True
            yt_oauth_item["detail"] = (
                "OAuth-Client gesetzt — noch nicht autorisiert "
                "(in Schritt 7 „Auf YouTube veröffentlichen“)"
            )

    missing = [i for i in items if not i["set"]]
    missing_required = [i for i in missing if i["required"]]
    # Treat configured-but-broken YouTube API as a status warning (still "set")
    warnings = [
        {
            "id": i["id"],
            "name": i["name"],
            "message": i.get("api_error") or i.get("detail"),
        }
        for i in items
        if i.get("api_ok") is False
    ]
    return {
        "items": items,
        "missing": missing,
        "missing_required": missing_required,
        "warnings": warnings,
        "youtube_api": youtube_api,
        "youtube_oauth": youtube_oauth,
        "postgres": postgres_status,
        "all_required_set": len(missing_required) == 0,
        "all_set": len(missing) == 0,
        "env_file": str(project_root() / ".env"),
        "env_file_present": (project_root() / ".env").is_file(),
    }
