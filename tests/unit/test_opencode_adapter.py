"""Tests for OpenCodeAdapter: command construction, availability, timeouts,
process failures. Subprocess execution is mocked; no real OpenCode run."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from agent_interop_lab.adapters.opencode import OpenCodeAdapter, detect_opencode
from agent_interop_lab.core.exceptions import (
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from agent_interop_lab.security.execution import SubprocessResult


def test_opencode_available_when_installed():
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
    ):
        adapter = OpenCodeAdapter()
        assert adapter.is_available() is True


def test_opencode_unavailable_when_not_installed():
    with patch(
        "agent_interop_lab.security.execution.resolve_opencode_executable",
        return_value=None,
    ):
        adapter = OpenCodeAdapter()
        assert adapter.is_available() is False


def test_detect_opencode():
    info = detect_opencode()
    assert isinstance(info.installed, bool)


def test_command_uses_argument_array():
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
    ):
        adapter = OpenCodeAdapter()
        cmd = adapter._build_command("run this")
        assert cmd == [
            "C:\\opencode.exe",
            "run",
            "--format",
            "json",
            "run this",
        ]
        # No shell joining anywhere.


def test_command_with_session_and_auto():
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
    ):
        adapter = OpenCodeAdapter(session_id="s-1", auto_approve=True)
        cmd = adapter._build_command("prompt")
        assert cmd == [
            "C:\\opencode.exe",
            "run",
            "--format",
            "json",
            "--session",
            "s-1",
            "--auto",
            "prompt",
        ]


@pytest.mark.asyncio
async def test_run_raises_when_unavailable():
    with patch(
        "agent_interop_lab.security.execution.resolve_opencode_executable",
        return_value=None,
    ):
        adapter = OpenCodeAdapter()
        with pytest.raises(AdapterUnavailableError):
            await adapter.run("prompt", 10)


@pytest.mark.asyncio
async def test_run_timeout():
    adapter = OpenCodeAdapter()
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
        patch(
            "agent_interop_lab.adapters.opencode.run_subprocess",
            side_effect=AdapterTimeoutError("timed out"),
        ),
    ):
        result = await adapter.run("prompt", 1)
        assert result.error_type == "AdapterTimeoutError"
        assert result.exit_code is None


@pytest.mark.asyncio
async def test_run_process_failure():
    adapter = OpenCodeAdapter()
    failing = SubprocessResult(
        stdout="", stderr="boom", exit_code=1, error="x", error_type="AdapterExecutionError"
    )
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
        patch(
            "agent_interop_lab.adapters.opencode.run_subprocess",
            return_value=failing,
        ),
    ):
        result = await adapter.run("prompt", 10)
        assert result.error is not None
        assert result.exit_code == 1


@pytest.mark.asyncio
async def test_run_structured_json_output():
    adapter = OpenCodeAdapter()
    structured = '{"output": "interop demo passed", "tool_calls": [{"name": "read", "arguments": {"path": "a.txt"}}]}'
    ok = SubprocessResult(stdout=structured, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
        patch("agent_interop_lab.adapters.opencode.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("prompt", 10)
        assert result.output == "interop demo passed"
        assert result.exit_code == 0
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0].name == "read"


@pytest.mark.asyncio
async def test_run_ndjson_multiple_events():
    """Multiple newline-delimited JSON events are all parsed."""
    adapter = OpenCodeAdapter()
    events = [
        '{"type": "tool_call", "tool_calls": [{"name": "read", "arguments": {"path": "a.txt"}}]}',
        '{"type": "message", "output": "interop demo passed"}',
        "not json at all",
        '{"type": "final", "output": "final answer"}',
    ]
    ok = SubprocessResult(
        stdout="\n".join(events), stderr="", exit_code=0, error=None, error_type=None
    )
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
        patch("agent_interop_lab.adapters.opencode.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("prompt", 10)
    # Output accumulates the textual message events in order.
    assert "interop demo passed" in result.output
    assert "final answer" in result.output
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "read"
    # Structured output reflects the last parsed event.
    assert result.structured is not None


@pytest.mark.asyncio
async def test_run_malformed_output_falls_back_to_raw():
    """Malformed/non-JSON output falls back to raw stdout instead of erroring."""
    adapter = OpenCodeAdapter()
    ok = SubprocessResult(
        stdout="just some plain text output", stderr="", exit_code=0, error=None, error_type=None
    )
    with (
        patch(
            "agent_interop_lab.security.execution.resolve_opencode_executable",
            return_value="C:\\opencode.exe",
        ),
        patch("os.path.isfile", return_value=True),
        patch("agent_interop_lab.adapters.opencode.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("prompt", 10)
    assert result.output == "just some plain text output"
    assert result.structured is None
    assert result.exit_code == 0
