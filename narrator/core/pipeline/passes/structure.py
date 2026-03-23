"""Structure pass: identify chapter boundaries using structured LLM output.

First pass in the three-pass pipeline. Analyzes the transcript to determine
which line ranges correspond to each chapter from the meeting metadata,
then extracts the corresponding text into TranscriptChunk objects.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, Field

from narrator.core.pipeline.base import Pass, PipelineContext
from narrator.models import MeetingMetadata, Transcript

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM response models
# ---------------------------------------------------------------------------


class ChapterBoundary(BaseModel):
    """A single chapter boundary identified by the LLM."""

    chapter_title: str
    start_line: int
    end_line: int


class StructurePassLLMOutput(BaseModel):
    """Structured output from the structure pass LLM call."""

    chapters: list[ChapterBoundary]


# ---------------------------------------------------------------------------
# Pipeline data models (pass input / output)
# ---------------------------------------------------------------------------


class TranscriptChunk(BaseModel):
    """A chunk of transcript corresponding to one chapter."""

    chapter_title: str
    chapter_description: str
    start_line: int
    end_line: int
    content: str
    topics: list[str] = Field(default_factory=list)


class StructureResult(BaseModel):
    """Result of the structure pass — transcript chunked by chapter."""

    session_id: str
    meeting_title: str
    chunks: list[TranscriptChunk] = Field(default_factory=list)
    total_lines: int
    unmatched_lines: int = 0


class StructurePassInput(BaseModel):
    """Input to the structure pass."""

    metadata: MeetingMetadata
    transcript: Transcript
    model_config = {"arbitrary_types_allowed": True}


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

STRUCTURE_PROMPT = """You are analyzing a meeting transcript to identify section boundaries.

Given these chapter summaries from the meeting:
{chapters_json}

And this transcript (with line numbers):
{numbered_transcript}

For each chapter, identify the line range where that topic is discussed.

Rules:
- Every chapter must have a line range
- Line ranges should not overlap
- Line ranges should cover the transcript sequentially
- If unsure, use the chapter description/topics to find relevant discussion"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MIN_CHUNK_LINES = 5


def _number_transcript_lines(transcript_text: str) -> tuple[str, int]:
    """Number each line of transcript for LLM reference."""
    lines = transcript_text.strip().split("\n")
    numbered_lines = [f"{i + 1}: {line}" for i, line in enumerate(lines)]
    return "\n".join(numbered_lines), len(lines)


def _format_chapters_json(metadata: MeetingMetadata) -> str:
    """Format chapter summaries as JSON for the prompt."""
    chapters = []
    for chapter in metadata.chapter_summaries:
        chapters.append({
            "title": chapter.title,
            "description": chapter.description,
            "topics": [t.text for t in chapter.topics],
        })
    return json.dumps(chapters, indent=2)


def _extract_lines(transcript_text: str, start_line: int, end_line: int) -> str:
    """Extract lines from transcript by line numbers (1-indexed, inclusive)."""
    lines = transcript_text.strip().split("\n")
    start_idx = max(0, start_line - 1)
    end_idx = min(len(lines), end_line)
    return "\n".join(lines[start_idx:end_idx])


def _resolve_overlaps(boundaries: list[ChapterBoundary]) -> list[ChapterBoundary]:
    """Force strictly sequential, non-overlapping line ranges."""
    if len(boundaries) <= 1:
        return boundaries
    sorted_bounds = sorted(boundaries, key=lambda x: x.start_line)
    for i in range(1, len(sorted_bounds)):
        prev = sorted_bounds[i - 1]
        current = sorted_bounds[i]
        if current.start_line <= prev.end_line:
            current.start_line = prev.end_line + 1
        if current.start_line > current.end_line:
            current.end_line = current.start_line
    return sorted_bounds


