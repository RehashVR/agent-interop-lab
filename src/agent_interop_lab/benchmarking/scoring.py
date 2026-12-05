"""Benchmark scoring: aggregate trial results into suite-level results.

Retains complete per-trial evidence alongside aggregate metrics. Does not
reduce outcomes to a single opaque score without also exposing the
underlying measurements.
"""

from __future__ import annotations

from typing import Any, cast

from .models import (
    BenchmarkResult,
    BenchmarkSuiteResult,
    BenchmarkTaskStatus,
    BenchmarkTrialResult,
    ExpectedToolInvocation,
)


def _classify_trial(status: BenchmarkTaskStatus) -> str:
    """Map a task status to a trial classification."""
    return {
        BenchmarkTaskStatus.PASSED: "passed",
        BenchmarkTaskStatus.FAILED: "failed",
        BenchmarkTaskStatus.ERROR: "error",
        BenchmarkTaskStatus.TIMEOUT: "timeout",
        BenchmarkTaskStatus.SKIPPED: "skipped",
    }.get(status, "untested")


def _compare_arguments(
    expected: dict[str, Any] | None,
    actual: dict[str, Any] | None,
) -> float | None:
    """Compare expected arguments against actual arguments.

    Returns a score between 0.0 and 1.0, or None if not applicable.
    - Exact match (same keys, same values with same types) = 1.0
    - Partial match = ratio of correctly matched keys
    - Missing expected = 0.0
    - Unexpected keys penalize the score
    """
    if expected is None and actual is None:
        return 1.0
    if expected is None:
        return 0.0
    if actual is None:
        return 0.0

    expected_keys = set(expected.keys())
    actual_keys = set(actual.keys())

    if not expected_keys and not actual_keys:
        return 1.0
    if not expected_keys:
        return 0.0

    # Count exact matches (same key, same value, same type)
    matching = 0
    for key in expected_keys:
        if key in actual_keys:
            exp_val = expected[key]
            act_val = actual[key]
            if exp_val == act_val and type(exp_val) is type(act_val):
                matching += 1

    # Calculate score: matching / total expected keys
    # Penalize unexpected keys by reducing score proportionally
    unexpected_keys = actual_keys - expected_keys
    penalty = len(unexpected_keys) * 0.1  # 10% penalty per unexpected key
    score = matching / len(expected_keys) - penalty
    return max(0.0, min(1.0, score))


def _get_actual_server(actual: dict[str, Any]) -> str | None:
    """Extract the MCP server name from an actual tool invocation."""
    server = actual.get("server") or actual.get("tool_server")
    if server:
        return cast(str, server)
    args = actual.get("arguments")
    if isinstance(args, dict):
        return cast(str | None, args.get("server"))
    return None


