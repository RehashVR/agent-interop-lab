"""MCP transport and capability schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StdioServerConfig(BaseModel):
    """Configuration for a stdio-based MCP server subprocess."""

    command: str
    args: list[str] = []
    env: dict[str, str] | None = None
    cwd: str | None = None


class StreamableHTTPConfig(BaseModel):
    """Configuration for a Streamable HTTP MCP server."""

    url: str


class MCPTool(BaseModel):
    """Observed metadata for a single MCP tool."""

    name: str
    description: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None


class MCPServerInfo(BaseModel):
    """Inspected information about an MCP server."""

    transport: str
    protocol_version: str | None = None
    server_name: str | None = None
    server_version: str | None = None
    capabilities: dict[str, Any] = Field(default_factory=dict)
    tools: list[MCPTool] = []
    diagnostics: dict[str, Any] = Field(default_factory=dict)
