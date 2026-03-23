"""Tests for the local input adapter."""

import json
from pathlib import Path

import pytest

from narrator.input.local import LocalInput
from narrator.input.base import TranscriptFile


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    return inbox


def test_list_pending_finds_json(inbox: Path) -> None:
    meeting = {
        "session_id": "abc123",
        "title": "Weekly Standup",
        "transcript": {"speaker_blocks": [{"words": "Hello"}]},
    }
    (inbox / "standup.json").write_text(json.dumps(meeting))
    adapter = LocalInput(dir=inbox, formats=["json"])
    files = adapter.list_pending()
    assert len(files) == 1
    assert files[0].path == inbox / "standup.json"
    assert files[0].format == "json"


def test_list_pending_finds_multiple_formats(inbox: Path) -> None:
    (inbox / "meeting.txt").write_text("Speaker 1: Hello")
    (inbox / "meeting.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nHello")
    (inbox / "meeting.json").write_text('{"title": "Test"}')
    (inbox / "notes.md").write_text("# Notes")  # Should be ignored
    adapter = LocalInput(dir=inbox, formats=["txt", "vtt", "json"])
    files = adapter.list_pending()
    assert len(files) == 3


def test_list_pending_empty_dir(inbox: Path) -> None:
    adapter = LocalInput(dir=inbox, formats=["json"])
    assert adapter.list_pending() == []


def test_mark_processed_move(inbox: Path, tmp_path: Path) -> None:
    done = tmp_path / "done"
    done.mkdir()
    (inbox / "meeting.json").write_text('{"title": "Test"}')
    adapter = LocalInput(dir=inbox, formats=["json"], after_processing="move", processed_dir=done)
    files = adapter.list_pending()
    adapter.mark_processed(files[0])
    assert not (inbox / "meeting.json").exists()
    assert (done / "meeting.json").exists()


def test_mark_processed_delete(inbox: Path) -> None:
    (inbox / "meeting.json").write_text('{"title": "Test"}')
    adapter = LocalInput(dir=inbox, formats=["json"], after_processing="delete")
    files = adapter.list_pending()
    adapter.mark_processed(files[0])
    assert not (inbox / "meeting.json").exists()


def test_mark_processed_keep(inbox: Path) -> None:
    (inbox / "meeting.json").write_text('{"title": "Test"}')
    adapter = LocalInput(dir=inbox, formats=["json"], after_processing="keep")
    files = adapter.list_pending()
    adapter.mark_processed(files[0])
    assert (inbox / "meeting.json").exists()
