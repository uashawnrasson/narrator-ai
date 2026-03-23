"""Tests for configuration loading."""

from pathlib import Path

import pytest

from narrator.config import NarratorConfig, load_config


def test_load_config_from_yaml(tmp_config: Path) -> None:
    config = load_config(tmp_config)
    assert config.input.dir == Path("/tmp/test-inbox")
    assert config.output.dir == Path("/tmp/test-output")
    assert config.llm.provider == "openai"
    assert config.llm.model == "gpt-4.1-mini"
    assert config.dashboard.port == 8000


def test_env_var_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRATOR_API_KEY", "resolved-key")
    config_file = tmp_path / "narrator.yaml"
    config_file.write_text("""
input:
  dir: /tmp/inbox
output:
  adapter: local
  dir: /tmp/output
llm:
  provider: openai
  model: gpt-4.1-mini
  api_key: ${NARRATOR_API_KEY}
dashboard:
  port: 8000
  host: 127.0.0.1
""")
    config = load_config(config_file)
    assert config.llm.api_key == "resolved-key"


def test_missing_config_file_raises() -> None:
    with pytest.raises(FileNotFoundError):
        load_config(Path("/nonexistent/narrator.yaml"))


def test_default_values(tmp_path: Path) -> None:
    """Minimal config should fill defaults."""
    config_file = tmp_path / "narrator.yaml"
    config_file.write_text("""
input:
  dir: /tmp/inbox
output:
  dir: /tmp/output
llm:
  provider: openai
  model: gpt-4.1-mini
  api_key: test-key
""")
    config = load_config(config_file)
    assert config.input.formats == ["txt", "vtt", "json"]
    assert config.input.after_processing == "keep"
    assert config.output.adapter == "local"
    assert config.output.frontmatter is True
    assert config.llm.reasoning.enabled is False
    assert config.dashboard.port == 8000
