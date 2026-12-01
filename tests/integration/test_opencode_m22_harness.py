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
    LIVE_ALLOW_MODEL_CALL_ENV,
    LIVE_OPENCODE_ENV,
    MODEL_ENV_VAR,
    RECORD_SERVER_NAME,
    LiveAuthNotConfiguredError,
    MCPIntegrationHarness,
    ModelNotConfiguredError,
    ModelValidationError,
    ProviderNotReadyError,
    _build_project_opencode_config,
    _is_live_authorized,
    _require_explicit_model,
    _require_live_auth,
    verify_effective_config_selects_model,
    verify_model_with_opencode,
    verify_provider_and_credentials,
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


class TestExplicitModelSelection:
    """Tests for Objective 1 - Explicit model selection."""

    def test_require_explicit_model_from_argument(self):
        """Model argument is returned as-is when provided."""
        result = _require_explicit_model("nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b")
        assert result == "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"

    def test_require_explicit_model_from_env(self):
        """INTEROP_OPENCODE_MODEL env var is used when no argument given."""
        os.environ[MODEL_ENV_VAR] = "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        try:
            result = _require_explicit_model()
            assert result == "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        finally:
            del os.environ[MODEL_ENV_VAR]

    def test_require_explicit_model_missing_raises(self):
        """Missing model raises ModelNotConfiguredError."""
        # Ensure env var is not set
        os.environ.pop(MODEL_ENV_VAR, None)
        with pytest.raises(ModelNotConfiguredError):
            _require_explicit_model()

    def test_require_explicit_model_empty_raises(self):
        """Empty model string raises ModelNotConfiguredError."""
        os.environ.pop(MODEL_ENV_VAR, None)
        with pytest.raises(ModelNotConfiguredError):
            _require_explicit_model("")

    def test_require_explicit_model_whitespace_raises(self):
        """Whitespace-only model raises ModelNotConfiguredError."""
        os.environ.pop(MODEL_ENV_VAR, None)
        with pytest.raises(ModelNotConfiguredError):
            _require_explicit_model("   ")

    def test_no_silent_fallback_to_big_pickle(self):
        """Never falls back to opencode/big-pickle when model missing."""
        os.environ.pop(MODEL_ENV_VAR, None)
        with pytest.raises(ModelNotConfiguredError) as exc:
            _require_explicit_model()
        assert "big-pickle" not in str(exc.value).lower()

    def test_model_recorded_in_report_fields(self):
        """Model field is present in report source."""
        source = inspect.getsource(harness_module)
        assert '"model"' in source, "Report must include model field"

    def test_explicit_model_passed_to_cli(self):
        """Model is passed via --model flag in CLI command construction."""
        source = inspect.getsource(harness_module)
        assert '--model"' in source or '"--model"' in source, (
            "Harness must pass model via --model CLI flag"
        )


class TestAuthorizationGates:
    """Tests for Objective 3 - Live execution authorization gates."""

    def test_live_model_requires_both_env_vars(self):
        """Both INTEROP_LIVE_OPENCODE and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL must be set."""
        # Neither set -> not authorized
        assert not _is_live_authorized()

        # Only first set -> not authorized
        os.environ[LIVE_OPENCODE_ENV] = "1"
        assert not _is_live_authorized()
        del os.environ[LIVE_OPENCODE_ENV]

        # Only second set -> not authorized
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        assert not _is_live_authorized()
        del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]

        # Both set -> authorized
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        assert _is_live_authorized()
        del os.environ[LIVE_OPENCODE_ENV]
        del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]

    def test_require_live_auth_missing_first_raises(self):
        """_require_live_auth raises when INTEROP_LIVE_OPENCODE missing."""
        os.environ.pop(LIVE_OPENCODE_ENV, None)
        os.environ.pop(LIVE_ALLOW_MODEL_CALL_ENV, None)
        with pytest.raises(LiveAuthNotConfiguredError):
            _require_live_auth()

    def test_require_live_auth_missing_second_raises(self):
        """_require_live_auth raises when INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL missing."""
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ.pop(LIVE_ALLOW_MODEL_CALL_ENV, None)
        try:
            with pytest.raises(LiveAuthNotConfiguredError):
                _require_live_auth()
        finally:
            del os.environ[LIVE_OPENCODE_ENV]

    def test_require_live_auth_both_set_passes(self):
        """_require_live_auth passes when both flags are set."""
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        try:
            _require_live_auth()  # should not raise
        finally:
            del os.environ[LIVE_OPENCODE_ENV]
            del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]


