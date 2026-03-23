"""End-to-end integration test for the full narrator pipeline.

Exercises the complete flow from a Read.ai JSON file on disk through
config loading, processor orchestration, LLM pipeline (mocked), output
writing, state tracking, and input file disposition.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import aiosqlite
import pytest
import yaml

from narrator.config import NarratorConfig, load_config
from narrator.core.pipeline.passes.narrative import NarrativeChunk, NarrativeResult
from narrator.core.pipeline.passes.speaker_id import SpeakerIdLLMOutput, SpeakerMatch
from narrator.core.pipeline.passes.structure import (
    ChapterBoundary,
    StructurePassLLMOutput,
)
from narrator.processor import NarratorProcessor


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE_JSON_TRANSCRIPT = {
    "session_id": "integ-001",
    "title": "Product Roadmap Review",
    "start_time": "2026-03-22T10:00:00Z",
    "end_time": "2026-03-22T10:45:00Z",
    "owner_name": "Alice Chen",
    "owner_email": "alice@example.com",
    "summary": "Team reviewed Q2 product roadmap priorities.",
    "participants": [
        {"name": "Alice Chen", "email": "alice@example.com"},
        {"name": "Bob Martinez", "email": "bob@example.com"},
        {"name": "Conference Room (Room - Abbey Road) - Speaker 1", "email": ""},
    ],
    "chapter_summaries": [
        {
            "title": "Q2 Priorities",
            "description": "Discussion of top priorities for Q2.",
            "topics": ["roadmap", "priorities"],
        },
        {
            "title": "Resource Allocation",
            "description": "Planning team assignments for the quarter.",
            "topics": ["staffing", "budget"],
        },
    ],
    "transcript": {
        "session_id": "integ-001",
        "format": "json",
        "speaker_blocks": [
            {
                "start_time": "0",
                "end_time": "5000",
                "speaker": {"name": "Alice Chen"},
                "words": "Let's review the Q2 roadmap. Our top priority is the Luna project.",
            },
            {
                "start_time": "5000",
                "end_time": "10000",
                "speaker": {"name": "Bob Martinez"},
                "words": "I agree. Luna should ship by end of April. We have $2M allocated.",
            },
            {
                "start_time": "10000",
                "end_time": "15000",
                "speaker": {"name": "Conference Room (Room - Abbey Road) - Speaker 1"},
                "words": "What about the mobile integration? That was on the list too.",
            },
            {
                "start_time": "15000",
                "end_time": "20000",
                "speaker": {"name": "Alice Chen"},
                "words": "Mobile integration is second priority. We need to staff up first.",
            },
            {
                "start_time": "20000",
                "end_time": "25000",
                "speaker": {"name": "Bob Martinez"},
                "words": "I can move two engineers from the platform team to mobile.",
            },
            {
                "start_time": "25000",
                "end_time": "30000",
                "speaker": {"name": "Conference Room (Room - Abbey Road) - Speaker 1"},
                "words": "That works. Let's finalize staffing by Friday.",
            },
            {
                "start_time": "30000",
                "end_time": "35000",
                "speaker": {"name": "Alice Chen"},
                "words": "Agreed. I'll send a staffing proposal to the group by Wednesday.",
            },
            {
                "start_time": "35000",
                "end_time": "40000",
                "speaker": {"name": "Bob Martinez"},
                "words": "We should also loop in the design team for the mobile project.",
            },
            {
                "start_time": "40000",
                "end_time": "45000",
                "speaker": {"name": "Alice Chen"},
                "words": "Good point. I'll set up a kickoff meeting for next Monday.",
            },
            {
                "start_time": "45000",
                "end_time": "50000",
                "speaker": {"name": "Bob Martinez"},
                "words": "Let's make sure we have the budget approved before then.",
            },
        ],
    },
}

CANNED_NARRATIVE_TEXT = (
    "Alice Chen opened the meeting by proposing a review of the Q2 roadmap, "
    "identifying the Luna project as the top priority. Bob Martinez concurred, "
    "noting a target ship date of end of April with $2M allocated. "
    "Speaker 1 raised the question of mobile integration, which was also "
    "on the priority list. Alice clarified that mobile integration ranks "
    "second, pending staffing increases. Bob offered to reassign two engineers "
    "from the platform team to mobile. Speaker 1 agreed and proposed "
    "finalizing staffing decisions by Friday."
)


def _build_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create inbox, output, and done directories."""
    inbox = tmp_path / "inbox"
    output = tmp_path / "output"
    done = tmp_path / "done"
    inbox.mkdir()
    output.mkdir()
    done.mkdir()
    return inbox, output, done


