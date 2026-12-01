"""End-to-end test: run the mock demo workflow and verify the stored result."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from typer.testing import CliRunner

from agent_interop_lab.cli import app

runner = CliRunner()


def test_e2e_mock_demo(tmp_path):
    os.chdir(tmp_path)
    repo = Path(__file__).resolve().parents[2]
    shutil.copy(repo / "examples" / "workflows" / "mock-demo.yaml", tmp_path / "mock-demo.yaml")

    result = runner.invoke(app, ["run", "mock-demo.yaml"])
    assert result.exit_code == 0, result.output
    assert "PASSED" in result.output

    runs = tmp_path / ".interop" / "runs"
    files = list(runs.glob("*.json"))
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["workflow_id"] == "mock-demo"
    assert data["adapter"] == "mock"
    assert data["assertions"][0]["passed"] is True
    assert data["prompt"] is None  # raw prompt not stored by default
