"""Tests for credential redaction and execution policy scope."""

from __future__ import annotations

import pytest

from agent_interop_lab.security.execution import ExecutionPolicy, SecurityError
from agent_interop_lab.security.redaction import is_credential_env_var, redact, redact_environment


def test_redact_removes_secrets():
    text = "key=sk-1234567890abcdef and more"
    assert "[REDACTED]" in redact(text, ["sk-1234567890abcdef"])
    assert "sk-1234567890abcdef" not in redact(text, ["sk-1234567890abcdef"])


def test_redact_environment_redacts_credentials():
    env = {"API_KEY": "secret", "NORMAL": "value", "PASSWORD": "pw"}
    red = redact_environment(env)
    assert red["API_KEY"] == "[REDACTED]"
    assert red["PASSWORD"] == "[REDACTED]"
    assert red["NORMAL"] == "value"


def test_is_credential_env_var():
    assert is_credential_env_var("API_KEY") is True
    assert is_credential_env_var("MY_PASSWORD") is True
    assert is_credential_env_var("HOME") is False
    assert is_credential_env_var("PATH") is False


class TestExecutionPolicyScope:
    """Tests for T7 - ExecutionPolicy scope.

    The ExecutionPolicy governs subprocess-based MCP server execution
    (e.g., ``interop mcp inspect --command``). It is intentionally
    limited to MCP server subprocesses and does NOT govern agent CLI
    subprocesses (OpenCode, Claude Code, Codex), which are governed
    by adapter availability checks and live authorization flags.
    """

    def test_default_denies_subprocess_server(self):
        """By default, subprocess server execution is not authorized."""
        policy = ExecutionPolicy()
        with pytest.raises(SecurityError):
            policy.require_authorization("subprocess_server")

    def test_explicit_allow_permits_subprocess_server(self):
        """Setting allow_subprocess_servers=True permits subprocess server execution."""
        policy = ExecutionPolicy(allow_subprocess_servers=True)
        policy.require_authorization("subprocess_server")  # should not raise

    def test_other_operations_not_blocked(self):
        """Operations other than subprocess_server are not blocked by default."""
        policy = ExecutionPolicy()
        # Any operation other than "subprocess_server" should not raise
        policy.require_authorization("some_other_operation")

    def test_policy_only_applies_to_mcp_subprocess(self):
        """Document that ExecutionPolicy is scoped to MCP server subprocesses,
        not agent CLI subprocesses."""
        policy = ExecutionPolicy(allow_subprocess_servers=False)
        # MCP server subprocess requires explicit authorization
        with pytest.raises(SecurityError):
            policy.require_authorization("subprocess_server")
        # Agent CLI subprocesses are NOT governed by ExecutionPolicy;
        # they are governed by adapter availability + live auth flags.
        # This is by design - ExecutionPolicy has no method to authorize
        # agent CLI execution.
