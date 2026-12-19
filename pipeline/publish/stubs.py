"""Legacy stub entrypoints — re-export real adapters (same factory names)."""

from __future__ import annotations

from .instagram import instagram_adapter
from .shopify import shopify_media_adapter
from .spotify import spotify_adapter
from .tiktok import tiktok_adapter

__all__ = [
    "instagram_adapter",
    "shopify_media_adapter",
    "spotify_adapter",
    "tiktok_adapter",
]
