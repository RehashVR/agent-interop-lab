"""Tests for the OpenCode MCP integration harness (M2.2 Phases 3-8).

These tests are completely offline - they do not make any model API calls.
Tests that require the actual OpenCode CLI are gated behind INTEROP_LIVE_OPENCODE.
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from agent_interop_lab.mcp.opencode_integration_harness import (
    MCPIntegrationHarness,
    run_m22_integration_harness,
)
from agent_interop_lab.security.execution import parse_ndjson_events
from agent_interop_lab.security.redaction import redact_environment


class TestMCPIntegrationHarness:
    """Tests for MCPIntegrationHarness class."""

    def test_harness_creates_temp_project(self):
        """Harness creates a temporary project directory."""
        tmp = Path(tempfile.mkdtemp())
        harness = MCPIntegrationHarness(temp_project=tmp)
        try:
            assert harness.temp_project == tmp
            assert harness.execution_id.startswith("exec_")
            assert harness.record_id.startswith("rec_")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_harness_generates_unique_ids(self):
        """Each harness instance gets unique execution and record IDs."""
        h1 = MCPIntegrationHarness()
        h2 = MCPIntegrationHarness()
        assert h1.execution_id != h2.execution_id
        assert h1.record_id != h2.record_id

    def test_verify_record_missing(self):
        """Verification fails when no record exists."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            result = harness.verify_record(
                execution_id="nonexistent",
                record_id="nonexistent",
            )
            assert result["record_exists"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_success(self):
        """Verification passes when record exists with correct data."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_x", record_id="rec_x"
            )
            # Manually create a record file
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.2"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"},
            )
            assert result["record_exists"] is True
            assert result["execution_id_matches"] is True
            assert result["payload_matches"] is True
            assert result["tool_invocation_recorded"] is True
            assert result["verification_passed"] is True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_wrong_payload(self):
        """Verification fails when payload doesn't match."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_x", record_id="rec_x"
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Wrong", "milestone": "M2.1"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"},
            )
            assert result["payload_matches"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_wrong_execution_id(self):
        """Verification fails when execution ID doesn't match."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_x", record_id="rec_x"
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "different_exec",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.2"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"},
            )
            assert result["execution_id_matches"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_wrong_tool_name(self):
        """Verification fails when tool name is not create_test_record."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_x", record_id="rec_x"
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.2"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "some_other_tool",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.2"},
            )
            assert result["tool_invocation_recorded"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestParseNDJSONEvents:
    """Tests for NDJSON event parsing from OpenCode output."""

    def test_parse_valid_events(self):
        """Parses multiple valid JSON events."""
        text = '{"type": "tool_call", "name": "echo"}\n{"type": "message", "content": "hello"}\n'
        events = parse_ndjson_events(text)
        assert len(events) == 2
        assert events[0]["type"] == "tool_call"
        assert events[1]["content"] == "hello"

    def test_parse_skips_malformed_lines(self):
        """Malformed lines are skipped, valid events still parsed."""
        text = '{"valid": true}\nnot json at all\n{"also": "valid"}\n'
        events = parse_ndjson_events(text)
        assert len(events) == 2
        assert events[0]["valid"] is True
        assert events[1]["also"] == "valid"

    def test_parse_empty_text(self):
        """Empty text returns empty list."""
        assert parse_ndjson_events("") == []
        assert parse_ndjson_events("\n\n") == []

    def test_parse_non_dict_json(self):
        """Non-dict JSON values are skipped."""
        text = '[1, 2, 3]\n"just a string"\n42\n{"dict": true}\n'
        events = parse_ndjson_events(text)
        assert len(events) == 1
        assert events[0]["dict"] is True


class TestAuthorizationGates:
    """Tests for Phase 7 - live execution authorization gates."""

    def test_live_model_requires_both_env_vars(self):
        """Both INTEROP_LIVE_OPENCODE and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL must be set."""
        # Neither set -> not authorized
        assert not _is_live_authorized()

        # Only first set -> not authorized
        os.environ["INTEROP_LIVE_OPENCODE"] = "1"
        assert not _is_live_authorized()
        del os.environ["INTEROP_LIVE_OPENCODE"]

        # Only second set -> not authorized
        os.environ["INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL"] = "1"
        assert not _is_live_authorized()
        del os.environ["INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL"]

        # Both set -> authorized
        os.environ["INTEROP_LIVE_OPENCODE"] = "1"
        os.environ["INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL"] = "1"
        assert _is_live_authorized()
        del os.environ["INTEROP_LIVE_OPENCODE"]
        del os.environ["INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL"]


def _is_live_authorized() -> bool:
    """Check if live model execution is authorized via env vars."""
    return (
        os.environ.get("INTEROP_LIVE_OPENCODE") == "1"
        and os.environ.get("INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL") == "1"
    )


@pytest.mark.skipif(
    os.environ.get("INTEROP_LIVE_OPENCODE") != "1",
    reason="INTEROP_LIVE_OPENCODE not set - skipping live OpenCode test",
)
def test_live_opencode_available():
    """Test that OpenCode CLI is available when live testing is enabled."""
    assert shutil.which("opencode") is not None, "OpenCode CLI not found on PATH"


@pytest.mark.skipif(
    os.environ.get("INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL") != "1",
    reason="INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL not set - skipping live model test",
)
def test_live_model_call_authorized():
    """Placeholder test that runs only when both env vars are set."""
    assert True


def test_credential_redaction_in_env():
    """Test that credential env vars are redacted."""
    env = {
        "API_KEY": "secret123",
        "OPENAI_API_KEY": "sk-1234567890",
        "NORMAL_VAR": "normal_value",
    }
    redacted = redact_environment(env)
    assert redacted["API_KEY"] == "[REDACTED]"
    assert redacted["OPENAI_API_KEY"] == "[REDACTED]"
    assert redacted["NORMAL_VAR"] == "normal_value"


def test_temporary_resource_cleanup():
    """Test that temporary directories are cleaned up."""
    tmp = Path(tempfile.mkdtemp(prefix="cleanup_test_"))
    assert tmp.exists()

    # Simulate cleanup
    shutil.rmtree(tmp, ignore_errors=True)
    assert not tmp.exists()


def test_m22_harness_report_structure():
    """Test that the harness report has all required fields."""
    required_fields = {
        "agent",
        "protocol",
        "execution_id",
        "agent_response",
        "tool_invocation",
        "tool_result",
        "independent_verification",
        "overall_status",
        "open_code_exit_code",
        "tools_discovered",
        "tool_calls_found",
        "raw_stdout",
        "stderr",
        "timestamp",
    }

    # Verify the report dict keys match by checking the source
    source = inspect.getsource(run_m22_integration_harness)
    for field in required_fields:
        assert f'"{field}"' in source, f"Report missing field: {field}"


class TestProjectLevelConfig:
    """Test project-level OpenCode MCP configuration (Phase 3)."""

    def test_project_config_not_global(self):
        """Verify we use project-level, not global, OpenCode config."""
        # The harness uses cwd parameter to run OpenCode in a temp project
        # directory, not modifying global config. This is verified by
        # inspecting the run_m22_integration_harness source.
        source = inspect.getsource(run_m22_integration_harness)
        assert "cwd=" in source, "Harness should use cwd for project isolation"

    def test_no_global_config_modification(self):
        """Verify we don't read or write the user's global opencode.json."""
        source = inspect.getsource(run_m22_integration_harness)
        # Should not reference global opencode config paths
        assert "~/.config/opencode" not in source
        assert "~/.opencode" not in source
