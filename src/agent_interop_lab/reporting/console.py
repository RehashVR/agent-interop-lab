"""Rich terminal report for a workflow run."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel

from ..core.results import RunResult

console = Console()


def print_run_report(result: RunResult) -> None:
    """Print a human-readable terminal report for a run result."""
    console.print()
    console.print(
        Panel.fit(
            f"[bold]{result.workflow_name}[/bold]  ([cyan]{result.workflow_id}[/cyan])",
            title="Workflow Run Report",
        )
    )

    console.print(f"Run id: {result.run_id}")
    console.print(f"Adapter: {result.adapter}")
    console.print(f"Created at: {result.created_at}")
    console.print(f"Interop version: {result.interop_version}")
    console.print(f"Python version: {result.python_version}")
    console.print(f"Timeout: {result.timeout_seconds}s")

    m = result.metrics
    console.print()
    console.print("[bold]Metrics[/bold]")
    console.print(f"  Task completed: {m.task_completed}")
    console.print(
        f"  Assertion pass rate: "
        f"{m.assertion_pass_rate if m.assertion_pass_rate is not None else 'n/a'}"
    )
    console.print(
        f"  Duration: {m.execution_duration_seconds:.3f}s"
        if m.execution_duration_seconds is not None
        else "  Duration: n/a"
    )
    tool_calls = m.tool_calls_observed if m.tool_calls_observed is not None else "n/a"
    console.print(f"  Tool calls observed: {tool_calls}")
    if m.token_usage is not None:
        console.print(f"  Token usage: {m.token_usage}")
    if m.estimated_cost_usd is not None:
        console.print(f"  Estimated cost: ${m.estimated_cost_usd:.4f}")
    console.print(f"  Failure category: {m.failure_category or 'none'}")
    console.print(f"  Timeout occurred: {m.timeout_occurred}")

    console.print()
    console.print("[bold]Assertions[/bold]")
    if not result.assertions:
        console.print("  (none defined)")
    for a in result.assertions:
        status = "[green]PASS[/green]" if a.passed else "[red]FAIL[/red]"
        console.print(f"  {status}  {a.type}: {a.detail}")

    if result.error:
        console.print()
        console.print(
            Panel.fit(
                f"[red]{result.error}[/red]",
                title=f"Error ({result.error_type})",
            )
        )

    overall = "PASSED" if result.metrics.failure_category is None else "FAILED"
    color = "green" if overall == "PASSED" else "red"
    console.print()
    console.print(f"[{color}]Overall status: {overall}[/{color}]")
    console.print()
