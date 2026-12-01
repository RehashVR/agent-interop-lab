"""OpenCodeAdapter — drives the OpenCode CLI (``opencode run``).

Uses argument arrays (never shell strings), never touches the user's global
OpenCode configuration, and redacts credentials from logs and errors.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from typing import Any

from pydantic import BaseModel

from ..core.exceptions import (
    AdapterError,
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from ..security.execution import parse_ndjson_events, run_subprocess
from .base import Adapter, AdapterResult, ToolCall

OPENCODE_COMMAND = "opencode"


class OpenCodeAdapter(Adapter):
    """Adapter that executes prompts through the OpenCode CLI.

    Calls ``opencode run --format json --session <session> --prompt <prompt>``
    (argument array) and parses the structured JSON output when available.
    """

    name = "opencode"

    def __init__(self, session_id: str | None = None, auto_approve: bool = False) -> None:
        self._session_id = session_id
        self._auto_approve = auto_approve

    def is_available(self) -> bool:
        return shutil.which(OPENCODE_COMMAND) is not None

    def _build_command(self, prompt: str) -> list[str]:
        cmd = [OPENCODE_COMMAND, "run", "--format", "json"]
        if self._session_id:
            cmd.extend(["--session", self._session_id])
        if self._auto_approve:
            cmd.append("--auto")
        cmd.extend(["--prompt", prompt])
        return cmd

    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        if not self.is_available():
            raise AdapterUnavailableError(
                "OpenCode CLI is not installed or not on PATH. Install it from https://opencode.ai"
            )

        start = time.monotonic()
        command = self._build_command(prompt)

        try:
            result = await run_subprocess(command, timeout_seconds)
        except AdapterTimeoutError as exc:
            duration = time.monotonic() - start
            return AdapterResult(
                adapter=self.name,
                output="",
                duration_seconds=duration,
                exit_code=None,
                error=str(exc),
                error_type="AdapterTimeoutError",
            )
        except AdapterError as exc:
            duration = time.monotonic() - start
            return AdapterResult(
                adapter=self.name,
                output=getattr(exc, "stdout", "") or "",
                duration_seconds=duration,
                exit_code=getattr(exc, "exit_code", None),
                error=str(exc),
                error_type="AdapterExecutionError",
            )

        duration = time.monotonic() - start
        raw_stdout = result.stdout or ""

        # OpenCode emits newline-delimited JSON events. Parse each line
        # independently so a malformed event never hides the rest of the
        # stream. Never assume the whole output is one JSON document.
        events = parse_ndjson_events(raw_stdout)

        structured: Any = None
        output_parts: list[str] = []
        tool_calls: list[ToolCall] = []

        for event in events:
            # The final assistant message is the authoritative output.
            for key in ("output", "message", "text", "content"):
                value = event.get(key)
                if isinstance(value, str):
                    output_parts.append(value)
            # Collect observed tool calls (actual evidence, not inferred).
            calls = event.get("tool_calls")
            if isinstance(calls, list):
                for call in calls:
                    if isinstance(call, dict):
                        name = call.get("name")
                        if isinstance(name, str):
                            tool_calls.append(
                                ToolCall(
                                    name=name,
                                    arguments=call.get("arguments"),
                                )
                            )

        output = "\n".join(output_parts) if output_parts else raw_stdout
        if events and output_parts:
            structured = events[-1]
        elif events:
            structured = events[0]

        return AdapterResult(
            adapter=self.name,
            output=output,
            structured=structured,
            duration_seconds=duration,
            tool_calls=tool_calls,
            exit_code=result.exit_code,
            error=result.error,
            error_type=result.error_type,
        )

    def __repr__(self) -> str:
        return f"OpenCodeAdapter(session_id={self._session_id!r})"


class OpenCodeVersionInfo(BaseModel):
    installed: bool
    version: str | None = None
    command: str | None = None


def detect_opencode() -> OpenCodeVersionInfo:
    """Detect whether OpenCode is installed and report its version."""
    command = shutil.which(OPENCODE_COMMAND)
    if command is None:
        return OpenCodeVersionInfo(installed=False)
    try:
        proc = subprocess.run(
            [command, "--version"],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        version = proc.stdout.strip() or proc.stderr.strip() or None
        return OpenCodeVersionInfo(installed=True, version=version, command=command)
    except Exception:  # pragma: no cover - defensive
        return OpenCodeVersionInfo(installed=True, version=None, command=command)
