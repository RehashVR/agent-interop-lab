"""Benchmark report rendering.

Produces JSON, Markdown, and HTML reports for benchmark trial and suite
results. All reports retain complete per-trial evidence and clearly mark
when MCP isolation cannot be verified (e.g., Codex).
"""

from __future__ import annotations

from .models import BenchmarkSuiteResult, BenchmarkTrialResult


def _format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    return f"{seconds:.3f}s"


def _format_rate(value: float | None) -> str:
    if value is None:
        return "unavailable"
    return f"{value:.2%}"


def _format_verification(value: bool | None) -> str:
    if value is None:
        return "unavailable"
    return "verified" if value else "failed"


def render_trial_json(trial: BenchmarkTrialResult) -> str:
    """Render a single trial result as JSON."""
    return trial.model_dump_json(indent=2)


def render_trial_markdown(trial: BenchmarkTrialResult) -> str:
    """Render a single trial result as Markdown."""
    lines: list[str] = []
    lines.append(f"# Trial Report: {trial.trial_id}")
    lines.append("")
    lines.append(f"- **Suite:** {trial.suite_id}")
    lines.append(f"- **Task:** {trial.task_id} ({trial.task_category})")
    lines.append(f"- **Agent:** {trial.agent}")
    lines.append(f"- **Model:** {trial.model}")
    lines.append(f"- **Status:** {trial.status}")
    lines.append(f"- **Exit code:** {trial.exit_code}")
    lines.append(f"- **Duration:** {_format_duration(trial.duration_seconds)}")
    lines.append(f"- **Assistant response:** {trial.assistant_response_status}")
    lines.append(f"- **MCP isolation verified:** {trial.mcp_isolation_verified}")
    lines.append("")
    lines.append("## Tool Invocations")
    if not trial.tool_invocations:
        lines.append("(none)")
    for inv in trial.tool_invocations:
        lines.append(f"- **{inv.get('name', 'unknown')}**")
        lines.append(f"  - Call ID: {inv.get('part_id') or inv.get('call_id')}")
        lines.append(f"  - Arguments: {inv.get('arguments')}")
    lines.append("")
    lines.append("## Independent Verification")
    lines.append(f"- Passed: {trial.verification_passed}")
    if trial.verification_detail:
        lines.append(f"- Detail: {trial.verification_detail}")
    lines.append("")
    if trial.error:
        lines.append("## Error")
        lines.append(f"- {trial.error}")
    lines.append("")
    lines.append(f"## Overall: **{trial.status}**")
    return "\n".join(lines)


def render_suite_json(result: BenchmarkSuiteResult) -> str:
    """Render a suite result as JSON."""
    return result.model_dump_json(indent=2)


def render_suite_markdown(result: BenchmarkSuiteResult) -> str:
    """Render a suite result as Markdown."""
    lines: list[str] = []
    lines.append(f"# Benchmark Suite Report: {result.suite_name}")
    lines.append("")
    lines.append(f"- **Suite ID:** {result.suite_id}")
    lines.append(f"- **Suite Version:** {result.suite_version}")
    lines.append(f"- **Agent:** {result.agent}")
    lines.append(f"- **Model:** {result.model}")
    lines.append(f"- **MCP isolation verified:** {result.mcp_isolation_verified}")
    lines.append("")
    lines.append("## Aggregate Metrics")
    lines.append(f"- **Total tasks:** {result.total_tasks}")
    lines.append(f"- **Passed:** {result.passed_tasks}")
    lines.append(f"- **Failed:** {result.failed_tasks}")
    lines.append(f"- **Error:** {result.error_tasks}")
    lines.append(f"- **Timeout:** {result.timeout_tasks}")
    lines.append(f"- **Mean task success rate:** {_format_rate(result.mean_task_success_rate)}")
    lines.append(
        f"- **Mean tool selection accuracy:** {_format_rate(result.mean_tool_selection_accuracy)}"
    )
    lines.append(f"- **Mean argument accuracy:** {_format_rate(result.mean_argument_accuracy)}")
    lines.append(
        f"- **Mean MCP execution success:** {_format_rate(result.mean_mcp_execution_success_rate)}"
    )
    sev_rate = _format_rate(result.mean_side_effect_verification_rate)
    lines.append(f"- **Mean side-effect verification:** {sev_rate}")
    lines.append(f"- **Mean latency:** {_format_duration(result.mean_latency_seconds)}")
    lines.append(f"- **Classification:** {result.classification}")
    if result.failure_category:
        lines.append(f"- **Failure category:** {result.failure_category}")
    lines.append("")
    lines.append("## Metric Availability Notes")
    if result.mean_tool_selection_accuracy is None:
        lines.append("- Tool selection accuracy: unavailable (no expected invocations defined)")
    if result.mean_argument_accuracy is None:
        lines.append(
            "- Argument accuracy: unavailable (no expected invocations with arguments defined)"
        )
    if result.mean_side_effect_verification_rate is None:
        lines.append(
            "- Side-effect verification: unavailable "
            "(requires independent persistent store verification)"
        )
    lines.append("")
    lines.append("## Trial Results")
    if not result.trial_results:
        lines.append("(none)")
    for t in result.trial_results:
        lines.append(f"- **{t.trial_id}** ({t.task_id}): {t.status} — {t.agent}")
    lines.append("")
    lines.append("## MCP Isolation")
    if result.mcp_isolation_verified:
        lines.append("- **MCP isolation verified:** yes")
    else:
        lines.append(
            "- **MCP isolation verified:** no — results may not be directly "
            "comparable to isolated agents"
        )
    return "\n".join(lines)


