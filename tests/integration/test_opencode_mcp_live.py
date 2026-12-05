"""Genuine live MCP interoperability test for OpenCode.

This test demonstrates real agent-to-MCP tool interoperability by calling the
actual OpenCode CLI through ``run_m22_integration_harness()``. It requires
all three authorization flags:

- INTEROP_LIVE_OPENCODE=1
- INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1
- INTEROP_OPENCODE_MODEL=<explicit-model>

The test:
1. Spawns a temporary project with isolated MCP configuration
2. Launches the actual OpenCode agent with a task to invoke the MCP tool
3. The agent independently discovers and invokes ``create_test_record``
4. After OpenCode finishes, independently verifies the persistent record

This is NOT a server capability test (which uses MCPClient.call_tool directly).
This IS a genuine agent interoperability test where the OpenCode agent must
discover and invoke the tool through MCP.

The test is skipped unless all authorization requirements are satisfied.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from agent_interop_lab.mcp.opencode_integration_harness import (
    _is_live_authorized,
    _require_explicit_model,
    format_diagnostic_summary,
    run_m22_integration_harness,
)

LIVE_AUTHORIZED = _is_live_authorized()


def _require_live_mcp_authorization() -> str:
    """Enforce full live MCP interop authorization and return the explicit model.

    Reuses the shared authorization and model validation functions from the
    harness module to ensure consistency across all live entry points.

    Returns:
        The explicitly configured model name.

    Raises:
        pytest.skip.Exception: If any authorization requirement is not met.
    """
    # Check both authorization gates
    if not LIVE_AUTHORIZED:
        pytest.skip(
            "Live MCP interop test requires both "
            "INTEROP_LIVE_OPENCODE=1 and "
            "INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1"
        )

    # Validate explicit model configuration
    try:
        model = _require_explicit_model()
    except Exception as exc:
        pytest.skip(f"Explicit model required: {exc}")

    return model


@pytest.mark.skipif(
    not LIVE_AUTHORIZED,
    reason="Set INTEROP_LIVE_OPENCODE=1 and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1 to run live MCP interop test",
)
@pytest.mark.asyncio
async def test_genuine_opencode_mcp_interoperability():
    """Run genuine OpenCode + MCP interoperability test.

    The actual OpenCode agent must independently discover and invoke the
    ``create_test_record`` MCP tool. After execution, independently verify
    the persistent record was created with correct data.
    """
    model = _require_live_mcp_authorization()

    # Task that requires the agent to use the MCP tool
    task = (
        "Use the create_test_record tool to create a test record with the "
        "following exact arguments: "
        'execution_id="exec_live_test", record_id="rec_live_test", '
        'payload={"project": "Agent Interop Lab", "milestone": "M2.4"}'
    )

    # This calls the full integration harness which:
    # 1. Creates isolated project config with only the record server
    # 2. Validates model and provider
    # 3. Runs actual OpenCode CLI with --model flag
    # 4. Independently verifies the persistent record
    report = await run_m22_integration_harness(
        task=task,
        model=model,
        auto_approve=True,  # Avoid interactive approval prompts
        timeout_seconds=120,
    )

    diagnostics = report.get("diagnostics", {})

    # --- Separate evidence assertions ---

    # 1. Server capability discovery (MCP server offers the tool)
    assert "create_test_record" in report["server_tools_available"], (
        f"MCP server does not expose create_test_record. "
        f"Available: {report['server_tools_available']}\n"
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )

    # 2. Agent tool discovery (OpenCode agent discovered the tool)
    assert "create_test_record" in report["tools_discovered_by_agent"], (
        f"OpenCode agent did not discover create_test_record. "
        f"Discovered: {report['tools_discovered_by_agent']}\n"
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )

    # 3. Tool invocation (agent actually called the tool)
    tool_invocations = [
        tc for tc in report["tool_calls_found"] if tc["name"] == "create_test_record"
    ]
    assert len(tool_invocations) >= 1, (
        f"OpenCode agent did not invoke create_test_record. "
        f"Tool calls found: {report['tool_calls_found']}\n"
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )

    # 4. Tool execution result (MCP server returned success)
    # The tool result is captured in the verification's recorded_data
    verification = report.get("independent_verification")
    assert verification == "PASSED", (
        "Independent verification failed. "
        f"Verification: {report.get('tool_result', {})}\n"
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )

    # 5. Persistent side effect (record file exists with correct data)
    verification_details = report.get("tool_result", {})
    assert verification_details, "No tool result captured in report"

    assert verification_details.get("record_exists") is True, (
        "Persistent record file does not exist. "
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )
    assert verification_details.get("execution_id_matches") is True, (
        f"Execution ID mismatch: expected exec_live_test, "
        f"got {verification_details.get('execution_id')}"
    )
    assert verification_details.get("record_id_matches") is True, (
        f"Record ID mismatch: expected rec_live_test, got {verification_details.get('record_id')}"
    )
    assert verification_details.get("payload_matches") is True, (
        f'Payload mismatch: expected {{"project": "Agent Interop Lab", '
        f'"milestone": "M2.4"}}, '
        f"got {verification_details.get('actual')}"
    )
    assert verification_details.get("tool_invocation_recorded") is True, (
        "Tool invocation not recorded in persistent record. "
        f"Diagnostics:\n{format_diagnostic_summary(diagnostics)}"
    )

    # 6. Timestamp validation (record timestamp belongs to current execution)
    recorded_data = verification_details.get("recorded_data", {})
    timestamp_str = recorded_data.get("timestamp")
    assert timestamp_str, "Record missing timestamp"
    try:
        record_time = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        # Record should be within a few minutes of now
        time_diff = abs((now - record_time).total_seconds())
        assert time_diff < 300, (
            f"Record timestamp {timestamp_str} is too far from current time (diff: {time_diff}s)"
        )
    except ValueError:
        pytest.fail(f"Invalid timestamp format: {timestamp_str}")

    # 7. Overall status
    assert report["overall_status"] == "PASS", (
        f"Overall status is {report['overall_status']}, expected PASS. Report: {report}"
    )

    # 8. Model and provider information present
    assert report["model"] == model, f"Report model mismatch: {report['model']} vs {model}"
    assert report["model_validation"]["recognized"] is True, (
        f"Model validation failed: {report['model_validation']}"
    )
    assert report["provider_readiness"]["provider_ready"] is True, (
        f"Provider not ready: {report['provider_readiness']}"
    )

    # 9. Configuration isolation verified
    isolation = report["config_isolation"]
    assert isolation["record_server_configured"] is True, "Record server not configured"
    assert isolation["global_servers_leaked"] is False, (
        f"Global MCP servers leaked: {isolation['effective_servers']}"
    )


@pytest.mark.skipif(
    not LIVE_AUTHORIZED,
    reason="Set INTEROP_LIVE_OPENCODE=1 and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1 to run live MCP interop test",
)
@pytest.mark.asyncio
async def test_genuine_opencode_mcp_interoperability_task_variation():
    """Run a second variation with a more natural language task.

    This tests whether the agent can discover and invoke the tool from a
    less prescriptive task description.
    """
    model = _require_live_mcp_authorization()

    # More natural task - agent must figure out which tool to use
    task = (
        "Create a test record for the Agent Interop Lab M2.4 milestone. "
        "Use execution ID 'exec_live_test_2' and record ID 'rec_live_test_2'. "
        "The payload should indicate the project name and milestone."
    )

    report = await run_m22_integration_harness(
        task=task,
        model=model,
        auto_approve=True,
        timeout_seconds=120,
    )

    # The agent should still discover and invoke create_test_record
    assert "create_test_record" in report["tools_discovered_by_agent"], (
        f"Agent did not discover create_test_record: {report['tools_discovered_by_agent']}"
    )

    tool_invocations = [
        tc for tc in report["tool_calls_found"] if tc["name"] == "create_test_record"
    ]
    assert len(tool_invocations) >= 1, (
        f"Agent did not invoke create_test_record: {report['tool_calls_found']}"
    )

    # Independent verification must still pass
    assert report["independent_verification"] == "PASSED", (
        f"Verification failed: {report.get('tool_result', {})}"
    )
    assert report["overall_status"] == "PASS"

    # Verify the record contains expected data (execution/record IDs may differ)
    verification_details = report.get("tool_result", {})
    assert verification_details.get("record_exists") is True
    assert verification_details.get("tool_invocation_recorded") is True
