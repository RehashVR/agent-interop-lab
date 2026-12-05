"""Tests for the execution engine (runner)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import agent_interop_lab.core.runner as runner_mod
from agent_interop_lab.adapters.base import (
    Adapter,
    AdapterResult,
    AgentExecutionResult,
    AgentRunRequest,
)


class FakeAdapter(Adapter):
    name = "fake"

    def __init__(self, result: AdapterResult) -> None:
        self._result = result

    def is_available(self) -> bool:
        return True

    async def run(self, prompt: str, timeout_seconds: int) -> AdapterResult:
        return self._result

    async def run_request(self, request: AgentRunRequest) -> AgentExecutionResult:
        return AgentExecutionResult(
            agent=self.name,
            exit_code=self._result.exit_code or 0,
            session_id=None,
            assistant_response_status="received" if self._result.output else "not_received",
            assistant_response=self._result.output or None,
            duration_seconds=self._result.duration_seconds,
            provider_event_count=0,
            tool_invocations=[],
            diagnostics={},
            status="success" if self._result.error is None else "error",
            raw_events=[],
        )


def _write_workflow(tmp_path, text):
    p = tmp_path / "wf.yaml"
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.asyncio
async def test_runner_success(tmp_path):
    p = _write_workflow(
        tmp_path,
        "schema_version: 1\nid: wf\nname: Wf\nagent:\n  adapter: mock\ntask:\n  prompt: hi\nassertions:\n  - type: output_contains\n    value: hello\n",
    )
    with patch.object(
        runner_mod,
        "_select_adapter",
        return_value=FakeAdapter(AdapterResult(adapter="fake", output="hello world", exit_code=0)),
    ):
        result = await runner_mod.run_workflow(p)
    assert result.error is None
    assert result.metrics.task_completed is True
    assert result.metrics.assertion_pass_rate == 1.0
    assert result.assertions[0].passed is True


@pytest.mark.asyncio
async def test_runner_failed_assertion_reported(tmp_path):
    p = _write_workflow(
        tmp_path,
        "schema_version: 1\nid: wf\nname: Wf\nagent:\n  adapter: mock\ntask:\n  prompt: hi\nassertions:\n  - type: output_contains\n    value: NOT_PRESENT\n",
    )
    with patch.object(
        runner_mod,
        "_select_adapter",
        return_value=FakeAdapter(AdapterResult(adapter="fake", output="hello world", exit_code=0)),
    ):
        result = await runner_mod.run_workflow(p)
    assert result.assertions[0].passed is False
    assert result.metrics.failure_category is not None


@pytest.mark.asyncio
async def test_runner_adapter_error_propagated(tmp_path):
    p = _write_workflow(
        tmp_path,
        "schema_version: 1\nid: wf\nname: Wf\nagent:\n  adapter: opencode\ntask:\n  prompt: hi\n",
    )
    with patch.object(
        runner_mod,
        "_select_adapter",
        return_value=FakeAdapter(
            AdapterResult(adapter="opencode", output="", exit_code=None, error="nope")
        ),
    ):
        result = await runner_mod.run_workflow(p)
    assert result.error == "nope"
    assert result.metrics.failure_category is not None
