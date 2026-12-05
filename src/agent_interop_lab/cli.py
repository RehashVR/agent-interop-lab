"""Command-line interface for Agent Interop Lab."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

# On Windows legacy consoles the stdout encoding is cp1252, which cannot
# represent non-ASCII characters in paths (e.g. a Chinese-named OneDrive
# folder). Reconfigure to UTF-8 with replacement so Rich output never crashes
# on such paths.
if sys.platform == "win32":  # pragma: no cover - platform-specific
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass

from . import __version__
from .adapters.claude_code import detect_claude_code
from .adapters.codex import detect_codex
from .adapters.opencode import detect_opencode
from .benchmarking.models import BenchmarkSuiteResult, BenchmarkTrialResult
from .benchmarking.orchestrator import BenchmarkOrchestrator
from .benchmarking.reporting import (
    render_suite_html,
    render_suite_json,
    render_suite_markdown,
    render_trial_json,
    render_trial_markdown,
)
from .benchmarking.suite import discover_suite_files, load_benchmark_suite
from .core.config import AppConfig
from .core.exceptions import InteropError
from .core.runner import run_workflow
from .core.workflow import load_workflow
from .mcp.inspector import inspect_server
from .reporting.console import print_run_report
from .reporting.html import render as render_html
from .reporting.json_report import render as render_json
from .reporting.markdown import render as render_markdown
from .storage.local import default_storage

app = typer.Typer(
    name="interop",
    help="Agent Interop Lab — reproducible cross-agent workflow testing and regression detection.",
    no_args_is_help=True,
)
console = Console(width=120, force_terminal=True)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"interop {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-v",
            callback=_version_callback,
            is_eager=True,
            help="Show the interop version and exit.",
        ),
    ] = None,
) -> None:
    """Agent Interop Lab entry point."""
    return None


@app.command()
def doctor() -> None:
    """Check the environment and installed tooling.

    Reports Python version, the interop package version, and whether the
    OpenCode, Claude Code, and Codex CLIs are available. Never uploads data.
    """
    config = AppConfig()
    info_opencode = detect_opencode()
    info_claude = detect_claude_code()
    info_codex = detect_codex()

    console.print("[bold]Agent Interop Lab — doctor[/bold]")
    console.print(f"interop version: {__version__}")
    console.print(f"python version: {config.python_version}")
    console.print(f"project root: {config.project_root}")
    console.print(f"runs directory: {config.runs_dir}")
    console.print(f"OpenCode installed: {'yes' if info_opencode.installed else 'no'}")
    if info_opencode.installed:
        console.print(f"OpenCode command: {info_opencode.command}")
        console.print(f"OpenCode version: {info_opencode.version or 'unknown'}")
    console.print(f"Claude Code installed: {'yes' if info_claude.installed else 'no'}")
    if info_claude.installed:
        console.print(f"Claude Code command: {info_claude.command}")
        console.print(f"Claude Code version: {info_claude.version or 'unknown'}")
    console.print(f"Codex installed: {'yes' if info_codex.installed else 'no'}")
    if info_codex.installed:
        console.print(f"Codex command: {info_codex.command}")
        console.print(f"Codex version: {info_codex.version or 'unknown'}")


@app.command()
def validate(
    workflow: Annotated[
        Path,
        typer.Argument(help="Path to a workflow YAML file."),
    ],
) -> None:
    """Validate a workflow YAML file without running it."""
    try:
        wf = load_workflow(workflow)
    except InteropError as exc:
        console.print(f"[red]Invalid workflow:[/red] {exc}")
        raise typer.Exit(code=1) from None

    console.print("[green]Workflow is valid.[/green]")
    console.print(f"id: {wf.id}")
    console.print(f"name: {wf.name}")
    console.print(f"schema_version: {wf.schema_version}")
    console.print(f"adapter: {wf.agent.adapter}")
    console.print(f"timeout_seconds: {wf.timeout_seconds}")
    console.print(f"assertions: {len(wf.assertions)}")


@app.command()
def run(
    workflow: Annotated[
        Path,
        typer.Argument(help="Path to a workflow YAML file."),
    ],
) -> None:
    """Run a workflow and store the result locally under .interop/runs/."""
    try:
        result = asyncio.run(run_workflow(workflow))
    except InteropError as exc:
        console.print(f"[red]Run failed:[/red] {exc}")
        raise typer.Exit(code=1) from None

    storage = default_storage()
    path = storage.save(result)
    console.print(f"[green]Run complete.[/green] Run id: {result.run_id}")
    console.print(f"Result stored at: {path}")
    print_run_report(result)


@app.command()
def report(
    run_id: Annotated[
        str | None,
        typer.Argument(help="Run id, or 'latest' for the most recent run."),
    ] = "latest",
    format: Annotated[
        str,
        typer.Option(help="Report format: console, json, markdown, or html."),
    ] = "console",
    out: Annotated[
        Path | None,
        typer.Option(help="Write the report to this file instead of stdout."),
    ] = None,
) -> None:
    """Show a run report."""
    if run_id is None:
        run_id = "latest"
    storage = default_storage(Path.cwd())

    if run_id == "latest":
        path = storage.latest()
        if path is None:
            console.print("[yellow]No runs found.[/yellow]")
            raise typer.Exit(code=0)
        result = storage.load(path.stem)
    else:
        try:
            result = storage.load(run_id)
        except InteropError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from None

    fmt = format.lower()
    if fmt == "console":
        print_run_report(result)
        return
    renderers = {
        "json": render_json,
        "markdown": render_markdown,
        "html": render_html,
    }
    render = renderers.get(fmt)
    if render is None:
        console.print(f"[red]Unknown format '{format}'. Use: console, json, markdown, html[/red]")
        raise typer.Exit(code=1) from None
    text = render(result)

    if out:
        out.write_text(text, encoding="utf-8")
        console.print(f"[green]Report written to {out}[/green]")
    else:
        console.print(text)


mcp_app = typer.Typer(
    name="mcp",
    help="MCP server inspection and diagnostics.",
)
app.add_typer(mcp_app, name="mcp")


@mcp_app.command("inspect")
def mcp_inspect(
    command: Annotated[
        str | None,
        typer.Option(
            "--command",
            help="Local subprocess command to start the MCP server (requires "
            "--allow-subprocess-servers).",
        ),
    ] = None,
    url: Annotated[
        str | None,
        typer.Option("--url", help="Streamable HTTP MCP server URL."),
    ] = None,
    allow_subprocess_servers: Annotated[
        bool,
        typer.Option(
            "--allow-subprocess-servers",
            help="Explicitly authorize local subprocess-based MCP server execution.",
        ),
    ] = False,
) -> None:
    """Inspect an MCP server: capabilities, tools, and diagnostics.

    Exactly one of --command or --url must be provided. Local subprocess
    commands require --allow-subprocess-servers and are never run
    automatically.
    """
    if (command is None) == (url is None):
        console.print("[red]Provide exactly one of --command or --url.[/red]")
        raise typer.Exit(code=1) from None

    try:
        report = asyncio.run(
            inspect_server(
                command=command, url=url, allow_subprocess_servers=allow_subprocess_servers
            )
        )
    except InteropError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    console.print(report)


benchmark_app = typer.Typer(
    name="benchmark",
    help="Run and report benchmark suites across agent adapters.",
)
app.add_typer(benchmark_app, name="benchmark")


@benchmark_app.command("list")
def benchmark_list(
    suite_dir: Annotated[
        str | None,
        typer.Option(
            "--suite-dir",
            help="Directory containing benchmark suite YAML files.",
        ),
    ] = None,
) -> None:
    """List available benchmark suites."""
    config = AppConfig()
    default_dir = config.interop_dir / "benchmarks" / "suites"
    suite_dir_path = Path(suite_dir) if suite_dir else default_dir
    files = discover_suite_files(suite_dir_path)
    if not files:
        console.print(f"[yellow]No benchmark suites found in {suite_dir_path}[/yellow]")
        return
    console.print("[bold]Available benchmark suites:[/bold]")
    for f in sorted(files):
        try:
            suite = load_benchmark_suite(f)
            console.print(f"  {suite.id} v{suite.version} — {suite.description}")
        except Exception as exc:
            console.print(f"  {f.name} (invalid: {exc})")


@benchmark_app.command("run")
def benchmark_run(  # noqa: PLR0913, PLR0917
    suite_path: Annotated[
        str,
        typer.Argument(help="Path to a benchmark suite YAML file."),
    ],
    agent: Annotated[
        str | None,
        typer.Option(
            "--agent",
            help="Agent adapter name (opencode, claude_code, codex, mock).",
        ),
    ] = None,
    agents: Annotated[
        str | None,
        typer.Option(
            "--agents",
            help="Comma-separated agent adapter names for multi-agent runs.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help="Explicit model identifier passed to the adapter.",
        ),
    ] = None,
    repetition: Annotated[
        int,
        typer.Option(
            "--repetition",
            help="Number of times to repeat each task (default: 1).",
        ),
    ] = 1,
    timeout: Annotated[
        int | None,
        typer.Option(
            "--timeout",
            help="Per-task timeout in seconds (overrides suite default).",
        ),
    ] = None,
    parallel: Annotated[
        bool,
        typer.Option(
            "--parallel",
            help="Run trials in parallel with isolated workspaces.",
        ),
    ] = False,
    allow_subprocess_servers: Annotated[
        bool,
        typer.Option(
            "--allow-subprocess-servers",
            help="Explicitly authorize local subprocess-based MCP server execution.",
        ),
    ] = False,
) -> None:
    """Run a benchmark suite against one or more agents."""
    try:
        suite_data = load_benchmark_suite(suite_path)
    except Exception as exc:
        console.print(f"[red]Failed to load suite:[/red] {exc}")
        raise typer.Exit(code=1) from None

    agent_names = (
        [a.strip() for a in agents.split(",")] if agents else ([agent] if agent else ["mock"])
    )

    orchestrator = BenchmarkOrchestrator(
        allow_subprocess_servers=allow_subprocess_servers,
    )

    for agent_name in agent_names:
        try:
            result = asyncio.run(
                orchestrator.run_suite(
                    suite=suite_data,
                    agent_name=agent_name,
                    model=model,
                    repetition=repetition,
                    parallel=parallel,
                )
            )
        except Exception as exc:
            console.print(f"[red]Benchmark failed for {agent_name}:[/red] {exc}")
            raise typer.Exit(code=1) from None

        console.print(f"[green]Benchmark complete:[/green] {result.suite_id}")
        console.print(f"  Agent: {result.agent}")
        lines = render_suite_markdown(result).splitlines()
        MAX_LINES = 12
        for line in lines[:MAX_LINES]:
            console.print(f"  {line}")
        if len(lines) > MAX_LINES:
            console.print("  ...")

        # Persist suite result for later reporting.
        config = AppConfig()
        benchmarks_dir: Path = config.interop_dir / "benchmarks"
        suite_result_path: Path = benchmarks_dir / f"{result.suite_id}.json"
        suite_result_path.write_text(render_suite_json(result), encoding="utf-8")


@benchmark_app.command("report")
def benchmark_report(  # noqa: PLR0912
    run_id: Annotated[
        str,
        typer.Argument(help="Benchmark run (trial) id, or path to suite result JSON."),
    ],
    format: Annotated[
        str,
        typer.Option(
            "--format",
            help="Report format: json, markdown, or html.",
        ),
    ] = "json",
    out: Annotated[
        Path | None,
        typer.Option(help="Write the report to this file instead of stdout."),
    ] = None,
) -> None:
    """Show a benchmark trial or suite report."""
    config = AppConfig()
    benchmarks_dir = config.interop_dir / "benchmarks"
    trial_path = benchmarks_dir / run_id / "trial.json"
    suite_path = benchmarks_dir / f"{run_id}.json"

    if trial_path.is_file():
        try:
            trial = BenchmarkTrialResult.model_validate_json(trial_path.read_text(encoding="utf-8"))
        except Exception as exc:
            console.print(f"[red]Failed to load trial:[/red] {exc}")
            raise typer.Exit(code=1) from None
        fmt = format.lower()
        if fmt == "json":
            text = render_trial_json(trial)
        elif fmt == "markdown":
            text = render_trial_markdown(trial)
        elif fmt == "html":
            # HTML only supported for suite reports; fall back to markdown
            text = render_trial_markdown(trial)
        else:
            console.print(f"[red]Unknown format '{format}'. Use: json, markdown, html[/red]")
            raise typer.Exit(code=1) from None
    elif suite_path.is_file():
        try:
            result = BenchmarkSuiteResult.model_validate_json(
                suite_path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            console.print(f"[red]Failed to load suite result:[/red] {exc}")
            raise typer.Exit(code=1) from None
        fmt = format.lower()
        if fmt == "json":
            text = render_suite_json(result)
        elif fmt == "markdown":
            text = render_suite_markdown(result)
        elif fmt == "html":
            text = render_suite_html(result)
        else:
            console.print(f"[red]Unknown format '{format}'. Use: json, markdown, html[/red]")
            raise typer.Exit(code=1) from None
    else:
        console.print(f"[red]No benchmark run or suite found for '{run_id}'[/red]")
        raise typer.Exit(code=1) from None

    if out:
        out.write_text(text, encoding="utf-8")
        console.print(f"[green]Report written to {out}[/green]")
    else:
        console.print(text)


def main() -> None:
    """Entry point for the ``interop`` console script."""
    app()


if __name__ == "__main__":
    main()
