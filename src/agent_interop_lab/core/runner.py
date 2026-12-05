"""Execution engine: orchestration, adapter selection, assertion evaluation,
metrics, failure classification, and result assembly."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from .. import __version__
from ..adapters.base import Adapter
from ..adapters.claude_code import ClaudeCodeAdapter
from ..adapters.codex import CodexAdapter
from ..adapters.mock import MockAdapter
from ..adapters.opencode import OpenCodeAdapter
from ..benchmarking.evaluator import classify_failure, pass_rate
from ..benchmarking.metrics import build_metrics
from ..core.assertions import evaluate
from .exceptions import (
    AdapterUnavailableError,
    ValidationError,
)
from .results import (
    AssertionResult,
    FailureCategory,
    RunResult,
)
from .workflow import load_workflow


def _select_adapter(adapter_name: str) -> Adapter:
    if adapter_name == "mock":
        return MockAdapter()
    if adapter_name == "opencode":
        return OpenCodeAdapter()
    if adapter_name == "claude_code":
        return ClaudeCodeAdapter()
    if adapter_name == "codex":
        return CodexAdapter()
    raise ValidationError(f"Unknown adapter '{adapter_name}'")


async def run_workflow(workflow_path: str | Path) -> RunResult:
    """Load, validate, execute, and record a single workflow run.

    Returns a RunResult regardless of outcome; failures are recorded in the
    result rather than raised, so callers always get a storable record.
    """
    workflow_path = Path(workflow_path)
    workflow = load_workflow(workflow_path)

    adapter = _select_adapter(workflow.agent.adapter)
    if not adapter.is_available():
        raise AdapterUnavailableError(
            f"Adapter '{workflow.agent.adapter}' is not available in this environment"
        )

    start = time.monotonic()
    error: str | None = None
    error_type: str | None = None
    timeout_occurred = False
    adapter_error = False
    authorization_error = False
    assertion_results: list[AssertionResult] = []
    tool_calls_observed: int | None = None
    token_usage = None
    result: Any = None

    try:
        result = await adapter.run(
            prompt=workflow.task.prompt,
            timeout_seconds=workflow.timeout_seconds,
        )
    except AdapterUnavailableError as exc:
        adapter_error = True
        error = str(exc)
        error_type = "AdapterUnavailableError"
    except Exception as exc:  # pragma: no cover - defensive
        adapter_error = True
        error = str(exc)
        error_type = exc.__class__.__name__

    duration = time.monotonic() - start

    if result is not None:
        timeout_occurred = result.error_type == "AdapterTimeoutError"
        adapter_error = adapter_error or result.error is not None
        tool_calls_observed = len(result.tool_calls) or None
        token_usage = result.token_usage
        if result.error:
            error = result.error
            error_type = result.error_type

        # Evaluate assertions against the observed output.
        workdir = str(workflow_path.parent)
        for assertion in workflow.assertions:
            assertion_results.append(evaluate_assertion(assertion, result.output, workdir))

    # Metrics.
    passed = sum(1 for a in assertion_results if a.passed)
    total = len(assertion_results)
    pr = pass_rate(passed, total)

    task_completed: bool | None = None
    if result is not None and result.succeeded:
        task_completed = total in (0, passed)

    has_failure = (
        adapter_error or timeout_occurred or authorization_error or (total > 0 and passed < total)
    )
    failure_category: FailureCategory | None = None
    if has_failure:
        failure_category = classify_failure(
            timeout_occurred=timeout_occurred,
            adapter_error=adapter_error,
            assertion_failed=(total > 0 and passed < total),
            authorization_error=authorization_error,
        )

    metrics = build_metrics(
        task_completed=task_completed,
        assertion_pass_rate=pr,
        execution_duration_seconds=duration,
        tool_calls_observed=tool_calls_observed,
        token_usage=token_usage,
        failure_category=failure_category,
        timeout_occurred=timeout_occurred,
    )

    return RunResult(
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        adapter=workflow.agent.adapter,
        agent_id=None,
        interop_version=__version__,
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        timeout_seconds=workflow.timeout_seconds,
        assertions=assertion_results,
        metrics=metrics,
        error=error,
        error_type=error_type,
    )


def evaluate_assertion(
    assertion: Any,
    output: str,
    workdir: str,
) -> AssertionResult:
    return evaluate(
        assertion.type,
        assertion.value,
        output,
        workdir=workdir,
    )


__all__ = ["run_workflow"]
