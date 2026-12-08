"""Safe subprocess execution with timeouts and authorization gating.

All subprocess execution uses argument arrays (never shell=True). Credential
environment variables are redacted before any logging or error output.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.exceptions import (
    AdapterError,
    AdapterExecutionError,
    AdapterTimeoutError,
    SecurityError,
)
from .redaction import redact_environment


def resolve_opencode_executable() -> str | None:
    """Resolve the OpenCode executable path for direct subprocess execution.

    On Windows, ``opencode`` resolves to a ``.cmd`` batch wrapper that cannot
    be executed directly via ``create_subprocess_exec`` (it requires the shell
    to interpret). This function resolves the native ``.exe`` entry point
    alongside the wrapper so subprocess calls can avoid the shell entirely,
    eliminating command-injection risk from shell metacharacters.

    Supports installation paths containing spaces and Unicode by using
    ``os.path`` operations throughout rather than string concatenation.

    Returns the resolved native executable path, or ``None`` if OpenCode is not
    installed or the native executable cannot be located. On non-Windows
    platforms, returns ``shutil.which("opencode")``.

    Raises nothing; callers should use :func:`require_opencode_executable`
    when a verified executable is required.
    """
    opencode_path = shutil.which("opencode")
    if opencode_path is None:
        return None

    # On Windows, resolve .cmd/.bat wrapper to the native .exe entry point.
    # Reject unsupported extensions (.ps1, etc.) — fail closed unless a
    # directly executable native entry point can be established.
    if os.name == "nt":
        lower = opencode_path.lower()
        if lower.endswith((".cmd", ".bat")):
            wrapper_dir = os.path.dirname(opencode_path)
            native_exe = os.path.join(
                wrapper_dir, "node_modules", "@opencode", "cli", "bin", "opencode.exe"
            )
            if os.path.isfile(native_exe):
                return native_exe
            # Native executable not found — fail closed rather than returning
            # the .cmd wrapper (which cannot be executed without the shell).
            return None
        if not lower.endswith(".exe"):
            return None

    return opencode_path


def require_opencode_executable() -> str:
    """Resolve the OpenCode executable path, raising if unavailable.

    Raises:
        AdapterError: If OpenCode is not installed or the native executable
            cannot be resolved on Windows.
    """
    exe = resolve_opencode_executable()
    if exe is None:
        raise AdapterError(
            "OpenCode CLI is not installed or not on PATH. Install it from https://opencode.ai"
        )
    if not os.path.isfile(exe):
        raise AdapterError(f"Resolved OpenCode executable does not exist: {exe!r}")
    return exe


@dataclass
class SubprocessResult:
    stdout: str
    stderr: str
    exit_code: int | None
    error: str | None
    error_type: str | None


def parse_ndjson_events(text: str) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON event streams.

    OpenCode emits one JSON object per line. Malformed lines are skipped
    rather than failing the whole parse, so a single bad event never hides
    the rest of the stream.
    """
    events: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def resolve_within(base_dir: str | os.PathLike[str], target: str) -> Path | None:
    """Resolve ``target`` within ``base_dir`` without escaping it.

    Returns the resolved ``Path`` if it lies inside ``base_dir``, else
    ``None``. Blocks ``..`` traversal, absolute paths, and symlink escapes.
    """
    base = Path(base_dir).resolve()
    try:
        candidate = (base / target).resolve(strict=False)
    except (OSError, ValueError):
        return None
    # ``is_relative_to`` is available on Python 3.9+.
    if not candidate.is_relative_to(base):
        return None
    return candidate


class ExecutionPolicy:
    """Policy governing whether subprocess-based commands may run.

    Local MCP server commands and similar subprocess-based operations require
    explicit user authorization; they are never run automatically.
    """

    def __init__(self, allow_subprocess_servers: bool = False) -> None:
        self.allow_subprocess_servers = allow_subprocess_servers

    def require_authorization(self, operation: str) -> None:
        """Raise SecurityError unless the operation is authorized."""
        if operation == "subprocess_server" and not self.allow_subprocess_servers:
            raise SecurityError(
                f"Subprocess-based MCP server execution is not authorized. "
                f"Set --allow-subprocess-servers to permit {operation}."
            )


async def run_subprocess(
    cmd: list[str],
    timeout_seconds: int,
    env: dict[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> SubprocessResult:
    """Run a command as an argument array with a timeout.

    Never uses shell=True. Credential-looking env vars are redacted in any
    error output. Raises AdapterTimeoutError / AdapterExecutionError on
    failure rather than leaking raw internals.
    """
    safe_env = redact_environment(dict(os.environ, **(env or {})))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=safe_env,
            cwd=str(cwd) if cwd else None,
        )
    except FileNotFoundError as exc:
        raise AdapterError(f"Command not found: {cmd[0]!r}") from exc
    except OSError as exc:
        raise AdapterError(f"Failed to start {cmd[0]!r}: {exc}") from exc

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=timeout_seconds
        )
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        raise AdapterTimeoutError(
            f"Command timed out after {timeout_seconds}s: {shlex.join(cmd)}"
        ) from None

    exit_code = await proc.wait()
    stdout = stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else ""
    stderr = stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else ""

    error: str | None = None
    if exit_code != 0:
        error = f"Command exited with code {exit_code}: {shlex.join(cmd)}\nstderr: {stderr.strip()}"
        raise AdapterExecutionError(error)

    return SubprocessResult(
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
        error=None,
        error_type=None,
    )
