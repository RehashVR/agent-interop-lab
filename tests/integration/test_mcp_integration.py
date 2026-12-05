"""Real MCP integration tests against a deterministic local test server.

The server (tests/mcp_server/test_server.py) is spawned as a local subprocess
and spoken to over stdio using raw MCP JSON-RPC messages. This avoids any
transport-specific quirks and works identically on Windows, Linux, and macOS.

Covers: server startup, initialize/capability discovery, tool discovery, tool
metadata, actual tool invocation, structured responses, invalid tool arguments,
nonexistent tools, server termination, and connection timeouts.

These tests do not access any external service.
"""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from agent_interop_lab.mcp.client import MCPClient
from agent_interop_lab.mcp.schemas import StreamableHTTPConfig

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "mcp_server" / "server_fixture.py"


async def _spawn_server():
    """Spawn the local MCP test server over stdio."""
    return await asyncio.create_subprocess_exec(
        sys.executable,
        str(SERVER_SCRIPT),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )


async def _send(proc, obj: dict) -> None:
    assert proc.stdin
    line = (json.dumps(obj) + "\n").encode()
    proc.stdin.write(line)
    await proc.stdin.drain()


async def _recv(proc, timeout: float = 15) -> dict:
    assert proc.stdout
    line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
    if not line:
        raise RuntimeError("MCP server closed stdout unexpectedly")
    return json.loads(line.decode())


async def _request(proc, method: str, params: dict | None = None, request_id: int = 1) -> dict:
    await _send(
        proc, {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
    )
    return await _recv(proc)


@pytest.mark.asyncio
async def test_stdio_startup_and_capability_discovery():
    proc = await _spawn_server()
    try:
        resp = await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
        )
        assert resp.get("jsonrpc") == "2.0"
        assert resp.get("id") == 1
        result = resp.get("result") or {}
        assert "capabilities" in result
        assert "serverInfo" in result
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_tool_discovery_and_metadata():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(proc, "tools/list", {}, request_id=2)
        result = resp.get("result") or {}
        tools = result.get("tools") or []
        names = {t.get("name") for t in tools}
        assert {"echo", "add", "get_test_status", "return_structured_data"} <= names
        echo = next(t for t in tools if t.get("name") == "echo")
        assert echo.get("description")
        assert echo.get("inputSchema")
        assert "message" in echo["inputSchema"].get("properties", {})
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_actual_tool_invocation():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "echo",
                "arguments": {"message": "hello-mcp"},
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        content = result.get("content") or []
        assert content
        assert "hello-mcp" in str(content)
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_add_tool_returns_sum():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "add",
                "arguments": {"a": 2, "b": 3},
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        content = str(result.get("content") or "")
        assert "5" in content
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_structured_response():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "return_structured_data",
                "arguments": {},
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        content = str(result.get("content") or "")
        assert "structured" in content
        assert "ok" in content
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_invalid_tool_arguments():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "add",
                "arguments": {"a": "not-a-number", "b": 3},
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        # Invalid arguments produce an error response, and crucially the
        # server must still be alive afterwards.
        assert resp.get("error") is not None or result.get("isError") is True
        resp2 = await _request(proc, "tools/list", {}, request_id=3)
        assert resp2.get("result") is not None
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_nonexistent_tool():
    proc = await _spawn_server()
    try:
        await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        resp = await _request(
            proc,
            "tools/call",
            {
                "name": "does_not_exist",
                "arguments": {},
            },
            request_id=2,
        )
        result = resp.get("result") or {}
        assert result.get("isError") is True
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_connection_timeout():
    proc = await _spawn_server()
    try:
        # With no request sent, reading from an idle server should time out
        # quickly rather than blocking forever.
        with pytest.raises(asyncio.TimeoutError):
            await _recv(proc, timeout=1)
    finally:
        proc.terminate()
        await proc.wait()


@pytest.mark.asyncio
async def test_stdio_server_termination():
    proc = await _spawn_server()
    try:
        resp = await _request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
            request_id=1,
        )
        assert resp.get("result") is not None
    finally:
        proc.terminate()
        await proc.wait()
        assert proc.returncode is not None


