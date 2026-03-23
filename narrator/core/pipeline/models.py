"""Pydantic models for pipeline results and metrics."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

ItemT = TypeVar("ItemT")


class PassMetric(BaseModel):
    """Timing and retry info for a single pipeline pass."""

    pass_name: str
    duration_ms: float
    retries: int = 0


class PipelineMetrics(BaseModel):
    """Aggregated metrics across all pipeline passes."""

    passes: list[PassMetric] = Field(default_factory=list)

    @property
    def total_duration_ms(self) -> float:
        return sum(p.duration_ms for p in self.passes)


class FailedItem(BaseModel):
    """Record of a single item that failed in a collection pass."""

    index: int
    input_key: str
    error: str
    attempts: int


class CollectionPassResult(BaseModel, Generic[ItemT]):
    """Result of a collection pass with succeeded/failed tracking."""

    succeeded: list[ItemT] = Field(default_factory=list)
    failed: list[FailedItem] = Field(default_factory=list)

    @property
    def success_ratio(self) -> float:
        total = len(self.succeeded) + len(self.failed)
        return len(self.succeeded) / total if total > 0 else 1.0


class PipelineResult(BaseModel):
    """Final result from running the full pipeline."""

    output: object
    metrics: PipelineMetrics = Field(default_factory=PipelineMetrics)
    partial_failures: list[FailedItem] = Field(default_factory=list)
    model_config = {"arbitrary_types_allowed": True}

    @property
    def is_complete(self) -> bool:
        return len(self.partial_failures) == 0
