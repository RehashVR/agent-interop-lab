"""HTML report rendering using Jinja2."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..core.results import RunResult

_TEMPLATE_DIR = Path(__file__).parent / "templates"


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def render(result: RunResult) -> str:
    """Render a run result as a professional HTML report."""
    env = _env()
    template = env.get_template("report.html")
    return template.render(result=result)
