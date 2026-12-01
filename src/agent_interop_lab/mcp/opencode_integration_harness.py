"""OpenCode MCP integration harness for M2.2 real agent interoperability testing.

This module creates a temporary project directory, configures the local MCP test
server, starts the actual OpenCode CLI, and captures evidence of tool discovery
and invocation. Independent verification inspects the persistent test store
after OpenCode terminates.

DO NOT modify global OpenCode configuration.
DO NOT overwrite the user's existing opencode.json or opencode.jsonc.

Configuration isolation:
- A project-level ``opencode.jsonc`` is created in the temp project directory.
- It defines only the MCP record test server (not the global MCP servers).
- Policies deny use of all other MCP servers, so globally configured servers
  (e.g. roblox-studio, playwright, github) cannot be reached by the agent.
- The model is selected via ``INTEROP_OPENCODE_MODEL`` env var or a safe
  default; no paid provider is chosen automatically.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..mcp.client import MCPClient
from ..mcp.schemas import StdioServerConfig
from ..security.execution import parse_ndjson_events

#: MCP server name used for the record test server in project config.
RECORD_SERVER_NAME = "agent-interop-record-server"


def _build_project_opencode_config(
    server_command: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Build a project-level OpenCode config dict.

    The config defines only the MCP record test server and uses policies to
    deny all other MCP servers, providing genuine isolation from globally
    configured servers (roblox-studio, playwright, github, etc.).
    """
    model_value = model or "{env:INTEROP_OPENCODE_MODEL}"
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": model_value,
        "mcp": {
            "servers": {
                RECORD_SERVER_NAME: {
                    "type": "local",
                    "command": server_command,
                    "timeout": {
                        "startup": 30000,
                        "catalog": 30000,
                        "execution": 300000,
                    },
                }
            }
        },
        "policies": [
            # Deny all MCP servers by default; only the record server below
            # is explicitly allowed via project config merge precedence.
            {"action": "mcp.server.use", "resource": "*", "effect": "deny"},
        ],
    }


class MCPIntegrationHarness:
    """Harness for OpenCode + MCP interoperability testing.

    Creates a temporary project, starts the MCP test server over STDIO,
    connects via MCPClient, starts the real OpenCode CLI with a task,
    then independently verifies the persistent side effect.

    Configuration isolation is provided by a project-level opencode.jsonc
    that scopes MCP server access to the record test server only.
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

    def write_project_config(self, model: str | None = None) -> Path:
        """Write a project-level opencode.jsonc into the temp project.

        Returns the path to the written config file. Does not touch any
        global or user configuration.
        """
        self.temp_project.mkdir(parents=True, exist_ok=True)
        server_command = [sys.executable, str(self.server_script)]
        config = _build_project_opencode_config(server_command, model=model)
        config_path = self.temp_project / "opencode.jsonc"
        config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
        return config_path

    def inspect_effective_config(self) -> list[dict[str, Any]] | None:
        """Run ``opencode debug config`` in the temp project directory.

        Returns the parsed JSON output showing which config sources and MCP
        servers are effective for this project. Returns None if the command
        fails or OpenCode is not available.
        """
        try:
            proc = subprocess.run(
                ["opencode", "debug", "config"],
                cwd=str(self.temp_project),
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
        except FileNotFoundError:
            return None
        if proc.returncode != 0:
            return None
        try:
            parsed: dict[str, Any] | list[Any] = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, list):
            return parsed
        return None

    def effective_mcp_servers(self) -> list[str]:
        """Return the names of MCP servers effective for this project.

        Parses ``opencode debug config`` output to list configured MCP
        server names. Used as evidence of configuration isolation.
        """
        config = self.inspect_effective_config()
        if config is None:
            return []
        servers: list[str] = []
        for doc in config:
            if not isinstance(doc, dict):
                continue
            info: dict[str, Any] = doc.get("info", {})
            mcp: dict[str, Any] = info.get("mcp", {}) if isinstance(info, dict) else {}
            mcp_servers: dict[str, Any] = mcp.get("servers", {}) if isinstance(mcp, dict) else {}
            if isinstance(mcp_servers, dict):
                servers.extend(mcp_servers.keys())
        return servers

    def verify_config_isolation(self) -> dict[str, Any]:
        """Verify that only the record server is configured for this project.

        Returns a dict with isolation check results.
        """
        servers = self.effective_mcp_servers()
        return {
            "record_server_configured": RECORD_SERVER_NAME in servers,
            "global_servers_leaked": any(
                s in servers
                for s in [
                    "roblox-studio",
                    "playwright",
                    "pyfluent",
                    "aeromcp-engineering",
                    "cadquery",
                    "solidworks",
                    "github",
                    "context7",
                    "gh_grep",
                ]
            ),
            "effective_servers": servers,
        }


async def _run_opcode_session(
    cmd: list[str],
    cwd: str,
    timeout_seconds: int,
) -> tuple[int, str, str]:
    """Run the OpenCode CLI and return (exit_code, stdout, stderr)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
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

    return (
        proc.returncode or -1,
        stdout.decode("utf-8", errors="replace") if stdout else "",
        stderr.decode("utf-8", errors="replace") if stderr else "",
    )


