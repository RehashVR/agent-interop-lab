# CI Documentation

## Overview

Agent Interop Lab uses GitHub Actions for continuous integration. The CI pipeline runs on every push to `main`, every pull request targeting `main`, and can be triggered manually via `workflow_dispatch`.

## Workflow Triggers

| Trigger | Description |
|---------|-------------|
| `push` | Runs on pushes to the `main` branch |
| `pull_request` | Runs on pull requests targeting the `main` branch |
| `workflow_dispatch` | Manual trigger from the GitHub Actions tab |

## Command Injection Prevention

All subprocess execution in the project uses argument arrays (never `shell=True`), and MCP subprocess execution requires explicit authorization via `--allow-subprocess-servers`. This policy is enforced in CI as part of the normal test suite.

## Python Versions

The project supports Python 3.12 only, as specified by `requires-python = ">=3.12"` in `pyproject.toml`. CI tests on:

- Ubuntu latest
- Windows latest
- macOS latest

All three operating systems run Python 3.12.

## Dependency Installation

Dependencies are installed using `uv` with the locked lockfile:

```bash
uv sync --locked --all-groups
```

This installs both runtime and development dependencies from `uv.lock`, ensuring reproducible builds. The `dev` dependency group includes `pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, and `mypy`.

Dependency caching is handled automatically by `astral-sh/setup-uv`, which caches based on `uv.lock` content hashes.

## Quality Checks

The CI runs the following quality checks:

| Check | Command |
|-------|---------|
| Ruff lint | `uv run ruff check src/ tests/` |
| Ruff format check | `uv run ruff format --check src/ tests/` |
| MyPy strict | `uv run mypy src/ --strict` |

No exclusions are added to make these checks pass; all code must comply with the project's linting and typing standards.

## Test Execution

The full offline test suite runs on every CI job:

```bash
uv run pytest --cov=src/agent_interop_lab --cov-report=term --cov-report=xml
```

This runs all unit and integration tests without any live model API calls. The seven skipped tests are live integration tests that require explicit authorization flags (`INTEROP_LIVE_OPENCODE=1` and `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1`) and are never enabled in CI.

## Benchmark Smoke Test

The CI runs a deterministic benchmark smoke test using the Mock adapter:

```bash
uv run interop benchmark list
uv run interop benchmark run tests/integration/benchmarks/suites/mcp_reliability_v1.yaml --agent mock
uv run interop benchmark report mcp_reliability_v1 --format json --out .interop/benchmarks/mcp_reliability_v1-report.json
uv run interop benchmark report mcp_reliability_v1 --format markdown --out .interop/benchmarks/mcp_reliability_v1-report.md
uv run interop benchmark report mcp_reliability_v1 --format html --out .interop/benchmarks/mcp_reliability_v1-report.html
```

This validates:

1. Suite discovery and loading
2. Task validation
3. Mock benchmark execution (all 10 tasks pass)
4. Tool-selection scoring (1.0)
5. Argument-accuracy scoring (1.0)
6. MCP execution scoring (1.0)
7. Side-effect verification is unavailable (`null`) for Mock — not confused with genuine verification
8. JSON, Markdown, and HTML report generation

Mock results are deterministic and are never presented as live agent performance.

## Artifact Retention

The following artifacts are uploaded with a 7-day retention period:

- **JUnit test results** — `junit.xml`
- **Coverage XML** — `coverage.xml`
- **Benchmark reports** — `mcp_reliability_v1-report.json`, `.md`, `.html`

Artifacts are uploaded with `if: always()` so that failure evidence is preserved even when jobs fail.

## Live-Test Isolation

Normal CI never makes live model/API requests. The following authorization gates remain disabled:

- `INTEROP_LIVE_OPENCODE` — not set
- `INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL` — not set

The seven skipped live integration tests remain skipped in CI. No provider credentials or model secrets are provided to the CI environment.

A separate live-integration workflow may be created under `workflow_dispatch` only, requiring explicit user confirmation and running under a protected GitHub Environment. As of M5, no such workflow has been implemented; see `docs/ci.md` for the required setup if one is added in the future.

## Reproducing CI Locally

```bash
# Install dependencies
uv sync --locked --all-groups

# Run the full test suite
uv run pytest

# Run quality checks
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
uv run mypy src/ --strict

# Run the benchmark smoke test
uv run interop benchmark run tests/integration/benchmarks/suites/mcp_reliability_v1.yaml --agent mock
uv run interop benchmark report mcp_reliability_v1 --format json
```

## Artifact Retention

All CI artifacts are retained for 7 days. After that, they are automatically deleted by GitHub Actions.

## Security

- No API keys, provider credentials, or authorization headers are stored in CI
- No environment dumps or raw execution output is uploaded
- The `.interop/` directory (local-first results) is gitignored and never uploaded
- All subprocess execution uses argument arrays (never `shell=True`)
- MCP subprocess execution requires explicit `--allow-subprocess-servers` authorization