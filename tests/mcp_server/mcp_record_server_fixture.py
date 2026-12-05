"""Deterministic local MCP test server with record storage for M2.2 interoperability testing.

Implements tools:
- create_test_record: Creates a record in a controlled persistent local test store.
- get_test_record: Retrieve the stored record.
- get_execution_status: Return execution evidence for the specified test.

This server never accesses external services and is suitable for automated
offline testing. It is a test fixture only and is not part of the shipped
package.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Any

# MCP SDK v1 uses FastMCP
from mcp.server.fastmcp import FastMCP

server = FastMCP("agent-interop-record-server")


@server.tool()
def create_test_record(
    execution_id: str,
    record_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Create a record in a controlled persistent local test store.

    Arguments:
        execution_id: Unique execution identifier.
        record_id: Unique record identifier.
        payload: Data payload to store.

    Returns:
        Confirmation record with stored data and timestamp.
    """
    # Use a temporary test directory local to the server process
    test_dir = os.environ.get(
        "AGENT_INTEROP_TEST_DIR",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_data"),
    )
    os.makedirs(test_dir, exist_ok=True)

    record = {
        "execution_id": execution_id,
        "record_id": record_id,
        "payload": payload,
        "timestamp": datetime.datetime.now().isoformat(),
        "tool_name": "create_test_record",
    }

    # Write record as JSON file
    record_path = os.path.join(test_dir, f"{record_id}.json")
    try:
        with open(record_path, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2)
    except OSError as exc:
        raise RuntimeError(f"Failed to write test record: {exc}") from exc

    return record


@server.tool()
def get_test_record(record_id: str) -> dict[str, Any] | None:
    """Retrieve the stored record.

    Arguments:
        record_id: Unique record identifier.

    Returns:
        The stored record, or None if not found.
    """
    # Use the same test directory as create_test_record
    test_dir = os.environ.get(
        "AGENT_INTEROP_TEST_DIR",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_data"),
    )

    record_path = os.path.join(test_dir, f"{record_id}.json")
    if not os.path.exists(record_path):
        return None

    try:
        with open(record_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Failed to read test record: {exc}") from exc


@server.tool()
def get_execution_status(execution_id: str) -> dict[str, Any] | None:
    """Return execution evidence for the specified test.

    Arguments:
        execution_id: Unique execution identifier.

    Returns:
        Execution evidence dict, or None if no records found for this execution ID.
    """
    # Use the same test directory as create_test_record
    test_dir = os.environ.get(
        "AGENT_INTEROP_TEST_DIR",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_data"),
    )

    test_path = Path(test_dir)
    if not test_path.is_dir():
        return None

    result: dict[str, Any] | None = None
    for record_file in test_path.glob("*.json"):
        try:
            with open(record_file, "r", encoding="utf-8") as f:
                record = json.load(f)
            if record.get("execution_id") == execution_id:
                if result is None:
                    result = {"execution_id": execution_id, "records": []}
                result["records"].append(
                    {
                        "record_id": record.get("record_id"),
                        "payload": record.get("payload"),
                        "timestamp": record.get("timestamp"),
                        "tool_name": record.get("tool_name"),
                    }
                )
        except (OSError, json.JSONDecodeError):
            continue

    return result


def main() -> None:
    """Run the server over stdio (for manual smoke testing)."""
    server.run()


if __name__ == "__main__":
    main()