def _extract_agent_tool_calls(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse NDJSON events from OpenCode output and extract MCP tool calls.

    Returns a list of {"name": ..., "arguments": ...} dicts for observed
    tool calls. These are actual evidence of agent tool discovery, separate
    from server capability discovery (MCPClient.inspect()).
    """
    events = parse_ndjson_events(raw_stdout)
    tool_calls_found: list[dict[str, Any]] = []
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
    return tool_calls_found


@dataclass
class _ReportData:
    """Collected data for building the M2.2 integration report."""

    harness: MCPIntegrationHarness
    server_tool_names: list[str]
    proc_returncode: int
    raw_stdout: str
    raw_stderr: str
    tool_calls_found: list[dict[str, Any]]
    verification: dict[str, Any]
    isolation: dict[str, Any]


def _build_report(data: _ReportData) -> dict[str, Any]:
    """Build the M2.2 integration report dict."""
    tool_invocation_observed = len(data.tool_calls_found) > 0
    return {
        "agent": "OpenCode",
        "protocol": "MCP / STDIO",
        "execution_id": data.harness.execution_id,
        "agent_response": "RECEIVED" if data.raw_stdout else "FAILED",
        "tool_invocation": ("OBSERVED" if tool_invocation_observed else "NOT OBSERVED"),
        "tool_result": data.verification.get("recorded_data"),
        "independent_verification": (
            "PASSED" if data.verification["verification_passed"] else "FAILED"
        ),
        "overall_status": ("PASS" if data.verification["verification_passed"] else "FAIL"),
        "open_code_exit_code": data.proc_returncode,
        # Server capability discovery (NOT agent discovery):
        "server_tools_available": data.server_tool_names,
        # Actual agent tool discovery (from NDJSON events):
        "tool_calls_found": data.tool_calls_found,
        "tools_discovered_by_agent": [tc["name"] for tc in data.tool_calls_found],
        "raw_stdout": data.raw_stdout,
        "stderr": data.raw_stderr,
        "config_isolation": data.isolation,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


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

    # Write project-level OpenCode config for configuration isolation.
    # This scopes MCP access to the record test server only and does not
    # modify any global or user configuration.
    harness.write_project_config(model=model)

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
            # --- Server capability discovery (MCPClient.inspect()) ---
            # This shows what the MCP server offers. It is NOT proof that
            # the OpenCode agent discovered or used any tool.
            info = await client.inspect()
            server_tool_names = [t.name for t in info.tools]

            # --- Run the actual OpenCode CLI session ---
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

            proc_returncode, raw_stdout, raw_stderr = await _run_opcode_session(
                cmd, str(harness.temp_project), timeout_seconds
            )

            # --- Agent tool discovery (from OpenCode NDJSON output) ---
            # Tool calls observed here are actual evidence that the agent
            # discovered and invoked MCP tools. This is separate from
            # server_tool_names (which is just server capability discovery).
            tool_calls_found = _extract_agent_tool_calls(raw_stdout)

            # --- Configuration isolation verification ---
            isolation = harness.verify_config_isolation()

            # --- Independent verification: inspect persistent test store ---
            verification = harness.verify_record(
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"}
            )

            return _build_report(
                _ReportData(
                    harness=harness,
                    server_tool_names=server_tool_names,
                    proc_returncode=proc_returncode,
                    raw_stdout=raw_stdout,
                    raw_stderr=raw_stderr,
                    tool_calls_found=tool_calls_found,
                    verification=verification,
                    isolation=isolation,
                )
            )
    finally:
        # Clean up: terminate MCP server
        if harness.mcp_proc:
            harness.mcp_proc.terminate()
            try:
                harness.mcp_proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                harness.mcp_proc.kill()
