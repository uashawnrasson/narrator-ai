"""Local directory input adapter."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from narrator.input.base import TranscriptFile


class LocalInput:
    """Read transcript files from a local directory."""

    def __init__(
        self,
        dir: Path,
        formats: list[str] | None = None,
        after_processing: Literal["move", "delete", "keep"] = "keep",
        processed_dir: Path | None = None,
    ) -> None:
        self.dir = Path(dir).expanduser()
        self.formats = formats or ["txt", "vtt", "json"]
        self.after_processing = after_processing
        self.processed_dir = Path(processed_dir).expanduser() if processed_dir else None

    def list_pending(self) -> list[TranscriptFile]:
        if not self.dir.exists():
            return []
        files = []
        for fmt in self.formats:
            for path in sorted(self.dir.glob(f"*.{fmt}")):
                files.append(TranscriptFile(path=path, format=fmt))
        return files

    def mark_processed(self, file: TranscriptFile) -> None:
        if self.after_processing == "move" and self.processed_dir:
            self.processed_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(file.path), str(self.processed_dir / file.path.name))
        elif self.after_processing == "delete":
            file.path.unlink()