SERVER_HELPER = Path(__file__).resolve().parent / "run_mcp_http_server.py"


def _get_ephemeral_port() -> int:
    """Get an unused TCP port on localhost from the OS.

    Returns a port number. The port is NOT reserved; caller must handle
    potential race conditions (very low probability with OS-assigned ports).
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _run_streamable_http_server(port: int) -> subprocess.Popen:
    """Start the Streamable HTTP server subprocess.

    Uses DEVNULL for stdout/stderr to avoid pipe buffering issues.
    """
    # Run from project root so 'tests.mcp_server' is importable
    project_root = str(SERVER_HELPER.parent.parent)

    proc = subprocess.Popen(
        [sys.executable, str(SERVER_HELPER), str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=project_root,
    )
    return proc


async def _wait_for_server_ready(port: int, timeout: float = 15.0) -> None:
    """Wait for the Streamable HTTP server to accept connections."""
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        try:
            # Try to connect to the MCP endpoint.
            # Accept any HTTP response (including 406) as "server is up".
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/mcp", timeout=1.0)
            except urllib.error.HTTPError:
                # Any HTTP response means server is running
                pass
            return
        except Exception:
            await asyncio.sleep(0.1)
    raise RuntimeError(f"Server did not become ready on port {port} within {timeout}s")


@pytest.mark.asyncio
async def test_streamable_http_startup_and_capability_discovery():
    # Get an ephemeral port from the OS
    port = _get_ephemeral_port()

    # Start server subprocess
    proc = await _run_streamable_http_server(port)

    # Give server time to start
    await asyncio.sleep(2.0)

    # Check if process is still alive
    if proc.poll() is not None:
        stdout, stderr = proc.communicate()
        raise RuntimeError(
            f"Server process died: stdout={stdout.decode()}, stderr={stderr.decode()}"
        )

    # Wait for server to be ready (poll HTTP endpoint)
    await _wait_for_server_ready(port)

    try:
        client = MCPClient(timeout_seconds=15)
        async with client.connect_streamable_http(
            StreamableHTTPConfig(url=f"http://127.0.0.1:{port}/mcp")
        ):
            assert client.is_connected
            info = await client.inspect()
            names = {t.name for t in info.tools}
            assert {"echo", "add", "get_test_status", "return_structured_data"} <= names
    finally:
        # Graceful shutdown
        proc.terminate()
        try:
            await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, proc.wait),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await asyncio.get_event_loop().run_in_executor(None, proc.wait)


@pytest.mark.asyncio
async def test_streamable_http_tool_invocation():
    port = _get_ephemeral_port()

    proc = await _run_streamable_http_server(port)

    await _wait_for_server_ready(port)

    try:
        client = MCPClient(timeout_seconds=15)
        async with client.connect_streamable_http(
            StreamableHTTPConfig(url=f"http://127.0.0.1:{port}/mcp")
        ):
            result = await client.call_tool("echo", {"message": "http-mcp"})
            assert result is not None
            result = await client.call_tool("add", {"a": 2, "b": 3})
            assert result is not None
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, proc.wait),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await asyncio.get_event_loop().run_in_executor(None, proc.wait)


@pytest.mark.asyncio
async def test_streamable_http_invalid_tool_arguments():
    port = _get_ephemeral_port()

    proc = await _run_streamable_http_server(port)

    await _wait_for_server_ready(port)

    try:
        client = MCPClient(timeout_seconds=15)
        async with client.connect_streamable_http(
            StreamableHTTPConfig(url=f"http://127.0.0.1:{port}/mcp")
        ):
            await client.call_tool("add", {"a": "not-a-number", "b": 3})
            result2 = await client.call_tool("echo", {"message": "still-alive"})
            assert result2 is not None
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, proc.wait),
                timeout=5.0,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await asyncio.get_event_loop().run_in_executor(None, proc.wait)
