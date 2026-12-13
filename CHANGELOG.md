# Changelog

## [1.0.1] — 2026-12-12

### Packaging Release

- Distribution metadata corrected: project.urls, project.classifiers, project.keywords added
- Build artifact hygiene: 44 exclude patterns added to prevent diagnostic files in sdist
- Distribution acceptance checks completed: wheel and sdist both clean of unwanted files
- Quality checks verified: 291 passed, 7 skipped, 0 failed; ruff lint/format clean; mypy strict clean
- Published to PyPI: agent-interop-lab v1.0.1 available via pip install agent-interop-lab==1.0.1
- Publishing workflow (chore/pypi-readiness): four-job pipeline (build → testpypi-publish → testpypi-verify → pypi-publish) with OIDC authentication, release-tag validation, version parity checks, artifact inspection, and 10/10 Mock benchmark gate
- Distribution inspection: wheel and sdist both clean of unwanted diagnostic files
- Independent installation verification: package installs cleanly from PyPI, version 1.0.1 confirmed, module located in site-packages, interop --help and interop doctor both succeed, Mock benchmark 10/10

## [1.0.0] — 2026-12-10

### Stable Release

- All CI jobs pass across Ubuntu, Windows, and macOS (lint, tests, MyPy, mock benchmark)
- M6 security hardening complete: 50/50 regression tests passing, zero introduced failures
- Version metadata corrected to 1.0.0 across pyproject.toml, __init__.py, uv.lock
- Ruff lint/format and MyPy strict clean on source files
- Mock benchmark: 10/10 tasks passing
- Complete package metadata: project URLs, classifiers, keywords added
- Build artifact hygiene: exclude patterns added to prevent diagnostic files in sdist

## [0.2.1] — 2026-12-01 (M2.2 Real Agent Interoperability)

### Added
- Deterministic MCP record test server (`tests/mcp_server/test_mcp_record_server.py`)
  with `create_test_record`, `get_test_record`, and `get_execution_status` tools.
- OpenCode MCP integration harness (`src/agent_interop_lab/mcp/opencode_integration_harness.py`):
  temp project, MCP server lifecycle, real OpenCode CLI session, independent side-effect
  verification.
- M2.2 interoperability report (`src/agent_interop_lab/reporting/interop.py`): PASS/FAIL
  report with agent response, tool invocation, tool result, and independent verification.
- Two-part live model authorization: `INTEROP_LIVE_OPENCODE=1` +
  `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1` (both required; never automatic).
- Optional model selection via `INTEROP_OPENCODE_MODEL`.
- Tests: 23 new integration tests (MCP record server, harness, verification,
  authorization gates, credential redaction, project-level config, cleanup).

### Changed
- Test count: 69 → 92 passed (23 new, 3 skipped including 2 live model gates).
- Coverage: 75% → 80% overall.
- README: updated test counts, added M2.2 section.
- docs/architecture.md: added M2.2 components and data flow.
- docs/adapters.md: added OpenCode MCP integration harness documentation.
- docs/security.md: MCP STDIO transport verified on Windows.
- docs/quickstart.md: added M2.2 quickstart.
- CHANGELOG: this entry.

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
