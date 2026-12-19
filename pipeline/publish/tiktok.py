"""TikTok PublishAdapter — Direct Post via Content Posting API (FILE_UPLOAD)."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import httpx

from ..access import load_project_env, _PLACEHOLDERS
from .types import (
    CanonicalPublishPackage,
    PlatformPublishRefs,
    PublishError,
    PublishResult,
    ValidationResult,
)

logger = logging.getLogger(__name__)
TT_API = "https://open.tiktokapis.com"
INIT_URL = f"{TT_API}/v2/post/publish/video/init/"
CREATOR_INFO_URL = f"{TT_API}/v2/post/publish/creator_info/query/"
STATUS_URL = f"{TT_API}/v2/post/publish/status/fetch/"

# Chunk rules from TikTok media-transfer guide
_MIN_CHUNK = 5 * 1024 * 1024
_MAX_SINGLE = 64 * 1024 * 1024
_DEFAULT_CHUNK = 10 * 1024 * 1024


def _env(name: str) -> str | None:
    load_project_env()
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def tiktok_access_token() -> str | None:
    return _env("TIKTOK_ACCESS_TOKEN")


def tiktok_privacy_level() -> str:
    return (_env("TIKTOK_PRIVACY_LEVEL") or "SELF_ONLY").strip().upper()


def tiktok_configured() -> bool:
    return bool(tiktok_access_token())


def _chunk_plan(size: int) -> tuple[int, int]:
    """Return (chunk_size, total_chunk_count) for FILE_UPLOAD."""
    if size <= 0:
        raise ValueError("video_size must be > 0")
    if size < _MIN_CHUNK:
        return size, 1
    if size <= _MAX_SINGLE:
        return size, 1
    chunk = _DEFAULT_CHUNK
    # floor division; last chunk absorbs remainder (allowed up to 128 MB)
    count = max(1, size // chunk)
    if size % chunk == 0:
        return chunk, count
    # last chunk larger than chunk_size is OK
    return chunk, count


class TikTokPublishAdapter:
    target = "tiktok"

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        if pkg.target != "tiktok":
            errors.append(
                PublishError(
                    code="VALIDATION_TARGET_MISMATCH",
                    message=f"Package target {pkg.target!r} ≠ tiktok",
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
        if not tiktok_configured():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message=(
                        "TikTok nicht konfiguriert — TIKTOK_ACCESS_TOKEN in .env setzen "
                        "(Content Posting API, Scope video.publish)."
                    ),
                )
            )
        return ValidationResult(ok=not errors, errors=errors)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        started = time.perf_counter()
        v = self.validate(pkg)
        if not v.ok:
            return self._early_fail(pkg, started, v.errors[0])
        p = self.preflight(pkg)
        if not p.ok:
            return self._early_fail(pkg, started, p.errors[0])

        if pkg.existing_video_id and pkg.idempotency_key:
            return PublishResult(
                ok=True,
                package_id=pkg.id,
                target="tiktok",
                status="published",
                platform_refs=PlatformPublishRefs(
                    external_id=pkg.existing_video_id,
                    url=pkg.existing_url,
                ),
                warnings=["IDEMPOTENT_REPLAY — bestehender Post, kein zweiter Upload."],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        token = tiktok_access_token() or ""
        video_path = Path(pkg.video_path)
        size = video_path.stat().st_size
        title = (pkg.caption or pkg.title or "").strip()[:2200]
        privacy = tiktok_privacy_level()
        # Map YouTube-style privacy if UI passed private/public
        ps = (pkg.privacy_status or "").strip().lower()
        if ps in ("private", "unlisted"):
            privacy = "SELF_ONLY"
        elif ps == "public" and privacy == "SELF_ONLY":
            # Keep env default unless explicitly public on package + env allows
            pass
        warnings: list[str] = []

        try:
            with httpx.Client(timeout=120.0) as client:
                headers = {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=UTF-8",
                }

                # Creator info — required before Direct Post; also validates privacy options
                creator = client.post(CREATOR_INFO_URL, headers=headers, json={})
                if creator.status_code >= 400:
                    return self._fail(
                        pkg,
                        started,
                        "AUTH_NOT_AUTHORIZED"
                        if creator.status_code in (401, 403)
                        else "UPSTREAM_4XX",
                        f"Creator-Info fehlgeschlagen: {creator.text[:400]}",
                        creator.status_code,
                        retryable=creator.status_code >= 500,
                    )
                creator_body = creator.json() or {}
                creator_err = (creator_body.get("error") or {}).get("code") or ""
                if creator_err and creator_err != "ok":
                    return self._fail(
                        pkg,
                        started,
                        "AUTH_NOT_AUTHORIZED",
                        f"Creator-Info error: {creator_body.get('error')}",
                        creator.status_code,
                    )
                cdata = creator_body.get("data") or {}
                options = list(cdata.get("privacy_level_options") or [])
                if options and privacy not in options:
                    warnings.append(
                        f"privacy_level {privacy} nicht in creator options "
                        f"{options} — nutze {options[0]}"
                    )
                    privacy = str(options[0])

                chunk_size, chunk_count = _chunk_plan(size)
                init = client.post(
                    INIT_URL,
                    headers=headers,
                    json={
                        "post_info": {
                            "title": title,
                            "privacy_level": privacy,
                            "disable_duet": False,
                            "disable_comment": False,
                            "disable_stitch": False,
                            "video_cover_timestamp_ms": 1000,
                        },
                        "source_info": {
                            "source": "FILE_UPLOAD",
                            "video_size": size,
                            "chunk_size": chunk_size,
                            "total_chunk_count": chunk_count,
                        },
                    },
                )
                if init.status_code >= 400:
                    return self._fail(
                        pkg,
                        started,
                        "YT_UPLOAD_INIT_FAILED"
                        if init.status_code >= 500
                        else "UPSTREAM_4XX",
                        f"Init fehlgeschlagen: {init.text[:400]}",
                        init.status_code,
                        retryable=init.status_code >= 500,
                    )
                init_body = init.json() or {}
                init_err = (init_body.get("error") or {}).get("code") or ""
                if init_err and init_err != "ok":
                    return self._fail(
                        pkg,
                        started,
                        "UPSTREAM_4XX",
                        f"Init error: {init_body.get('error')}",
                        init.status_code,
                    )
                data = init_body.get("data") or {}
                publish_id = str(data.get("publish_id") or "")
                upload_url = str(data.get("upload_url") or "")
                if not publish_id or not upload_url:
                    return self._fail(
                        pkg,
                        started,
                        "YT_UPLOAD_INIT_FAILED",
                        f"Keine publish_id/upload_url: {init_body}",
                        init.status_code,
                    )

                # Binary PUT (single or multi-chunk)
                with video_path.open("rb") as fh:
                    for i in range(chunk_count):
                        start = i * chunk_size
                        if i == chunk_count - 1:
                            chunk = fh.read()
                        else:
                            chunk = fh.read(chunk_size)
                        if not chunk:
                            break
                        end = start + len(chunk) - 1
                        put = client.put(
                            upload_url,
                            headers={
                                "Content-Type": "video/mp4",
                                "Content-Length": str(len(chunk)),
                                "Content-Range": f"bytes {start}-{end}/{size}",
                            },
                            content=chunk,
                            timeout=None,
                        )
                        if put.status_code >= 400:
                            logger.warning(
                                "tiktok upload chunk %s failed: %s",
                                i,
                                put.text[:300],
                            )
                            return self._fail(
                                pkg,
                                started,
                                "YT_UPLOAD_PUT_FAILED",
                                f"Chunk {i} PUT fehlgeschlagen: {put.text[:400]}",
                                put.status_code,
                                retryable=True,
                            )

                # Poll publish status
                status_name = "PROCESSING_UPLOAD"
                for _ in range(90):
                    st = client.post(
                        STATUS_URL,
                        headers=headers,
                        json={"publish_id": publish_id},
                    )
                    if st.status_code >= 400:
                        break
                    sbody = st.json() or {}
                    sdata = sbody.get("data") or {}
                    status_name = str(sdata.get("status") or "")
                    if status_name in {"PUBLISH_COMPLETE", "FAILED"}:
                        break
                    time.sleep(2)

                if status_name != "PUBLISH_COMPLETE":
                    return self._fail(
                        pkg,
                        started,
                        "UPSTREAM_5XX",
                        f"Publish nicht fertig (status={status_name}, id={publish_id})",
                        retryable=True,
                    )
        except httpx.TimeoutException as exc:
            return self._fail(
                pkg, started, "NETWORK", f"Timeout: {exc}", retryable=True
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("tiktok publish failed")
            return self._fail(pkg, started, "INTERNAL", str(exc), retryable=True)

        return PublishResult(
            ok=True,
            package_id=pkg.id,
            target="tiktok",
            status="published",
            platform_refs=PlatformPublishRefs(
                external_id=publish_id,
                url=None,  # Direct Post does not always return a public share URL
                raw={
                    "publish_id": publish_id,
                    "privacy_level": privacy,
                    "title": title,
                    "status": status_name,
                },
            ),
            warnings=warnings,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def _early_fail(
        self, pkg: CanonicalPublishPackage, started: float, err: PublishError
    ) -> PublishResult:
        return PublishResult(
            ok=False,
            package_id=pkg.id,
            target="tiktok",
            status="failed",
            error=err,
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
            target="tiktok",
            status="failed",
            error=PublishError(
                code=code,
                message=message,
                retryable=retryable,
                http_status=http_status,
            ),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )


def tiktok_adapter() -> TikTokPublishAdapter:
    return TikTokPublishAdapter()
