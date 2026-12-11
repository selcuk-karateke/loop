"""YouTube OAuth upload (videos.insert) — separate from YOUTUBE_API_KEY research."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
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
    "Google-Verifizierung nötig.\n"
    "7. Custom-Thumbnails: Kanal muss für individuelle Vorschaubilder freigeschaltet "
    "sein (YouTube Studio → Einstellungen / Telefonverifizierung).\n\n"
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

_HINT_LINE_RE = re.compile(
    r"(?im)^.*\b(Hinweis:|Loop veröffentlicht|herunterladen und|"
    r"YouTube Studio|kein automatischer Upload).*$"
)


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
        return {
            "ok": False,
            "error": friendly_google_error(res.status_code, res.text[:400]),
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


def friendly_google_error(status: int, body: str) -> str:
    low = (body or "").lower()
    if status == 403 and "access_denied" in low:
        return (
            "Google 403 access_denied — OAuth-App im Testmodus: "
            "Testnutzer in der Cloud Console hinzufügen "
            "(https://console.cloud.google.com/apis/credentials/consent)."
        )
    if status >= 500:
        return (
            f"Google-Serverfehler HTTP {status} — bitte später erneut versuchen "
            "(Console/OAuth können kurzzeitig 500 liefern). "
            f"Detail: {body[:200]}"
        )
    if "invalid_grant" in low:
        return (
            "Google invalid_grant — Code abgelaufen oder schon benutzt. "
            "Erneut „Mit YouTube verbinden“."
        )
    if "quota" in low or "rateLimitExceeded" in low:
        return (
            "YouTube-Quota erschöpft (Upload-Bucket oder allgemein). "
            "Cloud Console → Quotas prüfen; morgen erneut versuchen."
        )
    return f"Google/YouTube HTTP {status}: {body[:300]}"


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
        raise RuntimeError(friendly_google_error(res.status_code, res.text[:300]))
    payload = res.json()
    access = (payload.get("access_token") or "").strip()
    if not access:
        raise RuntimeError("Token-Refresh ohne access_token")
    expires_in = int(payload.get("expires_in") or 3600)
    tokens["access_token"] = access
    tokens["expires_at"] = time.time() + expires_in - 60
    save_tokens(tokens)
    return access


def _probe_video(path: Path) -> dict[str, Any]:
    """Best-effort ffprobe for width/height/duration."""
    try:
        from .ffmpeg_ops import probe

        info = probe(path)
        width = height = None
        duration = None
        for stream in info.get("streams") or []:
            if stream.get("codec_type") == "video":
                width = int(stream.get("width") or 0) or None
                height = int(stream.get("height") or 0) or None
                break
        fmt = info.get("format") or {}
        try:
            duration = float(fmt.get("duration") or 0) or None
        except (TypeError, ValueError):
            duration = None
        return {"width": width, "height": height, "duration_seconds": duration}
    except Exception:  # noqa: BLE001
        return {"width": None, "height": None, "duration_seconds": None}


def _quality_for_path(path: Path) -> str:
    name = path.name.lower()
    parent = path.parent.name.lower()
    if "full" in name or parent == "full":
        return "full_1080p"
    if "final_loop" in name or "1080" in name:
        return "final_loop_1080p"
    if "draft" in name or "preview" in name:
        return "draft_preview"
    meta = _probe_video(path)
    h = meta.get("height") or 0
    if h >= 1000:
        return "video_1080p"
    if h >= 700:
        return "video_720p"
    return "unknown"


def list_publish_candidates(run_dir: Path) -> list[dict[str, Any]]:
    """Ranked publish candidates — high quality first."""
    ordered: list[Path] = []
    out = run_dir / "out"
    if out.is_dir():
        ordered.extend(sorted(out.glob("full_*.mp4"), reverse=True))
        for name in ("full.mp4", "final_loop_1080p.mp4"):
            p = out / name
            if p.is_file():
                ordered.append(p)
    for rel in (
        "full/full.mp4",
        "preview/final_loop_1080p.mp4",
        "out/draft_30s.mp4",
        "preview/draft_30s.mp4",
        "preview/preview.mp4",
        "out/preview.mp4",
    ):
        p = run_dir / rel
        if p.is_file():
            ordered.append(p)

    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for p in ordered:
        key = str(p.resolve())
        if key in seen or p.stat().st_size <= 0:
            continue
        seen.add(key)
        quality = _quality_for_path(p)
        meta = _probe_video(p)
        rel = str(p.relative_to(run_dir)) if run_dir in p.resolve().parents or p.parent == run_dir else p.name
        try:
            rel = str(p.resolve().relative_to(run_dir.resolve()))
        except ValueError:
            rel = p.name
        rows.append(
            {
                "path": str(p),
                "rel": rel,
                "name": p.name,
                "bytes": p.stat().st_size,
                "quality": quality,
                "acceptable": quality
                in ("full_1080p", "final_loop_1080p", "video_1080p"),
                **meta,
            }
        )
    return rows


def resolve_publish_video(
    run_dir: Path, *, allow_low_quality: bool = False
) -> tuple[Path, dict[str, Any]]:
    """
    Prefer Langvideo / Final-Loop 1080p. Draft/preview only with allow_low_quality.
    Returns (path, candidate_meta).
    """
    candidates = list_publish_candidates(run_dir)
    if not candidates:
        raise FileNotFoundError(
            "Kein Video zum Hochladen — zuerst Final-Loop oder Langvideo erzeugen"
        )
    good = [c for c in candidates if c.get("acceptable")]
    if good:
        chosen = good[0]
        return Path(chosen["path"]), chosen
    if allow_low_quality:
        chosen = candidates[0]
        return Path(chosen["path"]), chosen
    raise FileNotFoundError(
        "Kein 1080p-Video (Langvideo/Final-Loop) gefunden — Draft/Preview "
        "wird standardmäßig nicht hochgeladen (Qualität). "
        "Zuerst Schritt 6 Final-Loop / Langvideo, oder allow_low_quality=true."
    )


def clean_youtube_description(text: str) -> str:
    """Strip Loop-internal download hints from package copy."""
    lines = []
    for line in (text or "").splitlines():
        if _HINT_LINE_RE.search(line):
            continue
        lines.append(line)
    cleaned = "\n".join(lines).strip()
    # Collapse excess blank lines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned[:4900]


def resolve_thumbnail(run_dir: Path) -> Path | None:
    out = run_dir / "out" / "thumbnail.png"
    if out.is_file():
        return out
    for name in ("thumbnail.png", "scene_still.png"):
        p = run_dir / "raw" / name
        if p.is_file():
            return p
    # first thumb variant
    variants = sorted((run_dir / "raw").glob("thumb_variant_*.png"))
    return variants[0] if variants else None


def prepare_thumbnail_for_youtube(src: Path, run_dir: Path) -> Path:
    """
    Ensure JPEG >= ~1280x720 for YouTube custom thumbs when possible.
    Falls back to original PNG if ffmpeg unavailable.
    """
    dest = run_dir / "out" / "youtube_thumbnail.jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-vf",
            "scale=1280:720:force_original_aspect_ratio=decrease,"
            "pad=1280:720:(ow-iw)/2:(oh-ih)/2",
            "-q:v",
            "2",
            str(dest),
        ]
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
        if dest.is_file() and dest.stat().st_size > 0:
            return dest
    except Exception:  # noqa: BLE001
        pass
    return src


def prepare_publish_package(
    run_dir: Path,
    *,
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
    allow_low_quality: bool = False,
    topic: str = "",
    duration_minutes: int | None = None,
) -> dict[str, Any]:
    """UI + publish shared snapshot of what will go to YouTube."""
    from .publish.youtube_metadata import autofix_youtube_metadata

    warnings: list[str] = []
    candidates = list_publish_candidates(run_dir)
    video_path: Path | None = None
    video_meta: dict[str, Any] | None = None
    try:
        video_path, video_meta = resolve_publish_video(
            run_dir, allow_low_quality=allow_low_quality
        )
    except FileNotFoundError as exc:
        warnings.append(str(exc))

    out = run_dir / "out"
    if not title and (out / "title.txt").exists():
        title = (out / "title.txt").read_text(encoding="utf-8").strip()
    if not description and (out / "description.txt").exists():
        description = (out / "description.txt").read_text(encoding="utf-8")
    description = clean_youtube_description(description)
    if tags is None:
        tags = []
        if (out / "tags.txt").exists():
            tags = [
                ln.strip()
                for ln in (out / "tags.txt").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]

    minutes = duration_minutes
    if minutes is None:
        try:
            from .manifest import load_manifest

            minutes = load_manifest(run_dir).duration_minutes
        except Exception:  # noqa: BLE001
            minutes = None
    topic_s = (topic or "").strip()
    if not topic_s:
        try:
            from .manifest import load_manifest

            topic_s = load_manifest(run_dir).topic or ""
        except Exception:  # noqa: BLE001
            topic_s = title or ""

    fixed = autofix_youtube_metadata(
        title=(title or "Loop Video").strip(),
        description=description,
        tags=list(tags or []),
        topic=topic_s,
        duration_minutes=minutes,
    )
    title = str(fixed["title"])
    description = clean_youtube_description(str(fixed["description"]))
    tags = list(fixed["tags"])
    if fixed.get("fixes"):
        warnings.append("Metadata autofix: " + ", ".join(fixed["fixes"]))

    thumb = resolve_thumbnail(run_dir)
    if not thumb:
        warnings.append(
            "Kein Thumbnail gefunden — YouTube zeigt ein Auto-Frame. "
            "Szene/Thumbnail in Schritt 3/7 wählen."
        )

    if video_meta and not video_meta.get("acceptable"):
        warnings.append(
            f"Gewählte Datei ist {video_meta.get('quality')} — für gute Qualität "
            "besser Final-Loop 1080p oder Langvideo nutzen."
        )

    return {
        "title": title[:100],
        "description": description,
        "tags": tags[:15],
        "category_id": "10",
        "privacy_status_default": "private",
        "preroll": "on",
        "midroll": "off",
        "midroll_seconds": 0,
        "ads": {"preroll": "on", "midroll": "off"},
        "title_formula": "versprechen | ohne Midroll | szene | zweck",
        "metadata_fixes": list(fixed.get("fixes") or []),
        "metadata_score": fixed.get("score") or {},
        "video": video_meta,
        "video_rel": video_meta.get("rel") if video_meta else None,
        "candidates": candidates,
        "thumbnail_rel": (
            str(thumb.resolve().relative_to(run_dir.resolve()))
            if thumb
            else None
        ),
        "thumbnail_url": None,  # filled by API with media URL
        "warnings": warnings,
        "oauth": oauth_status(),
    }


def upload_video_file(
    video_path: Path,
    *,
    title: str,
    description: str,
    privacy_status: str = "private",
    tags: list[str] | None = None,
    category_id: str = "10",
    thumbnail_path: Path | None = None,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Resumable videos.insert + optional custom thumbnail."""
    if privacy_status not in ("private", "unlisted", "public"):
        privacy_status = "private"
    access = _refresh_access_token()
    title = (title or "Loop Video").strip()[:100]
    description = clean_youtube_description(description or "")
    # Creator ads intent: Midroll aus, Pre-Roll an (Studio; Data API can't flip ads)
    if "ohne midroll" not in description.casefold():
        description = (
            description.rstrip()
            + "\n\nOhne Midroll — durchgehende Atmosphäre zum Entspannen.\n"
        )
    if "pre-roll an" not in description.casefold() and "preroll" not in description.casefold():
        description = (
            description.rstrip()
            + "\nPre-Roll an (Creator-Einstellung) · Midroll aus.\n"
        )
    if "ohne midroll" not in title.casefold() and len(title) < 85:
        title = f"{title.rstrip()} | Ohne Midroll"[:100]
    from .upload_defaults import youtube_ads_defaults, youtube_status_defaults

    ads = youtube_ads_defaults()
    status_defaults = youtube_status_defaults()
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": str(category_id or "10"),
            "defaultLanguage": "de",
            "defaultAudioLanguage": "de",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": bool(
                status_defaults.get("selfDeclaredMadeForKids", False)
            ),
            "embeddable": bool(status_defaults.get("embeddable", True)),
            "license": str(status_defaults.get("license") or "youtube"),
        },
    }
    if tags:
        body["snippet"]["tags"] = [t.strip() for t in tags if t.strip()][:15]

    headers = {
        "Authorization": f"Bearer {access}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(video_path.stat().st_size),
        "X-Upload-Content-Type": "video/mp4",
    }
    params = {"uploadType": "resumable", "part": "snippet,status"}
    with httpx.Client(timeout=120.0) as client:
        init = client.post(
            UPLOAD_URI,
            params=params,
            headers=headers,
            content=json.dumps(body).encode("utf-8"),
        )
        if init.status_code >= 400:
            raise RuntimeError(friendly_google_error(init.status_code, init.text[:500]))
        upload_url = init.headers.get("location") or init.headers.get("Location")
        if not upload_url:
            raise RuntimeError("Keine Upload-URL (Location) von YouTube")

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
            raise RuntimeError(friendly_google_error(put.status_code, put.text[:500]))
        result = put.json()
        video_id = result.get("id")
        if not video_id:
            raise RuntimeError(f"Upload ohne video id: {put.text[:300]}")

        thumb_ok = None
        thumb_error = None
        thumb_used: str | None = None
        if thumbnail_path and thumbnail_path.is_file():
            try:
                prepared = (
                    prepare_thumbnail_for_youtube(thumbnail_path, run_dir)
                    if run_dir
                    else thumbnail_path
                )
                thumb_used = str(prepared)
                ctype = (
                    "image/jpeg"
                    if prepared.suffix.lower() in (".jpg", ".jpeg")
                    else "image/png"
                )
                # Multipart form is more reliable for thumbnails.set
                thumb = client.post(
                    THUMBNAILS_URI,
                    params={"videoId": video_id},
                    headers={"Authorization": f"Bearer {access}"},
                    files={
                        "media": (
                            prepared.name,
                            prepared.read_bytes(),
                            ctype,
                        )
                    },
                    timeout=120.0,
                )
                if thumb.status_code >= 400:
                    thumb_ok = False
                    thumb_error = friendly_google_error(
                        thumb.status_code, thumb.text[:400]
                    )
                    # Common: channel not verified for custom thumbs
                    if thumb.status_code == 403:
                        thumb_error += (
                            " — Oft: Kanal nicht für individuelle Vorschaubilder "
                            "freigeschaltet (YouTube Studio)."
                        )
                else:
                    thumb_ok = True
            except Exception as exc:  # noqa: BLE001
                thumb_ok = False
                thumb_error = str(exc)

    quality = _quality_for_path(video_path)
    return {
        "ok": True,
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy_status": privacy_status,
        "title": title,
        "description": description,
        "tags": tags or [],
        "category_id": str(category_id or "10"),
        "thumbnail_set": thumb_ok,
        "thumbnail_error": thumb_error,
        "thumbnail_file": thumb_used,
        "file": str(video_path),
        "file_name": video_path.name,
        "quality": quality,
        "bytes": video_path.stat().st_size,
        "ads": ads,
        "preroll": ads["preroll"],
        "midroll": ads["midroll"],
        "midroll_seconds": ads["midroll_seconds"],
    }
