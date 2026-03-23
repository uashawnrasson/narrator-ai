"""Tests for the dashboard backend."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient, ASGITransport

from narrator.dashboard.app import create_app
from narrator.dashboard.models import RunStatus


@pytest.fixture
def mock_config(tmp_path: Path) -> MagicMock:
    config = MagicMock()
    config.input.dir = tmp_path / "inbox"
    config.input.formats = ["txt", "vtt", "json"]
    config.output.dir = tmp_path / "output"
    config.output.frontmatter = True
    config.output.adapter = "local"
    config.llm.provider = "openai"
    config.llm.model = "gpt-4.1-mini"
    config.dashboard.port = 8000
    config.dashboard.host = "127.0.0.1"
    (tmp_path / "inbox").mkdir()
    (tmp_path / "output").mkdir()
    return config


async def test_index_returns_200(mock_config: MagicMock) -> None:
    app = create_app(mock_config)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/")
    assert response.status_code == 200


async def test_api_status_returns_file_counts(mock_config: MagicMock, tmp_path: Path) -> None:
    (tmp_path / "inbox" / "meeting.json").write_text('{"title": "test"}')
    app = create_app(mock_config)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/status")
    assert response.status_code == 200
    data = response.json()
    assert data["pending_files"] == 1


async def test_api_files_lists_pending(mock_config: MagicMock, tmp_path: Path) -> None:
    (tmp_path / "inbox" / "test.json").write_text('{"title": "test"}')
    app = create_app(mock_config)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/files")
    assert response.status_code == 200
    files = response.json()
    assert len(files) == 1


def test_run_status_enum() -> None:
    assert RunStatus.PENDING.value == "pending"
    assert RunStatus.RUNNING.value == "running"
    assert RunStatus.COMPLETED.value == "completed"
    assert RunStatus.FAILED.value == "failed"
