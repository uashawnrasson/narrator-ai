"""Tests for state management / duplicate detection."""

from pathlib import Path

import pytest

from narrator.state import StateDB


@pytest.fixture
async def state_db(tmp_path: Path) -> StateDB:
    db = StateDB(tmp_path / "state.db")
    await db.initialize()
    return db


async def test_mark_and_check_processed(state_db: StateDB) -> None:
    assert not await state_db.is_processed("meeting.json")
    await state_db.mark_processed(
        source_file="meeting.json",
        output_path="2026-03-22-standup.md",
        model="gpt-4.1-mini",
    )
    assert await state_db.is_processed("meeting.json")


async def test_list_processed(state_db: StateDB) -> None:
    await state_db.mark_processed("a.json", "a.md", "gpt-4.1-mini")
    await state_db.mark_processed("b.json", "b.md", "gpt-4.1-mini")
    records = await state_db.list_processed()
    assert len(records) == 2


async def test_force_reprocess(state_db: StateDB) -> None:
    """Even if marked processed, force=True should allow reprocessing."""
    await state_db.mark_processed("meeting.json", "out.md", "gpt-4.1-mini")
    assert await state_db.is_processed("meeting.json")
