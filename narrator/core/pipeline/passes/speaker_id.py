"""Speaker identification pass: map generic labels to real names.

Second pass in the three-pass pipeline. Analyzes the full transcript to map
generic speaker labels (e.g., "Conference Room - Speaker 1") to real
participant names using LLM analysis of dialogue context clues.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from narrator.core.pipeline.base import Pass, PipelineContext
from narrator.core.pipeline.passes.structure import StructureResult
from narrator.models import MeetingMetadata

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Speaker label detection
# ---------------------------------------------------------------------------

# Regex to match conference room speaker labels
# e.g., "Conference Room (Room - Abbey Road) - Speaker 1"
CONF_ROOM_PATTERN = re.compile(
    r"Conference Room\s*\([^)]+\)\s*-\s*(Speaker \d+)"
)


def extract_speaker_labels(transcript: str) -> list[str]:
    """Extract unique generic speaker labels from transcript.

    Finds "Conference Room (...) - Speaker N" and "UNKNOWN_SPEAKER" labels.
    Named speakers (e.g., "Noah Fox") are excluded.

    Returns:
        Sorted list of unique generic speaker labels.
    """
    labels: set[str] = set()

    for match in CONF_ROOM_PATTERN.finditer(transcript):
        labels.add(match.group(1))

    if "UNKNOWN_SPEAKER" in transcript:
        labels.add("UNKNOWN_SPEAKER")

    return sorted(labels)


def extract_participant_names(metadata: MeetingMetadata) -> list[str] | None:
    """Extract participant names from meeting metadata.

    Filters conference rooms and returns clean name list.

    Returns:
        List of participant names, or None if no participants.
    """
    if not metadata.participants:
        return None

    names = []
    for participant in metadata.participants:
        name_lower = participant.name.lower()
        email_lower = participant.email.lower() if participant.email else ""

        # Skip conference rooms
        if (
            name_lower.startswith("room -")
            or name_lower.startswith("room-")
            or "conference" in name_lower
            or "_room@" in email_lower
            or "room_" in email_lower
            or email_lower.startswith("room@")
        ):
            continue

        # Handle email-as-name (contains @)
        if "@" in participant.name and participant.email:
            local_part = participant.email.split("@")[0].lower()
            if "." in local_part:
                parts = local_part.split(".")
                name = " ".join(p.capitalize() for p in parts if p)
            elif local_part.isalpha() and len(local_part) > 1:
                name = f"{local_part[0].upper()}. {local_part[1:].capitalize()}"
            else:
                name = local_part.capitalize() if local_part else None
        else:
            name = participant.name

        if name:
            names.append(name)

    return names if names else None


# ---------------------------------------------------------------------------
# Speaker mapping
# ---------------------------------------------------------------------------


@dataclass
class SpeakerMapping:
    """Result of speaker identification pass."""

    mappings: dict[str, str] = field(default_factory=dict)
    """Map of speaker label -> real name for high+medium confidence matches."""

    unmapped: list[str] = field(default_factory=list)
    """Speaker labels that could not be identified."""

    confidence: dict[str, str] = field(default_factory=dict)
    """Confidence level per mapped speaker."""

    evidence: dict[str, str] = field(default_factory=dict)
    """Evidence reasoning per mapped speaker."""


def apply_speaker_mapping(content: str, mapping: SpeakerMapping) -> str:
    """Apply speaker name substitution to chunk content.

    Replaces "Conference Room (...) - Speaker N" with the mapped name
    or just "Speaker N" if unmapped.
    """

    def replace_conf_room(match: re.Match) -> str:
        speaker_label = match.group(1)
        if speaker_label in mapping.mappings:
            return mapping.mappings[speaker_label]
        return speaker_label

    return CONF_ROOM_PATTERN.sub(replace_conf_room, content)


# ---------------------------------------------------------------------------
# LLM response models
# ---------------------------------------------------------------------------

SPEAKER_ID_PROMPT = """You are analyzing a meeting transcript to identify who each generic speaker label refers to.

KNOWN PARTICIPANTS: {participant_names}

GENERIC SPEAKER LABELS FOUND: {speaker_labels}

Below is the transcript. Using dialogue context clues — direct address by name, role references, topic ownership, self-identification, and conversational flow — determine which generic speaker label maps to which participant.

