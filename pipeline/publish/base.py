"""PublishAdapter protocol."""

from __future__ import annotations

from typing import Protocol

from .types import CanonicalPublishPackage, PublishResult, PublishTarget, ValidationResult


class PublishAdapter(Protocol):
    target: PublishTarget

    def validate(self, pkg: CanonicalPublishPackage) -> ValidationResult: ...

    def preflight(self, pkg: CanonicalPublishPackage) -> ValidationResult: ...

    def publish(self, pkg: CanonicalPublishPackage) -> PublishResult: ...
