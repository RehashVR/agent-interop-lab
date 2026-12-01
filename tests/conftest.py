"""Shared pytest fixtures for Agent Interop Lab tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_interop_lab.core.workflow import Workflow


@pytest.fixture
def sample_workflow() -> Workflow:
    return Workflow(
        id="test-wf",
        name="Test Workflow",
        agent={"adapter": "mock"},
        task={"prompt": "hello"},
        timeout_seconds=30,
        assertions=[
            {"type": "output_contains", "value": "hello"},
        ],
    )


@pytest.fixture
def tmp_workflow(tmp_path: Path) -> Path:
    p = tmp_path / "wf.yaml"
    p.write_text(
        "schema_version: 1\nid: tmp-wf\nname: Tmp\nagent:\n  adapter: mock\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    return p
