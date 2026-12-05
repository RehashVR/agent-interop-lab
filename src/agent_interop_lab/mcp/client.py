"""MCP client supporting STDIO and Streamable HTTP transports.

Wraps the official MCP Python SDK. Connection diagnostics and timeouts are
collected; tool responses are treated as untrusted input.
"""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator, Optional

import anyio
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.message import SessionMessage
from mcp.types import InitializeResult, JSONRPCMessage

from ..core.exceptions import MCPError
from ..mcp.schemas import (
    MCPServerInfo,
    MCPTool,
    StdioServerConfig,
    StreamableHTTPConfig,
)
from ..security.redaction import redact_environment


class MCPClientError(MCPError):
    """Raised for MCP client failures."""


class MCPClient:
    """MCP client that connects to a server and inspects its capabilities.

    Usage::

        async with MCPClient() as client:
            await client.connect_stdio(
                StdioServerConfig(command="npx", args=["-y", "x"])
            )
            info = await client.inspect()
    """

    def __init__(self, timeout_seconds: int = 30) -> None:
        self._timeout_seconds = timeout_seconds
        self._session: Optional[ClientSession] = None
        self._cleanup: Any = None

    @property
    def is_connected(self) -> bool:
        return self._session is not None

    @asynccontextmanager
    async def connect_stdio(
        self,
        config: StdioServerConfig,
        allow_subprocess: bool = False,
    ) -> AsyncGenerator["MCPClient", None]:
        """Connect to a stdio-based MCP server subprocess.

        ``allow_subprocess`` must be True; local subprocess server execution
        requires explicit authorization and is never automatic.
        """
        if not allow_subprocess:
            raise MCPClientError(
                "Subprocess-based MCP server execution is not authorized. "
                "Pass allow_subprocess=True to permit it."
            )
        proc = await self._spawn_stdio_process(config)
        read_stream, write_stream, stdout_task, stdin_task = await self._create_stdio_streams(proc)
        session = ClientSession(read_stream, write_stream)
        async with session:
            await session.initialize()
            self._session = session
            try:
                yield self
            finally:
                self._session = None
        await self._cleanup_stdio_process(proc, stdout_task, stdin_task)

    async def _spawn_stdio_process(self, config: StdioServerConfig) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            config.command,
            *config.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=redact_environment(dict(os.environ, **(config.env or {}))),
            cwd=str(config.cwd) if config.cwd else None,
        )

    async def _create_stdio_streams(
        self, proc: asyncio.subprocess.Process
    ) -> tuple[Any, Any, asyncio.Task[None], asyncio.Task[None]]:
        read_stream_writer: Any
        read_stream: Any
        read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
        write_stream: Any
        write_stream_reader: Any
        write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

        async def _pump_stdout_to_session() -> None:
            try:
                assert proc.stdout is not None
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    try:
                        msg = JSONRPCMessage.model_validate_json(line.decode())
                    except Exception:
                        continue
                    await read_stream_writer.send(SessionMessage(message=msg))
            except Exception:
                pass
            finally:
                await read_stream_writer.aclose()

        async def _pump_session_to_stdin() -> None:
            try:
                async for msg in write_stream_reader:
                    data = (
                        msg.message.model_dump_json(by_alias=True, exclude_none=True) + "\n"
                    ).encode()
                    assert proc.stdin is not None
                    proc.stdin.write(data)
                    await proc.stdin.drain()
            except Exception:
                pass
            finally:
                if proc.stdin is not None:
                    proc.stdin.close()

        stdout_task = asyncio.create_task(_pump_stdout_to_session())
        stdin_task = asyncio.create_task(_pump_session_to_stdin())
        return read_stream, write_stream, stdout_task, stdin_task

    async def _cleanup_stdio_process(
        self,
        proc: asyncio.subprocess.Process,
        stdout_task: asyncio.Task[None],
        stdin_task: asyncio.Task[None],
    ) -> None:
        stdout_task.cancel()
        stdin_task.cancel()
        for task in (stdout_task, stdin_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            proc.kill()

    @asynccontextmanager
    async def connect_streamable_http(
        self,
        config: StreamableHTTPConfig,
    ) -> AsyncGenerator["MCPClient", None]:
        """Connect to a Streamable HTTP MCP server."""
        async with streamable_http_client(config.url) as (
            read,
            write,
            _get_session_id,
        ):
            session = ClientSession(read, write)
            async with session:
                await session.initialize()
                self._session = session
                try:
                    yield self
                finally:
                    self._session = None

    async def inspect(self) -> MCPServerInfo:
        """Inspect the connected server: capabilities, tools, diagnostics."""
        if self._session is None:
            raise MCPClientError("Not connected to an MCP server")

        start = time.monotonic()
        initialize_result: Optional[InitializeResult] = None
        try:
            initialize_result = await asyncio.wait_for(
                self._session.initialize(), timeout=self._timeout_seconds
            )
        except Exception:  # pragma: no cover - initialize already done
            initialize_result = None

        tools: list[MCPTool] = []
        try:
            list_tools_result = await asyncio.wait_for(
                self._session.list_tools(), timeout=self._timeout_seconds
            )
            for tool in list_tools_result.tools or []:
                tools.append(
                    MCPTool(
                        name=tool.name,
                        description=tool.description,
                        input_schema=tool.inputSchema or {},
                        output_schema=tool.outputSchema,
                    )
                )
        except Exception as exc:
            raise MCPClientError(f"Failed to list MCP tools: {exc}") from exc

        capabilities: dict[str, Any] = {}
        if initialize_result is not None:
            capabilities = (
                initialize_result.capabilities.model_dump()
                if hasattr(initialize_result.capabilities, "model_dump")
                else dict(initialize_result.capabilities)
            )

        duration = time.monotonic() - start
        server = getattr(initialize_result, "serverInfo", None) if initialize_result else None
        server_name = getattr(server, "name", None) if server else None
        server_version = getattr(server, "version", None) if server else None
        protocol_version = (
            getattr(initialize_result, "protocolVersion", None) if initialize_result else None
        )

        return MCPServerInfo(
            transport="stdio",  # placeholder; caller may override
            protocol_version=protocol_version,
            server_name=server_name,
            server_version=server_version,
            capabilities=capabilities,
            tools=tools,
            diagnostics={
                "inspect_duration_seconds": round(duration, 4),
                "tools_count": len(tools),
            },
        )

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """Call a tool on the connected server. Returns the raw result content."""
        if self._session is None:
            raise MCPClientError("Not connected to an MCP server")
        try:
            result = await asyncio.wait_for(
                self._session.call_tool(name, arguments),
                timeout=self._timeout_seconds,
            )
        except Exception as exc:
            raise MCPClientError(f"MCP tool call {name!r} failed: {exc}") from exc
        return result

    async def close(self) -> None:
        self._session = None
