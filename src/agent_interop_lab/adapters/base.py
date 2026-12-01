"""Adapter interface and shared result model."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class ToolCall(BaseModel):
    """An observed tool call (actual evidence, not inferred usage)."""

    name: str
    arguments: dict[str, Any] | None = None


class AdapterResult(BaseModel):
    """The result of a single adapter execution."""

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
