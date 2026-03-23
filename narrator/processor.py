"""Top-level processor orchestrator.

Wires input -> pipeline -> output, with per-file error handling,
state tracking, and optional progress callbacks for dashboard SSE.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from narrator.config import NarratorConfig
from narrator.core.document.builder import DocumentBuilder
from narrator.core.llm import NarratorLLM
from narrator.core.pipeline.factory import TranscriptTransformer
from narrator.input.base import TranscriptFile
from narrator.input.local import LocalInput
from narrator.models import MeetingMetadata, Transcript
from narrator.output.local import LocalOutput
from narrator.state import StateDB

logger = logging.getLogger(__name__)

# Type alias for progress callbacks: (source_file, status, detail)
ProgressCallback = Callable[[str, str, str], None]


@dataclass
class ProcessResult:
    """Result of processing a single transcript file."""

    source_file: str
    output_path: str | None = None
    success: bool = False
    error: str | None = None


class NarratorProcessor:
    """Orchestrates the full transcript-to-narrative pipeline.

    Wires together input adapter, LLM transformer, document builder,
    output adapter, and state tracking into a single process loop.

    Usage::

        config = load_config(Path("narrator.yaml"))
        processor = NarratorProcessor(config)
        results = await processor.process_all()
    """

    def __init__(self, config: NarratorConfig) -> None:
        self.config = config
        self.input_adapter = LocalInput(
            dir=config.input.dir,
            formats=config.input.formats,
            after_processing=config.input.after_processing,
            processed_dir=config.input.processed_dir,
        )
        self.output_adapter = LocalOutput(
            dir=config.output.dir,
            frontmatter=config.output.frontmatter,
        )
        self.llm = NarratorLLM(config.llm)
        self.transformer = TranscriptTransformer(self.llm)
        self.state_db = StateDB(config.output.dir / ".narrator" / "state.db")
        self.on_progress: ProgressCallback | None = None

    async def process_all(self, force: bool = False) -> list[ProcessResult]:
        """Process all pending files in the input directory.

        Args:
            force: If True, reprocess files even if already in state_db.

        Returns:
            List of ProcessResult, one per file attempted.
        """
        await self.state_db.initialize()
        files = self.input_adapter.list_pending()
        results: list[ProcessResult] = []

        for file in files:
            if not force and await self.state_db.is_processed(file.path.name):
                logger.debug("Skipping already-processed file: %s", file.path.name)
                continue
            result = await self.process_file(file)
            results.append(result)

        return results

    async def process_file(self, file: TranscriptFile) -> ProcessResult:
        """Process a single transcript file through the full pipeline.

        Catches all exceptions and returns a ProcessResult with success=False
        rather than propagating, so one bad file doesn't halt the batch.

        Args:
            file: TranscriptFile to process.

        Returns:
            ProcessResult with success status and output path or error.
        """
        try:
            metadata, transcript = self._parse_file(file)

            # Run the three-pass pipeline
            transform_result = await self.transformer.transform(metadata, transcript)

            # Assemble narrative text from sections
            narrative_text = self._assemble_narrative(transform_result.narrative)

            # Build the output document
            builder = DocumentBuilder(model_name=self.config.llm.model)
            document = builder.build(
                metadata=metadata,
                narrative=narrative_text,
                source_file=file.path.name,
            )

            # Save (LocalOutput handles collision detection internally)
            output_path = await self.output_adapter.save(document)

            # Record in state DB
            await self.state_db.mark_processed(
                source_file=file.path.name,
                output_path=output_path,
                model=self.config.llm.model,
            )

            # Move/delete input file per config
            self.input_adapter.mark_processed(file)

            if self.on_progress:
                self.on_progress(file.path.name, "complete", output_path)

            return ProcessResult(
                source_file=file.path.name,
                output_path=output_path,
                success=True,
            )

        except Exception as e:
            logger.exception("Failed to process %s", file.path.name)
            if self.on_progress:
                self.on_progress(file.path.name, "failed", str(e))
            return ProcessResult(
                source_file=file.path.name,
                success=False,
                error=str(e),
            )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _parse_file(self, file: TranscriptFile) -> tuple[MeetingMetadata, Transcript]:
        """Parse a transcript file into metadata and transcript models.

        For JSON files (Read.ai format): extracts structured metadata and
        transcript with speaker blocks.

        For text/vtt files: creates minimal metadata from the filename and
        wraps the raw text as a transcript.
        """
        content = file.read_text()

        if file.format == "json":
            return self._parse_json(content, file.path.name)

        return self._parse_text(content, file.path)

    def _parse_json(
        self, content: str, filename: str
    ) -> tuple[MeetingMetadata, Transcript]:
        """Parse a Read.ai JSON transcript file."""
        data = json.loads(content)

        # Build metadata from top-level fields
        metadata_fields = {
            "session_id": data.get("session_id", filename),
            "title": data.get("title", filename),
            "start_time": data.get("start_time", datetime.now(timezone.utc).isoformat()),
        }
        # Include optional fields if present
        for key in (
            "end_time", "owner_name", "owner_email", "report_url", "summary",
            "action_items", "key_questions", "topics", "chapter_summaries",
            "participants",
        ):
            if key in data:
                metadata_fields[key] = data[key]

        metadata = MeetingMetadata(**metadata_fields)

        # Build transcript
        transcript_data = data.get("transcript", {})
        if isinstance(transcript_data, dict):
            transcript = Transcript(
                session_id=metadata.session_id,
                format="json",
                content={"transcript": transcript_data},
            )
        else:
            transcript = Transcript(
                session_id=metadata.session_id,
                format="text",
                content=str(transcript_data),
            )

        return metadata, transcript

    def _parse_text(
        self, content: str, path: Path
    ) -> tuple[MeetingMetadata, Transcript]:
        """Parse a plain text or VTT transcript file."""
        metadata = MeetingMetadata(
            session_id=path.stem,
            title=path.stem.replace("-", " ").replace("_", " ").title(),
            start_time=datetime.now(timezone.utc),
        )
        transcript = Transcript(
            session_id=metadata.session_id,
            format="text",
            content=content,
        )
        return metadata, transcript

    @staticmethod
    def _assemble_narrative(narrative_result: object) -> str:
        """Convert NarrativeResult sections into a single narrative string.

        Each section becomes a markdown H2 heading followed by its prose.
        """
        sections = getattr(narrative_result, "sections", [])
        if not sections:
            return ""

        parts: list[str] = []
        for section in sections:
            title = getattr(section, "chapter_title", "")
            text = getattr(section, "narrative", "")
            if title:
                parts.append(f"## {title}\n\n{text}")
            else:
                parts.append(text)

        return "\n\n".join(parts)
