"""CodexAdapter — drives the OpenAI Codex CLI (``codex exec``).

Uses argument arrays (never shell strings), never touches the user's global
Codex configuration, and redacts credentials from logs and errors.

Non-interactive execution uses ``codex exec <task> --json --model <model> --cd <workspace>``
which emits one JSON object per line (NDJSON) on stdout.

MCP configuration isolation: Codex reads MCP servers from configuration
sources (user config under CODEX_HOME, project config under
``.codex/config.toml``). Passing ``--ignore-user-config`` excludes the
user-level config but does NOT exclude project-level MCP servers from
``.codex/config.toml``. Complete MCP isolation cannot be guaranteed without
additional verification of the effective configuration. The adapter reports
this limitation via the :attr:`mcp_isolation_verified` property.
"""

from __future__ import annotations

import os
import shutil
import subprocess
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

#: Codex CLI executable name.
_CODEX_EXE = "codex"


def resolve_codex_executable() -> str | None:
    """Resolve the Codex executable path for direct subprocess execution.

    On Windows, ``codex`` may resolve to a ``.cmd`` batch wrapper that cannot
    be executed directly via ``create_subprocess_exec``. This function resolves
    the native ``.exe`` entry point or a directly executable Node.js entry
    point alongside the wrapper so subprocess calls can avoid the shell
    entirely.

    Returns the resolved executable path, or ``None`` if Codex is not
    installed or the native executable cannot be located.
    """
    codex_path = shutil.which(_CODEX_EXE)
    if codex_path is None:
        return None

    # On Windows, resolve .cmd/.bat wrapper to the native .exe entry point.
    # Reject unsupported extensions (.ps1, etc.) — fail closed unless a
    # directly executable native entry point can be established.
    if os.name == "nt":
        lower = codex_path.lower()
        if lower.endswith((".cmd", ".bat")):
            wrapper_dir = os.path.dirname(codex_path)
            native_exe = os.path.join(
                wrapper_dir, "node_modules", "@openai", "codex", "bin", "codex.exe"
            )
            if os.path.isfile(native_exe):
                return native_exe
            # Native executable not found — fail closed rather than returning
            # the .cmd wrapper (which cannot be executed without the shell).
            return None
        if not lower.endswith(".exe"):
            return None

    return codex_path


def require_codex_executable() -> str:
    """Resolve the Codex executable path, raising if unavailable."""
    exe = resolve_codex_executable()
    if exe is None:
        raise AdapterError(
            "Codex CLI is not installed or not on PATH. Install it from https://openai.com/codex"
        )
    return exe


class CodexVersionInfo(BaseModel):
    installed: bool
    version: str | None = None
    command: str | None = None


