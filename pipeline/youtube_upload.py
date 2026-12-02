"""YouTube OAuth upload (videos.insert) — separate from YOUTUBE_API_KEY research."""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .access import load_project_env, _PLACEHOLDERS, project_root

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
UPLOAD_URI = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAILS_URI = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"

SETUP_HELP = (
    "YouTube-Upload braucht einen OAuth-Client (nicht den Recherche-API-Key).\n\n"
    "1. Google Cloud Console → Projekt → APIs & Services → Library: "
    "„YouTube Data API v3“ aktivieren.\n"
    "2. Credentials → Create Credentials → OAuth client ID → "
    "Application type „Web application“.\n"
    "3. Authorized redirect URI eintragen (Standard lokal):\n"
    "   http://127.0.0.1:4317/api/youtube/oauth/callback\n"
    "4. In der Repo-Root-.env setzen:\n"
    "   YOUTUBE_OAUTH_CLIENT_ID=….apps.googleusercontent.com\n"
    "   YOUTUBE_OAUTH_CLIENT_SECRET=…\n"
    "   # optional: YOUTUBE_OAUTH_REDIRECT_URI=http://127.0.0.1:4317/api/youtube/oauth/callback\n"
    "5. API neu starten, dann „Mit YouTube verbinden“ → Google-Consent.\n"
    "6. OAuth-Zustimmungsbildschirm: Status „In Prüfung / Testing“ → "
    "unter Testnutzer deine Google-Adresse hinzufügen "
    "(sonst Fehler 403 access_denied: „Überprüfung nicht abgeschlossen“).\n"
    "   Für beliebige Nutzer: App veröffentlichen (Production) — oft zusätzliche "
    "Google-Verifizierung nötig.\n\n"
    "Quota (Cloud Console → APIs & Services → Quotas):\n"
    "• search.list (Recherche): eigener Bucket, Default ~100 Calls/Tag — "
    "unabhängig vom Upload.\n"
    "• videos.insert (Upload): eigener Bucket, Default ~100 Uploads/Tag "
    "(1 Unit/Call). Früher ~1600 Units aus dem gemeinsamen Pool — "
    "aktuell getrennt; Limits in der Quota-Seite prüfen.\n"
    "• Scope: https://www.googleapis.com/auth/youtube.upload"
)

# Short-lived CSRF states for OAuth start → callback
_OAUTH_STATES: dict[str, float] = {}


def _clean_env(name: str) -> str | None:
    load_project_env()
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def oauth_client_id() -> str | None:
    return _clean_env("YOUTUBE_OAUTH_CLIENT_ID")


def oauth_client_secret() -> str | None:
    return _clean_env("YOUTUBE_OAUTH_CLIENT_SECRET")


def oauth_redirect_uri() -> str:
    explicit = _clean_env("YOUTUBE_OAUTH_REDIRECT_URI")
    if explicit:
        return explicit
    # Default: Vite UI proxy (:4317) → API (:8787)
    return "http://127.0.0.1:4317/api/youtube/oauth/callback"


def oauth_configured() -> bool:
    return bool(oauth_client_id() and oauth_client_secret())


