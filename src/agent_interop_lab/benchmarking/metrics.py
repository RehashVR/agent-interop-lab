"""Execution metrics collection.

Measured values are distinguished from unavailable values. Token usage and
cost are only recorded when the adapter actually provides them; they are
never estimated or fabricated.
"""

from __future__ import annotations

from typing import Any

from ..core.results import FailureCategory, Metrics


def build_metrics(  # noqa: PLR0913 - builder with one optional arg per metric
    *,
    task_completed: bool | None = None,
    assertion_pass_rate: float | None = None,
    execution_duration_seconds: float | None = None,
    tool_calls_observed: int | None = None,
    token_usage: dict[str, Any] | None = None,
    estimated_cost_usd: float | None = None,
    failure_category: FailureCategory | None = None,
    timeout_occurred: bool = False,
) -> Metrics:
    """Build a Metrics object. Only provided values are recorded."""
    return Metrics(
        task_completed=task_completed,
        assertion_pass_rate=assertion_pass_rate,
        execution_duration_seconds=execution_duration_seconds,
        tool_calls_observed=tool_calls_observed,
        token_usage=token_usage,
        estimated_cost_usd=estimated_cost_usd,
        failure_category=failure_category,
        timeout_occurred=timeout_occurred,
    )
