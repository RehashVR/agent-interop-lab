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
from .adapters.opencode import detect_opencode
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
    OpenCode CLI is available. Never uploads data.
    """
    config = AppConfig()
    info = detect_opencode()

    console.print("[bold]Agent Interop Lab — doctor[/bold]")
    console.print(f"interop version: {__version__}")
    console.print(f"python version: {config.python_version}")
    console.print(f"project root: {config.project_root}")
    console.print(f"runs directory: {config.runs_dir}")
    console.print(f"OpenCode installed: {'yes' if info.installed else 'no'}")
    if info.installed:
        console.print(f"OpenCode command: {info.command}")
        console.print(f"OpenCode version: {info.version or 'unknown'}")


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


def main() -> None:
    """Entry point for the ``interop`` console script."""
    app()


if __name__ == "__main__":
    main()
