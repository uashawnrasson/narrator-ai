"""Pass protocol, CollectionPass base, and Pipeline runner with retry logic."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from narrator.core.llm import LLMError, NarratorLLM
from narrator.core.pipeline.models import (
    CollectionPassResult,
    FailedItem,
    PassMetric,
    PipelineMetrics,
    PipelineResult,
)

logger = logging.getLogger(__name__)

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")
ItemT = TypeVar("ItemT")
ResultT = TypeVar("ResultT")


class PassConfig(BaseModel):
    """Configuration for a pipeline pass."""

    max_retries: int = 2
    retry_on: tuple[type[Exception], ...] = (LLMError,)
    model_config = {"arbitrary_types_allowed": True}


class PipelineContext:
    """Shared context threaded through all pipeline passes.

    Holds the LLM client and accumulates metrics and partial failures.
    """

    def __init__(self, llm: NarratorLLM | Any) -> None:
        self.llm = llm
        self.metrics = PipelineMetrics()
        self.partial_failures: list[FailedItem] = []

    def log(self, message: str) -> None:
        logger.info(message)


class Pass(ABC, Generic[InputT, OutputT]):
    """Abstract base for a single pipeline pass."""

    name: str = "unnamed"
    config: PassConfig = PassConfig()

    @abstractmethod
    async def run(self, input: InputT, ctx: PipelineContext) -> OutputT: ...


class CollectionPassConfig(PassConfig):
    """Config for a collection pass with minimum success ratio."""

    min_success_ratio: float = 0.5


class CollectionPass(Pass[InputT, ResultT], ABC, Generic[InputT, ItemT, ResultT]):
    """Base for passes that process a collection of items with per-item retry.

    Items that fail are tracked but do not abort the pass — as long as
    at least `min_success_ratio` of items succeed.
    """

    config: CollectionPassConfig = CollectionPassConfig()

    @abstractmethod
    def get_items(self, input: InputT) -> list[tuple[str, Any]]:
        """Extract (key, raw_item) pairs from input."""
        ...

    @abstractmethod
    async def process_item(
        self, key: str, item: Any, ctx: PipelineContext, prior_results: list[ItemT]
    ) -> ItemT:
        """Process a single item. May raise to trigger retry."""
        ...

    @abstractmethod
    def assemble_result(self, input: InputT, result: CollectionPassResult) -> ResultT:
        """Assemble final output from collection result."""
        ...

    async def run(self, input: InputT, ctx: PipelineContext) -> ResultT:
        items = self.get_items(input)
        succeeded: list[ItemT] = []
        failed: list[FailedItem] = []

        for index, (key, raw_item) in enumerate(items):
            item_result = None
            attempts = 0
            for attempt in range(self.config.max_retries + 1):
                attempts += 1
                try:
                    item_result = await self.process_item(key, raw_item, ctx, succeeded)
                    break
                except Exception as e:
                    if isinstance(e, self.config.retry_on) and attempt < self.config.max_retries:
                        ctx.log(f"Item '{key}' attempt {attempt + 1} failed: {e}. Retrying...")
                        continue
                    failed.append(
                        FailedItem(index=index, input_key=key, error=str(e), attempts=attempts)
                    )
                    break

            if item_result is not None:
                succeeded.append(item_result)

        collection_result = CollectionPassResult(succeeded=succeeded, failed=failed)

        if collection_result.success_ratio < self.config.min_success_ratio:
            raise RuntimeError(
                f"Pass '{self.name}' below min success ratio: "
                f"{collection_result.success_ratio:.0%} < {self.config.min_success_ratio:.0%}"
            )

        ctx.partial_failures.extend(failed)
        return self.assemble_result(input, collection_result)


class Pipeline:
    """Runs a sequence of passes, threading output from one into the next."""

    def __init__(self, passes: list[Pass]) -> None:
        self.passes = passes

    async def run(self, initial_input: Any, ctx: PipelineContext) -> PipelineResult:
        current = initial_input
        for step in self.passes:
            current, metric = await self._run_with_retry(step, current, ctx)
            ctx.metrics.passes.append(metric)
        return PipelineResult(
            output=current, metrics=ctx.metrics, partial_failures=ctx.partial_failures
        )

    async def _run_with_retry(
        self, step: Pass, input: Any, ctx: PipelineContext
    ) -> tuple[Any, PassMetric]:
        retries = 0
        start = time.monotonic()
        for attempt in range(step.config.max_retries + 1):
            try:
                result = await step.run(input, ctx)
                duration = (time.monotonic() - start) * 1000
                return result, PassMetric(pass_name=step.name, duration_ms=duration, retries=retries)
            except Exception as e:
                if isinstance(e, step.config.retry_on) and attempt < step.config.max_retries:
                    retries += 1
                    ctx.log(f"Pass '{step.name}' attempt {attempt + 1} failed: {e}. Retrying...")
                    continue
                raise
        raise RuntimeError("Unreachable")  # pragma: no cover