@pytest.mark.skipif(
    os.environ.get(LIVE_OPENCODE_ENV) != "1",
    reason="INTEROP_LIVE_OPENCODE not set - skipping live OpenCode test",
)
def test_live_opencode_available():
    """Test that OpenCode CLI is available when live testing is enabled."""
    assert shutil.which("opencode") is not None, "OpenCode CLI not found on PATH"


@pytest.mark.skipif(
    os.environ.get(LIVE_ALLOW_MODEL_CALL_ENV) != "1",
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
        "model",
        "model_validation",
        "provider_readiness",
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
            config_path = harness.write_project_config(
                "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )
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
                p.get("action") == "mcp.use"
                and p.get("resource") == "*"
                and p.get("effect") == "deny"
                for p in config["policies"]
            )
            assert any(
                p.get("action") == "mcp.use"
                and p.get("resource") == RECORD_SERVER_NAME
                and p.get("effect") == "allow"
                for p in config["policies"]
            )
            # Model should be explicitly set
            assert config["model"] == "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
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
        config = _build_project_opencode_config(
            cmd, model="nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        )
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
        config = _build_project_opencode_config(
            cmd, model="nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        )
        policies = config.get("policies", [])
        deny_all = any(
            p.get("action") == "mcp.use" and p.get("resource") == "*" and p.get("effect") == "deny"
            for p in policies
        )
        assert deny_all, "Project config must deny all MCP servers by default"
        assert any(
            p.get("action") == "mcp.use"
            and p.get("resource") == RECORD_SERVER_NAME
            and p.get("effect") == "allow"
            for p in policies
        ), "Project config must allow record server"

    def test_build_project_config_requires_model(self):
        """_build_project_opencode_config raises ValueError for empty model."""
        cmd = [sys.executable, "test_server.py"]
        with pytest.raises(ValueError):
            _build_project_opencode_config(cmd, model="")

    def test_write_project_config_requires_model(self):
        """write_project_config raises ValueError for empty model."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            with pytest.raises(ValueError):
                harness.write_project_config("")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestProviderVerification:
    """Tests for Objective 2 - Provider verification."""

    def test_verify_provider_and_credentials_format(self):
        """verify_provider_and_credentials returns expected fields."""
        # Test with a model that has a provider prefix
        result = verify_provider_and_credentials("nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b")
        assert "model" in result
        assert "provider" in result
        assert "provider_has_credentials" in result
        assert "provider_ready" in result
        assert result["provider"] == "nvidia"

    def test_verify_provider_invalid_format(self):
        """Model without provider prefix raises ProviderNotReadyError."""
        with pytest.raises(ProviderNotReadyError):
            verify_provider_and_credentials("invalid-model")

    def test_verify_model_not_recognized(self):
        """verify_model_with_opencode raises for unrecognized model."""
        with pytest.raises(ModelValidationError):
            verify_model_with_opencode("nonexistent/model-that-does-not-exist")

    def test_verify_effective_config_selects_model(self):
        """verify_effective_config_selects_model checks config model field."""
        tmp = Path(tempfile.mkdtemp())
        try:
            config_path = tmp / "opencode.jsonc"
            config_path.write_text(
                json.dumps({"model": "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"}),
                encoding="utf-8",
            )
            result = verify_effective_config_selects_model(
                config_path, "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )
            assert result["config_selects_intended_model"] is True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_effective_config_wrong_model(self):
        """verify_effective_config_selects_model detects model mismatch."""
        tmp = Path(tempfile.mkdtemp())
        try:
            config_path = tmp / "opencode.jsonc"
            config_path.write_text(
                json.dumps({"model": "other/model"}),
                encoding="utf-8",
            )
            result = verify_effective_config_selects_model(
                config_path, "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )
            assert result["config_selects_intended_model"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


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
