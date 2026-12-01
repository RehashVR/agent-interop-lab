# Quickstart

## Install

```powershell
# Clone / create the repo, then:
uv sync --extra dev
```

This installs the package and dev dependencies into `.venv`.

## Verify the CLI

```powershell
uv run interop --help
uv run interop --version
uv run interop doctor
```

## Run the demo workflow

```powershell
uv run interop run examples/workflows/mock-demo.yaml
uv run interop report latest
```

## Generate an HTML report

```powershell
uv run interop report latest --format html --out report.html
```

See `docs/workflow-format.md` for the full workflow schema and `docs/adapters.md`
for adapter details once available.

## M2.2 Real Agent Interoperability

The M2.2 harness enables real agent-to-MCP interoperability testing. It runs
offline by default — no model calls are made unless both authorization flags
are set:

```powershell
# Offline (default) — verifies harness structure, no model calls
uv run pytest tests/integration/test_opencode_m22_harness.py

# Live model execution — requires both flags and a configured model
$env:INTEROP_LIVE_OPENCODE="1"
$env:INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL="1"
$env:INTEROP_OPENCODE_MODEL="your-model"  # optional
uv run pytest tests/integration/test_opencode_live.py
```

The harness:
1. Creates a temporary project directory.
2. Spawns the MCP record test server.
3. Starts the real OpenCode CLI with a task requiring MCP tool use.
4. Independently verifies the persistent side effect.

Reports are stored locally under `.interop/runs/` and never uploaded.
