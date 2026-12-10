"""ClaudeCodeAdapter — drives the Claude Code CLI (``claude -p``).

Uses argument arrays (never shell strings), never touches the user's global
Claude Code configuration, and redacts credentials from logs and errors.

Non-interactive execution uses ``claude -p <task> --output-format stream-json``
which emits one JSON object per line (stream-JSON) on stdout.

MCP configuration is isolated to a temporary project-level JSON file passed
via ``--mcp-config`` together with ``--strict-mcp-config`` so that no
user-level or global MCP servers are reachable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel

from ..core.exceptions import (
    AdapterError,
    AdapterTimeoutError,
    AdapterUnavailableError,
)
from ..security.execution import parse_ndjson_events, run_subprocess
from .base import (
    Adapter,
    AdapterResult,
    AgentExecutionResult,
    AgentRunRequest,
    NormalizedToolInvocation,
    ToolCall,
)

#: Claude Code CLI executable name.
_CLAUDE_EXE = "claude"


def resolve_claude_executable() -> str | None:
    """Resolve the Claude Code executable path for direct subprocess execution.

    On Windows, ``claude`` may resolve to a ``.cmd`` batch wrapper that cannot
    be executed directly via ``create_subprocess_exec``. This function resolves
    the native ``.exe`` entry point or a directly executable Node.js entry
    point alongside the wrapper so subprocess calls can avoid the shell
    entirely.

    Returns the resolved executable path, or ``None`` if Claude Code is not
    installed or the native executable cannot be located.
    """
    claude_path = shutil.which(_CLAUDE_EXE)
    if claude_path is None:
        return None

    # On Windows, resolve .cmd/.bat wrapper to the native .exe entry point.
    # Reject unsupported extensions (.ps1, etc.) — fail closed unless a
    # directly executable native entry point can be established.
    if os.name == "nt":
        lower = claude_path.lower()
        if lower.endswith((".cmd", ".bat")):
            wrapper_dir = os.path.dirname(claude_path)
            native_exe = os.path.join(
                wrapper_dir, "node_modules", "@anthropic", "claude-code", "bin", "claude.exe"
            )
            if os.path.isfile(native_exe):
                return native_exe
            # Native executable not found — fail closed rather than returning
            # the .cmd wrapper (which cannot be executed without the shell).
            return None
        if not lower.endswith(".exe"):
            return None

    return claude_path


def require_claude_executable() -> str:
    """Resolve the Claude Code executable path, raising if unavailable."""
    exe = resolve_claude_executable()
    if exe is None:
        raise AdapterError(
            "Claude Code CLI is not installed or not on PATH. Install it from https://claude.ai/code"
        )
    return exe


class ClaudeCodeVersionInfo(BaseModel):
    installed: bool
    version: str | None = None
    command: str | None = None


def detect_claude_code() -> ClaudeCodeVersionInfo:
    """Detect whether Claude Code is installed and report its version."""
    try:
        command = require_claude_executable()
    except AdapterError:
        return ClaudeCodeVersionInfo(installed=False)

    try:
        proc = subprocess.run(
            [command, "--version"],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        version = proc.stdout.strip() or proc.stderr.strip() or None
        return ClaudeCodeVersionInfo(installed=True, version=version, command=command)
    except Exception:  # pragma: no cover - defensive
        return ClaudeCodeVersionInfo(installed=True, version=None, command=command)


class ClaudeCodeAdapter(Adapter):
    """Adapter that executes prompts through the Claude Code CLI.

    Calls ``claude -p <task> --output-format stream-json --model <model>``
    (argument array) and parses the stream-JSON event output when available.

    MCP configuration is isolated via a temporary ``--mcp-config`` JSON file
    with ``--strict-mcp-config`` so only the intended MCP server is reachable.
    """

    name = "claude_code"

    def __init__(
        self,
        session_id: str | None = None,
        auto_approve: bool = False,
        mcp_config: dict[str, Any] | None = None,
        permission_policy: str = "manual",
    ) -> None:
        self._session_id = session_id
        self._auto_approve = auto_approve
        self._mcp_config = mcp_config or {}
        self._permission_policy = permission_policy
        self._resolved_exe: str | None = None

    def is_available(self) -> bool:
        """Return True if the Claude Code executable can be resolved."""
        try:
            self._resolved_exe = require_claude_executable()
        except AdapterError:
            self._resolved_exe = None
            return False
        return True

    def _build_command(self, request: AgentRunRequest) -> list[str]:
        """Build the Claude Code CLI command as an argument array.

        Uses ``claude -p <task> --output-format stream-json`` for
        non-interactive execution with stream-JSON event output.
        """
        exe = self._resolved_exe or require_claude_executable()
        cmd = [exe, "-p", request.task, "--output-format", "stream-json"]

        # Explicit model selection.
        if request.model:
            cmd.extend(["--model", request.model])

        # Session ID for continuity.
        if self._session_id:
            cmd.extend(["--resume", self._session_id])

        # MCP configuration isolation.
        if request.mcp_config or self._mcp_config:
            mcp_config = request.mcp_config or self._mcp_config
            mcp_config_path = self._write_mcp_config(mcp_config)
            cmd.extend(["--mcp-config", str(mcp_config_path)])
            cmd.append("--strict-mcp-config")

        # Permission handling - never use --dangerously-skip-permissions.
        # Use --permission-mode to set the policy; default is "manual".
        if self._permission_policy != "manual":
            cmd.extend(["--permission-mode", self._permission_policy])

        # No session persistence for automated runs to avoid leaking state.
        cmd.append("--no-session-persistence")

        return cmd

    def _write_mcp_config(self, mcp_config: dict[str, Any]) -> str:
        """Write MCP configuration to a temporary JSON file in the run directory.

        Returns the path to the written config file. Caller is responsible
        for cleanup.
        """
        fd, path = tempfile.mkstemp(suffix=".json", prefix="claude_mcp_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(mcp_config, f, indent=2)
        except Exception:
            os.unlink(path)
            raise
        return path

    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        if not self.is_available():
            raise AdapterUnavailableError(
                "Claude Code CLI is not installed or not on PATH. Install it from https://claude.ai/code"
            )

        request = AgentRunRequest(
            task=prompt,
            workspace="",
            model="",
            timeout_seconds=timeout_seconds,
            run_id=str(uuid.uuid4()),
        )
        result = await self.run_request(request)

        # Convert AgentExecutionResult to legacy AdapterResult for backward compatibility.
        tool_calls: list[ToolCall] = []
        for inv in result.tool_invocations:
            tool_calls.append(
                ToolCall(
                    name=inv.provider_tool_name,
                    arguments=inv.safe_arguments,
                )
            )

        return AdapterResult(
            adapter=self.name,
            output=result.assistant_response or "",
            structured=result.raw_events[-1] if result.raw_events else None,
            duration_seconds=result.duration_seconds,
            tool_calls=tool_calls,
            exit_code=result.exit_code,
            error=result.diagnostics.get("error"),
            error_type=result.diagnostics.get("error_type"),
        )

    async def run_request(self, request: AgentRunRequest) -> AgentExecutionResult:
        """Execute a standardized :class:`AgentRunRequest` through Claude Code.

        Returns a normalized :class:`AgentExecutionResult`.

        The temporary MCP config file created by ``_build_command()`` is
        cleaned up after command execution completes, regardless of success,
        failure, timeout, or cancellation.
        """
        start = time.monotonic()
        mcp_config_path: str | None = None

        try:
            cmd = self._build_command(request)
            # _build_command may have created a temp MCP config file; track
            # it for cleanup. We look for --mcp-config in the command to find
            # the path that was just created.
            if "--mcp-config" in cmd:
                mcp_idx = cmd.index("--mcp-config")
                if mcp_idx + 1 < len(cmd):
                    mcp_config_path = cmd[mcp_idx + 1]

            try:
                result = await run_subprocess(cmd, request.timeout_seconds)
            except AdapterTimeoutError as exc:
                duration = time.monotonic() - start
                return AgentExecutionResult(
                    agent=self.name,
                    exit_code=None,
                    assistant_response_status="not_received",
                    duration_seconds=duration,
                    status="timeout",
                    diagnostics={"error": str(exc), "error_type": "AdapterTimeoutError"},
                    raw_events=[],
                )
            except AdapterError as exc:
                duration = time.monotonic() - start
                return AgentExecutionResult(
                    agent=self.name,
                    exit_code=getattr(exc, "exit_code", None) or 0,
                    assistant_response_status="not_received",
                    duration_seconds=duration,
                    status="error",
                    diagnostics={"error": str(exc), "error_type": "AdapterExecutionError"},
                    raw_events=[],
                )

            duration = time.monotonic() - start
            raw_stdout = result.stdout or ""

            # Parse stream-JSON events (one JSON object per line).
            events = parse_ndjson_events(raw_stdout)
            output_parts, tool_invocations = self._parse_claude_events(events, request)

            output = "\n".join(output_parts) if output_parts else raw_stdout

            status: Literal["success", "failure", "error", "timeout"] = "success"
            if result.error_type == "AdapterTimeoutError":
                status = "timeout"
            elif result.error is not None:
                status = "error"
            elif result.exit_code not in (None, 0):
                status = "failure"

            return AgentExecutionResult(
                agent=self.name,
                exit_code=result.exit_code or 0,
                session_id=request.run_id,
                assistant_response_status=("received" if output_parts else "not_received"),
                assistant_response=output or None,
                duration_seconds=duration,
                provider_event_count=len(events),
                tool_invocations=tool_invocations,
                diagnostics={
                    "error": result.error,
                    "error_type": result.error_type,
                    "exit_code": result.exit_code,
                },
                status=status,
                raw_events=events,
            )
        finally:
            # Clean up the temporary MCP config file after command execution
            # completes, regardless of success, failure, timeout, or
            # cancellation.
            if mcp_config_path is not None:
                try:
                    os.unlink(mcp_config_path)
                except OSError:
                    pass

    def _parse_claude_events(
        self, events: list[dict[str, Any]], request: AgentRunRequest
    ) -> tuple[list[str], list[NormalizedToolInvocation]]:
        """Parse Claude Code stream-JSON events.

        Returns (output_parts, tool_invocations). Tool use blocks are nested
        inside assistant.message.content; tool_result blocks appear inside
        user.message.content and are not counted as invocations.
        """
        output_parts: list[str] = []
        tool_invocations: list[NormalizedToolInvocation] = []
        seen_call_ids: set[str] = set()

        for event in events:
            event_type = event.get("type")
            if event_type == "assistant":
                self._process_claude_assistant_event(
                    event, output_parts, tool_invocations, request, seen_call_ids
                )
            elif event_type == "user":
                self._process_claude_user_event(event, tool_invocations, seen_call_ids)

        return output_parts, tool_invocations

    def _process_claude_assistant_event(
        self,
        event: dict[str, Any],
        output_parts: list[str],
        tool_invocations: list[NormalizedToolInvocation],
        request: AgentRunRequest,
        seen_call_ids: set[str],
    ) -> None:
        """Process a single assistant event from Claude Code stream-JSON."""
        message = event.get("message")
        if not isinstance(message, dict):
            return
        content = message.get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "text":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    output_parts.append(text_val)
            elif block_type == "tool_use":
                invocation = self._extract_claude_tool_invocation(
                    block, message, request, seen_call_ids
                )
                if invocation is not None:
                    tool_invocations.append(invocation)
            # tool_result blocks inside assistant messages are results, not
            # invocations - they are ignored here.

    def _process_claude_user_event(
        self,
        event: dict[str, Any],
        tool_invocations: list[NormalizedToolInvocation],
        seen_call_ids: set[str],
    ) -> None:
        """Process a single user event from Claude Code stream-JSON.

        Tool results appear as tool_result blocks and are correlated with
        prior invocations by tool_use_id; they are not new invocations.
        """
        message = event.get("message")
        if not isinstance(message, dict):
            return
        content = message.get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type != "tool_result":
                continue
            tool_use_id = block.get("tool_use_id")
            if not tool_use_id:
                continue
            for inv in tool_invocations:
                if inv.call_id == tool_use_id:
                    # Results update status but are not new invocations.
                    break

    def _extract_claude_tool_invocation(
        self,
        block: dict[str, Any],
        message: dict[str, Any],
        request: AgentRunRequest,
        seen_call_ids: set[str],
    ) -> NormalizedToolInvocation | None:
        """Extract a single tool invocation from a Claude Code tool_use block.

        Returns None if the block is not a valid tool_use or is a duplicate.
        """
        tool_name = block.get("name")
        if not isinstance(tool_name, str):
            return None

        call_id = block.get("id")
        if call_id is None:
            return None
        if call_id in seen_call_ids:
            return None
        seen_call_ids.add(call_id)

        return NormalizedToolInvocation(
            agent=self.name,
            provider_tool_name=tool_name,
            normalized_tool_name=tool_name,
            call_id=call_id,
            message_id=message.get("id") or message.get("messageId"),
            session_id=request.run_id,
            status=block.get("status") or "in_progress",
            safe_arguments=block.get("input") if isinstance(block.get("input"), dict) else None,
            raw_event_type="tool_use",
            raw_event=block,
        )

    def __repr__(self) -> str:
        return f"ClaudeCodeAdapter(session_id={self._session_id!r})"
