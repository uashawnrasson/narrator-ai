"""Local filesystem output adapter."""

from __future__ import annotations

from pathlib import Path

from narrator.core.document.models import MeetingDocument


class LocalOutput:
    """Writes processed meeting documents to a local directory."""

    def __init__(self, dir: Path, frontmatter: bool = True) -> None:
        self.dir = dir
        self.frontmatter = frontmatter

    async def save(self, document: MeetingDocument) -> str:
        """Save a document to disk, handling collisions with a -rerun-N suffix."""
        filename = self._resolve_filename(document.filename)
        dest = self.dir / filename

        content = self._build_content(document)
        dest.write_text(content, encoding="utf-8")
        return str(dest)

    async def exists(self, filename: str) -> bool:
        """Return True if a file with this name already exists in the output dir."""
        return (self.dir / filename).exists()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _resolve_filename(self, filename: str) -> str:
        """Return a collision-free filename, appending -rerun-N when needed."""
        if not (self.dir / filename).exists():
            return filename

        stem = Path(filename).stem
        suffix = Path(filename).suffix
        counter = 1
        while True:
            candidate = f"{stem}-rerun-{counter}{suffix}"
            if not (self.dir / candidate).exists():
                return candidate
            counter += 1

    def _build_content(self, document: MeetingDocument) -> str:
        """Prepend YAML frontmatter block if enabled, then append body content."""
        if not self.frontmatter:
            return document.content

        meta = document.metadata
        # Build participants as a YAML list inline
        participants_yaml = (
            "[" + ", ".join(meta.participants) + "]" if meta.participants else "[]"
        )
        frontmatter = (
            "---\n"
            f"date: {meta.date}\n"
            f"title: {meta.title}\n"
            f"participants: {participants_yaml}\n"
            f"source_file: {meta.source_file}\n"
            f"model: {meta.model}\n"
            "---\n"
        )
        return frontmatter + document.content
