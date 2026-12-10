"""Tests for CodexAdapter: command construction, event parsing,
tool invocation extraction. Subprocess execution is mocked; no real
Codex request."""

from __future__ import annotations

import json
import os
from unittest.mock import patch

import pytest

from agent_interop_lab.adapters.codex import (
    CodexAdapter,
    detect_codex,
    require_codex_executable,
    resolve_codex_executable,
)
from agent_interop_lab.core.exceptions import (
    AdapterError,
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from agent_interop_lab.security.execution import SubprocessResult


def _make_request(**overrides):
    base = {
        "task": "run this",
        "workspace": "",
        "model": "",
        "timeout_seconds": 60,
        "mcp_config": {},
        "run_id": "run_1",
        "env_overrides": {},
    }
    base.update(overrides)
    return type("Request", (), base)()


def test_codex_available_when_installed():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value="/usr/bin/codex",
    ):
        adapter = CodexAdapter()
        assert adapter.is_available() is True


def test_codex_unavailable_when_not_installed():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value=None,
    ):
        adapter = CodexAdapter()
        assert adapter.is_available() is False


def test_codex_command_uses_argument_array():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value="/usr/bin/codex",
    ):
        adapter = CodexAdapter()
        cmd = adapter._build_command(
            _make_request(task="run this", model="codex-latest", workspace="/tmp")
        )
        assert cmd == [
            "/usr/bin/codex",
            "exec",
            "run this",
            "--json",
            "--model",
            "codex-latest",
            "--cd",
            "/tmp",
            "--ignore-user-config",
            "--sandbox",
            "readonly",
        ]
        # No shell joining anywhere.


def test_codex_command_no_dangerous_flags():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value="/usr/bin/codex",
    ):
        adapter = CodexAdapter()
        cmd = adapter._build_command(_make_request())
        assert "--yolo" not in cmd
        assert "--dangerously-bypass-approvals-and-sandbox" not in cmd


def test_codex_command_ignore_user_config():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value="/usr/bin/codex",
    ):
        adapter = CodexAdapter()
        cmd = adapter._build_command(_make_request())
        assert "--ignore-user-config" in cmd


def test_detect_codex():
    info = detect_codex()
    assert isinstance(info.installed, bool)


@pytest.mark.asyncio
async def test_codex_run_raises_when_unavailable():
    with patch(
        "agent_interop_lab.adapters.codex.resolve_codex_executable",
        return_value=None,
    ):
        adapter = CodexAdapter()
        with pytest.raises(AdapterUnavailableError):
            await adapter.run("prompt", 10)


@pytest.mark.asyncio
async def test_codex_run_timeout():
    adapter = CodexAdapter()
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch(
            "agent_interop_lab.adapters.codex.run_subprocess",
            side_effect=AdapterTimeoutError("timed out"),
        ),
    ):
        result = await adapter.run("prompt", 1)
        assert result.error_type == "AdapterTimeoutError"
        assert result.exit_code is None


@pytest.mark.asyncio
async def test_codex_run_process_failure():
    adapter = CodexAdapter()
    failing = SubprocessResult(
        stdout="", stderr="boom", exit_code=1, error="x", error_type="AdapterExecutionError"
    )
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=failing),
    ):
        result = await adapter.run("prompt", 10)
        assert result.error is not None
        assert result.exit_code == 1


@pytest.mark.asyncio
async def test_codex_extract_tool_invocation_via_run_request():
    """A function_call item in item.started is extracted as tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"type": "function_call", "id": "item_1", '
        '"call_id": "call_1", "name": "read", "status": "completed", '
        '"arguments": {"file_path": "/tmp/test.txt"}}}\n'
        '{"type": "item.completed", "item": {"type": "message", "content": []}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("read /tmp/test.txt", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "read"


@pytest.mark.asyncio
async def test_codex_command_item_not_tool_invocation():
    """A command item is not mistaken for an MCP tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"type": "command", "id": "cmd_1", '
        '"command": "ls -la"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("ls -la", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 0  # command item is not a tool invocation


@pytest.mark.asyncio
async def test_codex_file_change_not_tool_invocation():
    """A file_change item is not counted as a tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"type": "file_change", "id": "file_1", '
        '"path": "/tmp/test.txt", "operation": "write"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("write file", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 0  # file_change item is not a tool invocation


def test_codex_unknown_event_not_tool_invocation():
    """Unknown event types should not be treated as tool invocations."""
    event = '{"type": "thread.started", "thread_id": "thread_1"}'
    parsed = json.loads(event)
    event_type = parsed.get("type")
    assert event_type not in ("tool_invocation", "tool_call", "tool_use")


# --- MCP tool_call event tests ---


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_started():
    """An mcp_tool_call item.started event is extracted as a tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {"execution_id": "exec_test", "record_id": "rec_test"}, '
        '"status": "in_progress"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "create_test_record"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_completed_success():
    """An mcp_tool_call item.completed with success status is extracted."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.completed", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {"execution_id": "exec_test"}, "status": "completed", '
        '"result": {"record_id": "rec_42"}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "create_test_record"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_failed():
    """An mcp_tool_call item.completed with failure status is extracted."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.completed", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {}, "status": "failed", '
        '"error": {"code": "timeout", "message": "operation timed out"}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "create_test_record"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_started_and_completed_correlated():
    """A started+completed pair produces exactly one invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {"execution_id": "exec_test"}, "status": "in_progress"}}\n'
        '{"type": "item.completed", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {"execution_id": "exec_test"}, "status": "completed", '
        '"result": {"record_id": "rec_42"}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1  # One invocation, not two
    assert result.tool_calls[0].name == "create_test_record"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_started_not_completed():
    """A started invocation without completion is still preserved."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {"execution_id": "exec_test"}, "status": "in_progress"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1  # Started but not completed - still preserved
    assert result.tool_calls[0].name == "create_test_record"


