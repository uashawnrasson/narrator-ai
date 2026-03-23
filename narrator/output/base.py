"""Output adapter protocol."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from narrator.core.document.models import MeetingDocument


@runtime_checkable
class OutputAdapter(Protocol):
    async def save(self, document: MeetingDocument) -> str:
        """Save processed document. Returns the path/URL where it was saved."""
        ...

    async def exists(self, filename: str) -> bool:
        """Check if a document already exists (collision detection)."""
        ...
