"""Helper script to run the MCP test server over Streamable HTTP.

Usage:
    python run_mcp_http_server.py <port>

This script loads the deterministic MCP test server and serves it over
Streamable HTTP using uvicorn on the specified port.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add the current directory to sys.path so 'tests' is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import uvicorn
from tests.mcp_server.server_fixture import server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("port", type=int, help="Port to listen on")
    args = parser.parse_args()

    app = server.streamable_http_app()

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="error",
        lifespan="on",
    )
    server_instance = uvicorn.Server(config)
    server_instance.run()


if __name__ == "__main__":
    main()
