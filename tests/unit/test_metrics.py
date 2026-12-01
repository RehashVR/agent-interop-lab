"""Tests for metrics and failure classification."""

from __future__ import annotations

from agent_interop_lab.benchmarking.evaluator import classify_failure, pass_rate
from agent_interop_lab.benchmarking.metrics import build_metrics
from agent_interop_lab.core.results import FailureCategory


def test_build_metrics_records_only_provided():
    m = build_metrics(execution_duration_seconds=1.5, timeout_occurred=True)
    assert m.execution_duration_seconds == 1.5
    assert m.timeout_occurred is True
    assert m.task_completed is None
    assert m.token_usage is None


def test_classify_failure_priority():
    assert classify_failure(authorization_error=True) == FailureCategory.authorization_error
    assert classify_failure(timeout_occurred=True, adapter_error=True) == FailureCategory.timeout
    assert classify_failure(adapter_error=True) == FailureCategory.adapter_error
    assert classify_failure(assertion_failed=True) == FailureCategory.assertion_failure
    assert classify_failure() == FailureCategory.unknown


def test_pass_rate():
    assert pass_rate(3, 4) == 0.75
    assert pass_rate(0, 0) is None
    assert pass_rate(5, 5) == 1.0
