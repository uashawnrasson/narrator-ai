"""Tests for the transformation pipeline."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from narrator.core.pipeline.base import Pipeline, PipelineContext
from narrator.core.pipeline.models import (
    CollectionPassResult,
    FailedItem,
    PassMetric,
    PipelineMetrics,
    PipelineResult,
)


@pytest.mark.asyncio
async def test_pipeline_runs_passes_in_order() -> None:
    """Pipeline should execute passes sequentially."""
    call_order: list[str] = []

    class FakePass:
        def __init__(self, name: str):
            self.name = name
            self.config = MagicMock(max_retries=0, retry_on=())

        async def run(self, input_data, context):
            call_order.append(self.name)
            return input_data

    passes = [FakePass("structure"), FakePass("speaker_id"), FakePass("narrative")]
    pipeline = Pipeline(passes=passes)
    mock_llm = MagicMock()
    context = PipelineContext(llm=mock_llm)
    result = await pipeline.run("raw transcript", context)
    assert call_order == ["structure", "speaker_id", "narrative"]


@pytest.mark.asyncio
async def test_pipeline_context_provides_llm() -> None:
    """PipelineContext should provide access to LLM client and model resolution."""
    mock_llm = MagicMock()
    mock_llm.resolve_model.return_value = "gpt-4.1-mini"
    context = PipelineContext(llm=mock_llm)
    assert context.llm.resolve_model("narrative") == "gpt-4.1-mini"


@pytest.mark.asyncio
async def test_pipeline_collects_metrics() -> None:
    """Pipeline should record timing metrics for each pass."""

    class FakePass:
        def __init__(self, name: str):
            self.name = name
            self.config = MagicMock(max_retries=0, retry_on=())

        async def run(self, input_data, context):
            return input_data

    passes = [FakePass("structure"), FakePass("narrative")]
    pipeline = Pipeline(passes=passes)
    context = PipelineContext(llm=MagicMock())
    result = await pipeline.run("input", context)

    assert isinstance(result, PipelineResult)
    assert len(result.metrics.passes) == 2
    assert result.metrics.passes[0].pass_name == "structure"
    assert result.metrics.passes[1].pass_name == "narrative"
    assert result.metrics.total_duration_ms >= 0


def test_pipeline_metrics_total_duration() -> None:
    """PipelineMetrics total_duration_ms should sum pass durations."""
    metrics = PipelineMetrics(passes=[
        PassMetric(pass_name="a", duration_ms=100.0),
        PassMetric(pass_name="b", duration_ms=250.0),
    ])
    assert metrics.total_duration_ms == 350.0


def test_collection_pass_result_success_ratio() -> None:
    """CollectionPassResult should compute success ratio."""
    result = CollectionPassResult(
        succeeded=["a", "b", "c"],
        failed=[FailedItem(index=3, input_key="d", error="boom", attempts=1)],
    )
    assert result.success_ratio == 0.75


def test_collection_pass_result_empty() -> None:
    """Empty CollectionPassResult should have 1.0 success ratio."""
    result = CollectionPassResult(succeeded=[], failed=[])
    assert result.success_ratio == 1.0


def test_pipeline_result_is_complete() -> None:
    """PipelineResult.is_complete should reflect partial_failures."""
    complete = PipelineResult(output="done", metrics=PipelineMetrics())
    assert complete.is_complete is True

    incomplete = PipelineResult(
        output="done",
        metrics=PipelineMetrics(),
        partial_failures=[FailedItem(index=0, input_key="x", error="e", attempts=1)],
    )
    assert incomplete.is_complete is False


@pytest.mark.asyncio
async def test_pipeline_retry_on_pass_failure() -> None:
    """Pipeline should retry a pass when it fails with a retryable error."""
    attempts = []

    class RetryableError(Exception):
        pass

    class FlakyPass:
        name = "flaky"
        config = MagicMock(max_retries=2, retry_on=(RetryableError,))

        async def run(self, input_data, context):
            attempts.append(1)
            if len(attempts) < 2:
                raise RetryableError("transient failure")
            return "recovered"

    pipeline = Pipeline(passes=[FlakyPass()])
    context = PipelineContext(llm=MagicMock())
    result = await pipeline.run("input", context)
    assert result.output == "recovered"
    assert len(attempts) == 2
    assert result.metrics.passes[0].retries == 1
