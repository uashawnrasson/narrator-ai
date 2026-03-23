"""LLM client for narrator."""

from narrator.core.llm.client import NarratorLLM
from narrator.core.llm.errors import LLMError

__all__ = ["NarratorLLM", "LLMError"]
