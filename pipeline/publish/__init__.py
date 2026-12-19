"""Publish port — YouTube / Instagram / TikTok / Spotify / Shopify adapters."""

from __future__ import annotations

from .port import PublishPort, get_publish_port
from .types import (
    CanonicalPublishPackage,
    PublishError,
    PublishResult,
    PublishTarget,
    ValidationResult,
)

__all__ = [
    "CanonicalPublishPackage",
    "PublishError",
    "PublishPort",
    "PublishResult",
    "PublishTarget",
    "ValidationResult",
    "get_publish_port",
]
