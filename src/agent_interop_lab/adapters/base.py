"""Adapter interface and shared result model for cross-agent interoperability."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentRunRequest(BaseModel):
    """Standardized request to execute a task through an agent adapter."""

    task: str
    workspace: str
    model: str
    timeout_seconds: int = 60
    permission_policy: str = "manual"
    mcp_config: dict[str, Any] | None = None
    run_id: str
    env_overrides: dict[str, str] = Field(default_factory=dict)


class NormalizedToolInvocation(BaseModel):
    """Normalized tool-invocation evidence from any provider.

    Keeps raw provider evidence separate from normalized interpretation so
    that a tool name such as ``execute`` is never silently mapped to
    ``create_test_record`` without independent evidence.
    """

    agent: str
    provider_tool_name: str
    server: str | None = None
    normalized_tool_name: str | None = None
    call_id: str | None = None
    message_id: str | None = None
    session_id: str | None = None
    status: str | None = None
    safe_arguments: dict[str, Any] | None = None
    result: Any | None = None
    error: Any | None = None
    raw_event_type: str | None = None
    raw_event: dict[str, Any] | None = None


class AgentExecutionResult(BaseModel):
    """Normalized execution result from any agent adapter."""

    agent: str
    exit_code: int | None = None
    session_id: str | None = None
    assistant_response_status: str = "not_received"
    assistant_response: str | None = None
    duration_seconds: float | None = None
    provider_event_count: int = 0
    tool_invocations: list[NormalizedToolInvocation] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    status: Literal["success", "failure", "error", "timeout"] = "error"
    raw_events: list[dict[str, Any]] = Field(default_factory=list)


class ToolCall(BaseModel):
    """An observed tool call (actual evidence, not inferred usage)."""

    name: str
    arguments: dict[str, Any] | None = None


class AdapterResult(BaseModel):
    """The result of a single adapter execution.

    Kept for backward compatibility with existing OpenCode and Mock adapters.
    New code should use :class:`AgentExecutionResult` when possible.
    """

    adapter: str
    output: str = ""
    structured: Any | None = None
    duration_seconds: float | None = None
    tool_calls: list[ToolCall] = []
    token_usage: dict[str, Any] | None = None
    exit_code: int | None = None
    error: str | None = None
    error_type: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None and self.exit_code in (None, 0)


class Adapter(ABC):
    """Interface for agent adapters.

    Implementations must not expose credentials in logs or error messages,
    must use argument arrays for subprocess execution (never shell strings),
    and must enforce execution timeouts.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable adapter name."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the adapter can execute in this environment."""

    @abstractmethod
    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        """Execute a prompt through the agent and return an AdapterResult."""

    @abstractmethod
    async def run_request(self, request: AgentRunRequest) -> AgentExecutionResult:
        """Execute a standardized :class:`AgentRunRequest` through the agent.

        Returns a normalized :class:`AgentExecutionResult`.
        """
