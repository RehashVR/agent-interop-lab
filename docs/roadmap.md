# Roadmap

## Release 0.1.0 (this release — MVP)

- Core execution engine
- MockAdapter (deterministic, API-key-free)
- OpenCodeAdapter (drives `opencode run`)
- MCP client: STDIO + Streamable HTTP, inspection, tool discovery
- YAML workflow definitions with versioned schema
- Assertions: `output_contains`, `output_regex`, `file_exists`, `file_contains`, `json_value_equals`
- Benchmarking metrics (completion, duration, tool calls, tokens, cost when data exists, failure category)
- Local JSON storage under `.interop/runs/`
- Console, JSON, Markdown, HTML reports
- `interop` CLI: `doctor`, `validate`, `run`, `report`, `mcp inspect`
- Tests, linting, type checking, GitHub Actions CI

## Post-release (documented, not implemented)

- Additional adapters: Claude Code, Codex, Gemini CLI
- Additional protocols: A2A, OpenAPI, REST
- Advanced testing: prompt injection resistance, failure recovery, regression testing, multi-agent workflows, concurrency
- Domain packs: aerospace engineering, software development, finance, robotics, research, data science, healthcare
- Public platform: React/Next.js dashboard, public compatibility database, community benchmarks, version compatibility matrices
- Integrations: GitHub Actions, IDE workflows, CI/CD

No website or public platform will be built before a reliable testing engine and trustworthy execution data exist.
