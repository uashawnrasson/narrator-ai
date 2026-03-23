"""SQLite state management for processed transcript files.

Provides O(1) duplicate detection by storing processed source files in a
local SQLite table. State is recorded after successful output write to
ensure consistency.
"""

from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

__all__ = ["StateDB"]

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS processed_files (
    source_file  TEXT PRIMARY KEY,
    output_path  TEXT NOT NULL,
    model        TEXT NOT NULL,
    processed_at TEXT NOT NULL
)
"""


class StateDB:
    """Async SQLite-backed state store for processed transcript files.

    Tracks which source files have already been processed to prevent
    re-running the pipeline on the same input.

    Usage::

        db = StateDB(Path("narrator.db"))
        await db.initialize()

        if not await db.is_processed("meeting.json"):
            ...
            await db.mark_processed("meeting.json", "2026-03-22-standup.md", "gpt-4.1-mini")
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    async def initialize(self) -> None:
        """Create the processed_files table if it does not already exist."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(_CREATE_TABLE)
            await conn.commit()

    async def mark_processed(
        self,
        source_file: str,
        output_path: str,
        model: str,
    ) -> None:
        """Record a source file as processed.

        Uses INSERT OR REPLACE so that re-processing a file (force mode)
        updates the record rather than raising a constraint error.

        Args:
            source_file: Identifier for the input file (path or filename).
            output_path: Where the output document was written.
            model: LLM model used to process the file.
        """
        processed_at = datetime.now(UTC).isoformat()
        async with aiosqlite.connect(self._db_path) as conn:
            await conn.execute(
                """
                INSERT OR REPLACE INTO processed_files
                    (source_file, output_path, model, processed_at)
                VALUES (?, ?, ?, ?)
                """,
                (source_file, output_path, model, processed_at),
            )
            await conn.commit()

    async def is_processed(self, source_file: str) -> bool:
        """Return True if source_file has already been processed.

        O(1) lookup via PRIMARY KEY index.

        Args:
            source_file: Identifier for the input file.
        """
        async with aiosqlite.connect(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT 1 FROM processed_files WHERE source_file = ?",
                (source_file,),
            )
            row = await cursor.fetchone()
        return row is not None

    async def list_processed(self) -> list[dict]:
        """Return all processed-file records, most recent first.

        Returns:
            List of dicts with keys: source_file, output_path, model, processed_at.
        """
        async with aiosqlite.connect(self._db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                """
                SELECT source_file, output_path, model, processed_at
                FROM processed_files
                ORDER BY processed_at DESC
                """
            )
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]
