"""Tests for workflow parsing, validation, and schema."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from agent_interop_lab.core.exceptions import ValidationError, WorkflowError
from agent_interop_lab.core.workflow import SCHEMA_VERSION, load_workflow

VALID_WORKFLOW = """schema_version: 1
id: demo-workflow
name: Demo
description: A demo workflow.
agent:
  adapter: mock
task:
  prompt: "Execute the sample task."
timeout_seconds: 60
assertions:
  - type: output_contains
    value: "demo passed"
"""


def test_load_valid_workflow(tmp_path):
    p = tmp_path / "wf.yaml"
    p.write_text(VALID_WORKFLOW, encoding="utf-8")
    wf = load_workflow(p)
    assert wf.id == "demo-workflow"
    assert wf.name == "Demo"
    assert wf.schema_version == SCHEMA_VERSION
    assert wf.agent.adapter == "mock"
    assert wf.timeout_seconds == 60
    assert len(wf.assertions) == 1
    assert wf.assertions[0].type == "output_contains"


def test_missing_file():
    with pytest.raises(WorkflowError, match="not found"):
        load_workflow(Path("does/not/exist.yaml"))


def test_invalid_yaml(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("schema_version: [\n", encoding="utf-8")
    with pytest.raises(WorkflowError, match="Invalid YAML"):
        load_workflow(p)


def test_unknown_schema_version(tmp_path):
    p = tmp_path / "wf.yaml"
    p.write_text(
        "schema_version: 99\nid: x\nname: x\nagent:\n  adapter: mock\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="Unsupported schema_version"):
        load_workflow(p)


def test_unknown_adapter(tmp_path):
    p = tmp_path / "wf.yaml"
    p.write_text(
        "schema_version: 1\nid: x\nname: x\nagent:\n  adapter: nonexistent\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="Unknown adapter"):
        load_workflow(p)


def test_empty_id_rejected(tmp_path):
    p = tmp_path / "wf.yaml"
    p.write_text(
        "schema_version: 1\nid: ''\nname: x\nagent:\n  adapter: mock\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    with pytest.raises((ValidationError, PydanticValidationError)):
        load_workflow(p)


def test_unknown_assertion_type(tmp_path):
    p = tmp_path / "wf.yaml"
    p.write_text(
        "schema_version: 1\nid: x\nname: x\nagent:\n  adapter: mock\ntask:\n  prompt: hi\nassertions:\n  - type: not_a_real_type\n    value: hi\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="Unknown assertion type"):
        load_workflow(p)


def test_all_known_adapters_accepted(tmp_path):
    for adapter in ("mock", "opencode"):
        p = tmp_path / f"{adapter}.yaml"
        p.write_text(
            f"schema_version: 1\nid: x\nname: x\nagent:\n  adapter: {adapter}\ntask:\n  prompt: hi\n",
            encoding="utf-8",
        )
        wf = load_workflow(p)
        assert wf.agent.adapter == adapter
