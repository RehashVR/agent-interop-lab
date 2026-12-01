"""Reproduction test for MCPClient stdio connection (Phase 2 investigation).

Verifies whether the actual MCPClient.connect_stdio (SDK ClientSession over
stdio_client) works against a local deterministic server on Windows. This
isolates the previously observed ClientSession.initialize() timeout.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from agent_interop_lab.mcp.client import MCPClient
from agent_interop_lab.mcp.schemas import StdioServerConfig

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "mcp_server" / "test_server.py"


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
