"""Tests for MockAdapter."""

from __future__ import annotations

import pytest

from agent_interop_lab.adapters.mock import MockAdapter


def test_mock_available():
    adapter = MockAdapter()
    assert adapter.name == "mock"
    assert adapter.is_available() is True


@pytest.mark.asyncio
async def test_mock_run_deterministic():
    adapter = MockAdapter(response="interop demo passed")
    result = await adapter.run("any prompt", 60)
    assert result.adapter == "mock"
    assert result.output == "interop demo passed"
    assert result.succeeded is True
    assert result.exit_code == 0
    assert result.error is None


@pytest.mark.asyncio
async def test_mock_custom_response():
    adapter = MockAdapter(response="custom result")
    result = await adapter.run("prompt", 5)
    assert result.output == "custom result"
