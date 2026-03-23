"""Configuration loading and validation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class InputConfig(BaseModel):
    dir: Path
    formats: list[str] = Field(default=["txt", "vtt", "json"])
    after_processing: Literal["move", "delete", "keep"] = "keep"
    processed_dir: Path | None = None


class OutputConfig(BaseModel):
    adapter: str = "local"
    dir: Path
    filename_format: str = "{date}-{topic}"
    frontmatter: bool = True
    custom_class: str | None = None


class ReasoningConfig(BaseModel):
    enabled: bool = False
    model: str = "o3-mini"
    effort: Literal["low", "medium", "high"] = "medium"
    passes: list[str] = Field(default_factory=lambda: ["speaker_id"])


class PassOverrides(BaseModel):
    structure: str | None = None
    speaker_id: str | None = None
    narrative: str | None = None


class LLMConfig(BaseModel):
    provider: Literal["openai", "ollama"] = "openai"
    model: str = "gpt-4.1-mini"
    api_key: str | None = None
    base_url: str | None = None
    passes: PassOverrides = Field(default_factory=PassOverrides)
    reasoning: ReasoningConfig = Field(default_factory=ReasoningConfig)


class DashboardConfig(BaseModel):
    port: int = 8000
    host: str = "127.0.0.1"


class NarratorConfig(BaseModel):
    input: InputConfig
    output: OutputConfig
    llm: LLMConfig
    dashboard: DashboardConfig = Field(default_factory=DashboardConfig)


_ENV_VAR_PATTERN = re.compile(r"\$\{(\w+)\}")


def _resolve_env_vars(value: str) -> str:
    """Replace ${VAR_NAME} with environment variable values."""
    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        env_value = os.environ.get(var_name)
        if env_value is None:
            return match.group(0)
        return env_value

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _resolve_env_vars_recursive(data: dict | list | str) -> dict | list | str:
    """Walk a data structure and resolve env var references in strings."""
    if isinstance(data, dict):
        return {k: _resolve_env_vars_recursive(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_resolve_env_vars_recursive(item) for item in data]
    if isinstance(data, str):
        return _resolve_env_vars(data)
    return data


def load_config(path: Path) -> NarratorConfig:
    """Load and validate narrator.yaml configuration."""
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with open(path) as f:
        raw = yaml.safe_load(f)

    resolved = _resolve_env_vars_recursive(raw)
    return NarratorConfig(**resolved)
