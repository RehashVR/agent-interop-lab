# Workflow Format

Workflows are YAML files validated against a versioned schema.

## Example

```yaml
schema_version: 1
id: demo-workflow
name: Agent Interoperability Demo
description: Demonstrates a reproducible agent workflow.
agent:
  adapter: mock
task:
  prompt: "Execute the sample task and return the expected result."
timeout_seconds: 60
assertions:
  - type: output_contains
    value: "interop demo passed"
```

## Schema

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `schema_version` | int | Yes | Workflow schema version (currently `1`) |
| `id` | string | Yes | Stable workflow identifier |
| `name` | string | Yes | Human-readable workflow name |
| `description` | string | No | Workflow description |
| `agent.adapter` | string | Yes | Adapter to use (`mock`, `opencode`) |
| `task.prompt` | string | Yes | Prompt to send to the agent |
| `timeout_seconds` | int | No | Execution timeout in seconds (default 60) |
| `assertions` | list | No | Assertion list (default empty) |

## Assertions

| Type | Meaning |
|------|---------|
| `output_contains` | Agent output must contain `value` |
| `output_regex` | Agent output must match regex `value` |
| `file_exists` | A file at path `value` must exist |
| `file_contains` | A file at path `value` must contain `value` (see note) |
| `json_value_equals` | Parsed agent output (JSON) must have key equal to `value` |

Assertions independently determine whether the expected outcome was achieved.
An agent's claim of success is never treated as sufficient proof.

## Validation

Every workflow is validated before execution. Validation errors include field
information wherever practical. Unknown `schema_version` or unknown adapter
names are rejected.
