"""Input adapter protocol."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class TranscriptFile:
    """A transcript file ready for processing."""
    path: Path
    format: str  # "txt", "vtt", or "json"

    def read_text(self) -> str:
        return self.path.read_text(encoding="utf-8")


@runtime_checkable
class InputAdapter(Protocol):
    def list_pending(self) -> list[TranscriptFile]:
        ...

    def mark_processed(self, file: TranscriptFile) -> None:
        ...