def _token_path() -> Path:
    path = project_root() / "cache" / "youtube_oauth" / "tokens.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def load_tokens() -> dict[str, Any]:
    path = _token_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_tokens(data: dict[str, Any]) -> None:
    path = _token_path()
    payload = {
        **data,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def clear_tokens() -> None:
    path = _token_path()
    if path.is_file():
        path.unlink()


def has_refresh_token() -> bool:
    return bool((load_tokens().get("refresh_token") or "").strip())


def oauth_status() -> dict[str, Any]:
    configured = oauth_configured()
    tokens = load_tokens()
    authorized = bool((tokens.get("refresh_token") or "").strip())
    return {
        "configured": configured,
        "authorized": authorized,
        "redirect_uri": oauth_redirect_uri(),
        "scope": YOUTUBE_UPLOAD_SCOPE,
        "client_id_set": bool(oauth_client_id()),
        "client_secret_set": bool(oauth_client_secret()),
        "setup_help": SETUP_HELP if not configured else None,
        "channel_hint": tokens.get("channel_hint"),
        "token_expires_at": tokens.get("expires_at"),
    }


def build_auth_url() -> dict[str, Any]:
    if not oauth_configured():
        return {
            "ok": False,
            "auth_url": None,
            "error": "OAuth-Client fehlt",
            "setup_help": SETUP_HELP,
        }
    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = time.time()
    # Drop states older than 30 minutes
    cutoff = time.time() - 1800
    for key, ts in list(_OAUTH_STATES.items()):
        if ts < cutoff:
            _OAUTH_STATES.pop(key, None)
    params = {
        "client_id": oauth_client_id(),
        "redirect_uri": oauth_redirect_uri(),
        "response_type": "code",
        "scope": YOUTUBE_UPLOAD_SCOPE,
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
        "state": state,
    }
    return {
        "ok": True,
        "auth_url": f"{AUTH_URI}?{urlencode(params)}",
        "state": state,
        "redirect_uri": oauth_redirect_uri(),
        "setup_help": None,
    }


def exchange_code(code: str, state: str | None) -> dict[str, Any]:
    if not oauth_configured():
        return {"ok": False, "error": "OAuth-Client fehlt", "setup_help": SETUP_HELP}
    if not state or state not in _OAUTH_STATES:
        return {"ok": False, "error": "Ungültiger oder abgelaufener OAuth-State"}
    _OAUTH_STATES.pop(state, None)

    data = {
        "code": code,
        "client_id": oauth_client_id(),
        "client_secret": oauth_client_secret(),
        "redirect_uri": oauth_redirect_uri(),
        "grant_type": "authorization_code",
    }
    with httpx.Client(timeout=45.0) as client:
        res = client.post(TOKEN_URI, data=data)
    if res.status_code >= 400:
        detail = res.text[:400]
        return {
            "ok": False,
            "error": f"Token-Austausch fehlgeschlagen (HTTP {res.status_code}): {detail}",
        }
    payload = res.json()
    refresh = (payload.get("refresh_token") or "").strip()
    access = (payload.get("access_token") or "").strip()
    if not access:
        return {"ok": False, "error": "Kein access_token in der Antwort"}
    existing = load_tokens()
    if not refresh:
        refresh = (existing.get("refresh_token") or "").strip()
    if not refresh:
        return {
            "ok": False,
            "error": (
                "Kein refresh_token — erneut verbinden mit prompt=consent "
                "(oder App-Zugang in Google-Konto widerrufen und neu autorisieren)."
            ),
        }
    expires_in = int(payload.get("expires_in") or 3600)
    save_tokens(
        {
            "refresh_token": refresh,
            "access_token": access,
            "expires_at": time.time() + expires_in - 60,
            "scope": payload.get("scope") or YOUTUBE_UPLOAD_SCOPE,
            "token_type": payload.get("token_type") or "Bearer",
        }
    )
    return {"ok": True, "authorized": True}


def _refresh_access_token() -> str:
    tokens = load_tokens()
    refresh = (tokens.get("refresh_token") or "").strip()
    if not refresh:
        raise RuntimeError("Nicht verbunden — zuerst Google-Konto autorisieren")
    expires_at = float(tokens.get("expires_at") or 0)
    access = (tokens.get("access_token") or "").strip()
    if access and expires_at > time.time():
        return access
    if not oauth_configured():
        raise RuntimeError("OAuth-Client fehlt")
    data = {
        "client_id": oauth_client_id(),
        "client_secret": oauth_client_secret(),
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }
    with httpx.Client(timeout=45.0) as client:
        res = client.post(TOKEN_URI, data=data)
    if res.status_code >= 400:
        raise RuntimeError(
            f"Token-Refresh fehlgeschlagen (HTTP {res.status_code}): {res.text[:300]}"
        )
    payload = res.json()
    access = (payload.get("access_token") or "").strip()
    if not access:
        raise RuntimeError("Token-Refresh ohne access_token")
    expires_in = int(payload.get("expires_in") or 3600)
    tokens["access_token"] = access
    tokens["expires_at"] = time.time() + expires_in - 60
    save_tokens(tokens)
    return access


def resolve_publish_video(run_dir: Path) -> Path:
    """Prefer long-form out/full, then final loop, then draft."""
    out = run_dir / "out"
    candidates: list[Path] = []
    if out.is_dir():
        candidates.extend(sorted(out.glob("full_*.mp4"), reverse=True))
        for name in (
            "full.mp4",
            "final_loop_1080p.mp4",
            "draft_30s.mp4",
            "preview.mp4",
        ):
            p = out / name
            if p.is_file():
                candidates.append(p)
    for rel in (
        "full/full.mp4",
        "preview/final_loop_1080p.mp4",
        "preview/draft_30s.mp4",
        "preview/preview.mp4",
    ):
        p = run_dir / rel
        if p.is_file():
            candidates.append(p)
    # unique preserve order
    seen: set[str] = set()
    for p in candidates:
        key = str(p.resolve())
        if key in seen:
            continue
        seen.add(key)
        if p.stat().st_size > 0:
            return p
    raise FileNotFoundError(
        "Kein Video zum Hochladen — zuerst Draft/Final-Loop/Langvideo erzeugen"
    )


def upload_video_file(
    video_path: Path,
    *,
    title: str,
    description: str,
    privacy_status: str = "private",
    tags: list[str] | None = None,
    category_id: str = "10",
    thumbnail_path: Path | None = None,
) -> dict[str, Any]:
    """
    Resumable videos.insert upload.
    privacy_status: private | unlisted | public
    """
    if privacy_status not in ("private", "unlisted", "public"):
        privacy_status = "private"
    access = _refresh_access_token()
    title = (title or "Loop Video").strip()[:100]
    description = (description or "").strip()[:4900]
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    if tags:
        body["snippet"]["tags"] = [t.strip() for t in tags if t.strip()][:10]

    headers = {
        "Authorization": f"Bearer {access}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(video_path.stat().st_size),
        "X-Upload-Content-Type": "video/mp4",
    }
    params = {
        "uploadType": "resumable",
        "part": "snippet,status",
    }
    with httpx.Client(timeout=120.0) as client:
        init = client.post(
            UPLOAD_URI,
            params=params,
            headers=headers,
            content=json.dumps(body).encode("utf-8"),
        )
        if init.status_code >= 400:
            raise RuntimeError(
                f"Upload-Init fehlgeschlagen (HTTP {init.status_code}): {init.text[:500]}"
            )
        upload_url = init.headers.get("location") or init.headers.get("Location")
        if not upload_url:
            raise RuntimeError("Keine Upload-URL (Location) von YouTube")

        # Stream file in one PUT (fine for typical sleep-video sizes)
        put_headers = {
            "Authorization": f"Bearer {access}",
            "Content-Type": "video/mp4",
            "Content-Length": str(video_path.stat().st_size),
        }
        with video_path.open("rb") as fh:
            put = client.put(
                upload_url,
                headers=put_headers,
                content=fh,
                timeout=None,
            )
        if put.status_code >= 400:
            raise RuntimeError(
                f"Upload fehlgeschlagen (HTTP {put.status_code}): {put.text[:500]}"
            )
        result = put.json()
        video_id = result.get("id")
        if not video_id:
            raise RuntimeError(f"Upload ohne video id: {put.text[:300]}")

        thumb_ok = None
        thumb_error = None
        if thumbnail_path and thumbnail_path.is_file():
            try:
                thumb = client.post(
                    THUMBNAILS_URI,
                    params={"videoId": video_id},
                    headers={
                        "Authorization": f"Bearer {access}",
                        "Content-Type": "image/png"
                        if thumbnail_path.suffix.lower() == ".png"
                        else "image/jpeg",
                    },
                    content=thumbnail_path.read_bytes(),
                    timeout=120.0,
                )
                if thumb.status_code >= 400:
                    thumb_ok = False
                    thumb_error = f"HTTP {thumb.status_code}: {thumb.text[:200]}"
                else:
                    thumb_ok = True
            except Exception as exc:  # noqa: BLE001
                thumb_ok = False
                thumb_error = str(exc)

    return {
        "ok": True,
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy_status": privacy_status,
        "title": title,
        "thumbnail_set": thumb_ok,
        "thumbnail_error": thumb_error,
        "file": str(video_path),
        "bytes": video_path.stat().st_size,
    }
