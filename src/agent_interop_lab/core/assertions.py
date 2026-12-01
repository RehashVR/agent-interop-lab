"""Workflow assertion evaluation.

Assertions independently determine whether an expected outcome was achieved.
An agent's claim of success is never treated as sufficient proof.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..security.execution import resolve_within
from .exceptions import InteropError
from .results import AssertionResult


class AssertionError_(InteropError):
    """Raised when an assertion cannot be evaluated."""


def evaluate(  # noqa: PLR0912, PLR0915 - one branch per supported assertion type
    assertion_type: str,
    value: Any,
    output: str,
    workdir: str | None = None,
) -> AssertionResult:
    """Evaluate a single assertion against observed agent output.

    Returns an AssertionResult. A failed assertion is represented as
    passed=False with a detail message; this function never raises for a
    failed assertion.
    """
    workdir_path = Path(workdir) if workdir else Path.cwd()

    try:
        if assertion_type == "output_contains":
            passed = isinstance(output, str) and str(value) in output
            detail = (
                f'output contains "{value}"' if passed else f'output does not contain "{value}"'
            )
        elif assertion_type == "output_regex":
            pattern = str(value)
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                return AssertionResult(
                    type=assertion_type,
                    value=value,
                    passed=False,
                    detail=f"invalid regex {pattern!r}: {exc}",
                )
            passed = isinstance(output, str) and compiled.search(output) is not None
            detail = (
                f"output matches regex {pattern!r}"
                if passed
                else f"output does not match regex {pattern!r}"
            )
        elif assertion_type == "file_exists":
            target = str(value)
            path = resolve_within(workdir_path, target)
            if path is None or not path.exists():
                passed = False
                detail = f"file {target!r} does not exist or is outside the workspace"
            else:
                passed = True
                detail = f"file {target!r} exists"
        elif assertion_type == "file_contains":
            target = str(value)
            path = resolve_within(workdir_path, target)
            if path is None or not path.exists():
                passed = False
                detail = f"file {target!r} does not exist or is outside the workspace"
            else:
                try:
                    contents = path.read_text(encoding="utf-8")
                    passed = str(value) in contents
                    detail = (
                        f"file {target!r} contains {str(value)!r}"
                        if passed
                        else f"file {target!r} does not contain {str(value)!r}"
                    )
                except OSError as exc:
                    passed = False
                    detail = f"cannot read file {target!r}: {exc}"
        elif assertion_type == "json_value_equals":
            try:
                parsed = json.loads(output) if isinstance(output, str) else output
            except (json.JSONDecodeError, TypeError) as exc:
                return AssertionResult(
                    type=assertion_type,
                    value=value,
                    passed=False,
                    detail=f"output is not valid JSON: {exc}",
                )
            if isinstance(parsed, dict):
                passed = parsed == value
                detail = (
                    f"JSON value equals {value!r}"
                    if passed
                    else f"JSON value {parsed!r} does not equal {value!r}"
                )
            else:
                passed = False
                detail = "output is not a JSON object"
        else:
            return AssertionResult(
                type=assertion_type,
                value=value,
                passed=False,
                detail=f"unknown assertion type {assertion_type!r}",
            )

        return AssertionResult(type=assertion_type, value=value, passed=passed, detail=detail)
    except AssertionError_:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        return AssertionResult(
            type=assertion_type,
            value=value,
            passed=False,
            detail=f"assertion evaluation error: {exc}",
        )


__all__ = ["AssertionError_", "AssertionResult", "evaluate"]