def detect_codex() -> CodexVersionInfo:
    """Detect whether Codex CLI is installed and report its version."""
    try:
        command = require_codex_executable()
    except AdapterError:
        return CodexVersionInfo(installed=False)

    try:
        proc = subprocess.run(
            [command, "--version"],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        version = proc.stdout.strip() or proc.stderr.strip() or None
        return CodexVersionInfo(installed=True, version=version, command=command)
    except Exception:  # pragma: no cover - defensive
        return CodexVersionInfo(installed=True, version=None, command=command)


class CodexAdapter(Adapter):
    """Adapter that executes prompts through the Codex CLI.

    Calls ``codex exec <task> --json --model <model> --cd <workspace>``
    (argument array) and parses the NDJSON event output when available.

    MCP configuration isolation uses ``--ignore-user-config`` to exclude
    user-level config ($CODEX_HOME/config.toml) but does NOT exclude
    project-level MCP servers from .codex/config.toml. Complete MCP isolation
    cannot be guaranteed and is reported as a limitation via
    :attr:`mcp_isolation_verified`.
    """

    name = "codex"

    def __init__(
        self,
        session_id: str | None = None,
        auto_approve: bool = False,
        mcp_config: dict[str, Any] | None = None,
        sandbox_policy: str = "readonly",
    ) -> None:
        self._session_id = session_id
        self._auto_approve = auto_approve
        self._mcp_config = mcp_config or {}
        self._sandbox_policy = sandbox_policy
        self._resolved_exe: str | None = None
        self._mcp_isolation_verified = False
        self._pending_invocations: dict[str, dict[str, Any]] = {}
        self._seen_call_ids: set[str] = set()

    def is_available(self) -> bool:
        """Return True if the Codex executable can be resolved."""
        try:
            self._resolved_exe = require_codex_executable()
        except AdapterError:
            self._resolved_exe = None
            return False
        return True

    @property
    def mcp_isolation_verified(self) -> bool:
        """Return whether MCP isolation was verified for this adapter instance.

        ``--ignore-user-config`` excludes user-level config
        ($CODEX_HOME/config.toml) but does NOT exclude project-level MCP
        servers from .codex/config.toml. Complete MCP isolation cannot be
        guaranteed without additional verification of the effective
        configuration.
        """
        return self._mcp_isolation_verified

    def _build_command(self, request: AgentRunRequest) -> list[str]:
        """Build the Codex CLI command as an argument array.

        Uses ``codex exec <task> --json --model <model> --cd <workspace>``
        for non-interactive execution with NDJSON event output.
        """
        exe = self._resolved_exe or require_codex_executable()
        cmd = [exe, "exec", request.task, "--json"]

        # Explicit model selection.
        if request.model:
            cmd.extend(["--model", request.model])

        # Workspace selection.
        if request.workspace:
            cmd.extend(["--cd", request.workspace])

        # MCP configuration isolation.
        # Use --ignore-user-config to avoid inheriting user-configured MCP servers.
        cmd.append("--ignore-user-config")

        # Apply MCP config overrides as repeated --config key=value.
        mcp_config = request.mcp_config or self._mcp_config
        for key, value in mcp_config.items():
            cmd.extend(["--config", f"{key}={value}"])

        # Sandbox policy - never use --yolo or --dangerously-bypass-approvals-and-sandbox.
        # The documented flag is --sandbox with values read-only, workspace-write,
        # danger-full-access. Default is read-only (most restrictive).
        if self._sandbox_policy:
            cmd.extend(["--sandbox", self._sandbox_policy])

        return cmd

    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        if not self.is_available():
            raise AdapterUnavailableError(
                "Codex CLI is not installed or not on PATH. Install it from https://openai.com/codex"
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
        """Execute a standardized :class:`AgentRunRequest` through Codex.

        Returns a normalized :class:`AgentExecutionResult`.
        """
        start = time.monotonic()
        cmd = self._build_command(request)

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

        # Parse NDJSON events (one JSON object per line).
        # Codex codex exec --json emits lifecycle events:
        #   thread.started, turn.started, item.started, item.completed,
        #   turn.completed, turn.failed, error
        # Tool calls appear as function_call items nested under item.started/item.completed.
        events = parse_ndjson_events(raw_stdout)
        output_parts, tool_invocations = self._parse_codex_events(events, request)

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

    def _parse_codex_events(
        self, events: list[dict[str, Any]], request: AgentRunRequest
    ) -> tuple[list[str], list[NormalizedToolInvocation]]:
        """Parse Codex NDJSON events.

        Returns (output_parts, tool_invocations). Tool calls appear as
        ``function_call`` items or ``mcp_tool_call`` items nested under
        ``item.started``/``item.completed`` events.
        Other item types (command, file_change, etc.) are not MCP tool
        invocations and are ignored.
        """
        output_parts: list[str] = []
        tool_invocations: list[NormalizedToolInvocation] = []

        # Reset per-run state.
        self._seen_call_ids = set()
        self._pending_invocations = {}

        for event in events:
            event_type = event.get("type")
            if event_type in ("item.started", "item.completed"):
                item = event.get("item")
                if isinstance(item, dict):
                    item_type = item.get("type")
                    if item_type == "message":
                        self._process_codex_message_item(item, output_parts)
                    elif item_type == "mcp_tool_call":
                        self._process_codex_mcp_tool_call(
                            item, event_type, tool_invocations, request
                        )
                    elif item_type == "function_call":
                        invocation = self._extract_codex_tool_invocation(
                            item, request, self._seen_call_ids
                        )
                        if invocation is not None:
                            tool_invocations.append(invocation)
                    # Other item types (command, file_change, etc.) are not
                    # MCP tool invocations and are ignored here.
            # turn.failed and error events indicate failures but do not
            # produce tool invocations.

        # Flush any pending (started but not completed) invocations so they
        # are not discarded when a run ends before completion.
        for pending in self._pending_invocations.values():
            tool_invocations.append(self._build_mcp_invocation(pending, request))

        return output_parts, tool_invocations

    def _process_codex_mcp_tool_call(
        self,
        item: dict[str, Any],
        event_type: str,
        tool_invocations: list[NormalizedToolInvocation],
        request: AgentRunRequest,
    ) -> None:
        """Process a single Codex mcp_tool_call item.

        Correlates ``item.started`` and ``item.completed`` events by
        ``item.id`` so a single invocation produces one normalized record.
        Preserves server identity, tool name, arguments, result/error
        metadata, and execution status.
        """
        item_id = item.get("id")
        tool_name = item.get("tool")

        if not item_id or not isinstance(tool_name, str):
            return

        # Build the invocation data from this event.
        invocation_data = {
            "item_id": item_id,
            "tool_name": tool_name,
            "server": item.get("server"),
            "status": item.get("status"),
            "arguments": item.get("arguments") if isinstance(item.get("arguments"), dict) else None,
            "result": item.get("result"),
            "error": item.get("error"),
            "raw_event": item,
        }

        if event_type == "item.completed" and item_id in self._seen_call_ids:
            # This is the completed event for an already-started invocation.
            # Update the existing invocation with completion data.
            for inv in tool_invocations:
                if inv.call_id == item_id:
                    inv.status = item.get("status") or inv.status
                    if item.get("result") is not None:
                        inv.result = item.get("result")
                    if item.get("error") is not None:
                        inv.error = item.get("error")
                    inv.raw_event = item
                    inv.raw_event_type = "mcp_tool_call.completed"
                    break
            return

        # Not yet seen - register as pending or create immediately.
        self._seen_call_ids.add(item_id)

        if event_type == "item.started":
            # Store as pending; may be completed by a later event.
            self._pending_invocations[item_id] = invocation_data
        else:
            # item.completed without a prior started event - create directly.
            tool_invocations.append(self._build_mcp_invocation(invocation_data, request))

    def _build_mcp_invocation(
        self,
        pending: dict[str, Any],
        request: AgentRunRequest,
    ) -> NormalizedToolInvocation:
        """Build a NormalizedToolInvocation from pending mcp_tool_call data."""
        return NormalizedToolInvocation(
            agent=self.name,
            provider_tool_name=pending["tool_name"],
            normalized_tool_name=pending["tool_name"],
            server=pending.get("server"),
            call_id=pending["item_id"],
            message_id=pending["item_id"],
            session_id=request.run_id,
            status=pending.get("status"),
            safe_arguments=pending.get("arguments"),
            result=pending.get("result"),
            error=pending.get("error"),
            raw_event_type="mcp_tool_call",
            raw_event=pending.get("raw_event"),
        )

    def _process_codex_message_item(
        self,
        item: dict[str, Any],
        output_parts: list[str],
    ) -> None:
        """Extract text content from a Codex message item."""
        content = item.get("content")
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "output_text":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    output_parts.append(text_val)
            elif block_type == "reasoning_content":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    output_parts.append(text_val)

    def _extract_codex_tool_invocation(
        self,
        item: dict[str, Any],
        request: AgentRunRequest,
        seen_call_ids: set[str],
    ) -> NormalizedToolInvocation | None:
        """Extract a single tool invocation from a Codex function_call item.

        Returns None if the item is not a valid tool invocation or is a
        duplicate.
        """
        tool_name = item.get("name")
        if not isinstance(tool_name, str):
            return None

        call_id = item.get("call_id") or item.get("id")
        if call_id is None:
            return None
        call_id_str = str(call_id)
        if call_id_str in seen_call_ids:
            return None
        seen_call_ids.add(call_id_str)

        return NormalizedToolInvocation(
            agent=self.name,
            provider_tool_name=tool_name,
            normalized_tool_name=tool_name,
            call_id=call_id,
            message_id=item.get("id") or item.get("message_id"),
            session_id=request.run_id,
            status=item.get("status") or "in_progress",
            safe_arguments=(
                item.get("arguments") if isinstance(item.get("arguments"), dict) else None
            ),
            raw_event_type="function_call",
            raw_event=item,
        )

    def __repr__(self) -> str:
        return f"CodexAdapter(session_id={self._session_id!r})"
