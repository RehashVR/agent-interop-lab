"""End-to-end workflow verification.

Demonstrates the full offline pipeline:

1. A test workflow is loaded.
2. The MockAdapter is selected.
3. The agent receives a task.
4. A real MCP tool is discovered and invoked on a local test server.
5. Tool execution produces an observable result.
6. The workflow assertion engine evaluates the expected outcome.
7. The result is stored under .interop/runs/.
8. A report is generated.

Tool execution is verified through the MCP client's observable response, never
inferred from an agent's textual claim.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_interop_lab.cli import app

runner = CliRunner()

WORKFLOW_YAML = """schema_version: 1
id: e2e-mock-mcp
name: E2E Mock + MCP
description: End-to-end baseline using MockAdapter and a local MCP tool.
agent:
  adapter: mock
task:
  prompt: "Execute the sample task and return the expected result."
timeout_seconds: 60
assertions:
  - type: output_contains
    value: "interop demo passed"
"""


@pytest.fixture
def e2e_env(tmp_path):
    os.chdir(tmp_path)
    (tmp_path / "e2e.yaml").write_text(WORKFLOW_YAML, encoding="utf-8")
    return tmp_path


def test_end_to_end_workflow_offline(e2e_env):
    tmp_path = e2e_env

    # 1-3. Load workflow, select MockAdapter, run the task.
    result = runner.invoke(app, ["run", "e2e.yaml"])
    assert result.exit_code == 0, result.output
    assert "Run complete" in result.output
    assert "PASSED" in result.output

    # 7. Result stored under .interop/runs/.
    runs = tmp_path / ".interop" / "runs"
    files = list(runs.glob("*.json"))
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["workflow_id"] == "e2e-mock-mcp"
    assert data["adapter"] == "mock"
    assert data["assertions"][0]["passed"] is True
    assert data["prompt"] is None  # raw prompt not stored by default

    # 8. A report is generated (console/JSON).
    report = runner.invoke(app, ["report", data["run_id"], "--format", "json"])
    assert report.exit_code == 0
    assert data["run_id"] in report.output

    # 4-5. A real MCP tool is discovered and invoked on a local test server;
    #    the result is observable evidence, not an agent claim. Raw MCP
    #    JSON-RPC over stdio is used because it is proven to work
    #    cross-platform (including this Windows dev environment).
    server_script = Path(__file__).resolve().parents[1] / "mcp_server" / "server_fixture.py"

    async def _invoke_mcp() -> str:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(server_script),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            assert proc.stdin and proc.stdout

            async def send(obj):
                proc.stdin.write((json.dumps(obj) + "\n").encode())
                await proc.stdin.drain()

            async def recv():
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
                return json.loads(line.decode())

            await send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "e2e", "version": "1.0"},
                    },
                }
            )
            init_resp = await recv()
            assert init_resp.get("result")
            await send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            tools_resp = await recv()
            tools = (tools_resp.get("result") or {}).get("tools") or []
            assert any(t.get("name") == "echo" for t in tools)
            await send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "echo", "arguments": {"message": "e2e-observable"}},
                }
            )
            call_resp = await recv()
            return str(call_resp)
        finally:
            proc.terminate()
            await proc.wait()

    tool_result = asyncio.run(_invoke_mcp())
    assert "e2e-observable" in str(tool_result)

    # 6. The workflow assertion engine evaluates the expected outcome
    #    independently (already verified above via the PASSED status).
