"""Tests for the top-level processor orchestrator."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from narrator.processor import NarratorProcessor, ProcessResult


# ---------------------------------------------------------------------------
# ProcessResult
# ---------------------------------------------------------------------------


async def test_process_result_structure() -> None:
    result = ProcessResult(
        source_file="test.json",
        output_path="2026-03-22-test.md",
        success=True,
    )
    assert result.success
    assert result.error is None


async def test_process_result_failure() -> None:
    result = ProcessResult(
        source_file="bad.json",
        success=False,
        error="parse error",
    )
    assert not result.success
    assert result.error == "parse error"
    assert result.output_path is None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_json_transcript(path: Path) -> None:
    """Write a minimal Read.ai-style JSON transcript file."""
    data = {
        "session_id": "abc-123",
        "title": "Team Standup",
        "start_time": "2026-03-22T09:00:00Z",
        "end_time": "2026-03-22T09:30:00Z",
        "participants": [{"name": "Alice"}, {"name": "Bob"}],
        "summary": "Short standup.",
        "transcript": {
            "session_id": "abc-123",
            "format": "json",
            "speaker_blocks": [
                {
                    "start_time": "0",
                    "end_time": "1000",
                    "speaker": {"name": "Alice"},
                    "words": "Hello everyone.",
                },
            ],
        },
    }
    path.write_text(json.dumps(data), encoding="utf-8")


def _write_txt_transcript(path: Path) -> None:
    """Write a plain text transcript file."""
    path.write_text("Alice: Hello everyone.\nBob: Hi Alice.", encoding="utf-8")


def _make_config(tmp_path: Path) -> dict:
    """Return kwargs for a minimal NarratorConfig."""
    inbox = tmp_path / "inbox"
    outbox = tmp_path / "output"
    inbox.mkdir()
    outbox.mkdir()
    return {
        "input": {"dir": str(inbox), "formats": ["txt", "vtt", "json"], "after_processing": "keep"},
        "output": {"dir": str(outbox), "frontmatter": True},
        "llm": {"provider": "openai", "model": "gpt-4.1-mini", "api_key": "test-key"},
    }


# ---------------------------------------------------------------------------
# process_file — JSON input
# ---------------------------------------------------------------------------


async def test_process_file_json_success(tmp_path: Path) -> None:
    """Happy path: JSON transcript -> narrative -> saved document."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    # Write a JSON transcript
    json_file = Path(config.input.dir) / "meeting.json"
    _write_json_transcript(json_file)

    # Mock the transformer to skip actual LLM calls
    mock_narrative = MagicMock()
    mock_narrative.sections = [
        MagicMock(chapter_title="Standup", narrative="Alice greeted everyone.")
    ]
    mock_result = MagicMock()
    mock_result.narrative = mock_narrative
    processor.transformer.transform = AsyncMock(return_value=mock_result)

    # Mock state_db so it doesn't need a real SQLite DB
    processor.state_db.initialize = AsyncMock()
    processor.state_db.mark_processed = AsyncMock()

    from narrator.input.base import TranscriptFile

    file = TranscriptFile(path=json_file, format="json")
    result = await processor.process_file(file)

    assert result.success
    assert result.error is None
    assert result.output_path is not None
    assert Path(result.output_path).exists()


# ---------------------------------------------------------------------------
# process_file — plain text input
# ---------------------------------------------------------------------------


async def test_process_file_txt_success(tmp_path: Path) -> None:
    """Plain text transcript -> narrative -> saved document."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    txt_file = Path(config.input.dir) / "notes.txt"
    _write_txt_transcript(txt_file)

    mock_narrative = MagicMock()
    mock_narrative.sections = [
        MagicMock(chapter_title="Discussion", narrative="Alice and Bob exchanged greetings.")
    ]
    mock_result = MagicMock()
    mock_result.narrative = mock_narrative
    processor.transformer.transform = AsyncMock(return_value=mock_result)

    processor.state_db.initialize = AsyncMock()
    processor.state_db.mark_processed = AsyncMock()

    from narrator.input.base import TranscriptFile

    file = TranscriptFile(path=txt_file, format="txt")
    result = await processor.process_file(file)

    assert result.success
    assert result.output_path is not None


# ---------------------------------------------------------------------------
# process_file — error handling
# ---------------------------------------------------------------------------


async def test_process_file_returns_error_on_failure(tmp_path: Path) -> None:
    """Transformer exception -> ProcessResult(success=False)."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    txt_file = Path(config.input.dir) / "broken.txt"
    _write_txt_transcript(txt_file)

    processor.transformer.transform = AsyncMock(side_effect=RuntimeError("LLM exploded"))
    processor.state_db.initialize = AsyncMock()

    from narrator.input.base import TranscriptFile

    file = TranscriptFile(path=txt_file, format="txt")
    result = await processor.process_file(file)

    assert not result.success
    assert "LLM exploded" in (result.error or "")


# ---------------------------------------------------------------------------
# process_all
# ---------------------------------------------------------------------------


async def test_process_all_skips_already_processed(tmp_path: Path) -> None:
    """Files already in state_db should be skipped unless force=True."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    txt_file = Path(config.input.dir) / "done.txt"
    _write_txt_transcript(txt_file)

    processor.state_db.initialize = AsyncMock()
    processor.state_db.is_processed = AsyncMock(return_value=True)

    # transform should never be called
    processor.transformer.transform = AsyncMock()

    results = await processor.process_all(force=False)
    assert len(results) == 0
    processor.transformer.transform.assert_not_called()


async def test_process_all_processes_pending(tmp_path: Path) -> None:
    """Unprocessed files go through the pipeline."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    txt_file = Path(config.input.dir) / "new.txt"
    _write_txt_transcript(txt_file)

    processor.state_db.initialize = AsyncMock()
    processor.state_db.is_processed = AsyncMock(return_value=False)
    processor.state_db.mark_processed = AsyncMock()

    mock_narrative = MagicMock()
    mock_narrative.sections = [
        MagicMock(chapter_title="Chat", narrative="Some narrative text.")
    ]
    mock_result = MagicMock()
    mock_result.narrative = mock_narrative
    processor.transformer.transform = AsyncMock(return_value=mock_result)

    results = await processor.process_all(force=False)
    assert len(results) == 1
    assert results[0].success


# ---------------------------------------------------------------------------
# Progress callback
# ---------------------------------------------------------------------------


async def test_progress_callback_called(tmp_path: Path) -> None:
    """on_progress callback fires on success."""
    from narrator.config import NarratorConfig

    cfg_data = _make_config(tmp_path)
    config = NarratorConfig(**cfg_data)
    processor = NarratorProcessor(config)

    txt_file = Path(config.input.dir) / "cb.txt"
    _write_txt_transcript(txt_file)

    mock_narrative = MagicMock()
    mock_narrative.sections = [
        MagicMock(chapter_title="Section", narrative="Narrative here.")
    ]
    mock_result = MagicMock()
    mock_result.narrative = mock_narrative
    processor.transformer.transform = AsyncMock(return_value=mock_result)

    processor.state_db.initialize = AsyncMock()
    processor.state_db.mark_processed = AsyncMock()

    callback = MagicMock()
    processor.on_progress = callback

    from narrator.input.base import TranscriptFile

    file = TranscriptFile(path=txt_file, format="txt")
    await processor.process_file(file)

    callback.assert_called_once()
    args = callback.call_args[0]
    assert args[0] == "cb.txt"
    assert args[1] == "complete"
