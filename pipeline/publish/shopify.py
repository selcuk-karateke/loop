"""Shopify PublishAdapter — product video via Admin GraphQL staged upload."""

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
API_VERSION = "2024-10"


def _env(name: str) -> str | None:
    load_project_env()
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower() in {p.lower() for p in _PLACEHOLDERS}:
        return None
    return val


def shop_domain() -> str | None:
    raw = _env("SHOPIFY_SHOP_DOMAIN") or _env("SHOPIFY_SHOP")
    if not raw:
        return None
    raw = raw.replace("https://", "").replace("http://", "").rstrip("/")
    if raw.endswith(".myshopify.com"):
        return raw
    return f"{raw}.myshopify.com"


def admin_token() -> str | None:
    return _env("SHOPIFY_ADMIN_ACCESS_TOKEN") or _env("SHOPIFY_ACCESS_TOKEN")


def product_id() -> str | None:
    raw = _env("SHOPIFY_PRODUCT_ID")
    if not raw:
        return None
    if raw.startswith("gid://"):
        return raw
    return f"gid://shopify/Product/{raw}"


def shopify_configured() -> bool:
    return bool(shop_domain() and admin_token() and product_id())


class ShopifyMediaPublishAdapter:
    target = "shopify_media"

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        errors: list[PublishError] = []
        if pkg.target != "shopify_media":
            errors.append(
                PublishError(
                    code="VALIDATION_TARGET_MISMATCH",
                    message=f"Package target {pkg.target!r} ≠ shopify_media",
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
        if not shopify_configured():
            errors.append(
                PublishError(
                    code="AUTH_NOT_CONFIGURED",
                    message=(
                        "Shopify nicht konfiguriert — SHOPIFY_SHOP_DOMAIN, "
                        "SHOPIFY_ADMIN_ACCESS_TOKEN, SHOPIFY_PRODUCT_ID in .env."
                    ),
                )
            )
        return ValidationResult(ok=not errors, errors=errors)

    def _graphql(self, client: httpx.Client, query: str, variables: dict) -> dict:
        domain = shop_domain()
        token = admin_token()
        url = f"https://{domain}/admin/api/{API_VERSION}/graphql.json"
        resp = client.post(
            url,
            headers={
                "X-Shopify-Access-Token": token or "",
                "Content-Type": "application/json",
            },
            json={"query": query, "variables": variables},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Shopify GraphQL HTTP {resp.status_code}: {resp.text[:400]}")
        data = resp.json()
        if data.get("errors"):
            raise RuntimeError(f"Shopify GraphQL errors: {data['errors']!r}")
        return data.get("data") or {}

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        started = time.perf_counter()
        v = self.validate(pkg)
        if not v.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="shopify_media",
                status="failed",
                error=v.errors[0],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        p = self.preflight(pkg)
        if not p.ok:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="shopify_media",
                status="failed",
                error=p.errors[0],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        if pkg.existing_video_id and pkg.idempotency_key:
            return PublishResult(
                ok=True,
                package_id=pkg.id,
                target="shopify_media",
                status="published",
                platform_refs=PlatformPublishRefs(
                    external_id=pkg.existing_video_id,
                    url=pkg.existing_url,
                ),
                warnings=["IDEMPOTENT_REPLAY — bestehendes Media, kein zweiter Upload."],
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        video_path = Path(pkg.video_path)
        alt = (pkg.description or pkg.title or "").strip()[:512]
        title = (pkg.title or "").strip()
        pid = product_id() or ""

        try:
            with httpx.Client(timeout=120.0) as client:
                staged = self._graphql(
                    client,
                    """
                    mutation stagedUploadsCreate($input: [StagedUploadInput!]!) {
                      stagedUploadsCreate(input: $input) {
                        stagedTargets { url resourceUrl parameters { name value } }
                        userErrors { field message }
                      }
                    }
                    """,
                    {
                        "input": [
                            {
                                "filename": video_path.name,
                                "mimeType": "video/mp4",
                                "resource": "VIDEO",
                                "fileSize": str(video_path.stat().st_size),
                            }
                        ]
                    },
                )
                payload = staged.get("stagedUploadsCreate") or {}
                errs = payload.get("userErrors") or []
                if errs:
                    raise RuntimeError(f"stagedUploadsCreate: {errs}")
                targets = payload.get("stagedTargets") or []
                if not targets:
                    raise RuntimeError("Keine stagedTargets von Shopify")
                target = targets[0]
                upload_url = target["url"]
                resource_url = target["resourceUrl"]
                params = {
                    p["name"]: p["value"] for p in (target.get("parameters") or [])
                }

                # Multipart POST — parameters first, file last
                files = {k: (None, v) for k, v in params.items()}
                files["file"] = (video_path.name, video_path.read_bytes(), "video/mp4")
                up = client.post(upload_url, files=files, timeout=None)
                if up.status_code >= 400:
                    logger.warning("shopify staged PUT failed: %s", up.text[:300])
                    raise RuntimeError(
                        f"Staged upload HTTP {up.status_code}: {up.text[:400]}"
                    )

                created = self._graphql(
                    client,
                    """
                    mutation productCreateMedia(
                      $productId: ID!,
                      $media: [CreateMediaInput!]!
                    ) {
                      productCreateMedia(productId: $productId, media: $media) {
                        media { ... on Video { id status } ... on MediaImage { id } }
                        mediaUserErrors { code message field }
                      }
                    }
                    """,
                    {
                        "productId": pid,
                        "media": [
                            {
                                "originalSource": resource_url,
                                "mediaContentType": "VIDEO",
                                "alt": alt or title,
                            }
                        ],
                    },
                )
                pcm = created.get("productCreateMedia") or {}
                media_errs = pcm.get("mediaUserErrors") or []
                if media_errs:
                    raise RuntimeError(f"productCreateMedia: {media_errs}")
                media_list = pcm.get("media") or []
                if not media_list:
                    raise RuntimeError("productCreateMedia ohne media")
                media_id = str(media_list[0].get("id") or "")
                if not media_id:
                    raise RuntimeError(f"Keine Media-ID: {media_list}")
        except Exception as exc:  # noqa: BLE001
            logger.exception("shopify publish failed")
            msg = str(exc)
            code = "INTERNAL"
            retryable = True
            if "AUTH" in msg.upper() or "401" in msg or "403" in msg:
                code = "AUTH_DENIED"
                retryable = False
            elif "timeout" in msg.casefold():
                code = "NETWORK"
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target="shopify_media",
                status="failed",
                error=PublishError(
                    code=code, message=msg, retryable=retryable
                ),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        domain = shop_domain() or ""
        admin_url = f"https://{domain}/admin/products/{pid.split('/')[-1]}"
        return PublishResult(
            ok=True,
            package_id=pkg.id,
            target="shopify_media",
            status="published",
            platform_refs=PlatformPublishRefs(
                external_id=media_id,
                url=admin_url,
                studio_url=admin_url,
                raw={"product_id": pid, "title": title, "alt": alt},
            ),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )


def shopify_media_adapter() -> ShopifyMediaPublishAdapter:
    return ShopifyMediaPublishAdapter()
