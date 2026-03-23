"""FastAPI application factory for the Narrator dashboard."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from narrator.config import NarratorConfig
from narrator.dashboard.runner import get_runs, start_run
from narrator.dashboard.sse import SSEBroadcaster
from narrator.input.local import LocalInput

_TEMPLATES_DIR = Path(__file__).parent / "templates"
_STATIC_DIR = Path(__file__).parent / "static"


class ProcessRequest(BaseModel):
    files: list[str] = []
    force: bool = False


def create_app(config: NarratorConfig) -> FastAPI:
    """Create and configure the FastAPI dashboard application.

    Args:
        config: Narrator configuration loaded from narrator.yaml.

    Returns:
        Configured FastAPI application instance.
    """
    app = FastAPI(title="Narrator Dashboard")
    broadcaster = SSEBroadcaster()

    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

    if _STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    input_adapter = LocalInput(
        dir=config.input.dir,
        formats=config.input.formats,
    )

    # ------------------------------------------------------------------
    # Routes
    # ------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "provider": config.llm.provider,
                "model": config.llm.model,
                "host": config.dashboard.host,
                "port": config.dashboard.port,
            },
        )

    @app.get("/api/status")
    async def api_status() -> dict:
        pending = input_adapter.list_pending()
        output_dir = Path(config.output.dir)
        output_files = list(output_dir.glob("*.md")) if output_dir.exists() else []
        return {
            "pending_files": len(pending),
            "output_files": len(output_files),
            "provider": config.llm.provider,
            "model": config.llm.model,
        }

    @app.get("/api/files")
    async def api_files() -> list[dict]:
        pending = input_adapter.list_pending()
        return [
            {
                "name": f.path.name,
                "format": f.format,
                "size": f.path.stat().st_size if f.path.exists() else 0,
            }
            for f in pending
        ]

    @app.post("/api/process")
    async def api_process(body: ProcessRequest) -> dict:
        run_id = await start_run(
            config=config,
            file_names=body.files if body.files else None,
            broadcaster=broadcaster,
            force=body.force,
        )
        return {"run_id": run_id}

    @app.get("/api/history")
    async def api_history() -> list[dict]:
        runs = get_runs()
        return [
            {
                "id": run.id,
                "status": run.status.value,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
                "file_count": len(run.files),
            }
            for run in runs.values()
        ]

    @app.get("/api/events")
    async def api_events(request: Request) -> EventSourceResponse:
        async def event_generator():
            async for message in broadcaster.subscribe():
                if await request.is_disconnected():
                    break
                yield message

        return EventSourceResponse(event_generator())

    return app
