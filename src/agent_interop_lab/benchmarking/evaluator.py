"""Failure classification and assertion pass-rate evaluation."""

from __future__ import annotations

from ..core.results import FailureCategory


def classify_failure(
    *,
    timeout_occurred: bool = False,
    adapter_error: bool = False,
    assertion_failed: bool = False,
    authorization_error: bool = False,
) -> FailureCategory:
    """Classify why a run did not complete successfully.

    Priority order: authorization > timeout > adapter error > assertion
    failure > unknown.
    """
    if authorization_error:
        return FailureCategory.authorization_error
    if timeout_occurred:
        return FailureCategory.timeout
    if adapter_error:
        return FailureCategory.adapter_error
    if assertion_failed:
        return FailureCategory.assertion_failure
    return FailureCategory.unknown


def pass_rate(assertions_passed: int, assertions_total: int) -> float | None:
    """Return the assertion pass rate, or None when there are no assertions."""
    if assertions_total == 0:
        return None
    return assertions_passed / assertions_total
