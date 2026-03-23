"""Async runner that wraps NarratorProcessor and emits SSE events."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from narrator.config import NarratorConfig
from narrator.dashboard.models import Run, RunLog, RunStatus
from narrator.dashboard.sse import SSEBroadcaster
from narrator.input.local import LocalInput
from narrator.processor import NarratorProcessor

logger = logging.getLogger(__name__)

# In-memory store for active/recent runs
_runs: dict[str, Run] = {}


def get_runs() -> dict[str, Run]:
    """Return the global runs store."""
    return _runs


async def start_run(
    config: NarratorConfig,
    file_names: list[str] | None,
    broadcaster: SSEBroadcaster,
    force: bool = False,
) -> str:
    """Start a processing run in the background.

    Creates a Run record, launches the processing task, and returns the run ID.
    Emits SSE events as each file is started, completes, or fails.

    Args:
        config: Narrator configuration.
        file_names: Optional list of specific file names to process. If None,
            all pending files are processed.
        broadcaster: SSE broadcaster to publish events to.
        force: If True, reprocess files already in state DB.

    Returns:
        Run ID string.
    """
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    run = Run(
        id=run_id,
        status=RunStatus.RUNNING,
        started_at=datetime.now(timezone.utc).isoformat(),
        files=file_names or [],
    )
    _runs[run_id] = run

    await broadcaster.publish("run_started", {"run_id": run_id})

    asyncio.create_task(_execute_run(run, config, file_names, broadcaster, force))
    return run_id


async def _execute_run(
    run: Run,
    config: NarratorConfig,
    file_names: list[str] | None,
    broadcaster: SSEBroadcaster,
    force: bool,
) -> None:
    """Background task that runs processing and publishes SSE events."""
    processor = NarratorProcessor(config)

    def on_progress(source_file: str, status: str, detail: str) -> None:
        event = "file_completed" if status == "complete" else "file_failed"
        log = RunLog(
            timestamp=datetime.now(timezone.utc).isoformat(),
            message=f"{source_file}: {status} — {detail}",
            level="info" if status == "complete" else "error",
        )
        run.logs.append(log)
        asyncio.get_event_loop().call_soon_threadsafe(
            lambda: asyncio.ensure_future(
                broadcaster.publish(event, {"run_id": run.id, "file": source_file, "detail": detail})
            )
        )

    processor.on_progress = on_progress

    try:
        if file_names:
            # Filter input to only process requested files
            input_adapter = LocalInput(
                dir=config.input.dir,
                formats=config.input.formats,
            )
            all_files = input_adapter.list_pending()
            selected = [f for f in all_files if f.path.name in file_names]
            run.files = [f.path.name for f in selected]

            results = []
            for file in selected:
                await broadcaster.publish(
                    "file_started", {"run_id": run.id, "file": file.path.name}
                )
                result = await processor.process_file(file)
                results.append(result)
        else:
            results = await processor.process_all(force=force)

        run.results = [
            {
                "source_file": r.source_file,
                "success": r.success,
                "output_path": r.output_path,
                "error": r.error,
            }
            for r in results
        ]
        run.status = RunStatus.COMPLETED
        run.completed_at = datetime.now(timezone.utc).isoformat()

        await broadcaster.publish(
            "run_completed",
            {
                "run_id": run.id,
                "succeeded": sum(1 for r in results if r.success),
                "failed": sum(1 for r in results if not r.success),
            },
        )

    except Exception:
        logger.exception("Run %s failed unexpectedly", run.id)
        run.status = RunStatus.FAILED
        run.completed_at = datetime.now(timezone.utc).isoformat()
        await broadcaster.publish("run_completed", {"run_id": run.id, "error": "unexpected failure"})
