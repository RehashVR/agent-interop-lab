"""Tests for HTML report generation."""

from __future__ import annotations

from agent_interop_lab.core.results import RunResult
from agent_interop_lab.reporting.html import render


def test_html_report_contains_key_fields():
    result = RunResult(
        workflow_id="wf",
        workflow_name="My Workflow",
        adapter="mock",
        interop_version="0.1.0",
        python_version="3.12.0",
        timeout_seconds=60,
    )
    html = render(result)
    assert "<!DOCTYPE html>" in html
    assert "My Workflow" in html
    assert "wf" in html
    assert "PASSED" in html
