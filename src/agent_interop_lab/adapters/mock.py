"""MockAdapter — deterministic, API-key-free adapter for offline testing."""

from __future__ import annotations

import asyncio

from .base import Adapter, AdapterResult


class MockAdapter(Adapter):
    """Deterministic adapter that returns a canned response.

    Safe to run without any credentials or network access. Useful for
    testing the engine, assertions, storage, and reporting offline.
    """

    name = "mock"

    def __init__(self, response: str | None = None) -> None:
        self._response = response or "interop demo passed"

    def is_available(self) -> bool:
        return True

    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        # Simulate a small deterministic execution delay.
        await asyncio.sleep(0.01)
        return AdapterResult(
            adapter=self.name,
            output=self._response,
            duration_seconds=0.01,
            exit_code=0,
        )
