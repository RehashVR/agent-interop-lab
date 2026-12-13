# Agent Interop Lab

[![PyPI version](https://badge.fury.io/py/agent-interop-lab.svg)](https://pypi.org/project/agent-interop-lab/)

**The Open-Source Compatibility and Reliability Testing Platform for AI Agents.**

Agent Interop Lab verifies whether an AI agent actually completes a task instead
of trusting its final textual response. It is a local-first, provider-independent
CLI platform for reproducible cross-agent workflow testing and regression
detection.

## Problem

Most agent evaluation tools trust the agent's final text — "I completed the task"
— without independently verifying the outcome. Agent Interop Lab runs agents
against YAML-defined workflows, evaluates observable assertions
(`output_contains`, `file_exists`, `json_value_equals`, etc.), collects metrics,
and stores reproducible results under `.interop/runs/`.

## Features

- **Core execution engine** — workflow loading, validation, agent adapter
  selection, orchestration, timeouts, assertion evaluation, result storage,
  reporting.
- **MockAdapter** — deterministic, API-key-free testing for CI and offline use.
- **OpenCodeAdapter** — drives the OpenCode CLI (`opencode run --format json`)
  with argument arrays, structured output, timeouts, and credential redaction.
  Parses newline-delimited JSON (NDJSON) event streams; malformed events are
  skipped and never hide the rest of the stream.
- **MCP integration** — STDIO and Streamable HTTP clients, server capability
  inspection, tool discovery, structured response collection. Real-MCP
  integration tests exercise a deterministic local test server over stdio
  JSON-RPC (startup, discovery, invocation, structured responses, errors,
  termination, timeouts).
- **M2.2 Real Agent Interoperability** — Deterministic MCP record test server
  (create_test_record, get_test_record, get_execution_status), OpenCode MCP
  integration harness, independent side-effect verification, interoperability
  reporting, and two-part authorization gates for live model execution
  (INTEROP_LIVE_OPENCODE=1 + INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1).
- **YAML workflows** — versioned schema with five assertion types.
- **Benchmarking** — task completion, assertion pass rate, duration, tool calls,
  token usage (only when provided), cost (only when data exists), failure
  category, timeouts.
- **Local-first storage** — JSON results under `.interop/runs/`; nothing is
  uploaded automatically; no credentials or raw prompts stored by default.
- **Reporting** — terminal (Rich), JSON, Markdown, and HTML reports.
- **CLI** — `interop doctor`, `validate`, `run`, `report`, `mcp inspect`.

## Installation

### End users

```bash
pip install agent-interop-lab
```

This installs the `interop` command-line tool and its runtime dependencies.

### Developers

```powershell
uv sync --extra dev
```

This installs the package and development dependencies into `.venv` for contributing.

## Quickstart

```powershell
uv run interop --help
uv run interop doctor
uv run interop run examples/workflows/mock-demo.yaml
uv run interop report latest
```

Generate an HTML report:

```powershell
uv run interop report latest --format html --out report.html
```

## Commands

| Command | Purpose |
|---------|---------|
| `interop --help` | Show help |
| `interop --version` | Show version |
| `interop doctor` | Check environment and installed tooling |
| `interop validate <workflow.yaml>` | Validate a workflow without running it |
| `interop run <workflow.yaml>` | Run a workflow |
| `interop report latest` | Show the latest run report |
| `interop report <run-id>` | Show a specific run report |
| `interop mcp inspect` | Inspect an MCP server |

## Verification

The test suite runs fully offline (no API keys, external AI subscriptions,
running MCP servers, or internet required) and is enforced in CI on
Windows, Linux, and macOS:

| Check | Command | Result |
|-------|---------|--------|
| Unit + integration tests | `uv run pytest` | 291 passed, 7 skipped, 0 failed |
| Lint | `uv run ruff check src tests` | Clean |
| Format | `uv run ruff format --check src tests` | Clean |
| Static types | `uv run mypy src --strict` | Clean |

Test results above are local verification results on the current release; they
are not guaranteed to be identical on every operating system.

The 7 skipped tests are environment-dependent:
- 5 tests require live OpenCode authorization
  (`INTEROP_LIVE_OPENCODE=1` and `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1`)
- 1 test is Windows-specific behavior
- 1 test requires live MCP interop authorization
  (`INTEROP_LIVE_OPENCODE=1` and `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1`)

Run them only when explicitly opted in:

```powershell
$env:INTEROP_LIVE_OPENCODE="1"
$env:INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL="1"
uv run pytest tests/integration/test_opencode_live.py
```

Real-MCP integration tests exercise a deterministic local test server over
stdio JSON-RPC (startup, capability/tool discovery, invocation, structured
responses, invalid arguments, termination, timeouts). The MCPClient STDIO fix
(Windows `async with session:` pattern) is verified on this platform.

## Architecture

See `docs/architecture.md`. The project is modular: adapters, assertions,
transports, and report formats can be added without changing the core.

## Security

See `docs/security.md`. Credentials are redacted, subprocesses use argument
arrays (never shell strings), MCP subprocess servers require explicit
authorization, and nothing is uploaded automatically.

## Roadmap

See `docs/roadmap.md`.

## Contributing

See `CONTRIBUTING.md`. Security policy: `SECURITY.md`. Code of conduct:
`CODE_OF_CONDUCT.md`.

## License

MIT. See `LICENSE`.
