"""Tests for benchmark scoring engine.

Covers tool selection accuracy, argument accuracy, missing/unexpected
invocations, sequential invocations, and Mock adapter verification semantics.
"""

from __future__ import annotations

import pytest

from agent_interop_lab.adapters.base import AgentRunRequest
from agent_interop_lab.adapters.mock import BenchmarkMockAdapter
from agent_interop_lab.benchmarking.models import (
    BenchmarkTaskStatus,
    BenchmarkTrialResult,
    ExpectedToolInvocation,
)
from agent_interop_lab.benchmarking.scoring import (
    _compare_arguments,
    _compute_argument_accuracy,
    _compute_tool_selection_accuracy,
    compute_suite_result,
    compute_trial_result,
)

# ---------------------------------------------------------------------------
# _compare_arguments tests
# ---------------------------------------------------------------------------


def test_compare_arguments_exact_match():
    """Exact match of keys, values, and types returns 1.0."""
    expected = {"a": 1, "b": "hello", "c": True}
    actual = {"a": 1, "b": "hello", "c": True}
    assert _compare_arguments(expected, actual) == 1.0


def test_compare_arguments_empty_both():
    """Two empty dicts match perfectly."""
    assert _compare_arguments({}, {}) == 1.0


def test_compare_arguments_expected_none():
    """No expected arguments means nothing to match."""
    assert _compare_arguments(None, {"a": 1}) == 0.0


def test_compare_arguments_actual_none():
    """Expected arguments but none provided returns 0.0."""
    assert _compare_arguments({"a": 1}, None) == 0.0


def test_compare_arguments_type_mismatch():
    """Same value but different type is not a match."""
    expected = {"a": 1}  # int
    actual = {"a": "1"}  # str
    assert _compare_arguments(expected, actual) == 0.0


def test_compare_arguments_unexpected_key_penalty():
    """Unexpected keys reduce the score."""
    expected = {"a": 1}
    actual = {"a": 1, "b": 2}
    score = _compare_arguments(expected, actual)
    assert score == pytest.approx(0.9)  # 1.0 match - 0.1 penalty


def test_compare_arguments_partial_match():
    """Partial key match returns proportional score."""
    expected = {"a": 1, "b": 2}
    actual = {"a": 1}
    assert _compare_arguments(expected, actual) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# _compute_tool_selection_accuracy tests
# ---------------------------------------------------------------------------


def test_tool_selection_exact_match():
    """Exact tool match returns 1.0."""
    expected = [ExpectedToolInvocation(tool_name="create_test_record", required=True)]
    actual = [{"name": "create_test_record", "arguments": {}}]
    assert _compute_tool_selection_accuracy(expected, actual) == 1.0


def test_tool_selection_missing_expected():
    """Missing required invocation returns 0.0."""
    expected = [ExpectedToolInvocation(tool_name="create_test_record", required=True)]
    actual = []
    assert _compute_tool_selection_accuracy(expected, actual) == 0.0


def test_tool_selection_unexpected_invocation():
    """Unexpected invocation penalizes the score."""
    expected = [ExpectedToolInvocation(tool_name="echo", required=True)]
    actual = [
        {"name": "echo", "arguments": {}},
        {"name": "unknown_tool", "arguments": {}},
    ]
    score = _compute_tool_selection_accuracy(expected, actual)
    assert score == pytest.approx(0.9)  # 1.0 match - 0.1 penalty


def test_tool_selection_no_expected_no_actual():
    """No expected and no actual returns 1.0."""
    assert _compute_tool_selection_accuracy([], []) == 1.0


def test_tool_selection_no_expected_with_actual():
    """No expected but actual invocations returns 0.0."""
    expected = []
    actual = [{"name": "echo", "arguments": {}}]
    assert _compute_tool_selection_accuracy(expected, actual) == 0.0


def test_tool_selection_multiple_invocations():
    """Multiple sequential invocations all matched."""
    expected = [
        ExpectedToolInvocation(tool_name="echo", required=True),
        ExpectedToolInvocation(tool_name="add", required=True),
    ]
    actual = [
        {"name": "echo", "arguments": {}},
        {"name": "add", "arguments": {}},
    ]
    assert _compute_tool_selection_accuracy(expected, actual) == 1.0


def test_tool_selection_optional_not_required():
    """Optional invocation not called doesn't penalize."""
    expected = [
        ExpectedToolInvocation(tool_name="echo", required=True),
        ExpectedToolInvocation(tool_name="add", required=False),
    ]
    actual = [{"name": "echo", "arguments": {}}]
    assert _compute_tool_selection_accuracy(expected, actual) == 1.0


