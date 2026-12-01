"""OpenCode MCP integration harness for M2.2 real agent interoperability testing.

This module creates a temporary project directory, configures the local MCP test
server, starts the actual OpenCode CLI, and captures evidence of tool discovery
and invocation. Independent verification inspects the persistent test store
after OpenCode terminates.

DO NOT modify global OpenCode configuration.
DO NOT overwrite the user's existing opencode.json or opencode.jsonc.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..mcp.client import MCPClient
from ..mcp.schemas import StdioServerConfig
from ..security.execution import parse_ndjson_events


class MCPIntegrationHarness:
    """Harness for OpenCode + MCP interoperability testing.

    Creates a temporary project, starts the MCP test server over STDIO,
    connects via MCPClient, starts the real OpenCode CLI with a task,
    then independently verifies the persistent side effect.
    """

    _id_counter: int = 0

    def __init__(
        self,
        temp_project: Path | None = None,
        execution_id: str | None = None,
        record_id: str | None = None,
        server_script: Path | None = None,
    ) -> None:
        self.temp_project = temp_project or Path(tempfile.mkdtemp(prefix="agent_interop_m22_"))
        _counter = getattr(MCPIntegrationHarness, "_id_counter", 0)
        MCPIntegrationHarness._id_counter = _counter + 1
        self.execution_id = execution_id or f"exec_{time.time_ns()}_{_counter}"
        self.record_id = record_id or f"rec_{time.time_ns()}_{_counter}"
        self.server_script = (
            server_script
            or Path(__file__).resolve().parents[2]
            / "tests"
            / "mcp_server"
            / "test_mcp_record_server.py"
        )
        self.mcp_proc: subprocess.Popen[Any] | None = None
        self._temp_storage_dir: Path | None = None
        if temp_project is not None:
            self._temp_storage_dir = self.temp_project / "interop_runs"
            self._temp_storage_dir.mkdir(parents=True, exist_ok=True)

    def get_record_path(self, record_id: str | None = None) -> Path:
        """Get the file path for a stored record."""
        rid = record_id or self.record_id
        if self._temp_storage_dir is None:
            raise RuntimeError("Storage directory not initialized")
        return self._temp_storage_dir / f"{rid}.json"

    def verify_record(
        self,
        execution_id: str | None = None,
        record_id: str | None = None,
        expected_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify a record exists and matches expected values.

        This is the independent verification step - after OpenCode finishes,
        this method inspects the persistent test store to confirm the record
        was actually created.
        """
        eid = execution_id or self.execution_id
        rid = record_id or self.record_id

        record_path = self.get_record_path(rid)

        verification = {
            "execution_id": eid,
            "record_id": rid,
            "record_exists": record_path.is_file(),
            "payload_matches": False,
            "tool_invocation_recorded": False,
            "verification_passed": False,
        }

        if not record_path.is_file():
            return verification

        try:
            with open(record_path, "r", encoding="utf-8") as f:
                record = json.load(f)

            verification["recorded_data"] = record

            if record.get("execution_id") == eid:
                verification["execution_id_matches"] = True
            else:
                verification["execution_id_matches"] = False

            if expected_payload is not None:
                if record.get("payload") == expected_payload:
                    verification["payload_matches"] = True
                else:
                    verification["payload_matches"] = False
                    verification["expected"] = expected_payload
                    verification["actual"] = record.get("payload")
            else:
                verification["payload_matches"] = True

            if record.get("tool_name") == "create_test_record":
                verification["tool_invocation_recorded"] = True

            verification["verification_passed"] = (
                verification["record_exists"]
                and verification["execution_id_matches"]
                and verification["payload_matches"]
                and verification["tool_invocation_recorded"]
            )

        except (OSError, json.JSONDecodeError) as exc:
            verification["error"] = str(exc)

        return verification


async def run_m22_integration_harness(
    task: str,
    model: str | None = None,
    auto_approve: bool = False,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    """Run the full M2.2 integration harness.

    Creates a temporary project, starts the MCP test server, launches
    an actual OpenCode CLI session with the given task, and performs
    independent verification of the side effects.
    """
    harness = MCPIntegrationHarness()

    # Create temp project directory
    harness.temp_project.mkdir(parents=True, exist_ok=True)

    # Create a temporary storage directory for records
    harness._temp_storage_dir = harness.temp_project / "interop_runs"
    harness._temp_storage_dir.mkdir(parents=True, exist_ok=True)

    # Environment variable for test directory
    os.environ["AGENT_INTEROP_TEST_DIR"] = str(harness._temp_storage_dir)

    # Spawn the MCP test server
    harness.mcp_proc = subprocess.Popen(
        [sys.executable, str(harness.server_script)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(os.environ),
    )
    await asyncio.sleep(0.5)  # Give server time to start

    try:
        # Connect MCP client over STDIO using the existing connect_stdio context manager
        client = MCPClient(timeout_seconds=30)
        config = StdioServerConfig(command=sys.executable, args=[str(harness.server_script)])
        async with client.connect_stdio(config):
            # Discover available MCP tools via inspect()
            info = await client.inspect()
            tool_names = [t.name for t in info.tools]

            # Run the actual OpenCode CLI session
            cmd = [
                "opencode",
                "run",
                "--format",
                "json",
                "--prompt",
                task,
            ]
            if model:
                cmd.extend(["--model", model])
            if auto_approve:
                cmd.append("--auto")

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    cwd=str(harness.temp_project),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=dict(os.environ),
                )
            except FileNotFoundError:
                raise RuntimeError("OpenCode CLI not found on PATH") from None

            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise RuntimeError(f"OpenCode session timed out after {timeout_seconds}s") from None

            raw_stdout = stdout.decode("utf-8", errors="replace") if stdout else ""
            raw_stderr = stderr.decode("utf-8", errors="replace") if stderr else ""

            # Parse NDJSON events for tool calls
            events = parse_ndjson_events(raw_stdout)
            tool_calls_found = []
            for event in events:
                calls = event.get("tool_calls")
                if isinstance(calls, list):
                    for call in calls:
                        if isinstance(call, dict):
                            name = call.get("name")
                            if name in ["create_test_record", "echo", "add"]:
                                tool_calls_found.append(
                                    {
                                        "name": name,
                                        "arguments": call.get("arguments"),
                                    }
                                )

            tool_invocation_observed = len(tool_calls_found) > 0

            # Independent verification: inspect persistent test store
            verification = harness.verify_record(
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"}
            )

            report = {
                "agent": "OpenCode",
                "protocol": "MCP / STDIO",
                "execution_id": harness.execution_id,
                "agent_response": "RECEIVED" if raw_stdout else "FAILED",
                "tool_invocation": ("OBSERVED" if tool_invocation_observed else "NOT OBSERVED"),
                "tool_result": verification.get("recorded_data"),
                "independent_verification": (
                    "PASSED" if verification["verification_passed"] else "FAILED"
                ),
                "overall_status": ("PASS" if verification["verification_passed"] else "FAIL"),
                "open_code_exit_code": proc.returncode,
                "tools_discovered": tool_names,
                "tool_calls_found": tool_calls_found,
                "raw_stdout": raw_stdout,
                "stderr": raw_stderr,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

            return report
    finally:
        # Clean up: terminate MCP server
        if harness.mcp_proc:
            harness.mcp_proc.terminate()
            try:
                harness.mcp_proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                harness.mcp_proc.kill()