def _merge_small_chunks(boundaries: list[ChapterBoundary]) -> list[ChapterBoundary]:
    """Merge chunks shorter than MIN_CHUNK_LINES into an adjacent chunk."""
    if len(boundaries) <= 1:
        return boundaries

    result: list[ChapterBoundary] = []
    skip_next = False

    for i, bound in enumerate(boundaries):
        if skip_next:
            skip_next = False
            continue

        size = bound.end_line - bound.start_line + 1
        if size < MIN_CHUNK_LINES:
            if i + 1 < len(boundaries):
                boundaries[i + 1].start_line = bound.start_line
                logger.debug(
                    "Merged small chunk '%s' (%d lines) into next chunk '%s'",
                    bound.chapter_title, size, boundaries[i + 1].chapter_title,
                )
            elif result:
                result[-1].end_line = bound.end_line
                logger.debug(
                    "Merged small chunk '%s' (%d lines) into previous chunk '%s'",
                    bound.chapter_title, size, result[-1].chapter_title,
                )
            else:
                result.append(bound)
            continue

        result.append(bound)

    return result


def _normalize(s: str) -> str:
    """Normalize string for fuzzy chapter title matching."""
    return (
        s.lower()
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )


# ---------------------------------------------------------------------------
# Pass implementation
# ---------------------------------------------------------------------------


class StructurePass(Pass["StructurePassInput", "StructureResult"]):
    """Identify chapter boundaries in a transcript using LLM analysis."""

    name = "structure"

    async def run(self, input: StructurePassInput, ctx: PipelineContext) -> StructureResult:
        metadata = input.metadata
        transcript = input.transcript
        transcript_text = transcript.get_text_content()

        # Empty transcript
        if not transcript_text.strip():
            return StructureResult(
                session_id=metadata.session_id,
                meeting_title=metadata.title,
                chunks=[],
                total_lines=0,
            )

        # No chapters — treat entire transcript as one chunk
        if not metadata.chapter_summaries:
            lines = transcript_text.strip().split("\n")
            return StructureResult(
                session_id=metadata.session_id,
                meeting_title=metadata.title,
                chunks=[
                    TranscriptChunk(
                        chapter_title="Full Meeting",
                        chapter_description="No chapter summaries available",
                        start_line=1,
                        end_line=len(lines),
                        content=transcript_text,
                    )
                ],
                total_lines=len(lines),
            )

        # Build prompt
        numbered_transcript, total_lines = _number_transcript_lines(transcript_text)
        chapters_json = _format_chapters_json(metadata)
        prompt = STRUCTURE_PROMPT.format(
            chapters_json=chapters_json,
            numbered_transcript=numbered_transcript,
        )

        # LLM call — structured output
        llm_output: StructurePassLLMOutput = await ctx.llm.generate_structured(
            "structure",
            [
                {"role": "system", "content": "You are a precise transcript analyzer."},
                {"role": "user", "content": prompt},
            ],
            response_format=StructurePassLLMOutput,
        )

        # Post-process boundaries
        boundaries = _resolve_overlaps(llm_output.chapters)
        pre_merge = len(boundaries)
        boundaries = _merge_small_chunks(boundaries)
        if len(boundaries) < pre_merge:
            logger.info(
                "Merged %d small chunks (< %d lines)",
                pre_merge - len(boundaries),
                MIN_CHUNK_LINES,
            )

        # Map LLM chapter titles back to metadata chapters
        chapter_map = {_normalize(c.title): c for c in metadata.chapter_summaries}

        chunks = []
        for bound in boundaries:
            chapter = chapter_map.get(_normalize(bound.chapter_title))
            if chapter is None:
                logger.warning("Unknown chapter title from LLM: %s", bound.chapter_title)
                continue
            content = _extract_lines(transcript_text, bound.start_line, bound.end_line)
            chunks.append(
                TranscriptChunk(
                    chapter_title=chapter.title,
                    chapter_description=chapter.description,
                    start_line=bound.start_line,
                    end_line=bound.end_line,
                    content=content,
                    topics=[t.text for t in chapter.topics],
                )
            )

        return StructureResult(
            session_id=metadata.session_id,
            meeting_title=metadata.title,
            chunks=chunks,
            total_lines=total_lines,
            unmatched_lines=0,
        )
