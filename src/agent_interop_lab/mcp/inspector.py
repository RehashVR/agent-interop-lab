"""MCP server inspection for the ``interop mcp inspect`` command.

Explicit authorization is required for local subprocess-based server
execution; such servers are never started automatically.
"""

from __future__ import annotations

from ..core.exceptions import InteropError
from ..mcp.client import MCPClient, MCPClientError
from ..mcp.schemas import MCPServerInfo, StdioServerConfig, StreamableHTTPConfig
from ..security.execution import ExecutionPolicy


async def inspect_server(
    *,
    command: str | None = None,
    url: str | None = None,
    allow_subprocess_servers: bool = False,
) -> str:
    """Inspect an MCP server and return a human-readable report.

    Exactly one of ``command`` (stdio subprocess) or ``url`` (Streamable HTTP)
    must be provided. ``command`` requires ``allow_subprocess_servers=True``.
    """
    policy = ExecutionPolicy(allow_subprocess_servers=allow_subprocess_servers)

    if command is not None:
        policy.require_authorization("subprocess_server")
        client = MCPClient()
        try:
            async with client.connect_stdio(
                StdioServerConfig(command=command, args=[]), allow_subprocess=True
            ):
                info = await client.inspect()
        except MCPClientError as exc:
            raise InteropError(str(exc)) from exc
    else:
        if url is None:
            raise InteropError("Provide exactly one of --command or --url.")
        client = MCPClient()
        try:
            async with client.connect_streamable_http(StreamableHTTPConfig(url=url)):
                info = await client.inspect()
        except MCPClientError as exc:
            raise InteropError(str(exc)) from exc

    return _format_report(info)


def _format_report(info: MCPServerInfo) -> str:
    lines: list[str] = []
    lines.append("MCP Server Inspection Report")
    lines.append("=" * 40)
    lines.append(f"Transport: {info.transport}")
    lines.append(f"Protocol version: {info.protocol_version or 'unknown'}")
    lines.append(f"Server name: {info.server_name or 'unknown'}")
    lines.append(f"Server version: {info.server_version or 'unknown'}")
    lines.append("")
    lines.append("Capabilities:")
    if info.capabilities:
        for key, value in info.capabilities.items():
            lines.append(f"  - {key}: {value}")
    else:
        lines.append("  (none reported)")
    lines.append("")
    lines.append(f"Tools ({len(info.tools)}):")
    if info.tools:
        for tool in info.tools:
            lines.append(f"  - {tool.name}")
            if tool.description:
                lines.append(f"      {tool.description}")
            if tool.input_schema:
                lines.append(f"      inputSchema: {tool.input_schema}")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("Diagnostics:")
    for key, value in info.diagnostics.items():
        lines.append(f"  - {key}: {value}")
    lines.append("")
    return "\n".join(lines)
