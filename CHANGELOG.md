# Changelog

## [0.2.0] — 2026-12-01 (M2 Integration Verification & Reliability)

- OpenCodeAdapter now parses newline-delimited JSON (NDJSON) event streams
  instead of assuming a single JSON document; malformed events are skipped.
- Deterministic local MCP test server (tests/mcp_server) with echo, add,
  get_test_status, and return_structured_data tools.
- Real MCP integration tests (STDIO JSON-RPC): startup, capability/tool
  discovery, metadata, invocation, structured responses, invalid arguments,
  nonexistent tools, termination, timeouts.
- Optional live OpenCode integration test (gated by INTEROP_LIVE_OPENCODE=1).
- End-to-end offline workflow test (MockAdapter + local MCP tool invocation).
- Path confinement for file_exists/file_contains assertions (blocks .., absolute
  paths, and workspace escapes).
- NDJSON parsing and path-confinement helpers in security.execution.
- Cross-platform CI matrix (Windows/Linux/macOS × Python 3.12) with coverage.
- pytest-cov added; coverage reporting wired into CI.

## [0.1.0] — 2026-12-01

Initial release. Core execution engine, MockAdapter, OpenCodeAdapter, MCP
client (STDIO + Streamable HTTP), YAML workflow definitions with versioned
schema, five assertion types, benchmarking metrics, local JSON storage under
`.interop/runs/`, console/JSON/Markdown/HTML reports, and the `interop` CLI
(`doctor`, `validate`, `run`, `report`, `mcp inspect`).
