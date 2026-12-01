# Contributing

Thank you for contributing to Agent Interop Lab!

## How to contribute

1. Fork the repository and create a feature branch from `main`.
2. Install the dev environment: `uv sync --extra dev`.
3. Make your change, following the existing code style and conventions.
4. Add or update tests under `tests/`.
5. Run `uv run ruff check`, `uv run ruff format --check`, and `uv run mypy src`.
6. Run the test suite: `uv run pytest`.
7. Open a pull request with a clear description of the change.

## Conventions

- Source under `src/agent_interop_lab/`.
- Use argument arrays for subprocesses (never shell strings).
- Redact credentials before logging or storage.
- Type annotations on all public functions.
- No hardcoded API keys or credentials.

## Reporting security issues

See `SECURITY.md`.
