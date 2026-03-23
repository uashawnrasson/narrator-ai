"""Tests for the local output adapter."""

from pathlib import Path

import pytest

from narrator.core.document.models import MeetingDocument, DocumentMetadata
from narrator.output.local import LocalOutput


@pytest.fixture
def output_dir(tmp_path: Path) -> Path:
    out = tmp_path / "narratives"
    out.mkdir()
    return out


@pytest.fixture
def sample_doc() -> MeetingDocument:
    return MeetingDocument(
        metadata=DocumentMetadata(
            date="2026-03-22",
            title="Weekly Standup",
            participants=["Alice", "Bob"],
            source_file="standup.json",
            model="gpt-4.1-mini",
        ),
        filename="2026-03-22-weekly-standup.md",
        content="# Weekly Standup\n\nThe team discussed progress on Q1 goals.",
    )


async def test_save_writes_file(output_dir: Path, sample_doc: MeetingDocument) -> None:
    adapter = LocalOutput(dir=output_dir, frontmatter=True)
    path = await adapter.save(sample_doc)
    assert Path(path).exists()
    text = Path(path).read_text()
    assert "Weekly Standup" in text
    assert "---" in text  # Frontmatter delimiter


async def test_save_without_frontmatter(output_dir: Path, sample_doc: MeetingDocument) -> None:
    adapter = LocalOutput(dir=output_dir, frontmatter=False)
    path = await adapter.save(sample_doc)
    text = Path(path).read_text()
    assert not text.startswith("---")


async def test_exists_check(output_dir: Path, sample_doc: MeetingDocument) -> None:
    adapter = LocalOutput(dir=output_dir)
    assert not await adapter.exists(sample_doc.filename)
    await adapter.save(sample_doc)
    assert await adapter.exists(sample_doc.filename)


async def test_collision_appends_suffix(output_dir: Path, sample_doc: MeetingDocument) -> None:
    adapter = LocalOutput(dir=output_dir)
    path1 = await adapter.save(sample_doc)
    path2 = await adapter.save(sample_doc)
    assert path1 != path2
    assert "rerun-1" in path2
