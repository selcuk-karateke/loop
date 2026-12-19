"""PublishPort — routes packages to target adapters."""

from __future__ import annotations

from .stubs import (
    instagram_adapter,
    shopify_media_adapter,
    spotify_adapter,
    tiktok_adapter,
)
from .types import (
    CanonicalPublishPackage,
    PublishError,
    PublishResult,
    PublishTarget,
    ValidationResult,
)
from .youtube import youtube_adapter


class PublishPort:
    def __init__(self) -> None:
        self._adapters = {
            "youtube": youtube_adapter(),
            "instagram": instagram_adapter(),
            "tiktok": tiktok_adapter(),
            "spotify": spotify_adapter(),
            "shopify_media": shopify_media_adapter(),
        }

    def get_adapter(self, target: PublishTarget):
        adapter = self._adapters.get(target)
        if adapter is None:
            raise KeyError(f"Unknown publish target: {target}")
        return adapter

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        return self.get_adapter(pkg.target).validate(pkg)

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        return self.get_adapter(pkg.target).preflight(pkg)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        if not pkg.confirmed:
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target=pkg.target,
                status="failed",
                error=PublishError(
                    code="VALIDATION_PAYLOAD",
                    message=(
                        "Explizite Freigabe fehlt — kein automatischer Publish."
                    ),
                    retryable=False,
                ),
            )
        adapter = self.get_adapter(pkg.target)
        # validate → preflight → publish (adapter may re-check)
        v = adapter.validate(pkg)
        if not v.ok:
            err = v.errors[0] if v.errors else PublishError(
                code="VALIDATION_PAYLOAD", message="Validation failed"
            )
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target=pkg.target,
                status="failed",
                error=err,
                warnings=list(v.warnings),
            )
        p = adapter.preflight(pkg)
        if not p.ok:
            err = p.errors[0] if p.errors else PublishError(
                code="AUTH_NOT_AUTHORIZED", message="Preflight failed"
            )
            return PublishResult(
                ok=False,
                package_id=pkg.id,
                target=pkg.target,
                status="failed",
                error=err,
                warnings=list(v.warnings) + list(p.warnings),
            )
        return adapter.publish(pkg)


_PORT: PublishPort | None = None


def get_publish_port() -> PublishPort:
    global _PORT
    if _PORT is None:
        _PORT = PublishPort()
    return _PORT


def reset_publish_port() -> PublishPort:
    """Force-rebuild adapter map (tests / after env changes)."""
    global _PORT
    _PORT = PublishPort()
    return _PORT
