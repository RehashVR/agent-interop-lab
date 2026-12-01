# Architecture — Agent Interop Lab

## Overview

Agent Interop Lab is a local-first CLI platform that runs reproducible,
cross-agent workflow tests and detects regressions. It verifies whether an AI
agent actually completes a task instead of trusting its final textual response.

The design is modular: new agents, protocols, assertion types, and report
formats can be added without modifying the core application.

## Components

| Component | Responsibility |
|-----------|----------------|
| `cli.py` | Typer CLI: `doctor`, `validate`, `run`, `report`, `mcp inspect` |
| `core/workflow.py` | Workflow model (Pydantic), versioned schema, validation |
| `core/assertions.py` | Assertion evaluation: `output_contains`, `output_regex`, `file_exists`, `file_contains`, `json_value_equals` |
| `core/runner.py` | Execution engine: orchestration, timeouts, result collection |
| `core/results.py` | Result datamodels (run id, timestamps, metrics, assertions) |
| `core/exceptions.py` | Domain exceptions |
| `adapters/base.py` | Adapter interface (async `run`) |
| `adapters/mock.py` | Deterministic, API-key-free `MockAdapter` |
| `adapters/opencode.py` | `OpenCodeAdapter` — drives the OpenCode CLI (`opencode run --format json`). Parses newline-delimited JSON (NDJSON) event streams, never assumes one JSON document, skips malformed events. |
| `mcp/client.py` | MCP client: STDIO + Streamable HTTP, capability inspection, tool discovery |
| `mcp/inspector.py` | `mcp inspect` command with explicit authorization for subprocess servers |
| `mcp/schemas.py` | MCP transport / capability schemas |
| `benchmarking/metrics.py` | Metrics collection (completion, duration, tool calls, tokens, cost, failure category) |
| `benchmarking/evaluator.py` | Failure classification and assertion pass-rate evaluation |
| `reporting/console.py` | Rich terminal report |
| `reporting/json_report.py` | JSON report |
| `reporting/markdown.py` | Markdown report |
| `reporting/html.py` | Jinja2 HTML report |
| `storage/local.py` | Local-first JSON storage under `.interop/runs/` |
| `security/redaction.py` | Credential redaction |
| `security/execution.py` | Safe subprocess execution (argument arrays, timeouts), credential redaction,
| NDJSON event parsing (`parse_ndjson_events`), and path confinement
| (`resolve_within`) that blocks workspace escapes (`..`, absolute paths). |

## Adapter interface

```
class Adapter(ABC):
    @abstractmethod
    async def run(self, prompt: str, timeout_seconds: int) -> AdapterResult
    @abstractmethod
    def is_available(self) -> bool
```

`AdapterResult` carries `output`, `structured` (when available), `duration_seconds`,
`tool_calls` (observed evidence only), `token_usage` (when provided), `exit_code`,
`error`, and adapter identification.

## Security

- Credential redaction before logging/storage.
- Argument arrays for subprocesses (no `shell=True`).
- No automatic network uploads.
- MCP subprocess servers require explicit user authorization.
- Timeouts on every external process.
- File assertions (`file_exists`, `file_contains`) are confined to the workflow's
  working directory; `..`, absolute paths, and workspace escapes are rejected.

## Result storage

Each run writes one JSON file under `.interop/runs/<run-id>.json` with run id,
timestamp, workflow id/name, agent/adapter id, versions, assertion results,
metrics, and errors. Raw prompts are not stored by default.

## Data flow

`workflow.yaml` → validation → adapter selection → `runner.run()` →
adapter execution → assertion evaluation → metrics → result storage → report.

## What this release intentionally does NOT include

A frontend/dashboard, a database server, cloud infrastructure, A2A/OpenAPI/REST
protocol adapters, Claude Code/Codex/Gemini adapters, or a public compatibility
database. These are documented in `docs/roadmap.md`.