def _write_config(
    tmp_path: Path,
    inbox: Path,
    output: Path,
    done: Path,
    after_processing: str = "move",
) -> Path:
    """Write a narrator.yaml config file and return its path."""
    config_data = {
        "input": {
            "dir": str(inbox),
            "formats": ["txt", "vtt", "json"],
            "after_processing": after_processing,
            "processed_dir": str(done),
        },
        "output": {
            "adapter": "local",
            "dir": str(output),
            "frontmatter": True,
        },
        "llm": {
            "provider": "openai",
            "model": "gpt-4.1-mini",
            "api_key": "test-key-integration",
        },
    }
    config_path = tmp_path / "narrator.yaml"
    config_path.write_text(yaml.dump(config_data), encoding="utf-8")
    return config_path


def _write_source_file(inbox: Path, filename: str = "meeting.json") -> Path:
    """Write the sample transcript JSON to inbox and return the path."""
    source = inbox / filename
    source.write_text(json.dumps(SAMPLE_JSON_TRANSCRIPT), encoding="utf-8")
    return source


# ---------------------------------------------------------------------------
# Mock helpers — canned LLM responses for each pipeline pass
# ---------------------------------------------------------------------------


def _make_structure_output() -> StructurePassLLMOutput:
    """Return canned structure pass output with two chapter boundaries.

    Each chunk must be >= MIN_CHUNK_LINES (5) to avoid being merged.
    The sample transcript has 10 speaker blocks (10 lines).
    """
    return StructurePassLLMOutput(
        chapters=[
            ChapterBoundary(chapter_title="Q2 Priorities", start_line=1, end_line=5),
            ChapterBoundary(chapter_title="Resource Allocation", start_line=6, end_line=10),
        ]
    )


def _make_speaker_id_output() -> SpeakerIdLLMOutput:
    """Return canned speaker ID output — maps Speaker 1 to a participant."""
    return SpeakerIdLLMOutput(
        mappings=[],
        unmapped=["Speaker 1"],
    )


def _make_narrative_text() -> str:
    """Return canned narrative prose."""
    return CANNED_NARRATIVE_TEXT


def _mock_generate_side_effect(pass_name: str, messages: list[dict]) -> str:
    """Side effect for NarratorLLM.generate — returns canned narrative."""
    return _make_narrative_text()


def _mock_generate_structured_side_effect(
    pass_name: str, messages: list[dict], response_format: type
) -> object:
    """Side effect for NarratorLLM.generate_structured — returns the right type per pass."""
    if pass_name == "structure":
        return _make_structure_output()
    if pass_name == "speaker_id":
        return _make_speaker_id_output()
    raise ValueError(f"Unexpected structured call for pass: {pass_name}")


# ---------------------------------------------------------------------------
# Integration tests
# ---------------------------------------------------------------------------