def render_suite_html(result: BenchmarkSuiteResult) -> str:
    """Render a suite result as HTML."""
    rows: list[str] = []
    for t in result.trial_results:
        status_class = (
            "passed"
            if t.status == "passed"
            else "failed"
            if t.status == "failed"
            else "error"
            if t.status == "error"
            else "timeout"
            if t.status == "timeout"
            else "skipped"
        )
        rows.append(
            f"<tr><td>{t.trial_id}</td><td>{t.task_id}</td>"
            f"<td>{t.agent}</td><td class='{status_class}'>{t.status}</td>"
            f"<td>{_format_duration(t.duration_seconds)}</td></tr>"
        )
    mcp_isolation_text = (
        "MCP isolation verified: yes"
        if result.mcp_isolation_verified
        else "<strong>MCP isolation verified: no</strong> — results may not be "
        "directly comparable to isolated agents"
    )

    # Build availability notes
    availability_notes: list[str] = []
    if result.mean_tool_selection_accuracy is None:
        availability_notes.append(
            "Tool selection accuracy: unavailable (no expected invocations defined)"
        )
    if result.mean_argument_accuracy is None:
        availability_notes.append(
            "Argument accuracy: unavailable (no expected invocations with arguments defined)"
        )
    if result.mean_side_effect_verification_rate is None:
        availability_notes.append(
            "Side-effect verification: unavailable "
            "(requires independent persistent store verification)"
        )

    availability_html = ""
    if availability_notes:
        availability_html = (
            "<h2>Metric Availability Notes</h2><ul>"
            + "".join(f"<li>{note}</li>" for note in availability_notes)
            + "</ul>"
        )

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Benchmark Report: {result.suite_name}</title>
<style>
body{{font-family:sans-serif;margin:2em;}}
table{{border-collapse:collapse;width:100%;}}
th,td{{border:1px solid #ccc;padding:0.5em;text-align:left;}}
.passed{{color:green;}}.failed{{color:red;}}.error{{color:darkred;}}.timeout{{color:orange;}}
.unavailable{{color:gray;font-style:italic;}}
</style></head>
<body>
<h1>Benchmark Suite Report: {result.suite_name}</h1>
<p><b>Suite ID:</b> {result.suite_id}<br>
<b>Suite Version:</b> {result.suite_version}<br>
<b>Agent:</b> {result.agent}<br>
<b>Model:</b> {result.model}<br>
<b>MCP isolation verified:</b> {result.mcp_isolation_verified}</p>
<h2>Aggregate Metrics</h2>
<ul>
<li>Total tasks: {result.total_tasks}</li>
<li>Passed: {result.passed_tasks}</li>
<li>Failed: {result.failed_tasks}</li>
<li>Error: {result.error_tasks}</li>
<li>Timeout: {result.timeout_tasks}</li>
<li>Mean task success rate: {_format_rate(result.mean_task_success_rate)}</li>
<li>Mean tool selection accuracy: {_format_rate(result.mean_tool_selection_accuracy)}</li>
<li>Mean argument accuracy: {_format_rate(result.mean_argument_accuracy)}</li>
<li>Mean MCP execution success: {_format_rate(result.mean_mcp_execution_success_rate)}</li>
<li>Mean side-effect verification: {_format_rate(result.mean_side_effect_verification_rate)}</li>
<li>Mean latency: {_format_duration(result.mean_latency_seconds)}</li>
<li><b>Classification:</b> {result.classification}</li>
</ul>
{availability_html}
<h2>Trial Results</h2>
<table>
<tr><th>Trial ID</th><th>Task ID</th><th>Agent</th><th>Status</th><th>Duration</th></tr>
{"".join(rows)}
</table>
<h2>MCP Isolation</h2>
<p>{mcp_isolation_text}</p>
</body>
</html>"""


__all__ = [
    "render_suite_html",
    "render_suite_json",
    "render_suite_markdown",
    "render_trial_json",
    "render_trial_markdown",
]