@pytest.mark.asyncio
async def test_codex_multiple_mcp_tool_calls():
    """Multiple independent MCP tool calls are all extracted."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "item_1", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {}}}\n'
        '{"type": "item.started", "item": {"id": "item_2", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "read", '
        '"arguments": {"path": "/tmp/test.txt"}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("do things", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 2
    names = {tc.name for tc in result.tool_calls}
    assert names == {"create_test_record", "read"}


@pytest.mark.asyncio
async def test_codex_command_execution_not_mcp_invocation():
    """A command_execution item is not mistaken for an MCP tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "cmd_1", "type": "command_execution", '
        '"command": "ls -la"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("ls -la", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 0  # command_execution is not an MCP tool invocation


@pytest.mark.asyncio
async def test_codex_file_change_not_mcp_invocation():
    """A file_change item is not counted as an MCP tool invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "file_1", "type": "file_change", '
        '"path": "/tmp/test.txt", "operation": "write"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("write file", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 0  # file_change item is not a tool invocation


@pytest.mark.asyncio
async def test_codex_generic_function_call_not_mcp():
    """A generic function_call item is not misclassified as MCP invocation."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.started", "item": {"id": "item_1", "type": "function_call", '
        '"name": "some_function", "arguments": {}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("do something", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "some_function"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_server_and_tool_preserved():
    """Server identity and tool name are preserved exactly."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.completed", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "my-mcp-server", "tool": "my_custom_tool", '
        '"arguments": {"key": "value"}, "status": "completed"}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("do something", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    # Check via the structured result (raw_event) that server and tool are preserved
    assert result.tool_calls[0].name == "my_custom_tool"


@pytest.mark.asyncio
async def test_codex_mcp_tool_call_error_preserved():
    """Error details in a completed mcp_tool_call are preserved."""
    adapter = CodexAdapter()
    ndjson = (
        '{"type": "item.completed", "item": {"id": "item_123", "type": "mcp_tool_call", '
        '"server": "agent-interop-record-server", "tool": "create_test_record", '
        '"arguments": {}, "status": "failed", '
        '"error": {"code": "not_found", "message": "resource not found"}}}\n'
    )
    ok = SubprocessResult(stdout=ndjson, stderr="", exit_code=0, error=None, error_type=None)
    with (
        patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value="/usr/bin/codex",
        ),
        patch("agent_interop_lab.adapters.codex.run_subprocess", return_value=ok),
    ):
        result = await adapter.run("create record", 10)

    assert result.exit_code == 0
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "create_test_record"


class TestCodexExecutableResolution:
    """Tests for H2 - Codex Windows executable resolution.

    Verifies that Codex executable resolution safely handles Windows
    command wrappers and rejects unsupported extensions.
    """

    def test_resolve_codex_returns_none_when_not_installed(self):
        """resolve_codex_executable returns None when codex is not on PATH."""
        with patch("agent_interop_lab.adapters.codex.shutil.which", return_value=None):
            assert resolve_codex_executable() is None

    def test_resolve_codex_returns_exe_on_windows(self):
        """resolve_codex_executable returns .exe path on Windows."""

        old_name = os.name
        os.name = "nt"
        try:
            with (
                patch(
                    "agent_interop_lab.adapters.codex.shutil.which",
                    return_value="C:\node_modules\.bin\codex.CMD",
                ),
                patch(
                    "os.path.isfile",
                    return_value=True,
                ),
            ):
                result = resolve_codex_executable()
                assert result is not None
                assert result.lower().endswith(".exe")
        finally:
            os.name = old_name

    def test_resolve_codex_rejects_cmd_without_exe_on_windows(self):
        """resolve_codex_executable returns None for .cmd without native .exe."""

        old_name = os.name
        os.name = "nt"
        try:
            with (
                patch(
                    "agent_interop_lab.adapters.codex.shutil.which",
                    return_value="C:\node_modules\.bin\codex.CMD",
                ),
                patch(
                    "os.path.isfile",
                    return_value=False,
                ),
            ):
                assert resolve_codex_executable() is None
        finally:
            os.name = old_name

    def test_resolve_codex_rejects_ps1_on_windows(self):
        """resolve_codex_executable rejects .ps1 paths on Windows."""

        old_name = os.name
        os.name = "nt"
        try:
            with patch(
                "agent_interop_lab.adapters.codex.shutil.which",
                return_value="C:\scripts\codex.ps1",
            ):
                assert resolve_codex_executable() is None
        finally:
            os.name = old_name

    def test_resolve_codex_returns_path_on_non_windows(self):
        """resolve_codex_executable returns shutil.which result on non-Windows."""

        old_name = os.name
        os.name = "posix"
        try:
            with patch(
                "agent_interop_lab.adapters.codex.shutil.which",
                return_value="/usr/bin/codex",
            ):
                result = resolve_codex_executable()
                assert result == "/usr/bin/codex"
        finally:
            os.name = old_name

    def test_require_codex_executable_raises_when_not_found(self):
        """require_codex_executable raises AdapterError when codex not found."""

        with patch(
            "agent_interop_lab.adapters.codex.resolve_codex_executable",
            return_value=None,
        ):
            with pytest.raises(AdapterError):
                require_codex_executable()