def _strip_server_from_args(args: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip the 'server' metadata key from arguments before comparison.

    The 'server' key is added by the orchestrator for tool matching purposes
    but is not part of the actual expected arguments defined in the suite YAML.
    """
    if args is None:
        return None
    return {k: v for k, v in args.items() if k != "server"}


def _compute_tool_selection_accuracy(
    expected_invocations: list[ExpectedToolInvocation],
    actual_invocations: list[dict[str, Any]],
) -> float | None:
    """Compute tool selection accuracy.

    Compares expected tool invocations against actual invocations.
    Returns a score between 0.0 and 1.0, or None if not applicable.
    """
    if not expected_invocations:
        # No expected invocations - check if any actual invocations occurred
        if not actual_invocations:
            return 1.0  # Correctly invoked nothing
        return 0.0  # Unexpected invocations occurred

    required_expected = [inv for inv in expected_invocations if inv.required]
    optional_expected = [inv for inv in expected_invocations if not inv.required]

    # If no actual invocations but required expected, score is 0
    if not actual_invocations:
        return 0.0 if required_expected else 1.0

    # Match actual invocations to expected ones
    matched_required = 0
    matched_optional = 0
    used_actual: set[int] = set()

    for _i, expected in enumerate(required_expected):
        for j, actual in enumerate(actual_invocations):
            if j in used_actual:
                continue
            actual_name = actual.get("name")
            actual_server = _get_actual_server(actual)
            if actual_name == expected.tool_name and (
                expected.tool_server is None or actual_server == expected.tool_server
            ):
                matched_required += 1
                used_actual.add(j)
                break

    for _i, expected in enumerate(optional_expected):
        for j, actual in enumerate(actual_invocations):
            if j in used_actual:
                continue
            actual_name = actual.get("name")
            actual_server = _get_actual_server(actual)
            if actual_name == expected.tool_name and (
                expected.tool_server is None or actual_server == expected.tool_server
            ):
                matched_optional += 1
                used_actual.add(j)
                break

    # Unmatched actual invocations are unexpected
    unexpected_count = len(actual_invocations) - len(used_actual)

    # Total expected = required + matched optional (unmatched optional doesn't count)
    total_expected = len(required_expected) + matched_optional
    if total_expected == 0:
        return 1.0 if not actual_invocations else 0.0

    # Score: matched / total_expected, penalized by unexpected
    matched_total = matched_required + matched_optional
    score = matched_total / total_expected
    penalty = unexpected_count * 0.1  # 10% penalty per unexpected invocation
    return max(0.0, min(1.0, score - penalty))


def _compute_argument_accuracy(
    expected_invocations: list[ExpectedToolInvocation],
    actual_invocations: list[dict[str, Any]],
) -> float | None:
    """Compute argument accuracy.

    For each matched expected invocation, compare arguments.
    Returns average argument accuracy across matched invocations, or None if not applicable.
    """
    if not expected_invocations or not actual_invocations:
        return None

    # Match actual to expected by tool name and server
    matched_pairs: list[tuple[dict[str, Any] | None, dict[str, Any] | None]] = []
    used_actual: set[int] = set()

    for expected in expected_invocations:
        matched = False
        for j, actual in enumerate(actual_invocations):
            if j in used_actual:
                continue
            actual_name = actual.get("name")
            actual_server = _get_actual_server(actual)
            if actual_name == expected.tool_name and (
                expected.tool_server is None or actual_server == expected.tool_server
            ):
                # Strip 'server' metadata from actual arguments before comparison
                actual_args = actual.get("arguments")
                if isinstance(actual_args, dict):
                    actual_args = {k: v for k, v in actual_args.items() if k != "server"}
                matched_pairs.append((expected.expected_arguments, actual_args))
                used_actual.add(j)
                matched = True
                break
        if not matched:
            matched_pairs.append((expected.expected_arguments, None))

    if not matched_pairs:
        return None

    scores: list[float] = []
    for expected_args, actual_args in matched_pairs:
        score = _compare_arguments(expected_args, actual_args)
        if score is not None:
            scores.append(score)

    if not scores:
        return None
    return sum(scores) / len(scores)


def compute_trial_result(
    trial: BenchmarkTrialResult,
    task_expected_invocations: list[ExpectedToolInvocation] | None = None,
) -> BenchmarkResult:
    """Aggregate a single trial into a normalized result.

    Preserves all per-trial evidence (diagnostics, tool invocations,
    verification) plus derived scoring metrics.
    """
    diagnostics = trial.diagnostics or {}

    # Use explicitly computed accuracy if task expectations are provided
    tool_selection_accuracy = diagnostics.get("tool_selection_accuracy")
    argument_accuracy = diagnostics.get("argument_accuracy")
    mcp_execution_success_rate = diagnostics.get("mcp_execution_success_rate")
    side_effect_verification_rate = diagnostics.get("side_effect_verification_rate")

    if task_expected_invocations is not None:
        # Recompute from actual evidence
        actual_invocations = trial.tool_invocations

        # Compute tool selection accuracy from expectations
        computed_tool_sel = _compute_tool_selection_accuracy(
            task_expected_invocations, actual_invocations
        )
        if computed_tool_sel is not None:
            tool_selection_accuracy = computed_tool_sel

        # Compute argument accuracy from expectations
        computed_arg_acc = _compute_argument_accuracy(task_expected_invocations, actual_invocations)
        if computed_arg_acc is not None:
            argument_accuracy = computed_arg_acc

    return BenchmarkResult(
        suite_id=trial.suite_id,
        suite_version="1.0.0",
        task_id=trial.task_id,
        agent=trial.agent,
        model=trial.model,
        task_success=trial.status == BenchmarkTaskStatus.PASSED,
        task_category=trial.task_category,
        tool_selection_accuracy=tool_selection_accuracy,
        argument_accuracy=argument_accuracy,
        mcp_execution_success_rate=mcp_execution_success_rate,
        side_effect_verification_rate=side_effect_verification_rate,
        invocation_count=len(trial.tool_invocations),
        failure_count=(
            1 if trial.status in (BenchmarkTaskStatus.FAILED, BenchmarkTaskStatus.ERROR) else 0
        ),
        timeout_count=1 if trial.status == BenchmarkTaskStatus.TIMEOUT else 0,
        incomplete_invocation_count=(1 if trial.status == BenchmarkTaskStatus.TIMEOUT else 0),
        mcp_isolation_verified=trial.mcp_isolation_verified,
        permission_policy=trial.permission_policy,
        classification=_classify_trial(trial.status),
        trial_results=[trial],
    )


def _classify_suite(
    total_tasks: int,
    passed_tasks: int,
    failed_tasks: int,
    error_tasks: int,
    timeout_tasks: int,
) -> str:
    """Classify a suite based on aggregate task outcomes."""
    if total_tasks == 0:
        return "untested"
    if passed_tasks == total_tasks:
        return "passed"
    if timeout_tasks > 0:
        return "timeout"
    if failed_tasks > 0:
        return "failed"
    if error_tasks > 0:
        return "error"
    return "partial"


def compute_suite_result(  # noqa: PLR0912, PLR0915
    suite_id: str,
    suite_version: str,
    suite_name: str,
    trial_results: list[BenchmarkTrialResult],
    task_expectations: dict[str, list[ExpectedToolInvocation]] | None = None,
) -> BenchmarkSuiteResult:
    """Aggregate trial results into a suite-level result."""
    total_tasks = len(trial_results)
    passed_tasks = sum(1 for t in trial_results if t.status == BenchmarkTaskStatus.PASSED)
    failed_tasks = sum(1 for t in trial_results if t.status == BenchmarkTaskStatus.FAILED)
    error_tasks = sum(1 for t in trial_results if t.status == BenchmarkTaskStatus.ERROR)
    timeout_tasks = sum(1 for t in trial_results if t.status == BenchmarkTaskStatus.TIMEOUT)

    mean_task_success_rate: float | None = None
    if total_tasks > 0:
        mean_task_success_rate = passed_tasks / total_tasks

    durations = [t.duration_seconds for t in trial_results if t.duration_seconds is not None]
    mean_latency_seconds: float | None = None
    if durations:
        mean_latency_seconds = sum(durations) / len(durations)

    # Compute trial results with task expectations for proper accuracy metrics
    tool_accuracies: list[float] = []
    arg_accuracies: list[float] = []
    mcp_rates: list[float] = []
    sev_rates: list[float] = []

    for t in trial_results:
        # Get expected invocations for this task
        task_exp = task_expectations.get(t.task_id) if task_expectations else None

        # Compute trial result with task expectations for accurate metrics
        computed = compute_trial_result(t, task_exp)

        # Collect accuracies from computed results
        if computed.tool_selection_accuracy is not None:
            tool_accuracies.append(computed.tool_selection_accuracy)
        if computed.argument_accuracy is not None:
            arg_accuracies.append(computed.argument_accuracy)
        if computed.mcp_execution_success_rate is not None:
            mcp_rates.append(computed.mcp_execution_success_rate)
        if computed.side_effect_verification_rate is not None:
            sev_rates.append(computed.side_effect_verification_rate)

    mean_tool_selection_accuracy: float | None = None
    if tool_accuracies:
        mean_tool_selection_accuracy = sum(tool_accuracies) / len(tool_accuracies)

    mean_argument_accuracy: float | None = None
    if arg_accuracies:
        mean_argument_accuracy = sum(arg_accuracies) / len(arg_accuracies)

    mean_mcp_execution_success_rate: float | None = None
    if mcp_rates:
        mean_mcp_execution_success_rate = sum(mcp_rates) / len(mcp_rates)

    mean_side_effect_verification_rate: float | None = None
    if sev_rates:
        mean_side_effect_verification_rate = sum(sev_rates) / len(sev_rates)

    classification = _classify_suite(
        total_tasks, passed_tasks, failed_tasks, error_tasks, timeout_tasks
    )
    failure_category: str | None = None
    if timeout_tasks > 0:
        failure_category = "timeout"
    elif failed_tasks > 0:
        failure_category = "failure"
    elif error_tasks > 0:
        failure_category = "error"

    mcp_isolation_verified = (
        all(t.mcp_isolation_verified for t in trial_results) if trial_results else False
    )
    permission_policy = trial_results[0].permission_policy if trial_results else "manual"

    assistant_response_rate: float = sum(
        1 for t in trial_results if t.assistant_response_status == "received"
    )
    assistant_response_rate = assistant_response_rate / len(trial_results) if trial_results else 0.0

    return BenchmarkSuiteResult(
        suite_id=suite_id,
        suite_version=suite_version,
        suite_name=suite_name,
        agent=trial_results[0].agent if trial_results else "unknown",
        model=trial_results[0].model if trial_results else "unknown",
        mcp_isolation_verified=mcp_isolation_verified,
        permission_policy=permission_policy,
        trial_results=trial_results,
        total_tasks=total_tasks,
        completed_tasks=passed_tasks,
        passed_tasks=passed_tasks,
        failed_tasks=failed_tasks,
        error_tasks=error_tasks,
        timeout_tasks=timeout_tasks,
        mean_task_success_rate=mean_task_success_rate,
        mean_tool_selection_accuracy=mean_tool_selection_accuracy,
        mean_argument_accuracy=mean_argument_accuracy,
        mean_mcp_execution_success_rate=mean_mcp_execution_success_rate,
        mean_side_effect_verification_rate=mean_side_effect_verification_rate,
        mean_latency_seconds=mean_latency_seconds,
        failure_category=failure_category,
        classification=classification,
    )


__all__ = [
    "compute_suite_result",
    "compute_trial_result",
]
