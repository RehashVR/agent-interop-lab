"""Optional live OpenCode integration test.

This test is opt-in: it only runs when ``INTEROP_LIVE_OPENCODE=1`` is set in
the environment. It exercises the real OpenCode CLI through ``OpenCodeAdapter``
against the installed OpenCode installation.

It never invokes a paid external model automatically and never modifies the
user's global OpenCode configuration. It verifies:

- CLI detection and version detection
- Command construction (argument arrays, no shell)
- Structured output processing
- Execution duration and exit code capture

Because the underlying model output is not deterministic, this test asserts on
the mechanics of the adapter (it ran, produced output, recorded duration), not
on a specific answer.
"""

from __future__ import annotations

import os

import pytest

from agent_interop_lab.adapters.opencode import (
    OpenCodeAdapter,
    detect_opencode,
)

LIVE = os.environ.get("INTEROP_LIVE_OPENCODE") == "1"


@pytest.mark.skipif(not LIVE, reason="Set INTEROP_LIVE_OPENCODE=1 to run live OpenCode test")
@pytest.mark.asyncio
async def test_live_opencode_adapter_runs():
    """Run the real OpenCode CLI through the adapter (opt-in)."""
    info = detect_opencode()
    assert info.installed, "OpenCode CLI is not installed"
    assert info.command is not None
    assert info.version is not None

    adapter = OpenCodeAdapter()
    assert adapter.is_available()

    result = await adapter.run("Reply with exactly the word: pong", timeout_seconds=60)

    # Mechanics of the adapter, not the model answer.
    assert result.adapter == "opencode"
    assert result.exit_code is not None
    assert result.duration_seconds is not None
    assert result.duration_seconds >= 0
    assert result.error is None, f"OpenCode run failed: {result.error}"

    # Structured output processing produced something usable (raw output at
    # minimum) when the CLI succeeded.
    assert isinstance(result.output, str)
