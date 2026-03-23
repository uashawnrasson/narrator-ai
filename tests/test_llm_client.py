"""Tests for the LLM client."""

from unittest.mock import AsyncMock, patch

import pytest

from narrator.config import LLMConfig, PassOverrides, ReasoningConfig
from narrator.core.llm.client import NarratorLLM
from narrator.core.llm.errors import LLMError


@pytest.fixture
def openai_config() -> LLMConfig:
    return LLMConfig(
        provider="openai",
        model="gpt-4.1-mini",
        api_key="test-key",
    )


@pytest.fixture
def ollama_config() -> LLMConfig:
    return LLMConfig(
        provider="ollama",
        model="llama3",
        base_url="http://localhost:11434/v1",
    )


def test_model_resolution_default(openai_config: LLMConfig) -> None:
    client = NarratorLLM(openai_config)
    assert client.resolve_model("structure") == "gpt-4.1-mini"


def test_model_resolution_pass_override(openai_config: LLMConfig) -> None:
    openai_config.passes = PassOverrides(speaker_id="gpt-4.1")
    client = NarratorLLM(openai_config)
    assert client.resolve_model("speaker_id") == "gpt-4.1"
    assert client.resolve_model("narrative") == "gpt-4.1-mini"


def test_model_resolution_reasoning(openai_config: LLMConfig) -> None:
    openai_config.reasoning = ReasoningConfig(
        enabled=True, model="o3-mini", effort="medium", passes=["speaker_id"]
    )
    client = NarratorLLM(openai_config)
    assert client.resolve_model("speaker_id") == "o3-mini"
    assert client.resolve_model("narrative") == "gpt-4.1-mini"


def test_ollama_skips_reasoning(ollama_config: LLMConfig) -> None:
    ollama_config.reasoning = ReasoningConfig(
        enabled=True, model="o3-mini", passes=["speaker_id"]
    )
    client = NarratorLLM(ollama_config)
    assert client.resolve_model("speaker_id") == "llama3"


def test_ollama_sets_base_url(ollama_config: LLMConfig) -> None:
    client = NarratorLLM(ollama_config)
    assert str(client.client.base_url).rstrip("/").endswith("/v1")
