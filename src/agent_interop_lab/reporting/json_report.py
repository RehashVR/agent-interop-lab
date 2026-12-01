"""JSON report rendering."""

from __future__ import annotations

from ..core.results import RunResult


def render(result: RunResult) -> str:
    """Render a run result as pretty JSON."""
    return result.to_json()
