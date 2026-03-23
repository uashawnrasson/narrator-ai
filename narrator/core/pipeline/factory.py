"""Factory for building the pipeline and a convenience transformer wrapper."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from narrator.core.llm import NarratorLLM
from narrator.core.pipeline.base import Pipeline, PipelineContext
from narrator.core.pipeline.passes.narrative import NarrativeResult
from narrator.core.pipeline.passes.speaker_id import SpeakerIdPass
from narrator.core.pipeline.passes.structure import StructurePass, StructurePassInput
from narrator.core.pipeline.passes.narrative import NarrativePass
from narrator.models import MeetingMetadata, Transcript

logger = logging.getLogger(__name__)

MIN_EXPECTED_WORDS = 500


class TransformationWarning(BaseModel):
    """Warning about potential quality issues in transformation."""

    code: str
    message: str
    details: dict = Field(default_factory=dict)


class TransformationResult(BaseModel):
    """Complete transformation result with quality metadata."""

    session_id: str
    meeting_title: str
    narrative: NarrativeResult
    warnings: list[TransformationWarning] = Field(default_factory=list)

    @property
    def total_word_count(self) -> int:
        return self.narrative.total_word_count

    @property
    def has_warnings(self) -> bool:
        return len(self.warnings) > 0


def build_pipeline() -> Pipeline:
    """Assemble the three-pass transformation pipeline."""
    return Pipeline(
        passes=[
            StructurePass(),
            SpeakerIdPass(),
            NarrativePass(),
        ]
    )


class TranscriptTransformer:
    """High-level wrapper that runs the full pipeline on a transcript.

    Usage:
        transformer = TranscriptTransformer(llm_client)
        result = await transformer.transform(metadata, transcript)
        print(result.narrative.sections)
    """

    def __init__(self, llm_client: NarratorLLM) -> None:
        self._llm_client = llm_client
        self._pipeline = build_pipeline()

    async def transform(
        self, metadata: MeetingMetadata, transcript: Transcript
    ) -> TransformationResult:
        """Run the full three-pass pipeline and return the result.

        Args:
            metadata: Meeting metadata with participants and chapter summaries.
            transcript: The transcript to transform.

        Returns:
            TransformationResult with narrative sections and quality warnings.
        """
        ctx = PipelineContext(llm=self._llm_client)
        # Attach metadata so the speaker_id pass can access participants
        ctx.metadata = metadata  # type: ignore[attr-defined]

        initial_input = StructurePassInput(metadata=metadata, transcript=transcript)
        pipeline_result = await self._pipeline.run(initial_input, ctx)
        narrative_result: NarrativeResult = pipeline_result.output  # type: ignore[assignment]

        warnings: list[TransformationWarning] = []

        if narrative_result.total_word_count < MIN_EXPECTED_WORDS:
            warnings.append(
                TransformationWarning(
                    code="LOW_WORD_COUNT",
                    message=(
                        f"Output is only {narrative_result.total_word_count} words, "
                        f"expected at least {MIN_EXPECTED_WORDS}. "
                        "Possible content loss during transformation."
                    ),
                    details={
                        "word_count": narrative_result.total_word_count,
                        "threshold": MIN_EXPECTED_WORDS,
                    },
                )
            )

        if pipeline_result.partial_failures:
            warnings.append(
                TransformationWarning(
                    code="PARTIAL_FAILURE",
                    message=f"{len(pipeline_result.partial_failures)} chunk(s) failed transformation",
                    details={
                        "failed_chunks": [
                            {
                                "key": f.input_key,
                                "error": f.error,
                                "attempts": f.attempts,
                            }
                            for f in pipeline_result.partial_failures
                        ]
                    },
                )
            )

        return TransformationResult(
            session_id=metadata.session_id,
            meeting_title=metadata.title,
            narrative=narrative_result,
            warnings=warnings,
        )
