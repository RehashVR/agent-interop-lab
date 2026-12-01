"""Credential and secret redaction.

Redacts sensitive values from strings before logging or storage. Never
hardcodes API keys; this module only redacts values supplied at runtime.
"""

from __future__ import annotations

import re
from typing import Iterable

# Common environment-variable names that commonly hold credentials. These are
# *patterns to look for when redacting*, not credentials themselves.
CREDENTIAL_ENV_PATTERNS = (
    r"API_KEY",
    r"API_SECRET",
    r"SECRET_KEY",
    r"PASSWORD",
    r"PASSWD",
    r"TOKEN",
    r"CREDENTIAL",
    r"PRIVATE_KEY",
    r"CLIENT_SECRET",
    r"AUTH",
)


def is_credential_env_var(name: str) -> bool:
    """Return True if an environment variable name looks like a credential."""
    upper = name.upper()
    return any(pattern in upper for pattern in CREDENTIAL_ENV_PATTERNS)


def redact_environment(env: dict[str, str]) -> dict[str, str]:
    """Return a copy of ``env`` with credential-looking values replaced."""
    redacted: dict[str, str] = {}
    for key, value in env.items():
        if is_credential_env_var(key):
            redacted[key] = "[REDACTED]"
        else:
            redacted[key] = value
    return redacted


def redact(text: str, secrets: Iterable[str] | None = None) -> str:
    """Return ``text`` with known secret values replaced by [REDACTED].

    ``secrets`` is an optional iterable of literal strings to redact. The
    redaction is case-sensitive and escapes regex metacharacters so the
    values are treated as literal text.
    """
    result = text
    secrets_list = [s for s in (secrets or []) if s]
    # Redact longer secrets first to avoid partial matches.
    for secret in sorted(secrets_list, key=len, reverse=True):
        escaped = re.escape(secret)
        result = re.sub(escaped, "[REDACTED]", result)
    return result
