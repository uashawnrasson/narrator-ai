"""Narrative pass: transform transcript chunks into fact-dense prose.

Third pass in the three-pass pipeline. This is a CollectionPass that processes
each transcript chunk independently with per-chunk retry and partial failure
tolerance (min 50% success).
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from narrator.core.pipeline.base import CollectionPass, CollectionPassConfig, PipelineContext
from narrator.core.pipeline.models import CollectionPassResult
from narrator.core.pipeline.passes.structure import StructureResult, TranscriptChunk

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Output models
# ---------------------------------------------------------------------------


class NarrativeChunk(BaseModel):
    """A single transcript chunk transformed into narrative prose."""

    chapter_title: str
    narrative: str
    word_count: int
    original_line_count: int


class NarrativeResult(BaseModel):
    """Complete narrative transformation result."""

    session_id: str
    meeting_title: str
    sections: list[NarrativeChunk] = Field(default_factory=list)
    total_word_count: int
    original_line_count: int


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

NARRATIVE_PROMPT = """Restructure this meeting transcript into fact-dense text optimized for search retrieval. You are not summarizing - you are reorganizing and making explicit what was said.

Section: {chapter_title}
Context: {chapter_description}
{prior_context}
Transcript to restructure:
{content}

WRITING RULES:
1. Open each paragraph with the key fact, decision, or statement - not a lead-in
2. Use the exact speaker labels from the transcript. If the transcript says "Speaker 1", write "Speaker 1 noted..." — do not replace with "one participant" or other anonymous descriptors. If a speaker is identified by name in the transcript, use that name. NEVER invent or guess names.
3. State relationships only when explicitly spoken (e.g., "David proposed X, and Sarah agreed because she said...") - do not infer intent or reasoning
4. Include referenced context inline: instead of "the timeline was discussed", write "the Q1 timeline (targeting March 15) was discussed"
5. PRESERVE ALL SUBSTANTIVE CONTENT - do not summarize, condense, or omit details. Your output should be LONGER than a summary, not shorter. Err on the side of verbosity.

MANDATORY PRESERVATION - these categories MUST appear in your output if present in the transcript:
- Specific dollar figures, revenue numbers, and financial metrics (e.g., "$2M pipeline", "15% growth")
- Named initiatives, products, experiments, and opportunities (e.g., "Luna project", "JC's hardware experiment")
- Person-to-person assignments and ownership statements (e.g., "Dana will own the rollout")
- Concrete next steps, deadlines, and commitments (e.g., "review scheduled for Friday")
- Dissenting opinions or unresolved disagreements

If you find yourself writing "several initiatives were discussed" or "various financial metrics were reviewed", STOP - replace with the actual initiatives and metrics.

CONSTRAINTS:
- ONLY restructure content from the transcript text above. Do NOT add, repeat, or reconstruct any dialogue or events from other sections or from the PRIOR SECTIONS CONTEXT. If a statement does not appear in the "Transcript to restructure" block, it MUST NOT appear in your output
- Do not add interpretation, inference, or synthesis
- Do not use phrases like "the meeting covered" or "they discussed" - state what was actually said
- Do NOT include inline timestamps from the transcript. Omit all ISO timestamps, time codes, and similar temporal markers — they clutter the prose and add no value

Return ONLY the restructured content, no headers or labels."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _count_words(text: str) -> int:
    """Count words in text using whitespace split."""
    return len(text.split())


def _count_lines(chunk: TranscriptChunk) -> int:
    """Calculate line count from chunk's line range."""
    return chunk.end_line - chunk.start_line + 1


def _build_prior_context(
    completed_sections: list[NarrativeChunk], max_words: int = 150
) -> str:
    """Build compact context block from already-transformed sections.

    Uses the tail of the immediately preceding section to provide
    cross-chapter continuity without repeating full content.
    """
    if not completed_sections:
        return ""

    last_section = completed_sections[-1]
    words = last_section.narrative.split()
    tail_words = words[-min(100, len(words)):]
    preview = " ".join(tail_words)
    if len(words) > 100:
        preview = "..." + preview

    return (
        f"\nPRIOR SECTION CONTEXT (ending of '{last_section.chapter_title}'):\n"
        f"{preview}\n"
    )


# ---------------------------------------------------------------------------
# Pass implementation
# ---------------------------------------------------------------------------


class NarrativePass(CollectionPass["StructureResult", "NarrativeChunk", "NarrativeResult"]):
    """Transform transcript chunks into narrative prose with per-chunk retry."""

    name = "narrative"
    config = CollectionPassConfig(max_retries=2, min_success_ratio=0.5)

    def get_items(self, input: StructureResult) -> list[tuple[str, Any]]:
        return [(chunk.chapter_title, chunk) for chunk in input.chunks]

    async def process_item(
        self,
        key: str,
        item: Any,
        ctx: PipelineContext,
        prior_results: list[NarrativeChunk],
    ) -> NarrativeChunk:
        chunk: TranscriptChunk = item
        prior_context = _build_prior_context(prior_results)

        prompt = NARRATIVE_PROMPT.format(
            chapter_title=chunk.chapter_title,
            chapter_description=chunk.chapter_description,
            content=chunk.content,
            prior_context=prior_context,
        )

        narrative = await ctx.llm.generate(
            "narrative",
            [{"role": "user", "content": prompt}],
        )

        return NarrativeChunk(
            chapter_title=chunk.chapter_title,
            narrative=narrative,
            word_count=_count_words(narrative),
            original_line_count=_count_lines(chunk),
        )

    def assemble_result(
        self, input: StructureResult, result: CollectionPassResult
    ) -> NarrativeResult:
        total_word_count = sum(s.word_count for s in result.succeeded)
        return NarrativeResult(
            session_id=input.session_id,
            meeting_title=input.meeting_title,
            sections=result.succeeded,
            total_word_count=total_word_count,
            original_line_count=input.total_lines,
        )
