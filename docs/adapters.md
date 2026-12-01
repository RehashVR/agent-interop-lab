# Adapters

## MockAdapter

Deterministic, API-key-free adapter for offline testing and CI. Returns a
configurable canned response. Safe to run without any credentials.

## OpenCodeAdapter

Drives the OpenCode CLI (`opencode run --format json ...`).

Capabilities:
- Detects whether OpenCode is installed (`opencode --version`).
- Verifies CLI version and supported options.
- Executes prompts through `opencode run` using argument arrays (no shell strings).
- Supports structured JSON output when available (`--format json`).
- Captures stdout and stderr.
- Measures execution duration.
- Enforces execution timeouts.
- Handles unsuccessful process exits.
- Parses newline-delimited JSON (NDJSON) event streams; malformed events are
  skipped and never hide the rest of the stream.
- Preserves diagnostic information.
- Never exposes credentials in logs.
- Does not modify the user's global OpenCode configuration.
- Works with existing OpenCode config and project-level MCP configuration.

OpenCode output is newline-delimited. The adapter parses each event line
independently, accumulates the textual message events as the command output,
collects observed `tool_calls` from the events, and uses the last parsed event
as structured output. An agent's textual claim is never treated as proof of
tool execution; only observed tool-call events count.

## M2.2 OpenCode MCP Integration Harness

The `MCPIntegrationHarness` (in `mcp/opencode_integration_harness.py`) enables
real agent-to-MCP interoperability testing with OpenCode:

- Creates a temporary project directory (never modifies global OpenCode config).
- Spawns the deterministic MCP record test server as a stdio subprocess.
- Connects via `MCPClient.connect_stdio()` (verified STDIO transport).
- Discovers MCP tools through `client.inspect()`.
- Starts the real OpenCode CLI (`opencode run --format json --prompt <task>`).
- Parses NDJSON events to observe tool calls made by the agent.
- Independently verifies the persistent side effect in the test store.
- Generates a PASS/FAIL interoperability report.

### Authorization for Live Model Execution

Real model execution requires both environment variables:

- `INTEROP_LIVE_OPENCODE=1`
- `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1`

Neither alone is sufficient. Without both, tests run offline and mark live
interoperability as PENDING. No paid API calls are made automatically.

## Future adapters (documented, not implemented): Claude Code, Codex, Gemini CLI.
