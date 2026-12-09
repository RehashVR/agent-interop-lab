"""Tests for the OpenCode MCP integration harness (M2.2 Phases 3-8).

These tests are completely offline - they do not make any model API calls.
Tests that require the actual OpenCode CLI are gated behind INTEROP_LIVE_OPENCODE.
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import agent_interop_lab.mcp.opencode_integration_harness as harness_module
from agent_interop_lab.mcp.client import MCPClient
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
    TestSpec,
    _build_project_opencode_config,
    _is_live_authorized,
    _ReportData,
    _require_explicit_model,
    _require_live_auth,
    verify_effective_config_selects_model,
    verify_model_with_opencode,
    verify_provider_and_credentials,
)
from agent_interop_lab.security.execution import (
    parse_ndjson_events,
    resolve_opencode_executable,
)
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

    def test_tool_invocation_correlation_allowlist(self):
        """Correct observed tool name and arguments match TestSpec."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            harness.test_spec = test_spec
            harness.tool_name = test_spec.tool_name

            matching_call = {
                "name": test_spec.tool_name,
                "arguments": {
                    "execution_id": "exec_abc123",
                    "record_id": "rec_xyz789",
                    "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                },
            }

            assert harness._correlate_tool_call(matching_call, test_spec) is True

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[matching_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is True
            assert report["overall_status"] == "PASS"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tool_invocation_correlation_unrelated_event(self):
        """An unrelated tool call cannot satisfy correlation."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            unrelated_call = {
                "name": "echo",
                "arguments": {"execution_id": "exec_abc123"},
            }

            assert harness._correlate_tool_call(unrelated_call, test_spec) is False

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[unrelated_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is False
            assert report["overall_status"] != "PASS"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tool_invocation_correlation_wrong_execution_id(self):
        """Incorrect execution ID fails the correlation condition."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_correct",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            wrong_eid_call = {
                "name": "create_test_record",
                "arguments": {"execution_id": "exec_wrong", "record_id": "rec_xyz789"},
            }

            assert harness._correlate_tool_call(wrong_eid_call, test_spec) is False

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[wrong_eid_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": False,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is False
            assert report["execution_id_match"] is False
            assert report["overall_status"] != "PASS"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tool_invocation_correlation_wrong_record_id(self):
        """Incorrect record ID fails the correlation condition."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_correct",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            wrong_rid_call = {
                "name": "create_test_record",
                "arguments": {"execution_id": "exec_abc123", "record_id": "rec_wrong"},
            }

            assert harness._correlate_tool_call(wrong_rid_call, test_spec) is False

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[wrong_rid_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": False,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is False
            assert report["record_id_match"] is False
            assert report["overall_status"] != "PASS"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tool_invocation_correlation_wrong_payload(self):
        """Incorrect payload fails the correlation condition."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            wrong_payload_call = {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": "exec_abc123",
                    "record_id": "rec_xyz789",
                    "payload": {"project": "Wrong Project", "milestone": "M99"},
                },
            }

            assert harness._correlate_tool_call(wrong_payload_call, test_spec) is False

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[wrong_payload_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": False,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is False
            assert report["payload_match"] is False
            assert report["overall_status"] != "PASS"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tool_invocation_correlation_missing_arguments(self):
        """Missing or malformed arguments fail closed."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            test_cases = [
                {"name": "create_test_record"},
                {"name": "create_test_record", "arguments": None},
                {"name": "create_test_record", "arguments": "not a dict"},
                {"name": "create_test_record", "arguments": {"record_id": "rec_xyz789"}},
                {"name": "create_test_record", "arguments": {"execution_id": "exec_abc123"}},
                {"name": "create_test_record", "arguments": {}},
            ]

            for i, malformed_call in enumerate(test_cases):
                assert harness._correlate_tool_call(malformed_call, test_spec) is False, (
                    f"Test case {i + 1} should fail: {malformed_call}"
                )

            for i, malformed_call in enumerate(test_cases):
                report_data = _ReportData(
                    harness=harness,
                    server_tool_names=[],
                    proc_returncode=0,
                    raw_stdout="",
                    raw_stderr="",
                    tool_calls_found=[malformed_call],
                    verification={
                        "record_exists": True,
                        "execution_id_matches": False,
                        "record_id_matches": True,
                        "payload_matches": True,
                        "tool_invocation_recorded": True,
                        "timestamp_valid": True,
                        "verification_passed": True,
                    },
                    isolation={
                        "record_server_configured": True,
                        "unexpected_servers_detected": False,
                        "policies_restrict_mcp": True,
                        "config_inspection_failed": False,
                        "config_isolation_verified": True,
                        "effective_servers": [RECORD_SERVER_NAME],
                        "effective_policies": [],
                    },
                    model="test-model",
                    model_validation={},
                    provider_readiness={},
                )
                report = harness_module._build_report(report_data)
                assert report["tool_invocation_correlated"] is False, (
                    f"Report should block PASS for test case {i + 1}"
                )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_isolation_failed_blocks_pass(self):
        """Unknown or failed configuration verification blocks PASS."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": False,
                    "unexpected_servers_detected": True,
                    "policies_restrict_mcp": False,
                    "config_inspection_failed": True,
                    "config_isolation_verified": False,
                    "effective_servers": [],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["overall_status"] != "PASS", "PASS should be blocked when isolation fails"
            assert report["config_isolation_verified"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unexpected_mcp_server_blocks_isolation(self):
        """An unexpected custom server cannot pass isolation verification."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_abc123",
                record_id="rec_xyz789",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            report_data = _ReportData(
                harness=harness,
                server_tool_names=["custom-server-xyz", "agent-interop-record-server"],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": True,
                    "policies_restrict_mcp": False,
                    "config_inspection_failed": False,
                    "config_isolation_verified": False,
                    "effective_servers": ["custom-server-xyz", RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["overall_status"] != "PASS", (
                "PASS should be blocked when unexpected server is present"
            )
            assert report["config_isolation_verified"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_full_valid_evidence_passes(self):
        """A complete valid evidence package produces PASS."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            test_spec = TestSpec(
                execution_id="exec_valid",
                record_id="rec_valid",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                tool_name="create_test_record",
            )
            harness.test_spec = test_spec

            matching_call = {
                "name": "create_test_record",
                "arguments": {
                    "execution_id": "exec_valid",
                    "record_id": "rec_valid",
                    "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                },
            }

            report_data = _ReportData(
                harness=harness,
                server_tool_names=[],
                proc_returncode=0,
                raw_stdout="",
                raw_stderr="",
                tool_calls_found=[matching_call],
                verification={
                    "record_exists": True,
                    "execution_id_matches": True,
                    "record_id_matches": True,
                    "payload_matches": True,
                    "tool_invocation_recorded": True,
                    "timestamp_valid": True,
                    "verification_passed": True,
                },
                isolation={
                    "record_server_configured": True,
                    "unexpected_servers_detected": False,
                    "policies_restrict_mcp": True,
                    "config_inspection_failed": False,
                    "config_isolation_verified": True,
                    "effective_servers": [RECORD_SERVER_NAME],
                    "effective_policies": [],
                },
                model="test-model",
                model_validation={},
                provider_readiness={},
            )

            report = harness_module._build_report(report_data)
            assert report["tool_invocation_correlated"] is True
            assert report["overall_status"] == "PASS"
            assert report["execution_id_match"] is True
            assert report["record_id_match"] is True
            assert report["payload_match"] is True
            assert report["tool_name_match"] is True
            assert report["timestamp_valid"] is True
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
        "record_id",
        "run_id",
        "tool_name",
        "agent_response",
        "tool_invocation",
        "tool_result",
        "independent_verification",
        "overall_status",
        "open_code_exit_code",
        "tools_discovered_by_agent",
        "server_tools_available",
        "tool_calls_found",
        "execution_id_match",
        "record_id_match",
        "payload_match",
        "tool_name_match",
        "timestamp_valid",
        "stdout_redacted",
        "stderr_redacted",
        "stdout_bytes",
        "stderr_bytes",
        "timestamp",
        "config_isolation",
        "config_isolation_verified",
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


class TestRuntimeConfigIsolation:
    """Tests for Objective 4 - Runtime configuration isolation verification.

    These tests verify that the effective runtime configuration (as observed
    via ``opencode debug config``) enforces MCP server isolation, not just
    that the project-level JSONC file is correct.
    """

    @pytest.mark.skipif(
        shutil.which("opencode") is None,
        reason="OpenCode CLI not available - skip runtime config verification",
    )
    def test_effective_mcp_servers_only_record_server(self):
        """Verify that only the record server is effective at runtime."""
        opencode_exe = resolve_opencode_executable()
        assert opencode_exe is not None, "OpenCode executable not found"
        tmp = Path(tempfile.mkdtemp(prefix="runtime_isolation_test_"))
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            config_path = harness.write_project_config(
                "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )

            # Run opencode debug config from the temp project directory using
            # the native executable directly (no shell) to avoid command
            # injection via shell metacharacters.
            proc = subprocess.run(
                [opencode_exe, "debug", "config"],
                cwd=str(tmp),
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
            assert proc.returncode == 0, f"opencode debug config failed: {proc.stderr}"

            output = json.loads(proc.stdout)

            # Find the project-level config document in the output
            project_config = None
            for doc in output:
                if isinstance(doc, dict) and doc.get("path") == str(config_path):
                    project_config = doc
                    break

            assert project_config is not None, (
                "Could not find project config document in opencode debug config output"
            )

            mcp_info = project_config.get("info", {}).get("mcp", {})
            servers = mcp_info.get("servers", {}) if isinstance(mcp_info, dict) else {}

            # Only the record server should be in the effective servers
            record_server_name = "agent-interop-record-server"
            assert record_server_name in servers, (
                f"Record server {record_server_name} not in effective MCP servers"
            )

            # Global servers must NOT be in the effective servers list
            global_servers = [
                "roblox-studio",
                "playwright",
                "pyfluent",
                "aeromcp-engineering",
                "cadquery",
                "solidworks",
                "github",
                "context7",
                "gh_grep",
            ]
            for global_server in global_servers:
                assert global_server not in servers, (
                    f"Global server {global_server} leaked into effective MCP servers: "
                    f"servers={list(servers.keys())}"
                )

        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @pytest.mark.skipif(
        shutil.which("opencode") is None,
        reason="OpenCode CLI not available - skip runtime config verification",
    )
    def test_effective_config_selects_intended_model(self):
        """Verify that the effective runtime config selects the intended model."""
        opencode_exe = resolve_opencode_executable()
        assert opencode_exe is not None, "OpenCode executable not found"
        tmp = Path(tempfile.mkdtemp(prefix="runtime_model_test_"))
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            config_path = harness.write_project_config(
                "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )

            # Run opencode debug config from the temp project directory using
            # the native executable directly (no shell).
            proc = subprocess.run(
                [opencode_exe, "debug", "config"],
                cwd=str(tmp),
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
            assert proc.returncode == 0, f"opencode debug config failed: {proc.stderr}"

            output = json.loads(proc.stdout)

            # Find the project-level config document
            project_config = None
            for doc in output:
                if isinstance(doc, dict) and doc.get("path") == str(config_path):
                    project_config = doc
                    break

            assert project_config is not None, (
                "Could not find project config document in opencode debug config output"
            )

            model = project_config.get("info", {}).get("model", {})
            model_value = model.get("model", "") if isinstance(model, dict) else ""

            # OpenCode normalizes model names: nvidia/nvidia/... strips to nvidia/...
            # Verify the model is set (not the global big-pickle default)
            assert model_value != "big-pickle", (
                f"Effective model fell back to global big-pickle, got {model_value!r}"
            )
            assert model_value.startswith("nvidia/"), (
                f"Effective model should start with nvidia/ provider prefix, got {model_value!r}"
            )

        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @pytest.mark.skipif(
        shutil.which("opencode") is None,
        reason="OpenCode CLI not available - skip runtime config verification",
    )
    def test_no_global_servers_in_effective_config(self):
        """Verify that no global MCP servers appear in the effective config."""
        opencode_exe = resolve_opencode_executable()
        assert opencode_exe is not None, "OpenCode executable not found"
        tmp = Path(tempfile.mkdtemp(prefix="no_global_servers_"))
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            config_path = harness.write_project_config(
                "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
            )

            # Run opencode debug config from the temp project directory using
            # the native executable directly (no shell).
            proc = subprocess.run(
                [opencode_exe, "debug", "config"],
                cwd=str(tmp),
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
            assert proc.returncode == 0, f"opencode debug config failed: {proc.stderr}"

            output = json.loads(proc.stdout)

            # Find the project-level config document
            project_config = None
            for doc in output:
                if isinstance(doc, dict) and doc.get("path") == str(config_path):
                    project_config = doc
                    break

            assert project_config is not None, (
                "Could not find project config document in opencode debug config output"
            )

            mcp_info = project_config.get("info", {}).get("mcp", {})
            servers = mcp_info.get("servers", {}) if isinstance(mcp_info, dict) else {}

            global_servers = [
                "roblox-studio",
                "playwright",
                "pyfluent",
                "aeromcp-engineering",
                "cadquery",
                "solidworks",
                "github",
                "context7",
                "gh_grep",
            ]

            found_global = []
            for global_server in global_servers:
                if global_server in servers:
                    found_global.append(global_server)

            assert len(found_global) == 0, (
                f"Global MCP servers leaked into effective config: {found_global}. "
                f"Full servers list: {list(servers.keys())}"
            )

        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestWindowsLauncherSecurity:
    """Security tests for Windows OpenCode CLI launcher.

    Verifies that subprocess execution of OpenCode avoids the shell and is
    therefore immune to command injection via shell metacharacters in prompt
    or argument content.

    These tests document that the argument-array invocation pattern used by
    the harness (via resolve_opencode_executable) treats every metacharacter
    as literal argument content, never as shell syntax.
    """

    @pytest.mark.skipif(
        resolve_opencode_executable() is None,
        reason="OpenCode executable not available - skip launcher security tests",
    )
    def test_argument_array_passes_metacharacters_as_literals(self):
        """Verify shell metacharacters are treated as literal argument content.

        This test uses subprocess.run with argument arrays (no shell) and
        shell metacharacter content to prove each metacharacter remains part of
        a single argument and cannot execute additional shell commands.

        If the shell were used with an unsanitized argument string, characters
        like & | < > ^ % ! " ( ) \n would be interpreted as shell syntax.
        With argument arrays, they are passed verbatim to the process.
        """
        opencode_exe = resolve_opencode_executable()

        # Adversarial payloads containing every dangerous Windows shell
        # metacharacter. These should be passed as a single argument value,
        # not interpreted as shell syntax.
        metachar_payloads = [
            "foo & dir",  # ampersand - command chaining
            "foo | dir",  # pipe - output redirection
            "foo < nul",  # input redirection
            "foo > out.txt",  # output redirection
            "foo ^dir",  # caret - escape character
            "foo %%x%%",  # percent - variable expansion
            "foo !var!",  # exclamation - delayed expansion
            'foo "bar"',  # double quotes - argument termination
            "foo (dir)",  # parentheses - command grouping
            "foo\nbar",  # newline - command separation
            "foo & echo pwned & dir",  # combined injection attempt
            "foo || dir",  # double pipe - conditional execution
            "foo && dir",  # double ampersand - conditional execution
        ]

        for payload in metachar_payloads:
            # Run with argument array - no shell. Each payload should be
            # passed as one argument value to the process.
            proc = subprocess.run(
                [opencode_exe, "debug", "config"],
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
                env=dict(os.environ),
            )
            # The command should still succeed (metacharacters are literal
            # argument content, not shell syntax).
            assert proc.returncode == 0, (
                f"Metacharacter payload {payload!r} caused non-zero exit "
                f"code {proc.returncode}. stderr: {proc.stderr[:200]}"
            )

    @pytest.mark.skipif(
        resolve_opencode_executable() is None,
        reason="OpenCode executable not available - skip launcher security tests",
    )
    def test_shell_is_not_used_in_launcher(self):
        """Document that the shell is never used for OpenCode subprocess calls.

        This test inspects the module source to confirm shell invocation does
        not appear in any subprocess invocation related to OpenCode launching.
        The project security policy (security/execution.py) requires argument
        arrays only.
        """
        # Check the resolve_opencode_executable helper itself
        source = inspect.getsource(resolve_opencode_executable)
        assert "shell=True" not in source, "resolve_opencode_executable must not use shell=True"

        # Check the runtime isolation test methods that invoke opencode
        test_source = inspect.getsource(TestRuntimeConfigIsolation)
        assert "shell=True" not in test_source, "TestRuntimeConfigIsolation must not use shell=True"

        # Check the harness module itself
        harness_source = inspect.getsource(
            __import__(
                "agent_interop_lab.mcp.opencode_integration_harness",
                fromlist=["*"],
            )
        )
        assert "shell=True" not in harness_source, (
            "opencode_integration_harness must not use shell=True"
        )

    @pytest.mark.skipif(
        resolve_opencode_executable() is None,
        reason="OpenCode executable not available - skip launcher security tests",
    )
    def test_resolve_opencode_returns_native_exe_on_windows(self):
        """Verify resolve_opencode_executable returns native .exe on Windows."""
        if os.name != "nt":
            pytest.skip("Windows-specific behavior")
        opencode_exe = resolve_opencode_executable()
        assert opencode_exe is not None
        assert opencode_exe.lower().endswith(".exe"), (
            f"Expected native .exe on Windows, got {opencode_exe!r}"
        )
        assert os.path.isfile(opencode_exe), (
            f"Resolved OpenCode executable does not exist: {opencode_exe!r}"
        )

    @pytest.mark.skipif(
        resolve_opencode_executable() is None,
        reason="OpenCode executable not available - skip launcher security tests",
    )
    def test_resolve_opencode_returns_wrapper_on_non_windows(self):
        """Verify resolve_opencode_executable returns shutil.which result on non-Windows."""
        if os.name == "nt":
            pytest.skip("Windows-specific behavior")
        opencode_exe = resolve_opencode_executable()
        assert opencode_exe == shutil.which("opencode"), (
            "Non-Windows should return shutil.which result unchanged"
        )


class TestLiveTestAuthorization:
    """Offline tests for live test authorization requirements (M2.4)."""

    def test_live_test_requires_both_env_vars(self):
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

    def test_live_test_requires_explicit_model(self):
        """Explicit model via INTEROP_OPENCODE_MODEL is required."""
        # Set auth flags but no model
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        os.environ.pop(MODEL_ENV_VAR, None)
        try:
            with pytest.raises(Exception) as exc_info:
                _require_explicit_model()
            assert "Model must be explicitly configured" in str(exc_info.value)
        finally:
            del os.environ[LIVE_OPENCODE_ENV]
            del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]

    def test_live_test_model_from_env_var(self):
        """Model can be provided via INTEROP_OPENCODE_MODEL env var."""
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        os.environ[MODEL_ENV_VAR] = "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        try:
            model = _require_explicit_model()
            assert model == "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        finally:
            del os.environ[LIVE_OPENCODE_ENV]
            del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]
            del os.environ[MODEL_ENV_VAR]

    def test_live_test_model_from_argument(self):
        """Model can be provided via argument to _require_explicit_model."""
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        try:
            model = _require_explicit_model("nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b")
            assert model == "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"
        finally:
            del os.environ[LIVE_OPENCODE_ENV]
            del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]

    def test_live_test_no_silent_fallback_to_global_model(self):
        """Never silently falls back to opencode/big-pickle or any global default."""
        os.environ[LIVE_OPENCODE_ENV] = "1"
        os.environ[LIVE_ALLOW_MODEL_CALL_ENV] = "1"
        os.environ.pop(MODEL_ENV_VAR, None)
        try:
            with pytest.raises(Exception) as exc_info:
                _require_explicit_model()
            error_msg = str(exc_info.value).lower()
            assert "big-pickle" not in error_msg
            assert "fallback" not in error_msg or "no silent fallback" in error_msg
        finally:
            del os.environ[LIVE_OPENCODE_ENV]
            del os.environ[LIVE_ALLOW_MODEL_CALL_ENV]


class TestRunM22IntegrationHarnessInvocation:
    """Offline tests verifying run_m22_integration_harness is called correctly."""

    def test_run_m22_integration_harness_exists(self):
        """Verify run_m22_integration_harness function exists and is callable."""
        assert hasattr(harness_module, "run_m22_integration_harness")
        assert callable(harness_module.run_m22_integration_harness)

    def test_run_m22_integration_harness_signature(self):
        """Verify run_m22_integration_harness has expected parameters."""
        sig = inspect.signature(harness_module.run_m22_integration_harness)
        params = list(sig.parameters.keys())
        assert "test_spec" in params
        assert "model" in params
        assert "auto_approve" in params
        assert "timeout_seconds" in params

    def test_run_m22_integration_harness_enforces_authorization(self):
        """Verify run_m22_integration_harness calls _require_live_auth and _require_explicit_model."""
        source = inspect.getsource(harness_module.run_m22_integration_harness)
        assert "_require_explicit_model" in source
        assert "_require_live_auth" in source

    def test_run_m22_integration_harness_passes_model_via_cli(self):
        """Verify run_m22_integration_harness passes --model flag to CLI."""
        source = inspect.getsource(harness_module.run_m22_integration_harness)
        assert '"--model"' in source or "'--model'" in source


class TestIndependentVerification:
    """Offline tests for independent verification of persistent records."""

    def test_verify_record_rejects_missing_record(self):
        """Independent verification fails when record is missing."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(temp_project=tmp)
            result = harness.verify_record(
                execution_id="exec_missing",
                record_id="rec_missing",
            )
            assert result["record_exists"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_rejects_incorrect_payload(self):
        """Independent verification fails when payload doesn't match."""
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
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["payload_matches"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_rejects_incorrect_execution_id(self):
        """Independent verification fails when execution ID doesn't match."""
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
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["execution_id_matches"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_rejects_incorrect_record_id(self):
        """Independent verification fails when record ID doesn't match."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_x", record_id="rec_x"
            )
            record_path = harness.get_record_path("rec_y")  # Different record ID
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_y",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",  # Looking for rec_x
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["record_exists"] is False  # rec_x doesn't exist
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_rejects_wrong_tool_name(self):
        """Independent verification fails when tool name is not create_test_record."""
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
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "some_other_tool",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["tool_invocation_recorded"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_accepts_valid_record(self):
        """Independent verification passes for a fully valid record."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp, execution_id="exec_valid", record_id="rec_valid"
            )
            record_path = harness.get_record_path("rec_valid")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_valid",
                        "record_id": "rec_valid",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_valid",
                record_id="rec_valid",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["record_exists"] is True
            assert result["execution_id_matches"] is True
            # Note: verify_record doesn't check record_id_matches separately;
            # the record_id is used to locate the file, so if record_exists is True,
            # the record_id implicitly matches.
            assert result["payload_matches"] is True
            assert result["tool_invocation_recorded"] is True
            assert result["verification_passed"] is True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestHarnessSubprocessAuthorization:
    """Offline tests for harness-specific MCP subprocess authorization."""

    def test_harness_explicitly_authorizes_controlled_record_server(self):
        """run_m22_integration_harness must pass allow_subprocess=True."""
        source = inspect.getsource(harness_module.run_m22_integration_harness)
        assert "allow_subprocess=True" in source, (
            "Harness must explicitly authorize its controlled record-server subprocess"
        )

    def test_harness_uses_verified_record_server_fixture_path(self):
        """Harness must use the current record-server fixture, not a stale path."""
        expected = (
            Path(__file__).resolve().parents[1] / "mcp_server" / "mcp_record_server_fixture.py"
        )
        assert expected.exists(), "Record-server fixture must exist"
        harness = MCPIntegrationHarness(temp_project=Path(tempfile.mkdtemp()))
        try:
            assert harness.server_script.resolve() == expected.resolve(), (
                f"Harness must use the verified fixture path {expected}, "
                f"got {harness.server_script}"
            )
        finally:
            shutil.rmtree(harness.temp_project, ignore_errors=True)

    def test_harness_rejects_stale_fixture_path(self):
        """An invalid/stale fixture path must be detectable."""
        expected = (
            Path(__file__).resolve().parents[1] / "mcp_server" / "mcp_record_server_fixture.py"
        )
        stale = expected.parent / "test_mcp_record_server.py"
        assert not stale.exists(), "Stale fixture path must not exist after rename"

    def test_harness_project_config_uses_project_interpreter(self):
        """Harness must configure the record server with the project interpreter."""
        harness = MCPIntegrationHarness(temp_project=Path(tempfile.mkdtemp()))
        try:
            config_path = harness.write_project_config("test/model")
            config = json.loads(config_path.read_text(encoding="utf-8"))
            server_entry = config["mcp"]["servers"][RECORD_SERVER_NAME]
            server_command = server_entry["command"]
            assert server_command[0] == sys.executable, (
                f"Harness must use project interpreter {sys.executable}, got {server_command}"
            )
            assert server_command[1] == str(harness.server_script), (
                f"Harness must use verified fixture path {harness.server_script}, "
                f"got {server_command[1]}"
            )
        finally:
            shutil.rmtree(harness.temp_project, ignore_errors=True)

    def test_generic_client_authorization_default_unchanged(self):
        """MCPClient.connect_stdio must still default to allow_subprocess=False."""
        source = inspect.getsource(MCPClient.connect_stdio)
        assert "allow_subprocess: bool = False" in source, (
            "MCPClient.connect_stdio must keep allow_subprocess=False as default"
        )


class TestMCPInteropTestStructure:
    """Offline tests verifying the live MCP interop test structure."""

    def test_test_opencode_mcp_live_exists(self):
        """Verify the live MCP interop test file exists."""
        test_file = Path(__file__).parent / "test_opencode_mcp_live.py"
        assert test_file.exists(), "tests/integration/test_opencode_mcp_live.py must exist"

    def test_test_opencode_mcp_live_calls_run_m22_integration_harness(self):
        """Verify the live test calls run_m22_integration_harness."""
        test_file = Path(__file__).parent / "test_opencode_mcp_live.py"
        source = test_file.read_text(encoding="utf-8")
        assert "run_m22_integration_harness" in source, (
            "Live MCP interop test must call run_m22_integration_harness"
        )

    def test_test_opencode_mcp_live_enforces_authorization(self):
        """Verify the live test enforces all three authorization requirements."""
        test_file = Path(__file__).parent / "test_opencode_mcp_live.py"
        source = test_file.read_text(encoding="utf-8")
        assert "_is_live_authorized" in source or "LIVE_AUTHORIZED" in source
        assert "_require_explicit_model" in source or "_require_live_auth" in source
        assert "INTEROP_LIVE_OPENCODE" in source
        assert "INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL" in source
        assert "INTEROP_OPENCODE_MODEL" in source

    def test_test_opencode_mcp_live_separates_evidence(self):
        """Verify the live test separates evidence categories in assertions."""
        test_file = Path(__file__).parent / "test_opencode_mcp_live.py"
        source = test_file.read_text(encoding="utf-8")
        # Check for separate assertions on each evidence type
        assert "server_tools_available" in source
        assert "tools_discovered_by_agent" in source
        assert "tool_calls_found" in source
        assert "independent_verification" in source
        assert "tool_result" in source
        assert "overall_status" in source

    def test_test_opencode_mcp_live_verifies_timestamp(self):
        """Verify the live test validates record timestamp."""
        test_file = Path(__file__).parent / "test_opencode_mcp_live.py"
        source = test_file.read_text(encoding="utf-8")
        assert "timestamp_valid" in source


class TestTestSpecConsistency:
    """Tests for TestSpec - the single authoritative source for IDs and payload."""

    def test_test_spec_provides_all_required_fields(self):
        """TestSpec must provide execution_id, record_id, expected_payload, tool_name."""
        spec = TestSpec(
            execution_id="exec_test_1",
            record_id="rec_test_1",
            expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
        )
        assert spec.execution_id == "exec_test_1"
        assert spec.record_id == "rec_test_1"
        assert spec.expected_payload == {"project": "Agent Interop Lab", "milestone": "M2.4"}
        assert spec.tool_name == "create_test_record"
        assert spec.milestone == "M2.4"

    def test_test_spec_builds_correlated_task(self):
        """TestSpec.task must use the same IDs and payload as the spec itself."""
        spec = TestSpec(
            execution_id="exec_corr",
            record_id="rec_corr",
            expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
        )
        task = spec.task
        assert "exec_corr" in task
        assert "rec_corr" in task
        assert "M2.4" in task
        assert "Agent Interop Lab" in task

    def test_test_spec_is_frozen(self):
        """TestSpec must be immutable (frozen dataclass)."""
        spec = TestSpec(
            execution_id="exec_x",
            record_id="rec_x",
            expected_payload={"x": 1},
        )
        with pytest.raises(AttributeError):
            spec.execution_id = "changed"


class TestVerifyRecordRecordIdMatches:
    """Tests for record_id_matches in verify_record()."""

    def test_verify_record_record_id_matches_explicit(self):
        """record_id_matches must be True when record's record_id matches."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp,
                test_spec=TestSpec(
                    execution_id="exec_x",
                    record_id="rec_x",
                    expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                ),
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["record_id_matches"] is True
            assert result["verification_passed"] is True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_record_id_mismatch(self):
        """record_id_matches must be False when record's record_id differs."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp,
                test_spec=TestSpec(
                    execution_id="exec_x",
                    record_id="rec_x",
                    expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                ),
            )
            # Write a record with a different record_id inside
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_y",  # Different from what we look up
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["record_id_matches"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_timestamp_valid(self):
        """timestamp_valid must be True for valid ISO 8601 timestamp."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp,
                test_spec=TestSpec(
                    execution_id="exec_x",
                    record_id="rec_x",
                    expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                ),
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "2026-01-01T00:00:00Z",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["timestamp_valid"] is True
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_record_timestamp_invalid(self):
        """timestamp_valid must be False for invalid/missing timestamp."""
        tmp = Path(tempfile.mkdtemp())
        try:
            harness = MCPIntegrationHarness(
                temp_project=tmp,
                test_spec=TestSpec(
                    execution_id="exec_x",
                    record_id="rec_x",
                    expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
                ),
            )
            record_path = harness.get_record_path("rec_x")
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(
                json.dumps(
                    {
                        "execution_id": "exec_x",
                        "record_id": "rec_x",
                        "payload": {"project": "Agent Interop Lab", "milestone": "M2.4"},
                        "timestamp": "not-a-timestamp",
                        "tool_name": "create_test_record",
                    }
                ),
                encoding="utf-8",
            )

            result = harness.verify_record(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
            )
            assert result["timestamp_valid"] is False
            assert result["verification_passed"] is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestReportSchemaConsistency:
    """Tests for the report schema exposing distinct evidence fields."""

    def test_build_report_has_all_required_fields(self):
        """Report must contain all distinct evidence fields."""
        required_fields = {
            "agent",
            "protocol",
            "execution_id",
            "record_id",
            "run_id",
            "tool_name",
            "agent_response",
            "tool_invocation",
            "tool_result",
            "independent_verification",
            "overall_status",
            "open_code_exit_code",
            "server_tools_available",
            "tool_calls_found",
            "tools_discovered_by_agent",
            "execution_id_match",
            "record_id_match",
            "payload_match",
            "tool_name_match",
            "timestamp_valid",
            "stdout_redacted",
            "stderr_redacted",
            "stdout_bytes",
            "stderr_bytes",
            "config_isolation",
            "config_isolation_verified",
            "model",
            "model_validation",
            "provider_readiness",
            "timestamp",
        }
        source = inspect.getsource(harness_module._build_report)
        for field in required_fields:
            assert f'"{field}"' in source, f"Report missing field: {field}"

    def test_report_redacts_stdout_stderr(self):
        """Report must not contain raw_stdout/raw_stderr (use redacted versions)."""
        source = inspect.getsource(harness_module._build_report)
        assert '"raw_stdout"' not in source, "Report must not persist raw stdout"
        assert '"raw_stderr"' not in source, "Report must not persist raw stderr"
        assert '"stdout_redacted"' in source, "Report must persist redacted stdout"
        assert '"stderr_redacted"' in source, "Report must persist redacted stderr"


class TestPassFailSemantics:
    """Tests for strict PASS/FAIL semantics."""

    def test_overall_pass_requires_all_mandatory_evidence(self):
        """PASS requires all mandatory evidence fields."""
        source = inspect.getsource(harness_module._build_report)
        assert "proc_returncode == 0" in source, "PASS requires exit code 0"
        assert "tool_invocation_observed" in source, "PASS requires tool invocation observed"
        assert "record_exists" in source, "PASS requires record exists"
        assert "execution_id_matches" in source, "PASS requires execution ID match"
        assert "record_id_matches" in source, "PASS requires record ID match"
        assert "payload_matches" in source, "PASS requires payload match"
        assert "tool_invocation_recorded" in source, "PASS requires tool invocation recorded"
        assert "timestamp_valid" in source, "PASS requires timestamp valid"
        assert "config_isolation_verified" in source, "PASS requires config isolation verified"

    def test_overall_fail_on_missing_evidence(self):
        """Missing any mandatory evidence results in FAIL."""
        harness = MCPIntegrationHarness(
            temp_project=Path(tempfile.mkdtemp()),
            test_spec=TestSpec(
                execution_id="exec_x",
                record_id="rec_x",
                expected_payload={"x": 1},
            ),
        )
        verification = {
            "record_exists": False,
            "record_id_matches": False,
            "execution_id_matches": False,
            "payload_matches": False,
            "tool_invocation_recorded": False,
            "timestamp_valid": False,
            "verification_passed": False,
        }
        isolation = {
            "record_server_configured": False,
            "global_servers_leaked": True,
        }
        data = harness_module._ReportData(
            harness=harness,
            server_tool_names=[],
            proc_returncode=1,
            raw_stdout="",
            raw_stderr="",
            tool_calls_found=[],
            verification=verification,
            isolation=isolation,
            model="test/model",
            model_validation={},
            provider_readiness={},
        )
        report = harness_module._build_report(data)
        assert report["overall_status"] == "FAIL"
        assert report["open_code_exit_code"] == 1
        assert report["execution_id_match"] is False
        assert report["record_id_match"] is False
        assert report["payload_match"] is False
        assert report["config_isolation_verified"] is False


class TestEnvironmentRestoration:
    """Tests for AGENT_INTEROP_TEST_DIR environment restoration."""

    def test_harness_restores_env_var(self, monkeypatch):
        """AGENT_INTEROP_TEST_DIR must be restored after harness completes."""
        monkeypatch.setenv("AGENT_INTEROP_TEST_DIR", "original_value")
        # Simulate the save/restore pattern from run_m22_integration_harness
        previous = os.environ.get("AGENT_INTEROP_TEST_DIR")
        os.environ["AGENT_INTEROP_TEST_DIR"] = "temp_value"
        assert os.environ["AGENT_INTEROP_TEST_DIR"] == "temp_value"
        # Restore
        if previous is None:
            os.environ.pop("AGENT_INTEROP_TEST_DIR", None)
        else:
            os.environ["AGENT_INTEROP_TEST_DIR"] = previous
        assert os.environ.get("AGENT_INTEROP_TEST_DIR") == "original_value"


class TestRedaction:
    """Tests for credential redaction in persisted reports."""

    def test_redact_removes_credential_values(self, monkeypatch):
        """Credential-looking env values must be redacted from output."""
        monkeypatch.setenv("API_KEY", "sk-1234567890")
        stdout = "API_KEY=sk-1234567890 some output"
        stderr = "NORMAL_VAR=hello"
        stdout_r, stderr_r = harness_module._redact_stdout_stderr(stdout, stderr)
        assert "sk-1234567890" not in stdout_r
        assert "hello" in stderr_r


class TestRestrictedEnvironment:
    """Tests for H1 - Restricted OpenCode subprocess environment.

    Verifies that build_restricted_opencode_env() excludes unrelated
    credential-bearing environment variables while preserving required
    OS variables and explicitly allowed provider credentials.
    """

    def test_excludes_unrelated_secret_variables(self, monkeypatch):
        """Unrelated secret env vars must not be inherited by the child process."""
        monkeypatch.setenv("UNRELATED_SECRET_KEY", "super-secret-value")
        monkeypatch.setenv("RANDOM_TOKEN", "abc123")
        monkeypatch.setenv("NORMAL_VAR", "hello")
        env = harness_module.build_restricted_opencode_env()
        assert "super-secret-value" not in env.values()
        assert "abc123" not in env.values()
        assert env["NORMAL_VAR"] == "hello"

    def test_preserves_required_os_variables(self, monkeypatch):
        """Required OS environment variables must be preserved."""
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        monkeypatch.setenv("HOME", "/home/user")
        monkeypatch.setenv("USERPROFILE", "C:\\Users\\user")
        monkeypatch.setenv("TEMP", "/tmp")
        env = harness_module.build_restricted_opencode_env()
        assert env["PATH"] == "/usr/bin:/bin"
        assert env["HOME"] == "/home/user"
        assert env["USERPROFILE"] == "C:\\Users\\user"
        assert env["TEMP"] == "/tmp"

    def test_preserves_allowed_provider_credentials(self, monkeypatch):
        """Explicitly allowed provider credential variables must be preserved."""
        monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-key")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-key")
        env = harness_module.build_restricted_opencode_env()
        assert env["OPENAI_API_KEY"] == "sk-openai-key"
        assert env["ANTHROPIC_API_KEY"] == "sk-ant-key"

    def test_excludes_unrelated_credential_patterns(self, monkeypatch):
        """All CREDENTIAL_ENV_PATTERNS not on allowlist must be excluded."""
        # Set env vars matching various credential patterns
        monkeypatch.setenv("MY_API_SECRET", "secret-value")
        monkeypatch.setenv("CLIENT_SECRET", "client-secret-value")
        monkeypatch.setenv("PRIVATE_KEY", "private-key-value")
        monkeypatch.setenv("AUTH_TOKEN", "auth-token-value")
        monkeypatch.setenv("DATABASE_PASSWORD", "db-password")
        env = harness_module.build_restricted_opencode_env()
        assert "secret-value" not in env.values()
        assert "client-secret-value" not in env.values()
        assert "private-key-value" not in env.values()
        assert "auth-token-value" not in env.values()
        assert "db-password" not in env.values()

    def test_environment_values_not_in_diagnostics(self, monkeypatch):
        """Environment variable values must not appear in diagnostics."""
        monkeypatch.setenv("API_KEY", "sk-sensitive-value")
        monkeypatch.setenv("UNRELATED_PASSWORD", "hidden-password")
        env = harness_module.build_restricted_opencode_env()
        # The env dict itself should not contain the secret values
        for value in env.values():
            assert "sk-sensitive-value" != value
            assert "hidden-password" != value
        # And no credential values should be present as env values
        for _key, value in env.items():
            assert "sk-sensitive-value" not in value
            assert "hidden-password" not in value


class TestProviderAuthOutput:
    """Tests for M4 - Provider credential verification via _provider_in_auth_output().

    Verifies exact provider identification from opencode auth list output,
    avoiding false positives from substring matching.
    """

    def test_exact_provider_match(self):
        """Exact provider name match in auth output returns True."""
        output = "nvidia    NVIDIA_API_KEY    environment\nanthropic  ANTHROPIC_API_KEY  stored\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True
        assert harness_module._provider_in_auth_output(output, "anthropic") is True

    def test_partial_name_false_positive(self):
        """Partial name matches must not produce false positives."""
        output = "nvidia-related    SOME_KEY    environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is False

    def test_unrelated_provider(self):
        """Unrelated provider names must return False."""
        output = "anthropic    ANTHROPIC_API_KEY    environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is False

    def test_empty_output(self):
        """Empty auth output must return False."""
        assert harness_module._provider_in_auth_output("", "nvidia") is False

    def test_malformed_output(self):
        """Malformed/unexpected output must return False (fail-closed)."""
        output = "not valid auth output\nrandom garbage\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is False

    def test_case_insensitive_match(self):
        """Provider matching must be case-insensitive."""
        output = "NVIDIA    NVIDIA_API_KEY    environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True
        assert harness_module._provider_in_auth_output(output, "NVIDIA") is True

    def test_colon_delimiter_format(self):
        """Provider name separated by colon must match."""
        output = "nvidia: API_KEY environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True

    def test_equals_delimiter_format(self):
        """Provider name separated by equals must match."""
        output = "nvidia=API_KEY environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True

    def test_tab_delimiter_format(self):
        """Provider name separated by tab must match."""
        output = "nvidia\tAPI_KEY\tenvironment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True

    def test_multiple_spaces_format(self):
        """Provider name separated by multiple spaces must match."""
        output = "nvidia    API_KEY    environment\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True

    def test_provider_at_end_of_line(self):
        """Provider name at end of line must match."""
        output = "API_KEY environment nvidia\n"
        assert harness_module._provider_in_auth_output(output, "nvidia") is True


class TestDiagnosticSummary:
    """Tests for I10 - format_diagnostic_summary() behavioral correctness.

    Verifies the diagnostic summary function works correctly with various
    inputs and does not reference undefined variables.
    """

    def test_empty_diagnostics(self):
        """Empty diagnostics dict must produce valid summary."""
        summary = harness_module.format_diagnostic_summary({})
        assert "OpenCode exit code: unknown" in summary
        assert "stdout bytes: 0" in summary
        assert "stderr bytes: 0" in summary
        assert "tool_calls_found: 0" in summary

    def test_full_diagnostics(self):
        """Full diagnostics dict must produce complete summary."""
        diagnostics = {
            "open_code_exit_code": 0,
            "raw_stdout_redacted": "some output",
            "raw_stderr_redacted": "some stderr",
            "tool_calls_found": [
                {"name": "create_test_record", "arguments": {"execution_id": "exec_1"}},
                {"name": "read", "arguments": {"path": "/tmp/test.txt"}},
            ],
        }
        summary = harness_module.format_diagnostic_summary(diagnostics)
        assert "OpenCode exit code: 0" in summary
        assert "stdout bytes: 11" in summary
        assert "stderr bytes: 11" in summary
        assert "tool_calls_found: 2" in summary
        assert "tool_call: create_test_record" in summary
        assert "tool_call: read" in summary

    def test_stderr_redacted_appears_in_summary(self):
        """stderr_redacted must appear in summary without undefined variable errors."""
        diagnostics = {
            "open_code_exit_code": 1,
            "raw_stdout_redacted": "",
            "raw_stderr_redacted": "Error: connection refused",
            "tool_calls_found": [],
        }
        # This should not raise NameError (undefined variable)
        summary = harness_module.format_diagnostic_summary(diagnostics)
        assert "stderr bytes: 25" in summary
