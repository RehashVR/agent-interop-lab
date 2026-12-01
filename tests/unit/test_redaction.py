"""Tests for credential redaction."""

from __future__ import annotations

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
