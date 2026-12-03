"""YouTube PublishAdapter — resumable videos.insert via youtube_upload."""

from __future__ import annotations

import time
from pathlib import Path

from ..upload_defaults import youtube_ads_defaults
from ..youtube_upload import (
    SETUP_HELP,
    friendly_google_error,
    has_refresh_token,
    oauth_configured,
    upload_video_file,
)
from .types import (
    CanonicalPublishPackage,
    PlatformPublishRefs,
    PublishError,
    PublishResult,
    ValidationResult,
)


class YouTubePublishAdapter:
    target = "youtube"

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        warnings: list[str] = []
        if pkg.target != "youtube":
            errors.append(
                PublishError(
                    code="VALIDATION_TARGET_MISMATCH",
                    message=f"Package target {pkg.target!r} ≠ youtube",
                )
            )
        if not pkg.confirmed:
            errors.append(
                PublishError(
                    code="VALIDATION_PAYLOAD",
                    message=(
                        "Explizite Freigabe fehlt — Upload nur nach Ja in der UI."
                    ),
                )
            )
        title = (pkg.title or "").strip()
        if not title:
            errors.append(
                PublishError(
                    code="VALIDATION_PAYLOAD",
                    message="Titel fehlt",
                )
            )
        elif len(title) > 100:
            errors.append(
                PublishError(
                    code="VALIDATION_PAYLOAD",
                    message="Titel länger als 100 Zeichen",
                )
            )
        video = Path(pkg.video_path) if pkg.video_path else None
        if video is None or not video.is_file():
            errors.append(
                PublishError(
                    code="VALIDATION_MISSING_ASSET",
                    message="Video-Datei fehlt oder nicht lesbar",
                    details=pkg.video_path or "",
                )
            )
        if pkg.privacy_status not in ("private", "unlisted", "public"):
            errors.append(
                PublishError(
                    code="YT_INVALID_PRIVACY",
                    message=f"Ungültiger privacyStatus: {pkg.privacy_status!r}",
                )
            )
        quality = (pkg.meta or {}).get("quality")
        _high = {"high", "full_1080p", "final_loop_1080p", "video_1080p"}
        if quality and quality not in _high and not pkg.allow_low_quality:
            errors.append(
                PublishError(
                    code="VALIDATION_QUALITY",
                    message=(
                        f"Qualität {quality!r} — Draft nur mit allowLowQuality."
                    ),
                )
            )
        if pkg.thumbnail_path:
            thumb = Path(pkg.thumbnail_path)
            if not thumb.is_file():
                warnings.append("Thumbnail-Pfad gesetzt, Datei fehlt — Auto-Frame.")
        return ValidationResult(ok=not errors, errors=errors, warnings=warnings)

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        if not oauth_configured():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message="YouTube-OAuth-Client fehlt in .env",
                    details=SETUP_HELP[:240],
                )
            )
        elif not has_refresh_token():
            errors.append(
                PublishError(
                    code="AUTH_NOT_AUTHORIZED",
                    message=(
                        "Kein Refresh-Token — zuerst „Mit YouTube verbinden“."
                    ),
                )
            )
        return ValidationResult(ok=not errors, errors=errors)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        started = time.perf_counter()
        v = self.validate(pkg)
        if not v.ok:
            err = v.errors[0] if v.errors else PublishError(
                code="VALIDATION_PAYLOAD", message="Validation failed"
            )
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="youtube",
                status="failed",
                error=err,
                warnings=list(v.warnings),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        p = self.preflight(pkg)
        if not p.ok:
            err = p.errors[0] if p.errors else PublishError(
                code="AUTH_NOT_AUTHORIZED", message="Preflight failed"
            )
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="youtube",
                status="failed",
                error=err,
                warnings=list(v.warnings) + list(p.warnings),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        # Idempotent replay when same key already published
        if pkg.existing_video_id and pkg.idempotency_key:
            refs = PlatformPublishRefs(
                external_id=pkg.existing_video_id,
                url=pkg.existing_url
                or f"https://www.youtube.com/watch?v={pkg.existing_video_id}",
                studio_url=(
                    f"https://studio.youtube.com/video/{pkg.existing_video_id}/edit"
                ),
            )
            return PublishResult(
                ok=True,
                package_id=pkg.id,
                target="youtube",
                status="published",
                platform_refs=refs,
                warnings=[
                    "IDEMPOTENT_REPLAY — bestehendes Video, kein zweiter Upload."
                ],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        warnings = list(v.warnings)
        ads = youtube_ads_defaults()
        # Stamp Creator ads intent on the package for the next upload
        pkg.meta = {
            **(pkg.meta or {}),
            "ads": ads,
            "preroll": ads["preroll"],
            "midroll": ads["midroll"],
            "midroll_seconds": ads["midroll_seconds"],
        }
        try:
            raw = upload_video_file(
                Path(pkg.video_path),
                title=pkg.title,
                description=pkg.description,
                privacy_status=pkg.privacy_status or "private",
                tags=list(pkg.tags or []),
                category_id=pkg.category_id or "10",
                thumbnail_path=(
                    Path(pkg.thumbnail_path) if pkg.thumbnail_path else None
                ),
                run_dir=(
                    Path(pkg.meta["run_dir"])
                    if pkg.meta.get("run_dir")
                    else None
                ),
            )
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            code = "INTERNAL"
            retryable = True
            http_status = None
            low = msg.casefold()
            if "quota" in low or "rate limit" in low:
                code = "QUOTA_EXCEEDED"
            elif "access_denied" in low or "403" in low:
                code = "AUTH_DENIED"
                retryable = False
            elif "401" in low or "invalid_grant" in low:
                code = "AUTH_EXPIRED"
            elif "privacy" in low:
                code = "YT_INVALID_PRIVACY"
                retryable = False
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="youtube",
                status="failed",
                error=PublishError(
                    code=code,
                    message=msg,
                    retryable=retryable,
                    http_status=http_status,
                    details=friendly_google_error(0, msg)[:300],
                ),
                warnings=warnings,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        if raw.get("thumbnail_set") is False:
            warnings.append(
                raw.get("thumbnail_error")
                or "Custom-Thumbnail nicht gesetzt (Kanal ggf. nicht freigeschaltet)."
            )

        refs = PlatformPublishRefs(
            external_id=str(raw.get("video_id")),
            url=raw.get("url"),
            studio_url=raw.get("studio_url"),
            thumbnail_set=raw.get("thumbnail_set"),
            raw={
                "privacy_status": raw.get("privacy_status") or pkg.privacy_status,
                "title": raw.get("title"),
                "description": raw.get("description"),
                "tags": raw.get("tags"),
                "file_name": raw.get("file_name"),
                "quality": raw.get("quality"),
                "bytes": raw.get("bytes"),
                "thumbnail_error": raw.get("thumbnail_error"),
                "ads": raw.get("ads") or ads,
                "preroll": (raw.get("ads") or ads).get("preroll"),
                "midroll": (raw.get("ads") or ads).get("midroll"),
            },
        )
        return PublishResult(
            ok=True,
            package_id=pkg.id,
            target="youtube",
            status="published",
            platform_refs=refs,
            warnings=warnings,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )


def youtube_adapter() -> YouTubePublishAdapter:
    return YouTubePublishAdapter()
