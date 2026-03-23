"""DocumentBuilder for assembling meeting documents.

Assembles MeetingDocument from MeetingMetadata and a narrative string,
with smart filename generation and content assembly.
"""

from __future__ import annotations

import re

from narrator.core.document.models import DocumentMetadata, MeetingDocument
from narrator.models import MeetingMetadata, Participant

__all__ = ["DocumentBuilder"]


# Generic meeting terms to strip from filenames — keeps slugs meaningful
GENERIC_TERMS = frozenset([
    "meeting", "call", "discussion", "chat", "sync", "standup",
    "catchup", "catch-up", "check-in", "checkin", "session",
    "weekly", "daily", "monthly",
])

# Common filler words to strip from slugs
COMMON_WORDS = frozenset([
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "have", "in", "is", "it", "of", "on", "or", "that", "the",
    "this", "to", "was", "were", "will", "with", "we", "our",
])


def _slugify(text: str) -> str:
    """Convert text to a lowercase hyphen-separated slug."""
    slug = re.sub(r"[^\w\s-]", "", text.lower())
    slug = re.sub(r"[-\s]+", "-", slug)
    return slug.strip("-")


def _extract_meaningful_words(text: str) -> list[str]:
    """Extract meaningful words from text, filtering filler and generic terms."""
    cleaned = re.sub(r"[^\w\s]", " ", text)
    words = cleaned.lower().split()
    return [
        w for w in words
        if w not in COMMON_WORDS
        and w not in GENERIC_TERMS
        and len(w) > 1
    ]


def _extract_participant_names(participants: list) -> list[str]:
    """Extract name strings from a list of Participant objects or dicts."""
    names: list[str] = []
    for p in participants:
        if isinstance(p, Participant):
            name = p.name
        elif isinstance(p, dict):
            name = p.get("name", "")
        else:
            name = str(p)
        name = name.strip()
        if name:
            names.append(name)
    return names


def _is_one_on_one(title: str, participants: list[str]) -> bool:
    """Return True if this looks like a 1:1 meeting."""
    title_lower = title.lower()
    # Title explicitly calls it a 1:1 or 1-on-1
    if "1:1" in title_lower or "1-on-1" in title_lower or "one on one" in title_lower:
        return True
    # Exactly two participants
    return len(participants) == 2


class DocumentBuilder:
    """Builds a MeetingDocument from metadata, a narrative, and a source file name.

    Keeps all logic generic — no company-specific filtering or name corrections.
    """

    def __init__(self, model_name: str) -> None:
        """Store the model name used to generate the narrative."""
        self._model_name = model_name

    def build(
        self,
        metadata: MeetingMetadata,
        narrative: str,
        source_file: str,
    ) -> MeetingDocument:
        """Assemble and return a MeetingDocument.

        Args:
            metadata: Meeting metadata (title, start_time, participants, …).
            narrative: Pre-generated narrative prose for the meeting.
            source_file: Original source filename (for provenance).

        Returns:
            Fully assembled MeetingDocument ready for output.
        """
        date_str = metadata.start_time.strftime("%Y-%m-%d")
        participant_names = _extract_participant_names(metadata.participants)

        filename = self._generate_filename(
            date_str=date_str,
            title=metadata.title,
            participants=participant_names,
        )

        doc_metadata = DocumentMetadata(
            date=date_str,
            title=metadata.title,
            participants=participant_names,
            source_file=source_file,
            model=self._model_name,
        )

        content = self._assemble_content(title=metadata.title, narrative=narrative)

        return MeetingDocument(
            metadata=doc_metadata,
            filename=filename,
            content=content,
        )

    # -------------------------------------------------------------------------
    # Filename generation
    # -------------------------------------------------------------------------

    def _generate_filename(
        self,
        date_str: str,
        title: str,
        participants: list[str],
    ) -> str:
        """Generate a smart filename.

        - 1:1 meetings: YYYY-MM-DD-name1-name2-1-1.md  (names sorted)
        - Group meetings: YYYY-MM-DD-slug-from-title.md (3-6 meaningful words)
        """
        if _is_one_on_one(title, participants):
            slug = self._one_on_one_slug(title, participants)
        else:
            slug = self._title_slug(title)

        # Guard against runaway lengths
        if len(slug) > 60:
            slug = slug[:60].rsplit("-", 1)[0]

        return f"{date_str}-{slug}.md"

    def _one_on_one_slug(self, title: str, participants: list[str]) -> str:
        """Build a 1:1 slug from participant first names."""
        if participants:
            # Use first names, sorted for determinism
            first_names = sorted(name.split()[0].lower() for name in participants)
            return "-".join(first_names) + "-1-1"
        # No participants — fall back to title slug + 1-1 suffix
        base = self._title_slug(title)
        return f"{base}-1-1" if base else "1-1"

    def _title_slug(self, title: str) -> str:
        """Derive a slug from the meeting title, filtering generic words."""
        words = _extract_meaningful_words(title)
        words = words[:6]  # Limit to 6 meaningful words
        if not words:
            return _slugify(title) or "untitled"
        return "-".join(words)

    # -------------------------------------------------------------------------
    # Content assembly
    # -------------------------------------------------------------------------

    def _assemble_content(self, title: str, narrative: str) -> str:
        """Assemble final document content: heading + narrative."""
        return f"# {title}\n\n{narrative}"
