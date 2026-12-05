"""Reproduction test for MCPClient stdio connection (Phase 2 investigation).

Verifies whether the actual MCPClient.connect_stdio (SDK ClientSession over
stdio_client) works against a local deterministic server on Windows. This
isolates the previously observed ClientSession.initialize() timeout.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agent_interop_lab.mcp.client import MCPClient, MCPClientError
from agent_interop_lab.mcp.opencode_integration_harness import (
    _extract_agent_tool_calls,
    format_diagnostic_summary,
)
from agent_interop_lab.mcp.schemas import StdioServerConfig

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "mcp_server" / "server_fixture.py"


@pytest.mark.asyncio
async def test_mcpclient_stdio_connect_and_list_tools():
    config = StdioServerConfig(command=sys.executable, args=[str(SERVER_SCRIPT)])
    client = MCPClient(timeout_seconds=15)
    async with client.connect_stdio(config, allow_subprocess=True):
        assert client.is_connected
        info = await client.inspect()
        names = {t.name for t in info.tools}
        assert {"echo", "add"} <= names


@pytest.mark.asyncio
async def test_mcpclient_stdio_call_tool():
    config = StdioServerConfig(command=sys.executable, args=[str(SERVER_SCRIPT)])
    client = MCPClient(timeout_seconds=15)
    async with client.connect_stdio(config, allow_subprocess=True):
        result = await client.call_tool("add", {"a": 2, "b": 3})
        assert result is not None


@pytest.mark.asyncio
async def test_mcpclient_subprocess_denied_by_default():
    """Generic MCP subprocess execution must remain denied by default."""
    config = StdioServerConfig(command=sys.executable, args=[str(SERVER_SCRIPT)])
    client = MCPClient(timeout_seconds=15)
    with pytest.raises(MCPClientError, match="not authorized"):
        async with client.connect_stdio(config):
            pass


@pytest.mark.asyncio
async def test_mcpclient_stale_fixture_path_fails_clearly():
    """An invalid/stale fixture path must fail clearly when authorized."""
    stale_script = SERVER_SCRIPT.parent / "does_not_exist.py"
    config = StdioServerConfig(command=sys.executable, args=[str(stale_script)])
    client = MCPClient(timeout_seconds=5)
    # The MCP SDK raises an exception group when the child process exits early.
    with pytest.raises(BaseExceptionGroup):
        async with client.connect_stdio(config, allow_subprocess=True):
            pass


# --- OpenCode NDJSON event parser regression tests ---

# Representative OpenCode v2.4.3 --format json NDJSON events.
_TOOL_USE_EVENT = (
    '{"type": "tool_use", "timestamp": 1733000000000, "sessionID": "s_1",'
    ' "part": {"type": "tool", "state": {"status": "completed", '
    '"output": "ok"}, "tool": "create_test_record", "callID": "c_1", '
    '"messageID": "m_1", "partID": "p_1"}}'
)

_TOOL_RESULT_EVENT = (
    '{"type": "mcp_tool_result", "tool_use_id": "c_1", "is_error": false, '
    '"content": [{"type": "text", "text": "recorded"}]}'
)

_AGENT_MESSAGE_EVENT = (
    '{"type": "message.part.updated", "timestamp": 1733000000001, '
    '"sessionID": "s_1", "properties": {"part": {"type": "tool", '
    '"state": {"status": "completed"}, "tool": "echo", "callID": "c_2", '
    '"messageID": "m_2", "partID": "p_2"}}}'
)

_TEXT_EVENT = '{"type": "text", "timestamp": 1733000000002, "sessionID": "s_1"}'


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_recognizes_tool_use():
    """A tool_use event with part.type == "tool" is extracted."""
    events = f"{_TOOL_USE_EVENT}\n{_TEXT_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    assert len(calls) == 1
    assert calls[0]["name"] == "create_test_record"
    assert calls[0]["part_id"] == "p_1"
    assert calls[0]["message_id"] == "m_1"


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_recognizes_multiple_tool_calls():
    """Multiple tool_use events are all extracted."""
    events = f"{_TOOL_USE_EVENT}\n{_TOOL_RESULT_EVENT}\n{_AGENT_MESSAGE_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    names = [c["name"] for c in calls]
    assert names == ["create_test_record", "echo"]


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_ignores_non_tool_events():
    """Non-tool NDJSON events do not produce tool calls."""
    events = f"{_TEXT_EVENT}\n{_TOOL_RESULT_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    assert calls == []


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_handles_malformed_json():
    """Malformed JSON lines are skipped without failing the whole parse."""
    events = f"{_TOOL_USE_EVENT}\nnot json at all\n{_TEXT_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    assert len(calls) == 1
    assert calls[0]["name"] == "create_test_record"


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_empty_input():
    """Empty input yields no tool calls."""
    assert _extract_agent_tool_calls("") == []
    assert _extract_agent_tool_calls("\n\n") == []


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_tool_result_not_mistaken_for_invocation():
    """A tool_result event is not counted as an agent tool invocation."""
    events = f"{_TOOL_RESULT_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    assert calls == []


@pytest.mark.asyncio
async def test_extract_agent_tool_calls_recognizes_custom_tool_name():
    """A tool_use event with a custom tool name (outside the old allowlist)
    is correctly extracted. The old allowlist ['create_test_record', 'echo', 'add']
    previously prevented extraction of any tool with a different name."""
    custom_event = (
        '{"type": "tool_use", "timestamp": 1733000000000, "sessionID": "s_1",'
        ' "part": {"type": "tool", "state": {"status": "completed"}, '
        '"tool": "custom_tool_x", "callID": "c_3", "messageID": "m_3", '
        '"partID": "p_3"}}'
    )
    events = f"{custom_event}\n{_TEXT_EVENT}\n"
    calls = _extract_agent_tool_calls(events)
    assert len(calls) == 1
    assert calls[0]["name"] == "custom_tool_x"
    assert calls[0]["part_id"] == "p_3"
    assert calls[0]["message_id"] == "m_3"


@pytest.mark.asyncio
async def test_format_diagnostic_summary_exit_code_zero():
    """Exit code 0 is preserved in diagnostic summary."""
    diag = {
        "open_code_exit_code": 0,
        "raw_stdout_redacted": '{"type": "tool_use", "part": {"type": "tool", "tool": "create_test_record"}}',
        "raw_stderr_redacted": "",
        "tool_calls_found": [{"name": "create_test_record"}],
    }
    summary = format_diagnostic_summary(diag)
    assert "OpenCode exit code: 0" in summary


@pytest.mark.asyncio
async def test_format_diagnostic_summary_nonzero_exit_code():
    """Non-zero exit code is preserved in diagnostic summary."""
    diag = {
        "open_code_exit_code": 1,
        "raw_stdout_redacted": "",
        "raw_stderr_redacted": "error: model not found",
        "tool_calls_found": [],
    }
    summary = format_diagnostic_summary(diag)
    assert "OpenCode exit code: 1" in summary


@pytest.mark.asyncio
async def test_format_diagnostic_summary_no_stdout():
    """Missing stdout is reported clearly."""
    diag = {
        "open_code_exit_code": 0,
        "raw_stdout_redacted": "",
        "raw_stderr_redacted": "",
        "tool_calls_found": [],
    }
    summary = format_diagnostic_summary(diag)
    assert "stdout bytes: 0" in summary


@pytest.mark.asyncio
async def test_format_diagnostic_summary_tool_calls_found():
    """Valid tool invocation events appear in diagnostic summary."""
    diag = {
        "open_code_exit_code": 0,
        "raw_stdout_redacted": "",
        "raw_stderr_redacted": "",
        "tool_calls_found": [
            {"name": "create_test_record", "arguments": {"execution_id": "exec_1"}},
            {"name": "create_test_record", "arguments": {"execution_id": "exec_2"}},
        ],
    }
    summary = format_diagnostic_summary(diag)
    assert "tool_calls_found: 2" in summary
    assert "tool_call: create_test_record" in summary


@pytest.mark.asyncio
async def test_format_diagnostic_summary_no_credentials_leaked():
    """No credentials appear in diagnostic summary output."""
    diag = {
        "open_code_exit_code": 0,
        "raw_stdout_redacted": "INTEROP_OPENCODE_MODEL=sk-1234567890abcdef",
        "raw_stderr_redacted": "",
        "tool_calls_found": [],
    }
    summary = format_diagnostic_summary(diag)
    assert "sk-1234567890abcdef" not in summary
    assert "INTEROP_OPENCODE_MODEL=sk-" not in summary
