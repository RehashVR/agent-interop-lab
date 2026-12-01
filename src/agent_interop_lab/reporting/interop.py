"""M2.2 real agent interoperability report.

Generates a human-readable report for OpenCode + MCP interoperability testing,
distinguishing MCP client interoperability from real AI-agent interoperability.

The report is stored locally and never uploaded automatically.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..core.config import AppConfig


def render_interop_report(report: dict[str, Any]) -> str:
    """Render an M2.2 interoperability report as plain text.

    Args:
        report: Dict produced by run_m22_integration_harness or similar.

    Returns:
        Formatted report text.
    """
    lines: list[str] = []
    lines.append("AGENT INTEROP LAB")
    lines.append("REAL AGENT INTEROPERABILITY TEST")
    lines.append("")
    lines.append(f"Agent: {report.get('agent', 'OpenCode')}")
    lines.append(f"Protocol: {report.get('protocol', 'MCP / STDIO')}")
    lines.append("")
    lines.append(f"Execution ID: {report.get('execution_id', 'unknown')}")
    lines.append("")
    lines.append(f"Agent response: {report.get('agent_response', 'FAILED')}")
    lines.append(f"Tool invocation: {report.get('tool_invocation', 'NOT OBSERVED')}")
    tool_result = "SUCCESS" if report.get("tool_result") else "FAILURE"
    lines.append(f"Tool result: {tool_result}")
    lines.append(f"Independent verification: {report.get('independent_verification', 'FAILED')}")
    lines.append("")
    lines.append(f"Overall: {report.get('overall_status', 'FAIL')}")
    lines.append("")
    lines.append("--- Metrics ---")
    lines.append(f"OpenCode exit code: {report.get('open_code_exit_code', 'n/a')}")
    tools = report.get("tools_discovered", [])
    lines.append(f"Tools discovered: {', '.join(tools) or 'none'}")
    lines.append(f"Timestamp: {report.get('timestamp', 'unknown')}")
    lines.append("")
    lines.append("--- Evidence ---")
    agent_received = report.get("agent_response", "FAILED") == "RECEIVED"
    lines.append(f"Agent response received: {agent_received}")
    tool_observed = report.get("tool_invocation", "NOT OBSERVED") == "OBSERVED"
    lines.append(f"MCP tool invocation observed: {tool_observed}")
    verification_passed = report.get("independent_verification", "FAILED") == "PASSED"
    lines.append(f"Independent verification passed: {verification_passed}")
    lines.append("")
    lines.append("Report stored locally under .interop/runs/. No data uploaded.")

    return "\n".join(lines)


def save_interop_report(
    report: dict[str, Any],
    runs_dir: str | None = None,
) -> str:
    """Save the interoperability report to local storage.

    Args:
        report: The interop report dict.
        runs_dir: Optional runs directory. Defaults to .interop/runs/.

    Returns:
        Path to the saved report file.
    """
    if runs_dir is None:
        config = AppConfig()
        config.ensure_dirs()
        runs_dir = str(config.runs_dir)

    path = Path(runs_dir)
    path.mkdir(parents=True, exist_ok=True)

    exec_id = report.get("execution_id", "unknown")
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(exec_id))
    report_path = path / f"interop_{safe_id}.json"

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return str(report_path)