Important: participants who are in the conference room often refer to themselves by name when addressing the group (e.g., "Shawn's been working on X" may be Shawn speaking about himself). Do not assume that a speaker mentioning a name must be someone else.

TRANSCRIPT:
{transcript}

For EACH speaker label, provide your best guess mapping AND a confidence level.
The default should be "low" — only upgrade when you have concrete, specific evidence:

- "high": The speaker is directly addressed by name by another speaker, OR explicitly self-identifies (e.g., "This is Dave" or another speaker says "Dave, what do you think?"). Multiple independent clues confirm the same person.
- "medium": At least one concrete identifying clue — a unique role reference ("as the CEO"), a specific project they are known to own that no one else could, or they are the only remaining candidate after high-confidence matches eliminate others. Do NOT use "medium" if you are choosing between two or more equally plausible candidates.
- "low": Process of elimination, topic-area guessing, or any situation where multiple participants could plausibly be the speaker. If you find yourself reasoning "this person discusses X, which sounds like Y's area," that is low confidence.

Return a JSON object with exactly this structure:
{{
  "mappings": [
    {{"speaker": "Speaker 1", "name": "Full Name", "confidence": "high", "evidence": "brief reason"}},
    {{"speaker": "Speaker 3", "name": "Full Name", "confidence": "medium", "evidence": "brief reason"}}
  ],
  "unmapped": ["Speaker 2"]
}}

Rules:
- Use the exact names from the KNOWN PARTICIPANTS list
- Do not map multiple speaker labels to the same participant unless evidence is strong
- UNKNOWN_SPEAKER entries should go in "unmapped"
- Put speakers in "unmapped" if confidence is low — it is far better to leave a speaker unmapped than to map them incorrectly
- When in doubt, use "low". Wrong mappings are worse than missing mappings.

Return ONLY the JSON object, no explanation."""


class SpeakerMatch(BaseModel):
    """A single speaker-to-name mapping from the LLM."""

    speaker: str
    name: str
    confidence: Literal["high", "medium", "low"]
    evidence: str


class SpeakerIdLLMOutput(BaseModel):
    """Structured output from the speaker ID LLM call."""

    mappings: list[SpeakerMatch] = Field(default_factory=list)
    unmapped: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Pass implementation
# ---------------------------------------------------------------------------


class SpeakerIdPass(Pass["StructureResult", "StructureResult"]):
    """Map generic speaker labels to real participant names."""

    name = "speaker_id"

    async def run(self, input: StructureResult, ctx: PipelineContext) -> StructureResult:
        full_text = "\n".join(chunk.content for chunk in input.chunks)
        labels = extract_speaker_labels(full_text)

        # Need metadata on context to get participant names
        metadata = getattr(ctx, "metadata", None)
        participant_names = extract_participant_names(metadata) if metadata else None

        if not labels or not participant_names:
            logger.info("Speaker ID: no generic labels or no participants, skipping")
            return input

        logger.info("Speaker ID: identifying %d labels", len(labels))

        llm_output: SpeakerIdLLMOutput = await ctx.llm.generate_structured(
            "speaker_id",
            [
                {
                    "role": "user",
                    "content": SPEAKER_ID_PROMPT.format(
                        participant_names=", ".join(participant_names),
                        speaker_labels=", ".join(labels),
                        transcript=full_text,
                    ),
                }
            ],
            response_format=SpeakerIdLLMOutput,
        )

        applied: dict[str, str] = {}
        unmapped: list[str] = list(llm_output.unmapped)
        confidence: dict[str, str] = {}
        evidence: dict[str, str] = {}

        for match in llm_output.mappings:
            if match.confidence in ("high", "medium"):
                applied[match.speaker] = match.name
                confidence[match.speaker] = match.confidence
                evidence[match.speaker] = match.evidence
            else:
                unmapped.append(match.speaker)

        mapping = SpeakerMapping(
            mappings=applied,
            unmapped=unmapped,
            confidence=confidence,
            evidence=evidence,
        )

        if mapping.mappings:
            for chunk in input.chunks:
                chunk.content = apply_speaker_mapping(chunk.content, mapping)

        return input
