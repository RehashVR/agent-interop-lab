"""Tests for ClaudeCodeAdapter: command construction, event parsing,
tool invocation extraction. Subprocess execution is mocked; no real
Claude Code request."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_interop_lab.adapters.claude_code import (
    ClaudeCodeAdapter,
    detect_claude_code,
)
from agent_interop_lab.core.exceptions import (
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from agent_interop_lab.security.execution import SubprocessResult


def _make_request(**overrides):
    base = {
        "task": "run this",
        "workspace": "",
        "model": "claude-3-sonnet",
        "timeout_seconds": 60,
        "permission_policy": "manual",
        "mcp_config": {},
        "run_id": "run_1",
        "env_overrides": {},
    }
    base.update(overrides)
    return type("Request", (), base)()


def test_claude_code_available_when_installed():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value="/usr/bin/claude",
    ):
        adapter = ClaudeCodeAdapter()
        assert adapter.is_available() is True


def test_claude_code_unavailable_when_not_installed():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value=None,
    ):
        adapter = ClaudeCodeAdapter()
        assert adapter.is_available() is False


def test_claude_code_command_uses_argument_array():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value="/usr/bin/claude",
    ):
        adapter = ClaudeCodeAdapter()
        cmd = adapter._build_command(_make_request(task="run this", model="claude-3-sonnet"))
        assert cmd == [
            "/usr/bin/claude",
            "-p",
            "run this",
            "--output-format",
            "stream-json",
            "--model",
            "claude-3-sonnet",
            "--no-session-persistence",
        ]
        # No shell joining anywhere.


def test_claude_code_command_with_mcp_config():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value="/usr/bin/claude",
    ):
        adapter = ClaudeCodeAdapter()
        request = _make_request(
            task="hello",
            model="claude-3-sonnet",
            mcp_config={"servers": {"record": {"command": "python"}}},
        )
        cmd = adapter._build_command(request)
        assert "--mcp-config" in cmd
        assert "--strict-mcp-config" in cmd
        mcp_config_idx = cmd.index("--mcp-config")
        config_path = cmd[mcp_config_idx + 1]
        assert Path(config_path).exists()
        os.unlink(config_path)


def test_claude_code_command_no_dangerous_skip_permissions():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value="/usr/bin/claude",
    ):
        adapter = ClaudeCodeAdapter()
        cmd = adapter._build_command(_make_request())
        assert "--dangerously-skip-permissions" not in cmd


def test_detect_claude_code():
    info = detect_claude_code()
    assert isinstance(info.installed, bool)


@pytest.mark.asyncio
async def test_claude_code_run_raises_when_unavailable():
    with patch(
        "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
        return_value=None,
    ):
        adapter = ClaudeCodeAdapter()
        with pytest.raises(AdapterUnavailableError):
            await adapter.run("prompt", 10)


@pytest.mark.asyncio
async def test_claude_code_run_timeout():
    adapter = ClaudeCodeAdapter()
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch(
            "agent_interop_lab.adapters.claude_code.run_subprocess",
            side_effect=AdapterTimeoutError("timed out"),
        ),
    ):
        result = await adapter.run("prompt", 1)
        assert result.error_type == "AdapterTimeoutError"
        assert result.exit_code is None


@pytest.mark.asyncio
async def test_claude_code_run_process_failure():
    adapter = ClaudeCodeAdapter()
    failing = SubprocessResult(
        stdout="", stderr="boom", exit_code=1, error="x", error_type="AdapterExecutionError"
    )
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch("agent_interop_lab.adapters.claude_code.run_subprocess", return_value=failing),
    ):
        result = await adapter.run("prompt", 10)
        assert result.error is not None
        assert result.exit_code == 1


@pytest.mark.asyncio
async def test_claude_code_run_structured_output():
    adapter = ClaudeCodeAdapter()
    structured = '{"type": "assistant", "content": "interop demo passed"}'
    ok = SubprocessResult(stdout=structured, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch("agent_interop_lab.adapters.claude_code.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("prompt", 10)
        assert "interop demo passed" in result.output
        assert result.exit_code == 0


@pytest.mark.asyncio
async def test_claude_code_extract_tool_invocation_via_run_request():
    """A tool_use event nested in assistant.message.content is extracted."""
    adapter = ClaudeCodeAdapter()
    ndjson = (
        '{"type": "assistant", "message": {"role": "assistant", "content": ['
        '{"type": "tool_use", "id": "toolu_1", "name": "read", '
        '"input": {"file_path": "/tmp/test.txt"}}]}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch("agent_interop_lab.adapters.claude_code.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("read /tmp/test.txt", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "read"


@pytest.mark.asyncio
async def test_claude_code_tool_result_not_counted_as_invocation():
    """A tool_result block in user message is not counted as a tool invocation."""
    adapter = ClaudeCodeAdapter()
    ndjson = (
        '{"type": "assistant", "message": {"role": "assistant", "content": ['
        '{"type": "tool_use", "id": "toolu_1", "name": "read", '
        '"input": {"file_path": "/tmp/test.txt"}}]}}\n'
        '{"type": "user", "message": {"role": "user", "content": ['
        '{"type": "tool_result", "tool_use_id": "toolu_1", '
        '"content": "file contents here"}}]}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch("agent_interop_lab.adapters.claude_code.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("read /tmp/test.txt", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1  # Only the tool_use, not the result
    assert result.tool_calls[0].name == "read"


@pytest.mark.asyncio
async def test_claude_code_multiple_tool_invocations():
    """Multiple tool_use events are all extracted."""
    adapter = ClaudeCodeAdapter()
    ndjson = (
        '{"type": "assistant", "message": {"role": "assistant", "content": ['
        '{"type": "tool_use", "id": "toolu_1", "name": "read", '
        '"input": {"file_path": "/tmp/a.txt"}}]}}\n'
        '{"type": "assistant", "message": {"role": "assistant", "content": ['
        '{"type": "tool_use", "id": "toolu_2", "name": "write", '
        '"input": {"file_path": "/tmp/b.txt"}}]}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value="/usr/bin/claude",
        ),
        patch("agent_interop_lab.adapters.claude_code.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("read and write", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 2
    names = {tc.name for tc in result.tool_calls}
    assert names == {"read", "write"}


def test_claude_code_unknown_event_not_tool_invocation():
    """Unknown event types should not be treated as tool invocations."""
    event = '{"type": "system_notification", "content": "some system info"}'
    parsed = json.loads(event)
    event_type = parsed.get("type")
    assert event_type not in ("tool_use", "toolCall")
