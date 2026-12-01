# Security

Security is a first-class requirement of Agent Interop Lab.

## Guarantees

- No hardcoded API keys or credentials anywhere in the codebase.
- Credentials and secrets are redacted before logging or storage (`security/redaction.py`).
- Subprocesses use argument arrays, never shell strings (`security/execution.py`).
- Timeouts bound every external process.
- No automatic network uploads of execution data.
- Results are stored locally under `.interop/runs/` only.
- Raw prompts are not stored by default.
- API credentials are never stored in result files.
- Untrusted local MCP server commands are never executed automatically; explicit authorization is required for subprocess-based server execution.
- Third-party MCP servers and tool responses are treated as untrusted input.

## Limitations

Honestly documented:
- Tool responses from MCP servers are not sandboxed; treat them as untrusted.
- `MockAdapter` is deterministic and safe; real adapters execute code on your machine.
- The `doctor` command reports installed tooling but does not sandbox it.
- File assertions (`file_exists`, `file_contains`) are confined to the workflow's
  working directory; `..`, absolute paths, and workspace escapes are rejected.
- MCP transport note: this release's real-MCP integration testing was performed
  against a local deterministic server over raw stdio JSON-RPC. The
  `MCPClient.connect_stdio` path uses the official MCP SDK `stdio_client`;
  on this Windows development environment the SDK's `ClientSession.initialize()`
  over `stdio_client` did not complete, so live stdio-based `MCPClient`
  verification is pending on Windows (it is expected to work on Linux/macOS).
  Streamable HTTP is implemented in `MCPClient` but not yet exercised by a live
  server test in this release.

Report security concerns through the process in `SECURITY.md`.
