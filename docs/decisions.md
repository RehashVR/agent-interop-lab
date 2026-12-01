# Decision Log

## 2026-12-01 — Project stack

**Decision:** Python 3.12+, uv, Typer, Pydantic, PyYAML, official MCP Python SDK, Rich, Jinja2, Pytest, Ruff, MyPy.

**Why:** Matches the project's technology-stock preferences; minimal dependencies; strong typing; good Windows/macOS/Linux support.

**Alternatives considered:** FastAPI/Click (rejected: Typer is simpler for a CLI); Django/Flask (rejected: not a web project); SQLAlchemy/SQLite (rejected: local-first JSON storage is sufficient for MVP).

## 2026-12-01 — Local-first storage

**Decision:** Store results as JSON files under `.interop/runs/` with unique run IDs. No database server, no automatic upload.

**Why:** Satisfies the "local-first" requirement and avoids exposing execution data. Credentials and raw prompts are not stored by default.

## 2026-12-01 — Adapter interface

**Decision:** Async `Adapter` interface with `run(prompt, timeout_seconds) -> AdapterResult` and `is_available()`. MockAdapter and OpenCodeAdapter implement it.

**Why:** Keeps the engine provider-independent; new adapters (Claude Code, Codex, Gemini CLI) can be added without touching the engine.

## 2026-12-01 — OpenCode CLI invocation

**Decision:** Use argument arrays (`["opencode", "run", "--format", "json", "--prompt", ...]`), never `shell=True`. Use `opencode run --format json` for structured output. Never modify global OpenCode config.

**Why:** Safe subprocess execution; structured output enables reliable parsing; `--format json` is the documented OpenCode interface.

## 2026-12-01 — MCP authorization

**Decision:** Local subprocess-based MCP servers require explicit `--allow-subprocess-servers`; they are never started automatically.

**Why:** Security requirement — never execute untrusted local server commands automatically.

## 2026-12-01 — Assertion `file_contains` semantics

**Decision:** `file_contains` treats `value` as both the file path and the substring to find within that file (per the workflow spec: "a file at path `value` must contain `value`").

**Why:** Follows the spec literally with the single `value` field available in the assertion schema.

## 2026-12-01 — Dependency version pinning

**Decision:** Pin `click>=8.0,<8.2` because typer 0.12.5 is incompatible with click 8.2+ (`make_metavar(ctx)` signature change).

**Why:** typer 0.12.5's `rich_utils` calls `param.make_metavar()` without `ctx`, which click 8.2+ requires.

## 2026-12-01 — Scope for 0.1.0

**Decision:** Do not implement a frontend, database, cloud platform, A2A/REST adapters, Claude Code/Codex/Gemini adapters, or public compatibility database in 0.1.0.

**Why:** Per the roadmap, the website and public platform come after a reliable testing engine and trustworthy execution data exist.
