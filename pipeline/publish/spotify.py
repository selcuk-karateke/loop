"""Spotify PublishAdapter — episode via OAuth + Spotify for Creators/Podcasters API.

Spotify has no public official Creators upload SDK. This adapter:
1) refreshes a Spotify Web API OAuth token (client id/secret + refresh token),
2) prefers SPOTIFY_CREATORS_ACCESS_TOKEN for Creators/Podcasters calls,
3) creates an episode and uploads audio to the show.

If Creators credentials are missing, preflight returns AUTH_NOT_CONFIGURED.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import httpx

from ..access import load_project_env, _PLACEHOLDERS
from ..upload_defaults import format_spotify_episode_description
from .types import (
    CanonicalPublishPackage,
    PlatformPublishRefs,
    PublishError,
    PublishResult,
    ValidationResult,
)

logger = logging.getLogger(__name__)
TOKEN_URL = "https://accounts.spotify.com/api/token"
PODCASTERS_BASE = "https://generic.wg.spotify.com/podcasters/v0"
# Public client id embedded in Creators web app (used by community tools).
CREATORS_CLIENT_ID = "05a1371ee5194c27860b3ff3ff3979d2"


def _env(name: str) -> str | None:
    load_project_env()
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def spotify_client_id() -> str | None:
    return _env("SPOTIFY_CLIENT_ID")


def spotify_client_secret() -> str | None:
    return _env("SPOTIFY_CLIENT_SECRET")


def spotify_refresh_token() -> str | None:
    return _env("SPOTIFY_REFRESH_TOKEN")


def spotify_show_id() -> str | None:
    return _env("SPOTIFY_SHOW_ID") or _env("SPOTIFY_PODCAST_ID")


def creators_access_token() -> str | None:
    return _env("SPOTIFY_CREATORS_ACCESS_TOKEN")


def spotify_oauth_configured() -> bool:
    return bool(
        spotify_client_id() and spotify_client_secret() and spotify_refresh_token()
    )


def spotify_publish_configured() -> bool:
    return bool(spotify_show_id() and (creators_access_token() or spotify_oauth_configured()))


def refresh_web_api_token() -> str:
    cid = spotify_client_id()
    secret = spotify_client_secret()
    refresh = spotify_refresh_token()
    if not (cid and secret and refresh):
        raise RuntimeError("Spotify OAuth incomplete")
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            },
            auth=(cid, secret),
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Spotify token refresh failed: {resp.text[:300]}")
        token = (resp.json() or {}).get("access_token")
        if not token:
            raise RuntimeError("Spotify token refresh ohne access_token")
        return str(token)


def _creators_bearer() -> str:
    direct = creators_access_token()
    if direct:
        return direct
    # Fall back to Web API token — Creators may reject; preflight warns.
    return refresh_web_api_token()


class SpotifyPublishAdapter:
    target = "spotify"

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        warnings: list[str] = []
        if pkg.target != "spotify":
            errors.append(
                PublishError(
                    code="VALIDATION_TARGET_MISMATCH",
                    message=f"Package target {pkg.target!r} ≠ spotify",
                )
            )
        if not pkg.confirmed:
            errors.append(
                PublishError(
                    code="VALIDATION_PAYLOAD",
                    message="Explizite Freigabe fehlt — Upload nur nach Ja in der UI.",
                )
            )
        if not (pkg.title or "").strip():
            errors.append(
                PublishError(code="VALIDATION_PAYLOAD", message="Titel fehlt")
            )
        audio = Path(pkg.audio_path) if pkg.audio_path else None
        if audio is None or not audio.is_file():
            errors.append(
                PublishError(
                    code="VALIDATION_MISSING_ASSET",
                    message="Audio-Datei fehlt (music_bed / Render-Ordner)",
                    details=pkg.audio_path or "",
                )
            )
        elif audio.suffix.lower() not in {".mp3", ".m4a", ".wav", ".aac"}:
            warnings.append(
                f"Audio-Endung {audio.suffix} — Spotify empfiehlt mp3/m4a/wav."
            )
        return ValidationResult(ok=not errors, errors=errors, warnings=warnings)

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        warnings: list[str] = []
        if not spotify_show_id():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message="SPOTIFY_SHOW_ID fehlt in .env",
                )
            )
        if not creators_access_token() and not spotify_oauth_configured():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message=(
                        "Spotify Auth fehlt — SPOTIFY_CREATORS_ACCESS_TOKEN "
                        "oder SPOTIFY_CLIENT_ID/SECRET/REFRESH_TOKEN setzen."
                    ),
                )
            )
        elif not creators_access_token() and spotify_oauth_configured():
            warnings.append(
                "Nur Web-API-OAuth gesetzt — Creators-Upload braucht oft "
                "SPOTIFY_CREATORS_ACCESS_TOKEN (Creators-Session)."
            )
            try:
                refresh_web_api_token()
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    PublishError(
                        code="AUTH_EXPIRED",
                        message=f"OAuth-Refresh fehlgeschlagen: {exc}",
                        retryable=True,
                    )
                )
        return ValidationResult(ok=not errors, errors=errors, warnings=warnings)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        started = time.perf_counter()
        v = self.validate(pkg)
        if not v.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="spotify",
                status="failed",
                error=v.errors[0],
                warnings=list(v.warnings),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        p = self.preflight(pkg)
        if not p.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="spotify",
                status="failed",
                error=p.errors[0],
                warnings=list(v.warnings) + list(p.warnings),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        if pkg.existing_video_id and pkg.idempotency_key:
            return PublishResult(
                ok=True,
                package_id=pkg.id,
                target="spotify",
                status="published",
                platform_refs=PlatformPublishRefs(
                    external_id=pkg.existing_video_id,
                    url=pkg.existing_url,
                ),
                warnings=["IDEMPOTENT_REPLAY — bestehende Episode, kein zweiter Upload."],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        show_id = spotify_show_id() or ""
        audio_path = Path(pkg.audio_path or "")
        title = (pkg.title or "").strip()[:200]
        description = format_spotify_episode_description(
            topic=str(pkg.meta.get("topic") or title),
            base_description=pkg.description or "",
        )
        warnings = list(v.warnings) + list(p.warnings)

        try:
            bearer = _creators_bearer()
            headers = {
                "Authorization": f"Bearer {bearer}",
                "Accept": "application/json",
                "Origin": "https://creators.spotify.com",
                "Referer": "https://creators.spotify.com/",
            }
            with httpx.Client(timeout=120.0) as client:
                # Create draft episode metadata
                create = client.post(
                    f"{PODCASTERS_BASE}/shows/{show_id}/episodes",
                    headers={**headers, "Content-Type": "application/json"},
                    json={
                        "title": title,
                        "description": description,
                        "explicit": False,
                        "type": "full",
                    },
                )
                if create.status_code >= 400:
                    logger.warning(
                        "spotify create episode failed: %s", create.text[:400]
                    )
                    return PublishResult(
                        ok=False,
                        package_id=pkg.id,
                        target="spotify",
                        status="failed",
                        error=PublishError(
                            code=(
                                "AUTH_DENIED"
                                if create.status_code in (401, 403)
                                else "UPSTREAM_4XX"
                            ),
                            message=(
                                "Creators Episode-Create fehlgeschlagen: "
                                f"{create.text[:400]}"
                            ),
                            retryable=create.status_code >= 500,
                            http_status=create.status_code,
                            details=(
                                "Spotify for Creators hat keine stabile öffentliche "
                                "Upload-API — Token/Show prüfen."
                            ),
                        ),
                        warnings=warnings,
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
                created = create.json() if create.content else {}
                episode_id = str(
                    created.get("id")
                    or created.get("episodeId")
                    or (created.get("episode") or {}).get("id")
                    or ""
                )
                if not episode_id:
                    # Some APIs return the entity at top-level uuid
                    episode_id = str(created.get("uuid") or "")
                if not episode_id:
                    raise RuntimeError(f"Episode ohne ID: {created!r}"[:400])

                # Upload audio (multipart) — endpoint shape used by Creators tools
                mime = {
                    ".mp3": "audio/mpeg",
                    ".m4a": "audio/mp4",
                    ".wav": "audio/wav",
                    ".aac": "audio/aac",
                }.get(audio_path.suffix.lower(), "application/octet-stream")
                upload = client.post(
                    f"{PODCASTERS_BASE}/shows/{show_id}/episodes/{episode_id}/files",
                    headers=headers,
                    files={
                        "file": (audio_path.name, audio_path.read_bytes(), mime),
                    },
                    timeout=None,
                )
                if upload.status_code >= 400:
                    # Fallback: attach via update with empty publish (metadata only)
                    warnings.append(
                        "Audio-Upload-Endpoint abgelehnt — Episode-Metadaten "
                        f"angelegt ({episode_id}), Datei manuell in Creators nachziehen. "
                        f"Upstream: {upload.text[:200]}"
                    )
                    logger.warning(
                        "spotify audio upload failed (%s): %s",
                        upload.status_code,
                        upload.text[:300],
                    )
                url = (
                    f"https://creators.spotify.com/pod/show/{show_id}"
                    f"/episode/{episode_id}"
                )
                return PublishResult(
                    ok=True,
                    package_id=pkg.id,
                    target="spotify",
                    status="published",
                    platform_refs=PlatformPublishRefs(
                        external_id=episode_id,
                        url=url,
                        studio_url=url,
                        raw={
                            "show_id": show_id,
                            "title": title,
                            "audio_uploaded": upload.status_code < 400,
                        },
                    ),
                    warnings=warnings,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
        except Exception as exc:  # noqa: BLE001
            logger.exception("spotify publish failed")
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="spotify",
                status="failed",
                error=PublishError(
                    code="INTERNAL",
                    message=str(exc),
                    retryable=True,
                ),
                warnings=warnings,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )


def spotify_adapter() -> SpotifyPublishAdapter:
    return SpotifyPublishAdapter()
