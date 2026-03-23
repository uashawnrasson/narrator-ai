"""Document models for narrator output."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DocumentMetadata:
    """Metadata for a processed meeting document."""
    date: str
    title: str
    participants: list[str] = field(default_factory=list)
    source_file: str = ""
    model: str = ""


@dataclass
class MeetingDocument:
    """A fully assembled meeting document ready for output."""
    metadata: DocumentMetadata
    filename: str
    content: str
