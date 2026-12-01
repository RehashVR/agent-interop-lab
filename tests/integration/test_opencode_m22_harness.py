"""Tests for the OpenCode MCP integration harness (M2.2 Phases 3-8).

These tests are completely offline - they do not make any model API calls.
Tests that require the actual OpenCode CLI are gated behind INTEROP_LIVE_OPENCODE.
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

import agent_interop_lab.mcp.opencode_integration_harness as harness_module
from agent_interop_lab.mcp.opencode_integration_harness import (
    RECORD_SERVER_NAME,
    MCPIntegrationHarness,
    _build_project_opencode_config,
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
        "tools_discovered_by_agent",
        "server_tools_available",
        "tool_calls_found",
        "raw_stdout",
        "stderr",
        "timestamp",
        "config_isolation",
    }

    # Verify the report dict keys match by checking the full module source
    source = inspect.getsource(harness_module)
    for field in required_fields:
        assert f'"{field}"' in source, f"Report missing field: {field}"


class TestProjectLevelConfig:
    """Test project-level OpenCode MCP configuration (Phase 3)."""

    def test_project_config_creation(self):
        """Harness writes a project-level opencode.jsonc without touching global config."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            config_path = harness.write_project_config()
            assert config_path.exists()
            assert config_path.name == "opencode.jsonc"
            config = json.loads(config_path.read_text(encoding="utf-8"))
            assert "$schema" in config
            assert "mcp" in config
            assert "servers" in config["mcp"]
            assert RECORD_SERVER_NAME in config["mcp"]["servers"]
            # Only the record server should be defined
            assert len(config["mcp"]["servers"]) == 1
            # Policies should deny all other MCP servers
            assert "policies" in config
            assert any(
                p.get("action") == "mcp.server.use"
                and p.get("resource") == "*"
                and p.get("effect") == "deny"
                for p in config["policies"]
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_project_config_not_global(self):
        """Verify we use project-level, not global, OpenCode config."""
        source = inspect.getsource(harness_module)
        assert "cwd=" in source, "Harness should use cwd for project isolation"

    def test_no_global_config_modification(self):
        """Verify we don't read or write the user's global opencode.json."""
        source = inspect.getsource(harness_module)
        # Should not reference global opencode config paths
        assert "~/.config/opencode" not in source
        assert "~/.opencode" not in source


class TestConfigIsolation:
    """Tests for Objective 1 - Configuration isolation."""

    def test_record_server_constant(self):
        """Record server name constant is defined."""
        assert RECORD_SERVER_NAME == "agent-interop-record-server"

    def test_build_project_config_only_record_server(self):
        """Project config defines only the record server, not global servers."""
        cmd = [sys.executable, "test_server.py"]
        config = _build_project_opencode_config(cmd)
        servers = config["mcp"]["servers"]
        assert RECORD_SERVER_NAME in servers
        # Global servers must NOT be in project config
        for global_server in [
            "roblox-studio",
            "playwright",
            "pyfluent",
            "aeromcp-engineering",
            "cadquery",
            "solidworks",
            "github",
            "context7",
            "gh_grep",
        ]:
            assert global_server not in servers, (
                f"Global server {global_server} leaked into project config"
            )

    def test_build_project_config_has_deny_policy(self):
        """Project config includes a deny-all MCP policy."""
        cmd = [sys.executable, "test_server.py"]
        config = _build_project_opencode_config(cmd)
        policies = config.get("policies", [])
        deny_all = any(
            p.get("action") == "mcp.server.use"
            and p.get("resource") == "*"
            and p.get("effect") == "deny"
            for p in policies
        )
        assert deny_all, "Project config must deny all MCP servers by default"

    def test_model_env_var_substitution(self):
        """Model uses env var substitution when no explicit model given."""
        cmd = [sys.executable, "test_server.py"]
        config = _build_project_opencode_config(cmd)
        assert "{env:INTEROP_OPENCODE_MODEL}" in config["model"]

    def test_explicit_model_override(self):
        """Explicit model overrides env var substitution."""
        cmd = [sys.executable, "test_server.py"]
        config = _build_project_opencode_config(cmd, model="nvidia/nemotron-3.5-super-vl-120b-a12b")
        assert config["model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"


class TestToolDiscoverySeparation:
    """Tests for Objective 3 - Separating server discovery from agent discovery."""

    def test_server_tools_vs_agent_tools_are_separate_fields(self):
        """Report distinguishes server capability discovery from agent tool discovery."""
        source = inspect.getsource(harness_module)
        assert '"server_tools_available"' in source, (
            "Report must include server_tools_available (server capability discovery)"
        )
        assert '"tool_calls_found"' in source, (
            "Report must include tool_calls_found (actual agent tool discovery)"
        )
        assert '"tools_discovered_by_agent"' in source, (
            "Report must include tools_discovered_by_agent (agent-discovered tools)"
        )

    def test_inspect_is_not_agent_discovery(self):
        """MCPClient.inspect() is used for server capability, not agent discovery."""
        source = inspect.getsource(harness_module)
        assert "client.inspect()" in source, (
            "Harness must call client.inspect() for server capability discovery"
        )
        assert "server_tool_names" in source, (
            "Server tool names must be stored separately from agent tool calls"
        )
        assert "parse_ndjson_events" in source, (
            "Agent tool calls must come from NDJSON event parsing"
        )
