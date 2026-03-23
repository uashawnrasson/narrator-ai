"""Pydantic models for Read.ai meeting data.

Models match the Read.ai webhook JSON structure. These are pure data
structures with no business logic or external dependencies.
"""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


# -----------------------------------------------------------------------------
# Participants and Structured Extracts
# -----------------------------------------------------------------------------


class Participant(BaseModel):
    """Meeting participant."""
    model_config = ConfigDict(extra="ignore")

    name: str
    email: str = ""


class ActionItem(BaseModel):
    """Action item from meeting."""
    model_config = ConfigDict(extra="ignore")

    text: str


class KeyQuestion(BaseModel):
    """Key question from meeting."""
    model_config = ConfigDict(extra="ignore")

    text: str


class Topic(BaseModel):
    """Topic discussed in meeting."""
    model_config = ConfigDict(extra="ignore")

    text: str


class ChapterSummary(BaseModel):
    """Chapter summary from Read.ai analysis."""
    model_config = ConfigDict(extra="ignore")

    title: str
    description: str  # Note: API uses 'description', not 'summary'
    topics: list[Topic] = Field(default_factory=list)

    @field_validator("topics", mode="before")
    @classmethod
    def normalize_topics(cls, v):
        """Handle topics as either list of strings or list of Topic dicts."""
        if not v:
            return []
        return [
            {"text": item} if isinstance(item, str) else item
            for item in v
        ]


# -----------------------------------------------------------------------------
# Transcript
# -----------------------------------------------------------------------------


class SpeakerBlock(BaseModel):
    """Single speaker block in transcript (from JSON format)."""
    model_config = ConfigDict(extra="ignore")

    start_time: str  # Unix timestamp in milliseconds (as string)
    end_time: str    # Unix timestamp in milliseconds (as string)
    speaker: dict    # {"name": "Speaker Name"}
    words: str

    @property
    def speaker_name(self) -> str:
        """Extract speaker name from speaker dict."""
        return self.speaker.get("name", "Unknown")


class Transcript(BaseModel):
    """Transcript from Read.ai.

    Can be in 'text' or 'json' format:
    - text: content is a multi-line string, line_count and total_lines provided
    - json: content is the full webhook payload with speaker_blocks
    """
    model_config = ConfigDict(extra="ignore")

    session_id: str
    format: str  # "text" or "json"
    content: str | dict  # String for text format, dict for json format
    line_count: int | None = None    # Only for text format
    total_lines: int | None = None   # Only for text format

    def get_line_count(self) -> int:
        """Get line count for validation.

        For text format: uses line_count field or counts lines in content.
        For json format: counts speaker_blocks in the transcript.
        """
        if self.format == "text":
            if self.line_count is not None:
                return self.line_count
            if isinstance(self.content, str):
                return len([line for line in self.content.strip().split('\n') if line.strip()])
            return 0
        elif self.format == "json" and isinstance(self.content, dict):
            transcript = self.content.get("transcript", {})
            speaker_blocks = transcript.get("speaker_blocks", [])
            return len(speaker_blocks)
        return 0

    def get_text_content(self) -> str:
        """Get transcript as plain text.

        For text format: returns content directly.
        For json format: assembles text from speaker_blocks.
        """
        if self.format == "text" and isinstance(self.content, str):
            return self.content
        elif self.format == "json" and isinstance(self.content, dict):
            transcript = self.content.get("transcript", {})
            speaker_blocks = transcript.get("speaker_blocks", [])
            lines = []
            for block in speaker_blocks:
                speaker_name = block.get("speaker", {}).get("name", "Unknown")
                words = block.get("words", "")
                lines.append(f"{speaker_name}: {words}")
            return "\n".join(lines)
        return ""


# -----------------------------------------------------------------------------
# Meeting Metadata and Summary
# -----------------------------------------------------------------------------


class MeetingMetadata(BaseModel):
    """Full meeting metadata from Read.ai."""
    model_config = ConfigDict(extra="ignore")

    session_id: str
    title: str
    start_time: datetime
    end_time: datetime | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    report_url: str | None = None
    summary: str | None = None
    action_items: list[ActionItem] = Field(default_factory=list)
    key_questions: list[KeyQuestion] = Field(default_factory=list)
    topics: list[Topic] = Field(default_factory=list)
    chapter_summaries: list[ChapterSummary] = Field(default_factory=list)
    participants: list[Participant] = Field(default_factory=list)


class MeetingSummary(BaseModel):
    """Summary of a meeting from a list endpoint."""
    model_config = ConfigDict(extra="ignore")

    session_id: str
    title: str
    start_time: datetime
    end_time: datetime
    owner_name: str | None = None
    participant_count: int = 0
    has_summary: bool = False
