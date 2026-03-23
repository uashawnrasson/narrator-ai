"""Async LLM client with OpenAI/Ollama support and per-pass model resolution."""

from __future__ import annotations

import logging

from openai import APIError, AsyncOpenAI, AuthenticationError, RateLimitError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from narrator.config import LLMConfig
from narrator.core.llm.errors import LLMError

logger = logging.getLogger(__name__)


def _retry_on_api_error():
    """Retry decorator for transient LLM API errors.

    Retries up to 3 times with exponential backoff (1s, 2s, 4s).
    Only retries on RateLimitError and general APIError.
    AuthenticationError fails immediately without retry.
    """
    return retry(
        retry=retry_if_exception_type((RateLimitError, APIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        reraise=True,
    )


class NarratorLLM:
    """Async LLM client supporting OpenAI and Ollama providers.

    Handles per-pass model resolution with three-tier priority:
    1. Reasoning model (if enabled and pass is in reasoning.passes, non-Ollama only)
    2. Per-pass model override (from config.passes)
    3. Default model from config

    Example:
        config = LLMConfig(provider="openai", model="gpt-4.1-mini", api_key="sk-...")
        llm = NarratorLLM(config)
        text = await llm.generate("narrative", messages)
    """

    def __init__(self, config: LLMConfig) -> None:
        self._config = config

        # Ollama uses the OpenAI-compatible API; set a dummy key if none provided
        api_key = config.api_key or ("ollama" if config.provider == "ollama" else None)

        client_kwargs: dict = {"api_key": api_key}
        if config.base_url:
            client_kwargs["base_url"] = config.base_url

        self.client = AsyncOpenAI(**client_kwargs)

    def resolve_model(self, pass_name: str) -> str:
        """Resolve which model to use for a given pipeline pass.

        Three-tier resolution:
        1. Reasoning model — if reasoning is enabled, this pass is in reasoning.passes,
           and the provider is not ollama (Ollama doesn't support reasoning models).
        2. Per-pass override — if config.passes has a non-None value for this pass.
        3. Default model from config.

        Args:
            pass_name: Pipeline pass name (e.g. "structure", "speaker_id", "narrative").

        Returns:
            Model name string to use for this pass.
        """
        reasoning = self._config.reasoning

        # Tier 1: reasoning model (OpenAI only)
        if (
            reasoning.enabled
            and pass_name in reasoning.passes
            and self._config.provider != "ollama"
        ):
            return reasoning.model

        # Tier 2: per-pass override
        pass_override = getattr(self._config.passes, pass_name, None)
        if pass_override is not None:
            return pass_override

        # Tier 3: default model
        return self._config.model

    @_retry_on_api_error()
    async def generate(self, pass_name: str, messages: list[dict]) -> str:
        """Generate text for the given pipeline pass.

        Resolves the model for the pass, applies reasoning params when applicable,
        and returns the response content string.

        Args:
            pass_name: Pipeline pass name used for model resolution.
            messages: List of message dicts with 'role' and 'content' keys.

        Returns:
            Generated text content as a string.

        Raises:
            LLMError: On unexpected generation failures.
            AuthenticationError: On invalid API key (not retried).
            RateLimitError: After exhausting retries on rate limit.
            APIError: After exhausting retries on API errors.
        """
        model = self.resolve_model(pass_name)
        logger.info("Generating with model=%s pass=%s", model, pass_name)

        params: dict = {"model": model, "messages": list(messages)}

        # Apply reasoning params when this pass uses a reasoning model
        reasoning = self._config.reasoning
        if (
            reasoning.enabled
            and pass_name in reasoning.passes
            and self._config.provider != "ollama"
        ):
            # Reasoning models use 'developer' role instead of 'system'
            params["messages"] = [
                {**msg, "role": "developer"} if msg.get("role") == "system" else msg
                for msg in messages
            ]
            params["reasoning_effort"] = reasoning.effort

        try:
            response = await self.client.chat.completions.create(**params)
            content = response.choices[0].message.content or ""
            logger.debug("Generated %d chars for pass=%s", len(content), pass_name)
            return content
        except AuthenticationError:
            logger.exception("Authentication error — not retrying")
            raise
        except (RateLimitError, APIError):
            logger.exception("API error for pass=%s, will retry", pass_name)
            raise
        except Exception as e:
            logger.exception("Generation failed for pass=%s", pass_name)
            raise LLMError(f"Generation failed for pass '{pass_name}': {e}") from e

    @_retry_on_api_error()
    async def generate_structured(
        self, pass_name: str, messages: list[dict], response_format: type
    ) -> object:
        """Generate a structured response parsed against a Pydantic model.

        Uses OpenAI's beta structured output (client.beta.chat.completions.parse).

        Args:
            pass_name: Pipeline pass name used for model resolution.
            messages: List of message dicts with 'role' and 'content' keys.
            response_format: Pydantic model class defining the expected output shape.

        Returns:
            Parsed Pydantic model instance.

        Raises:
            LLMError: On unexpected generation failures.
            AuthenticationError: On invalid API key (not retried).
            RateLimitError: After exhausting retries on rate limit.
            APIError: After exhausting retries on API errors.
        """
        model = self.resolve_model(pass_name)
        logger.info(
            "Generating structured output model=%s pass=%s schema=%s",
            model,
            pass_name,
            response_format.__name__,
        )

        params: dict = {
            "model": model,
            "messages": list(messages),
            "response_format": response_format,
        }

        # Apply reasoning params when this pass uses a reasoning model
        reasoning = self._config.reasoning
        if (
            reasoning.enabled
            and pass_name in reasoning.passes
            and self._config.provider != "ollama"
        ):
            params["messages"] = [
                {**msg, "role": "developer"} if msg.get("role") == "system" else msg
                for msg in messages
            ]
            params["reasoning_effort"] = reasoning.effort

        try:
            response = await self.client.beta.chat.completions.parse(**params)
            parsed = response.choices[0].message.parsed
            logger.debug(
                "Structured output generated schema=%s pass=%s",
                response_format.__name__,
                pass_name,
            )
            return parsed
        except AuthenticationError:
            logger.exception("Authentication error — not retrying")
            raise
        except (RateLimitError, APIError):
            logger.exception("API error for pass=%s, will retry", pass_name)
            raise
        except Exception as e:
            logger.exception("Structured generation failed for pass=%s", pass_name)
            raise LLMError(
                f"Structured generation failed for pass '{pass_name}': {e}"
            ) from e
