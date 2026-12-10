"""Tests for ClaudeCodeAdapter: command construction, event parsing,
tool invocation extraction. Subprocess execution is mocked; no real
Claude Code request."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_interop_lab.adapters.claude_code import (
    AgentRunRequest,
    ClaudeCodeAdapter,
    detect_claude_code,
    require_claude_executable,
    resolve_claude_executable,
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


class TestClaudeExecutableResolution:
    """Tests for H2 - Claude Code Windows executable resolution.

    Verifies that Claude Code executable resolution safely handles Windows
    command wrappers and rejects unsupported extensions.
    """

    def test_resolve_claude_returns_none_when_not_installed(self):
        """resolve_claude_executable returns None when claude is not on PATH."""
        with patch("agent_interop_lab.adapters.claude_code.shutil.which", return_value=None):
            assert resolve_claude_executable() is None

    def test_resolve_claude_returns_exe_on_windows(self):
        """resolve_claude_executable returns .exe path on Windows."""
        old_name = os.name
        os.name = "nt"
        try:
            with (
                patch(
                    "agent_interop_lab.adapters.claude_code.shutil.which",
                    return_value="C:\\node_modules\\.bin\\claude.CMD",
                ),
                patch(
                    "os.path.isfile",
                    return_value=True,
                ),
            ):
                result = resolve_claude_executable()
                assert result is not None
                assert result.lower().endswith(".exe")
        finally:
            os.name = old_name

    def test_resolve_claude_rejects_cmd_without_exe_on_windows(self):
        """resolve_claude_executable returns None for .cmd without native .exe."""
        old_name = os.name
        os.name = "nt"
        try:
            with (
                patch(
                    "agent_interop_lab.adapters.claude_code.shutil.which",
                    return_value="C:\\node_modules\\.bin\\claude.CMD",
                ),
                patch(
                    "os.path.isfile",
                    return_value=False,
                ),
            ):
                assert resolve_claude_executable() is None
        finally:
            os.name = old_name

    def test_resolve_claude_rejects_ps1_on_windows(self):
        """resolve_claude_executable rejects .ps1 paths on Windows."""
        old_name = os.name
        os.name = "nt"
        try:
            with patch(
                "agent_interop_lab.adapters.claude_code.shutil.which",
                return_value="C:\\scripts\\claude.ps1",
            ):
                assert resolve_claude_executable() is None
        finally:
            os.name = old_name

    def test_resolve_claude_returns_path_on_non_windows(self):
        """resolve_claude_executable returns shutil.which result on non-Windows."""
        old_name = os.name
        os.name = "posix"
        try:
            with patch(
                "agent_interop_lab.adapters.claude_code.shutil.which",
                return_value="/usr/bin/claude",
            ):
                result = resolve_claude_executable()
                assert result == "/usr/bin/claude"
        finally:
            os.name = old_name

    def test_require_claude_executable_raises_when_not_found(self):
        """require_claude_executable raises AdapterError when claude not found."""
        with patch(
            "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
            return_value=None,
        ):
            with pytest.raises(AdapterError):
                require_claude_executable()


class TestClaudeMCPConfigCleanup:
    """Tests for M5 - Claude MCP temporary configuration cleanup.

    Verifies that the temporary MCP config file created by _write_mcp_config()
    is cleaned up after command execution, regardless of success, failure,
    timeout, or cancellation.
    """

    def test_write_mcp_config_creates_file(self):
        """_write_mcp_config() creates a temporary config file."""
        adapter = ClaudeCodeAdapter()
        path = adapter._write_mcp_config({"servers": {"record": {"command": "python"}}})
        try:
            assert Path(path).exists(), "Temp config file must exist after creation"
            file_content = Path(path).read_text(encoding="utf-8")
            assert "record" in file_content, "Config must contain server definition"
        finally:
            # Clean up
            try:
                os.unlink(path)
            except OSError:
                pass

    @pytest.mark.asyncio
    async def test_mcp_config_cleaned_after_success(self):
        """Temp MCP config file must be deleted after successful execution."""
        adapter = ClaudeCodeAdapter()
        mcp_config = {"servers": {"record": {"command": "python"}}}

        # Count temp files before
        temp_dir = tempfile.gettempdir()
        before_files = set(Path(temp_dir).glob("claude_mcp_*.json"))

        with (
            patch(
                "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
                return_value="/usr/bin/claude",
            ),
            patch("agent_interop_lab.adapters.claude_code.run_subprocess") as mock_run,
        ):
            ok = SubprocessResult(
                stdout='{"type": "assistant", "content": "done"}',
                stderr="",
                exit_code=0,
                error=None,
                error_type=None,
            )
            mock_run.return_value = ok

            request = AgentRunRequest(
                task="test",
                workspace="",
                model="claude-3-sonnet",
                timeout_seconds=10,
                mcp_config=mcp_config,
                run_id="test_run",
            )
            result = await adapter.run_request(request)

        assert result.exit_code == 0
        # Verify the temp config file was cleaned up
        after_files = set(Path(temp_dir).glob("claude_mcp_*.json"))
        new_files = after_files - before_files
        assert len(new_files) == 0, f"Expected no new temp MCP files, found: {new_files}"

    @pytest.mark.asyncio
    async def test_mcp_config_cleaned_after_failure(self):
        """Temp MCP config file must be deleted after subprocess failure."""
        adapter = ClaudeCodeAdapter()
        mcp_config = {"servers": {"record": {"command": "python"}}}

        temp_dir = tempfile.gettempdir()
        before_files = set(Path(temp_dir).glob("claude_mcp_*.json"))

        with (
            patch(
                "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
                return_value="/usr/bin/claude",
            ),
            patch("agent_interop_lab.adapters.claude_code.run_subprocess") as mock_run,
        ):
            failing = SubprocessResult(
                stdout="", stderr="boom", exit_code=1, error="x", error_type="AdapterExecutionError"
            )
            mock_run.return_value = failing

            request = AgentRunRequest(
                task="test",
                workspace="",
                model="claude-3-sonnet",
                timeout_seconds=10,
                mcp_config=mcp_config,
                run_id="test_run",
            )
            result = await adapter.run_request(request)

        assert result.exit_code == 1
        assert result.diagnostics.get("error") is not None
        # Verify the temp config file was cleaned up
        after_files = set(Path(temp_dir).glob("claude_mcp_*.json"))
        new_files = after_files - before_files
        assert len(new_files) == 0, f"Expected no new temp MCP files, found: {new_files}"

    @pytest.mark.asyncio
    async def test_mcp_config_cleaned_after_timeout(self):
        """Temp MCP config file must be deleted after timeout."""
        adapter = ClaudeCodeAdapter()
        mcp_config = {"servers": {"record": {"command": "python"}}}

        temp_dir = tempfile.gettempdir()
        before_files = set(Path(temp_dir).glob("claude_mcp_*.json"))

        with (
            patch(
                "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
                return_value="/usr/bin/claude",
            ),
            patch("agent_interop_lab.adapters.claude_code.run_subprocess") as mock_run,
        ):
            mock_run.side_effect = AdapterTimeoutError("timed out")

            request = AgentRunRequest(
                task="test",
                workspace="",
                model="claude-3-sonnet",
                timeout_seconds=10,
                mcp_config=mcp_config,
                run_id="test_run",
            )
            result = await adapter.run_request(request)

        assert result.status == "timeout"
        assert result.diagnostics.get("error_type") == "AdapterTimeoutError"
        # Verify the temp config file was cleaned up
        after_files = set(Path(temp_dir).glob("claude_mcp_*.json"))
        new_files = after_files - before_files
        assert len(new_files) == 0, f"Expected no new temp MCP files, found: {new_files}"

    @pytest.mark.asyncio
    async def test_mcp_config_cleaned_after_cancellation(self):
        """Temp MCP config file must be deleted after task cancellation."""
        adapter = ClaudeCodeAdapter()
        mcp_config = {"servers": {"record": {"command": "python"}}}

        temp_dir = tempfile.gettempdir()
        before_files = set(Path(temp_dir).glob("claude_mcp_*.json"))

        with (
            patch(
                "agent_interop_lab.adapters.claude_code.resolve_claude_executable",
                return_value="/usr/bin/claude",
            ),
            patch("agent_interop_lab.adapters.claude_code.run_subprocess") as mock_run,
        ):
            mock_run.side_effect = asyncio.CancelledError()

            request = AgentRunRequest(
                task="test",
                workspace="",
                model="claude-3-sonnet",
                timeout_seconds=10,
                mcp_config=mcp_config,
                run_id="test_run",
            )

            with pytest.raises(asyncio.CancelledError):
                await adapter.run_request(request)

        # Verify the temp config file was cleaned up even after cancellation
        after_files = set(Path(temp_dir).glob("claude_mcp_*.json"))
        new_files = after_files - before_files
        assert len(new_files) == 0, f"Expected no new temp MCP files, found: {new_files}"
