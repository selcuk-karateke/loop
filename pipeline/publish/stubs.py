"""Stub adapters — same interface, not implemented yet."""

from __future__ import annotations

from .types import (
    CanonicalPublishPackage,
    PublishError,
    PublishResult,
    PublishTarget,
    ValidationResult,
)


class _StubAdapter:
    target: PublishTarget

    def __init__(self, target: PublishTarget) -> None:
        self.target = target

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        if pkg.target != self.target:
            return ValidationResult(
                ok=False,
                errors=[
                    PublishError(
                        code="VALIDATION_TARGET_MISMATCH",
                        message=f"Package target {pkg.target!r} ≠ {self.target!r}",
                    )
                ],
            )
        return ValidationResult(ok=True)

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult:
        return ValidationResult(ok=True)

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult:
        return PublishResult(
            ok=False,
            package_id=pkg.id,
            target=self.target,
            status="failed",
            error=PublishError(
                code="INTERNAL",
                message="Adapter nicht implementiert",
                retryable=False,
                details=f"target={self.target}",
            ),
        )


def instagram_adapter() -> _StubAdapter:
    return _StubAdapter("instagram")


def spotify_adapter() -> _StubAdapter:
    return _StubAdapter("spotify")


def shopify_media_adapter() -> _StubAdapter:
    return _StubAdapter("shopify_media")
