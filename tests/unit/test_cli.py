"""Tests for the CLI commands."""

from __future__ import annotations

import re

from typer.testing import CliRunner

from agent_interop_lab.cli import app

runner = CliRunner()


def test_version():
    from agent_interop_lab import __version__
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    clean = re.sub(r"\[[0-9;]*m", "", result.output)
    assert f"interop {__version__}" in clean


def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("doctor", "validate", "run", "report", "mcp"):
        assert cmd in result.output


def test_doctor():
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "interop version" in result.output
    assert "OpenCode installed" in result.output


def test_validate_valid(tmp_path):
    wf = tmp_path / "wf.yaml"
    wf.write_text(
        "schema_version: 1\nid: x\nname: X\nagent:\n  adapter: mock\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["validate", str(wf)])
    assert result.exit_code == 0
    assert "Workflow is valid" in result.output


def test_validate_invalid(tmp_path):
    wf = tmp_path / "wf.yaml"
    wf.write_text(
        "schema_version: 99\nid: x\nname: X\nagent:\n  adapter: noop\ntask:\n  prompt: hi\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["validate", str(wf)])
    assert result.exit_code == 1


def test_run_mock_workflow(tmp_path):
    wf = tmp_path / "wf.yaml"
    wf.write_text(
        "schema_version: 1\nid: cli-wf\nname: CLI Wf\nagent:\n  adapter: mock\ntask:\n  prompt: hi\nassertions:\n  - type: output_contains\n    value: interop demo passed\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["run", str(wf)])
    assert result.exit_code == 0
    assert "Run complete" in result.output
    assert "PASSED" in result.output


def test_report_latest_no_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["report", "latest"])
    assert result.exit_code == 0
    assert "No runs found" in result.output
