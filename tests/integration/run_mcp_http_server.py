"""Helper script to run the MCP test server over Streamable HTTP.

Usage:
    python run_mcp_http_server.py <port>

This script loads the deterministic MCP test server and serves it over
Streamable HTTP using uvicorn on the specified port.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "agent_interop_test_server",
    Path(__file__).resolve().parents[1] / "mcp_server" / "test_server.py",
)
server_module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(server_module)
server = server_module.server

import uvicorn  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python run_mcp_http_server.py <port>", file=sys.stderr)
        sys.exit(1)
    port = int(sys.argv[1])
    app = server.streamable_http_app()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error")
