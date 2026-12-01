# Agent Interop Lab

Agent Interop Lab — a local-first, provider-independent platform for testing,
evaluating and verifying the reliability and interoperability of AI agents, MCP
servers, APIs and tools. Core differentiator: reproducible cross-agent workflow
testing and regression detection — the platform verifies whether an agent
actually completes a task instead of trusting its final textual response.

## Stack
- Python 3.12+, uv for dependency management
- Typer (CLI), Pydantic (validation), PyYAML (workflows), official MCP Python SDK
- Rich (terminal), Jinja2 (HTML reports), Pytest (tests), Ruff (lint/format), MyPy (types)

## Key conventions
- Source lives under `src/agent_interop_lab/`.
- CLI entry point: `interop` (Typer), defined in `src/agent_interop_lab/cli.py`.
- Workflow results are stored locally under `.interop/runs/` (never uploaded).
- No API keys or raw prompts are stored in result files by default.
- The normal test suite must run without paid API keys, external AI subscriptions,
  running MCP servers, or internet connectivity. External API tests are optional.
- Use argument arrays for subprocess execution (never shell strings).
- Never execute an untrusted local MCP server command automatically; explicit
  authorization is required for subprocess-based server execution.

## Common commands
- `uv sync` — install dependencies into `.venv`
- `uv sync --extra dev` — install dev dependencies
- `uv run pytest` — run the test suite
- `uv run ruff check` / `uv run ruff format` — lint and format
- `uv run mypy src` — static type check
- `uv run interop --help` — CLI help (after install)
