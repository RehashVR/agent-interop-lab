"""Benchmark suite loading.

Loads versioned benchmark suite definitions from YAML files. The suite
schema intentionally mirrors the existing workflow schema
(src/agent_interop_lab/core/workflow.py) so that suite loading and
validation reuse consistent patterns.
"""

from __future__ import annotations

from pathlib import Path

import yaml  # type: ignore[import-untyped]

from .models import BenchmarkSuite


class BenchmarkSuiteError(Exception):
    """Raised when a benchmark suite cannot be loaded or validated."""


def load_benchmark_suite(path: str | Path) -> BenchmarkSuite:
    """Load and validate a benchmark suite YAML file.

    Raises BenchmarkSuiteError if the file cannot be read, parsed, or
    validated.
    """
    suite_path = Path(path)
    if not suite_path.is_file():
        raise BenchmarkSuiteError(f"Benchmark suite file not found: {suite_path}")
    try:
        text = suite_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BenchmarkSuiteError(f"Cannot read suite file {suite_path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise BenchmarkSuiteError(f"Invalid YAML in suite file {suite_path}: {exc}") from exc
    if data is None:
        raise BenchmarkSuiteError(f"Benchmark suite file {suite_path} is empty")
    try:
        return BenchmarkSuite.model_validate(data)
    except Exception as exc:
        if isinstance(exc, Exception):
            raise BenchmarkSuiteError(
                f"Benchmark suite validation failed for {suite_path}: {exc}"
            ) from exc
        raise


def discover_suite_files(directory: str | Path) -> list[Path]:
    """Discover all benchmark suite YAML files in a directory."""
    suite_dir = Path(directory)
    if not suite_dir.is_dir():
        return []
    return sorted(suite_dir.glob("*.yaml")) + sorted(suite_dir.glob("*.yml"))


__all__ = [
    "BenchmarkSuiteError",
    "discover_suite_files",
    "load_benchmark_suite",
]
