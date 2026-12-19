"""Instagram PublishAdapter — Reel via Graph API (resumable upload)."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import httpx

from ..access import load_project_env, _PLACEHOLDERS
from ..upload_defaults import format_instagram_caption
from .types import (
    CanonicalPublishPackage,
    PlatformPublishRefs,
    PublishError,
    PublishResult,
    ValidationResult,
)

logger = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v21.0"


def _env(name: str) -> str | None:
    load_project_env()
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def ig_user_id() -> str | None:
    return _env("INSTAGRAM_USER_ID") or _env("INSTAGRAM_BUSINESS_ACCOUNT_ID")


def ig_access_token() -> str | None:
    # Page token (Facebook Login) or IG user token
    return (
        _env("INSTAGRAM_ACCESS_TOKEN")
        or _env("INSTAGRAM_PAGE_ACCESS_TOKEN")
        or _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    )


def ig_configured() -> bool:
    return bool(ig_user_id() and ig_access_token())


class InstagramPublishAdapter:
    target = "instagram"

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        if pkg.target != "instagram":
            errors.append(
                PublishError(
                    code="VALIDATION_TARGET_MISMATCH",
                    message=f"Package target {pkg.target!r} ≠ instagram",
                )
            )
        if not pkg.confirmed:
            errors.append(
                PublishError(
                    code="VALIDATION_PAYLOAD",
                    message="Explizite Freigabe fehlt — Upload nur nach Ja in der UI.",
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
        return ValidationResult(ok=not errors, errors=errors)

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        if not ig_configured():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message=(
                        "Instagram nicht konfiguriert — braucht "
                        "INSTAGRAM_USER_ID (IG Business/Creator) + "
                        "INSTAGRAM_ACCESS_TOKEN (Facebook-Page-Token mit "
                        "instagram_content_publish). Konto muss mit einer "
                        "Facebook-Page verknüpft sein; Graph Reels API."
                    ),
                )
            )
        return ValidationResult(ok=not errors, errors=errors)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        started = time.perf_counter()
        v = self.validate(pkg)
        if not v.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="instagram",
                status="failed",
                error=v.errors[0],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        p = self.preflight(pkg)
        if not p.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="instagram",
                status="failed",
                error=p.errors[0],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        if pkg.existing_video_id and pkg.idempotency_key:
            return PublishResult(
                ok=True,
                package_id=pkg.id,
                target="instagram",
                status="published",
                platform_refs=PlatformPublishRefs(
                    external_id=pkg.existing_video_id,
                    url=pkg.existing_url,
                ),
                warnings=["IDEMPOTENT_REPLAY — bestehendes Reel, kein zweiter Upload."],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        user_id = ig_user_id() or ""
        token = ig_access_token() or ""
        video_path = Path(pkg.video_path)
        caption = (pkg.caption or "").strip() or format_instagram_caption(
            topic=str(pkg.meta.get("topic") or pkg.title or ""),
            base_description=pkg.description or "",
        )
        warnings: list[str] = []

        try:
            with httpx.Client(timeout=120.0) as client:
                # 1) Create resumable REELS container
                create = client.post(
                    f"{GRAPH}/{user_id}/media",
                    params={
                        "media_type": "REELS",
                        "upload_type": "resumable",
                        "caption": caption[:2200],
                        "access_token": token,
                    },
                )
                if create.status_code >= 400:
                    return self._fail(
                        pkg,
                        started,
                        "YT_UPLOAD_INIT_FAILED"
                        if create.status_code >= 500
                        else "UPSTREAM_4XX",
                        f"Container-Init fehlgeschlagen: {create.text[:400]}",
                        create.status_code,
                        retryable=create.status_code >= 500,
                    )
                created = create.json()
                container_id = str(created.get("id") or "")
                upload_uri = created.get("uri")
                if not container_id or not upload_uri:
                    return self._fail(
                        pkg,
                        started,
                        "YT_UPLOAD_INIT_FAILED",
                        f"Keine Container-URI: {created}",
                        create.status_code,
                    )

                # 2) Binary upload to rupload
                data = video_path.read_bytes()
                put = client.post(
                    upload_uri,
                    headers={
                        "Authorization": f"OAuth {token}",
                        "offset": "0",
                        "file_size": str(len(data)),
                        "Content-Type": "application/octet-stream",
                    },
                    content=data,
                    timeout=None,
                )
                if put.status_code >= 400:
                    logger.warning("instagram rupload failed: %s", put.text[:300])
                    return self._fail(
                        pkg,
                        started,
                        "YT_UPLOAD_PUT_FAILED",
                        f"Video-PUT fehlgeschlagen: {put.text[:400]}",
                        put.status_code,
                        retryable=True,
                    )

                # 3) Wait until FINISHED
                status_code = "IN_PROGRESS"
                for _ in range(60):
                    st = client.get(
                        f"{GRAPH}/{container_id}",
                        params={
                            "fields": "status_code,status",
                            "access_token": token,
                        },
                    )
                    if st.status_code >= 400:
                        break
                    body = st.json()
                    status_code = str(body.get("status_code") or "")
                    if status_code in {"FINISHED", "ERROR", "EXPIRED"}:
                        break
                    time.sleep(2)
                if status_code != "FINISHED":
                    return self._fail(
                        pkg,
                        started,
                        "UPSTREAM_5XX",
                        f"Container nicht fertig (status={status_code})",
                        retryable=True,
                    )

                # 4) Publish
                pub = client.post(
                    f"{GRAPH}/{user_id}/media_publish",
                    params={
                        "creation_id": container_id,
                        "access_token": token,
                    },
                )
                if pub.status_code >= 400:
                    logger.warning("instagram media_publish failed: %s", pub.text[:300])
                    return self._fail(
                        pkg,
                        started,
                        "UPSTREAM_4XX",
                        f"media_publish fehlgeschlagen: {pub.text[:400]}",
                        pub.status_code,
                    )
                media_id = str((pub.json() or {}).get("id") or "")
                if not media_id:
                    return self._fail(
                        pkg,
                        started,
                        "INTERNAL",
                        f"Publish ohne Media-ID: {pub.text[:300]}",
                    )
        except httpx.TimeoutException as exc:
            return self._fail(
                pkg, started, "NETWORK", f"Timeout: {exc}", retryable=True
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("instagram publish failed")
            return self._fail(pkg, started, "INTERNAL", str(exc), retryable=True)

        return PublishResult(
            ok=True,
            package_id=pkg.id,
            target="instagram",
            status="published",
            platform_refs=PlatformPublishRefs(
                external_id=media_id,
                url=f"https://www.instagram.com/reel/{media_id}/",
                raw={"container_id": container_id, "caption": caption},
            ),
            warnings=warnings,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def _fail(
        self,
        pkg: CanonicalPublishPackage,
        started: float,
        code: str,
        message: str,
        http_status: int | None = None,
        *,
        retryable: bool = False,
    ) -> PublishResult:
        return PublishResult(
            ok=False,
            package_id=pkg.id,
            target="instagram",
            status="failed",
            error=PublishError(
                code=code,
                message=message,
                retryable=retryable,
                http_status=http_status,
            ),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )


def instagram_adapter() -> InstagramPublishAdapter:
    return InstagramPublishAdapter()