def test_tool_selection_tool_server_match():
    """Tool server is considered when matching."""
    expected = [
        ExpectedToolInvocation(
            tool_name="create_test_record",
            tool_server="agent-interop-record-server",
            required=True,
        )
    ]
    actual = [
        {"name": "create_test_record", "arguments": {}, "server": "agent-interop-record-server"}
    ]
    assert _compute_tool_selection_accuracy(expected, actual) == 1.0

    # Wrong server should not match
    actual_wrong = [{"name": "create_test_record", "arguments": {}, "server": "other-server"}]
    assert _compute_tool_selection_accuracy(expected, actual_wrong) == 0.0


# ---------------------------------------------------------------------------
# _compute_argument_accuracy tests
# ---------------------------------------------------------------------------


def test_argument_accuracy_exact_match():
    """Exact argument match returns 1.0."""
    expected = [
        ExpectedToolInvocation(
            tool_name="create_test_record",
            expected_arguments={"a": 21, "b": 21},
            required=True,
        )
    ]
    actual = [{"name": "create_test_record", "arguments": {"a": 21, "b": 21}}]
    assert _compute_argument_accuracy(expected, actual) == 1.0


def test_argument_accuracy_type_mismatch():
    """Different types for same value don't match."""
    expected = [
        ExpectedToolInvocation(
            tool_name="add",
            expected_arguments={"a": 1},
            required=True,
        )
    ]
    actual = [{"name": "add", "arguments": {"a": "1"}}]
    assert _compute_argument_accuracy(expected, actual) == 0.0


def test_argument_accuracy_missing_expected():
    """Expected arguments but none provided returns 0.0."""
    expected = [
        ExpectedToolInvocation(
            tool_name="add",
            expected_arguments={"a": 1},
            required=True,
        )
    ]
    actual = [{"name": "add", "arguments": {}}]
    assert _compute_argument_accuracy(expected, actual) == 0.0


def test_argument_accuracy_unexpected_key_penalty():
    """Unexpected keys reduce the score."""
    expected = [
        ExpectedToolInvocation(
            tool_name="add",
            expected_arguments={"a": 1},
            required=True,
        )
    ]
    actual = [{"name": "add", "arguments": {"a": 1, "b": 2}}]
    score = _compute_argument_accuracy(expected, actual)
    assert score == pytest.approx(0.9)


def test_argument_accuracy_server_metadata_stripped():
    """The 'server' metadata key is stripped before comparison."""
    expected = [
        ExpectedToolInvocation(
            tool_name="add",
            expected_arguments={"a": 1},
            required=True,
        )
    ]
    actual = [
        {
            "name": "add",
            "arguments": {"a": 1, "server": "agent-interop-record-server"},
        }
    ]
    assert _compute_argument_accuracy(expected, actual) == 1.0


def test_argument_accuracy_multiple_invocations():
    """Multiple invocations averaged."""
    expected = [
        ExpectedToolInvocation(tool_name="echo", expected_arguments={"msg": "hi"}, required=True),
        ExpectedToolInvocation(tool_name="add", expected_arguments={"a": 1}, required=True),
    ]
    actual = [
        {"name": "echo", "arguments": {"msg": "hi"}},
        {"name": "add", "arguments": {"a": 1}},
    ]
    assert _compute_argument_accuracy(expected, actual) == 1.0


def test_argument_accuracy_no_expected_returns_none():
    """No expected invocations returns None."""
    assert _compute_argument_accuracy([], [{"name": "echo", "arguments": {}}]) is None


def test_argument_accuracy_no_actual_returns_none():
    """No actual invocations returns None."""
    expected = [
        ExpectedToolInvocation(tool_name="echo", expected_arguments={"msg": "hi"}, required=True)
    ]
    assert _compute_argument_accuracy(expected, []) is None


# ---------------------------------------------------------------------------
# compute_trial_result tests
# ---------------------------------------------------------------------------


def test_compute_trial_result_with_expectations():
    """Trial result with task expectations computes accurate metrics."""
    expected_invocations = [
        ExpectedToolInvocation(
            tool_name="create_test_record",
            expected_arguments={"project": "X"},
            required=True,
        )
    ]
    trial = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[
            {
                "name": "create_test_record",
                "arguments": {"project": "X", "server": "agent-interop-record-server"},
            }
        ],
        diagnostics={"mcp_execution_success_rate": 1.0},
        status=BenchmarkTaskStatus.PASSED,
    )

    result = compute_trial_result(trial, expected_invocations)

    assert result.tool_selection_accuracy == 1.0
    assert result.argument_accuracy == 1.0
    assert result.mcp_execution_success_rate == 1.0
    assert result.side_effect_verification_rate is None  # Mock doesn't verify


