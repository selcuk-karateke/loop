"""Shared publish types (Python mirror of docs/specs/publish-interface.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

PublishTarget = Literal[
    "youtube", "instagram", "tiktok", "spotify", "shopify_media"
]

PublishPackageStatus = Literal[
    "draft",
    "validated",
    "queued",
    "publishing",
    "published",
    "failed",
    "cancelled",
]


@dataclass
class PublishError:
    code: str
    message: str
    retryable: bool = False
    http_status: int | None = None
    details: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "httpStatus": self.http_status,
            "details": self.details,
        }


@dataclass
class ValidationResult:
    ok: bool
    errors: list[PublishError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": list(self.warnings),
        }


@dataclass
class PlatformPublishRefs:
    external_id: str
    url: str | None = None
    studio_url: str | None = None
    thumbnail_set: bool | None = None
    raw: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "externalId": self.external_id,
            "url": self.url,
            "studioUrl": self.studio_url,
            "thumbnailSet": self.thumbnail_set,
            "raw": self.raw,
        }


@dataclass
class PublishResult:
    ok: bool
    package_id: str
    target: PublishTarget
    status: PublishPackageStatus
    platform_refs: PlatformPublishRefs | None = None
    error: PublishError | None = None
    warnings: list[str] = field(default_factory=list)
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "packageId": self.package_id,
            "target": self.target,
            "status": self.status,
            "platformRefs": (
                self.platform_refs.to_dict() if self.platform_refs else None
            ),
            "error": self.error.to_dict() if self.error else None,
            "warnings": list(self.warnings),
            "durationMs": self.duration_ms,
            # Loop-compat aliases used by existing UI / DB writers
            "video_id": (
                self.platform_refs.external_id if self.platform_refs else None
            ),
            "url": self.platform_refs.url if self.platform_refs else None,
            "studio_url": (
                self.platform_refs.studio_url if self.platform_refs else None
            ),
            "thumbnail_set": (
                self.platform_refs.thumbnail_set if self.platform_refs else None
            ),
            "thumbnail_error": None,
            "privacy_status": None,
        }


@dataclass
class CanonicalPublishPackage:
    """Minimal package the Loop job runner passes into PublishPort."""

    id: str
    target: PublishTarget
    title: str
    description: str
    tags: list[str]
    video_path: str
    thumbnail_path: str | None = None
    audio_path: str | None = None  # Spotify episode audio
    caption: str | None = None  # Instagram caption override
    privacy_status: str = "private"
    category_id: str = "10"
    allow_low_quality: bool = False
    idempotency_key: str | None = None
    run_id: str | None = None
    status: PublishPackageStatus = "draft"
    # Explicit UI Freigabe — required before publish
    confirmed: bool = False
    existing_video_id: str | None = None
    existing_url: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
