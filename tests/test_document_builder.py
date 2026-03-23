"""Tests for the document builder."""

from narrator.core.document.builder import DocumentBuilder
from narrator.models import MeetingMetadata


def test_build_document_from_readai_json() -> None:
    metadata = MeetingMetadata(
        session_id="abc123",
        title="Weekly Standup",
        start_time="2026-03-22T10:00:00Z",
        participants=[{"name": "Alice"}, {"name": "Bob"}],
        summary="Team discussed Q1 goals.",
    )
    builder = DocumentBuilder(model_name="gpt-4.1-mini")
    doc = builder.build(
        metadata=metadata,
        narrative="The team met to discuss quarterly objectives. Alice presented the roadmap.",
        source_file="standup.json",
    )
    assert doc.filename.startswith("2026-03-22")
    assert doc.metadata.title == "Weekly Standup"
    assert "Alice" in doc.metadata.participants
    assert "quarterly objectives" in doc.content


def test_filename_generation_slug() -> None:
    metadata = MeetingMetadata(
        session_id="def456",
        title="Product Design Review Meeting",
        start_time="2026-03-20T14:00:00Z",
    )
    builder = DocumentBuilder(model_name="gpt-4.1-mini")
    doc = builder.build(metadata=metadata, narrative="Content.", source_file="review.json")
    assert "product-design-review" in doc.filename
    assert doc.filename.endswith(".md")


def test_filename_generation_1_on_1() -> None:
    metadata = MeetingMetadata(
        session_id="ghi789",
        title="1:1 Meeting",
        start_time="2026-03-21T09:00:00Z",
        participants=[{"name": "Alice"}, {"name": "Bob"}],
    )
    builder = DocumentBuilder(model_name="gpt-4.1-mini")
    doc = builder.build(metadata=metadata, narrative="Content.", source_file="1on1.json")
    assert "alice" in doc.filename.lower() or "bob" in doc.filename.lower()