def test_compute_trial_result_without_expectations():
    """Trial result without task expectations uses diagnostics as-is."""
    trial = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[],
        diagnostics={"tool_selection_accuracy": 0.5},
        status=BenchmarkTaskStatus.PASSED,
    )

    result = compute_trial_result(trial, None)

    assert result.tool_selection_accuracy == 0.5


# ---------------------------------------------------------------------------
# compute_suite_result tests
# ---------------------------------------------------------------------------


def test_compute_suite_result_excludes_ineligible_trials():
    """Trials with None metrics are excluded from aggregate averages."""
    expected = [ExpectedToolInvocation(tool_name="echo", required=True)]

    trial1 = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[{"name": "echo", "arguments": {}}],
        diagnostics={"mcp_execution_success_rate": 1.0},
        status=BenchmarkTaskStatus.PASSED,
    )
    trial2 = BenchmarkTrialResult(
        trial_id="t2",
        suite_id="s1",
        task_id="t2",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[],
        diagnostics={},
        status=BenchmarkTaskStatus.PASSED,
    )

    task_expectations = {"t1": expected, "t2": []}

    result = compute_suite_result(
        suite_id="s1",
        suite_version="1.0.0",
        suite_name="s1",
        trial_results=[trial1, trial2],
        task_expectations=task_expectations,
    )

    # trial1 has tool_selection_accuracy=1.0, trial2 has no expectations so None
    # Only trial1's accuracy should be included
    assert result.mean_tool_selection_accuracy == 1.0
    assert result.total_tasks == 2
    assert result.passed_tasks == 2


def test_compute_suite_result_side_effect_verification_null():
    """Side-effect verification rate is None when no trials verify."""
    expected = [ExpectedToolInvocation(tool_name="echo", required=True)]

    trial = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[{"name": "echo", "arguments": {}}],
        diagnostics={"side_effect_verification_rate": None},
        status=BenchmarkTaskStatus.PASSED,
    )

    result = compute_suite_result(
        suite_id="s1",
        suite_version="1.0.0",
        suite_name="s1",
        trial_results=[trial],
        task_expectations={"t1": expected},
    )

    assert result.mean_side_effect_verification_rate is None


def test_compute_suite_result_all_passed():
    """All tasks passed means classification is 'passed'."""
    expected = [ExpectedToolInvocation(tool_name="echo", required=True)]

    trial = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[{"name": "echo", "arguments": {}}],
        diagnostics={"mcp_execution_success_rate": 1.0},
        status=BenchmarkTaskStatus.PASSED,
    )

    result = compute_suite_result(
        suite_id="s1",
        suite_version="1.0.0",
        suite_name="s1",
        trial_results=[trial],
        task_expectations={"t1": expected},
    )

    assert result.classification == "passed"
    assert result.mean_task_success_rate == 1.0


def test_compute_suite_result_mixed_outcomes():
    """Mixed outcomes produce correct aggregate counts."""
    trial1 = BenchmarkTrialResult(
        trial_id="t1",
        suite_id="s1",
        task_id="t1",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[],
        diagnostics={},
        status=BenchmarkTaskStatus.PASSED,
    )
    trial2 = BenchmarkTrialResult(
        trial_id="t2",
        suite_id="s1",
        task_id="t2",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[],
        diagnostics={},
        status=BenchmarkTaskStatus.FAILED,
    )
    trial3 = BenchmarkTrialResult(
        trial_id="t3",
        suite_id="s1",
        task_id="t3",
        task_category="tool_discovery",
        agent="mock",
        model="unknown",
        tool_invocations=[],
        diagnostics={},
        status=BenchmarkTaskStatus.ERROR,
    )

    result = compute_suite_result(
        suite_id="s1",
        suite_version="1.0.0",
        suite_name="s1",
        trial_results=[trial1, trial2, trial3],
    )

    assert result.total_tasks == 3
    assert result.passed_tasks == 1
    assert result.failed_tasks == 1
    assert result.error_tasks == 1
    assert result.classification == "failed"


# ---------------------------------------------------------------------------
# Mock adapter verification semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mock_success_without_persistent_verification():
    """Mock adapter succeeds but side_effect_verification_rate is None."""
    adapter = BenchmarkMockAdapter()
    request = AgentRunRequest(
        task="Use the MCP tool 'echo' to",
        workspace="/tmp",
        model="unknown",
        timeout_seconds=60,
        permission_policy="manual",
        mcp_config=None,
        run_id="test",
    )

    result = await adapter.run_request(request)

    assert result.status == "success"
    assert result.assistant_response_status == "received"
    assert result.diagnostics["side_effect_verification_rate"] is None
    assert result.diagnostics["mcp_execution_success_rate"] == 1.0
