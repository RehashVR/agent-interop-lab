# CLI Reference

`interop` is the command-line interface.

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
| `interop mcp inspect` | Inspect an MCP server (requires explicit authorization for subprocess servers) |

Every command provides meaningful help output and actionable error messages.

## Global options

Most commands accept `--format` (console/json/markdown/html) and `--out` to write a report file.
