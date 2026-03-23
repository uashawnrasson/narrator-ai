"""Tests for the CLI."""

from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest
from typer.testing import CliRunner

from narrator.cli import app

runner = CliRunner()


def test_cli_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "narrator" in result.output.lower() or "transcript" in result.output.lower()


def test_init_creates_config(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["init", "--dir", str(tmp_path)],
        input="/tmp/inbox\n/tmp/output\nopenai\ntest-key\n",
    )
    assert result.exit_code == 0
    config_file = tmp_path / "narrator.yaml"
    assert config_file.exists()


def test_status_without_config(tmp_path: Path) -> None:
    result = runner.invoke(app, ["status", "--dir", str(tmp_path)])
    assert "not found" in result.output.lower() or result.exit_code != 0