class TestFullPipelineIntegration:
    """End-to-end tests exercising the full pipeline with mocked LLM."""

    async def test_json_file_to_output_with_move(self, tmp_path: Path) -> None:
        """Full pipeline: JSON in inbox -> narrative in output, source moved to done."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="move")
        source_file = _write_source_file(inbox)

        # Load config through the real loader
        config = load_config(config_path)
        processor = NarratorProcessor(config)

        # Mock LLM at the client level (generate + generate_structured)
        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        # Re-create transformer with the mocked LLM so pipeline uses it
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        # Run the full pipeline
        results = await processor.process_all()

        # --- Assertions ---

        # 1. One result, success
        assert len(results) == 1
        result = results[0]
        assert result.success, f"Expected success but got error: {result.error}"
        assert result.source_file == "meeting.json"

        # 2. Output file exists
        assert result.output_path is not None
        output_file = Path(result.output_path)
        assert output_file.exists(), f"Output file not found: {output_file}"

        # 3. Output file contains narrative text
        content = output_file.read_text(encoding="utf-8")
        assert "Luna project" in content
        assert "Product Roadmap Review" in content

        # 4. Frontmatter present
        assert content.startswith("---\n")
        assert "title: Product Roadmap Review" in content
        assert "model: gpt-4.1-mini" in content
        assert "source_file: meeting.json" in content

        # 5. Source file was moved to done dir
        assert not source_file.exists(), "Source file should have been moved"
        assert (done / "meeting.json").exists(), "Source file should be in done dir"

        # 6. State DB shows the file as processed
        state_db_path = output / ".narrator" / "state.db"
        assert state_db_path.exists(), "State DB should have been created"
        async with aiosqlite.connect(state_db_path) as conn:
            cursor = await conn.execute(
                "SELECT source_file, output_path, model FROM processed_files WHERE source_file = ?",
                ("meeting.json",),
            )
            row = await cursor.fetchone()
            assert row is not None, "meeting.json should be in state DB"
            assert row[0] == "meeting.json"
            assert row[2] == "gpt-4.1-mini"

    async def test_json_file_with_keep(self, tmp_path: Path) -> None:
        """With after_processing=keep, the source file remains in inbox."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        source_file = _write_source_file(inbox)

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        results = await processor.process_all()

        assert len(results) == 1
        assert results[0].success
        # Source file stays in inbox
        assert source_file.exists(), "Source file should remain with after_processing=keep"

    async def test_already_processed_is_skipped(self, tmp_path: Path) -> None:
        """Running process_all twice skips already-processed files."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        _write_source_file(inbox)

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        # First run: processes the file
        results1 = await processor.process_all()
        assert len(results1) == 1
        assert results1[0].success

        # Second run: file already in state DB, should be skipped
        results2 = await processor.process_all()
        assert len(results2) == 0

    async def test_multiple_files_processed(self, tmp_path: Path) -> None:
        """Multiple files in inbox are all processed."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        _write_source_file(inbox, "meeting1.json")
        _write_source_file(inbox, "meeting2.json")

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        results = await processor.process_all()

        assert len(results) == 2
        assert all(r.success for r in results)
        # Both output files exist
        for r in results:
            assert Path(r.output_path).exists()

    async def test_output_contains_all_narrative_sections(self, tmp_path: Path) -> None:
        """Output document includes narrative sections with chapter headings."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        _write_source_file(inbox)

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        results = await processor.process_all()
        assert results[0].success

        content = Path(results[0].output_path).read_text(encoding="utf-8")
        # The narrative pass is called per-chunk — we should see chapter headings
        # assembled by _assemble_narrative in the processor
        assert "## Q2 Priorities" in content
        assert "## Resource Allocation" in content

    async def test_progress_callback_fires(self, tmp_path: Path) -> None:
        """on_progress callback is called with (filename, 'complete', output_path)."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        _write_source_file(inbox)

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        progress_calls: list[tuple[str, str, str]] = []
        processor.on_progress = lambda f, s, d: progress_calls.append((f, s, d))

        results = await processor.process_all()
        assert results[0].success

        assert len(progress_calls) == 1
        assert progress_calls[0][0] == "meeting.json"
        assert progress_calls[0][1] == "complete"

    async def test_force_reprocesses_completed_file(self, tmp_path: Path) -> None:
        """With force=True, already-processed files are reprocessed."""
        inbox, output, done = _build_dirs(tmp_path)
        config_path = _write_config(tmp_path, inbox, output, done, after_processing="keep")
        _write_source_file(inbox)

        config = load_config(config_path)
        processor = NarratorProcessor(config)

        processor.llm.generate = AsyncMock(side_effect=_mock_generate_side_effect)
        processor.llm.generate_structured = AsyncMock(
            side_effect=_mock_generate_structured_side_effect
        )
        from narrator.core.pipeline.factory import TranscriptTransformer

        processor.transformer = TranscriptTransformer(processor.llm)

        # First run
        results1 = await processor.process_all()
        assert len(results1) == 1

        # Force reprocess
        results2 = await processor.process_all(force=True)
        assert len(results2) == 1
        assert results2[0].success
