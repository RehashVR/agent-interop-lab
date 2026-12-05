"""OpenCodeAdapter — drives the OpenCode CLI (``opencode run``).

Uses argument arrays (never shell strings), never touches the user's global
OpenCode configuration, and redacts credentials from logs and errors.

On Windows, ``opencode`` resolves to a ``.cmd`` batch wrapper that cannot be
executed directly via ``create_subprocess_exec``. The adapter uses
``resolve_opencode_executable()`` to find the native ``.exe`` entry point so
subprocess calls avoid the shell entirely.
"""

from __future__ import annotations

import subprocess
import time
from typing import Any, Literal

from pydantic import BaseModel

from ..core.exceptions import (
    AdapterError,
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from ..security.execution import (
    parse_ndjson_events,
    require_opencode_executable,
    run_subprocess,
)
from .base import (
    Adapter,
    AdapterResult,
    AgentExecutionResult,
    AgentRunRequest,
    NormalizedToolInvocation,
    ToolCall,
)


class OpenCodeAdapter(Adapter):
    """Adapter that executes prompts through the OpenCode CLI.

    Calls ``opencode run --format json --session <session> <prompt>``
    (argument array) and parses the structured JSON output when available.
    """

    name = "opencode"

    def __init__(self, session_id: str | None = None, auto_approve: bool = False) -> None:
        self._session_id = session_id
        self._auto_approve = auto_approve
        self._resolved_exe: str | None = None

    def is_available(self) -> bool:
        """Return True if the OpenCode executable can be resolved."""
        try:
            self._resolved_exe = require_opencode_executable()
        except AdapterError:
            self._resolved_exe = None
            return False
        return True

    def _build_command(self, prompt: str) -> list[str]:
        """Build the OpenCode CLI command as an argument array.

        Uses the resolved native executable path (not the literal string
        "opencode") so Windows ``.cmd`` wrappers are bypassed.
        """
        exe = self._resolved_exe or require_opencode_executable()
        cmd = [exe, "run", "--format", "json"]
        if self._session_id:
            cmd.extend(["--session", self._session_id])
        if self._auto_approve:
            cmd.append("--auto")
        cmd.append(prompt)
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
            # Collect observed tool calls (actual evidence, not inferred usage).
            self._extract_tool_calls(event, tool_calls)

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

    async def run_request(self, request: AgentRunRequest) -> AgentExecutionResult:
        """Execute a standardized :class:`AgentRunRequest` through OpenCode.

        Returns a normalized :class:`AgentExecutionResult`.
        """
        start = time.monotonic()
        adapter_result = await self.run(request.task, request.timeout_seconds)
        duration = time.monotonic() - start

        # Build normalized tool invocations from legacy ToolCall objects.
        invocations: list[NormalizedToolInvocation] = []
        for tc in adapter_result.tool_calls:
            invocations.append(
                NormalizedToolInvocation(
                    agent=self.name,
                    provider_tool_name=tc.name,
                    normalized_tool_name=tc.name,
                    safe_arguments=tc.arguments,
                    raw_event_type="legacy_tool_calls",
                    raw_event=None,
                )
            )

        status: Literal["success", "failure", "error", "timeout"] = "success"
        if adapter_result.error_type == "AdapterTimeoutError":
            status = "timeout"
        elif adapter_result.error is not None:
            status = "error"
        elif adapter_result.exit_code not in (None, 0):
            status = "failure"

        return AgentExecutionResult(
            agent=self.name,
            exit_code=adapter_result.exit_code or 0,
            session_id=self._session_id,
            assistant_response_status=("received" if adapter_result.output else "not_received"),
            assistant_response=adapter_result.output or None,
            duration_seconds=duration,
            provider_event_count=len(adapter_result.tool_calls),
            tool_invocations=invocations,
            diagnostics={
                "error": adapter_result.error,
                "error_type": adapter_result.error_type,
            },
            status=status,
            raw_events=[adapter_result.structured] if adapter_result.structured else [],
        )

    def _extract_tool_calls(self, event: dict[str, Any], tool_calls: list[ToolCall]) -> None:
        """Extract MCP tool calls from a single OpenCode NDJSON event.

        Handles both the modern OpenCode v2.4.3 ``tool_use`` event shape
        (``event["part"]["type"] == "tool"``) and the legacy ``tool_calls``
        argument-array shape for backward compatibility.
        """
        part = event.get("part")
        if not isinstance(part, dict):
            part = (
                event.get("properties", {}).get("part")
                if isinstance(event.get("properties"), dict)
                else None
            )
        if isinstance(part, dict) and part.get("type") == "tool":
            name = part.get("tool")
            if isinstance(name, str):
                tool_calls.append(
                    ToolCall(
                        name=name,
                        arguments=part.get("state", {}).get("arguments")
                        if isinstance(part.get("state"), dict)
                        else None,
                    )
                )
        # Legacy argument-array shape (defensive).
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

    def __repr__(self) -> str:
        return f"OpenCodeAdapter(session_id={self._session_id!r})"


class OpenCodeVersionInfo(BaseModel):
    installed: bool
    version: str | None = None
    command: str | None = None


def detect_opencode() -> OpenCodeVersionInfo:
    """Detect whether OpenCode is installed and report its version.

    Uses the resolved native executable path (never ``shell=True``) so
    Windows ``.cmd`` wrappers are bypassed.
    """
    try:
        command = require_opencode_executable()
    except AdapterError:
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
