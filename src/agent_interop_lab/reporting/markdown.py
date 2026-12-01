"""Markdown report rendering."""

from __future__ import annotations

from ..core.results import RunResult


def render(result: RunResult) -> str:
    """Render a run result as Markdown."""
    m = result.metrics
    lines: list[str] = []
    lines.append(f"# Workflow Run Report: {result.workflow_name}")
    lines.append("")
    lines.append(f"- **Run id:** {result.run_id}")
    lines.append(f"- **Adapter:** {result.adapter}")
    lines.append(f"- **Created at:** {result.created_at}")
    lines.append(f"- **Timeout:** {result.timeout_seconds}s")
    lines.append("")
    lines.append("## Metrics")
    lines.append(f"- Task completed: {m.task_completed}")
    pr = f"{m.assertion_pass_rate:.2%}" if m.assertion_pass_rate is not None else "n/a"
    lines.append(f"- Assertion pass rate: {pr}")
    dur = (
        f"{m.execution_duration_seconds:.3f}s"
        if m.execution_duration_seconds is not None
        else "n/a"
    )
    lines.append(f"- Duration: {dur}")
    tc = m.tool_calls_observed if m.tool_calls_observed is not None else "n/a"
    lines.append(f"- Tool calls observed: {tc}")
    if m.token_usage is not None:
        lines.append(f"- Token usage: {m.token_usage}")
    if m.estimated_cost_usd is not None:
        lines.append(f"- Estimated cost: ${m.estimated_cost_usd:.4f}")
    lines.append(f"- Failure category: {m.failure_category or 'none'}")
    lines.append(f"- Timeout occurred: {m.timeout_occurred}")
    lines.append("")
    lines.append("## Assertions")
    if not result.assertions:
        lines.append("(none defined)")
    for a in result.assertions:
        status = "PASS" if a.passed else "FAIL"
        lines.append(f"- [{status}] {a.type}: {a.detail}")
    lines.append("")
    if result.error:
        lines.append("## Error")
        lines.append(f"- Type: {result.error_type}")
        lines.append(f"- Message: {result.error}")
        lines.append("")
    overall = "PASSED" if result.metrics.failure_category is None else "FAILED"
    lines.append(f"## Overall status: {overall}")
    return "\n".join(lines)
