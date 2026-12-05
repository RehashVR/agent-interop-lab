"""Benchmark suite definitions for Agent Interop Lab.

Each suite is a YAML file defining versioned benchmark tasks with
deterministic expected outcomes. Suites are loaded by the benchmark
orchestrator and executed against registered adapters.

The schema intentionally mirrors the existing workflow schema
(src/agent_interop_lab/core/workflow.py) so that suite loading and
execution reuse the same validation and assertion infrastructure.

All task fixtures are synthetic: they are designed for offline, deterministic
testing and do not represent live agent behavior.
"""
