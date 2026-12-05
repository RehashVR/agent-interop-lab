"""Deterministic local MCP test server for Agent Interop Lab integration tests.

Implements a small collection of tools:

- echo: returns the provided message.
- add: returns the sum of two numbers.
- get_test_status: returns a fixed status object.
- return_structured_data: returns structured content.

This server never accesses external services and is suitable for automated
offline testing. It is a test fixture only and is not part of the shipped
package.
"""

from __future__ import annotations

from typing import Any

# MCP SDK v1 uses FastMCP
from mcp.server.fastmcp import FastMCP

server = FastMCP("agent-interop-test-server")


@server.tool()
def echo(message: str) -> str:
    """Echo the provided message back to the caller."""
    return message


@server.tool()
def add(a: float, b: float) -> float:
    """Return the sum of two numbers."""
    return a + b


@server.tool()
def get_test_status() -> dict[str, Any]:
    """Return a fixed test status object."""
    return {"status": "ok", "checks": 3}


@server.tool()
def return_structured_data() -> dict[str, Any]:
    """Return structured content with nested values."""
    return {
        "kind": "structured",
        "values": [1, 2, 3],
        "nested": {"ok": True},
    }


def main() -> None:
    """Run the server over stdio (for manual smoke testing)."""
    server.run()


if __name__ == "__main__":
    main()
