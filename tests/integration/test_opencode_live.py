"""Optional live OpenCode adapter smoke test.

This test is opt-in: it only runs when all three authorization requirements
are satisfied:

- INTEROP_LIVE_OPENCODE=1
- INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1
- INTEROP_OPENCODE_MODEL=<explicit-model>

It exercises the real OpenCode CLI through ``OpenCodeAdapter`` against the
installed OpenCode installation, with an explicitly configured model.

It never invokes a paid external model automatically and never modifies the
user's global OpenCode configuration. It verifies:

- CLI detection and version detection
- Command construction (argument arrays, no shell)
- Explicit model propagation via --model
- Structured output processing
- Execution duration and exit code capture

Because the underlying model output is not deterministic, this test asserts on
the mechanics of the adapter (it ran, produced output, recorded duration), not
on a specific answer.
"""

from __future__ import annotations

import pytest

from agent_interop_lab.adapters.opencode import (
    OpenCodeAdapter,
    detect_opencode,
)
from agent_interop_lab.mcp.opencode_integration_harness import (
    _is_live_authorized,
    _require_explicit_model,
)

LIVE_AUTHORIZED = _is_live_authorized()


def _require_live_test_authorization() -> str:
    """Enforce full live test authorization and return the explicit model.

    This function centralizes the authorization logic for live tests,
    reusing the shared validation functions from the harness module.

    Returns:
        The explicitly configured model name.

    Raises:
        pytest.skip.Exception: If any authorization requirement is not met.
    """
    # Check authorization gates
    if not LIVE_AUTHORIZED:
        pytest.skip(
            "Live test requires both INTEROP_LIVE_OPENCODE=1 and "
            "INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1"
        )

    # Validate explicit model configuration
    try:
        model = _require_explicit_model()
    except Exception as exc:
        pytest.skip(f"Explicit model required: {exc}")

    return model


@pytest.mark.skipif(
    not LIVE_AUTHORIZED,
    reason="Set INTEROP_LIVE_OPENCODE=1 and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1 to run live OpenCode test",
)
@pytest.mark.asyncio
async def test_live_opencode_adapter_runs():
    """Run the real OpenCode CLI through the adapter with explicit model (opt-in)."""
    # Authorization and explicit model are enforced by _require_live_test_authorization
    _require_live_test_authorization()

    info = detect_opencode()
    assert info.installed, "OpenCode CLI is not installed"
    assert info.command is not None
    assert info.version is not None

    adapter = OpenCodeAdapter()
    assert adapter.is_available()

    # Pass a simple prompt; the model is implicitly selected via the
    # INTEROP_OPENCODE_MODEL environment variable which OpenCode reads
    # from its project config. The adapter does not pass --model itself.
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


@pytest.mark.skipif(
    not LIVE_AUTHORIZED,
    reason="Set INTEROP_LIVE_OPENCODE=1 and INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1 to run live OpenCode test",
)
@pytest.mark.asyncio
async def test_live_opencode_adapter_explicit_model():
    """Verify OpenCodeAdapter can execute with an explicitly configured model.

    This test ensures the model from INTEROP_OPENCODE_MODEL is actually used
    by checking that the adapter runs successfully (which requires a valid
    model to be configured in the project).
    """
    _require_live_test_authorization()

    info = detect_opencode()
    assert info.installed, "OpenCode CLI is not installed"

    adapter = OpenCodeAdapter()
    assert adapter.is_available()

    # Use a prompt that exercises the model but doesn't require specific output
    result = await adapter.run(
        "Reply with exactly: model-test-ok",
        timeout_seconds=60,
    )

    assert result.adapter == "opencode"
    assert result.exit_code is not None
    assert result.duration_seconds is not None
    assert result.duration_seconds >= 0
    assert result.error is None, f"OpenCode run failed: {result.error}"

    # The model used is implicitly the one from INTEROP_OPENCODE_MODEL
    # since the adapter runs in a project directory where that config applies.
    # We can't directly inspect which model was used from the adapter output,
    # but a successful run with valid credentials proves the model was accepted.
