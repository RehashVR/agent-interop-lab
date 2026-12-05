"""Benchmarking package for Agent Interop Lab.

Provides benchmark data models, suite loading, execution orchestration,
scoring, and reporting for cross-agent interoperability testing.
"""

from .models import (
    BenchmarkCategory,
    BenchmarkResult,
    BenchmarkSuite,
    BenchmarkSuiteResult,
    BenchmarkTask,
    BenchmarkTaskStatus,
    BenchmarkTrialResult,
)
from .orchestrator import BenchmarkOrchestrator, BenchmarkOrchestratorError
from .reporting import (
    render_suite_html,
    render_suite_json,
    render_suite_markdown,
    render_trial_json,
    render_trial_markdown,
)
from .scoring import compute_suite_result, compute_trial_result
from .suite import BenchmarkSuiteError, discover_suite_files, load_benchmark_suite

__all__ = [
    "BenchmarkCategory",
    "BenchmarkOrchestrator",
    "BenchmarkOrchestratorError",
    "BenchmarkResult",
    "BenchmarkSuite",
    "BenchmarkSuiteError",
    "BenchmarkSuiteResult",
    "BenchmarkTask",
    "BenchmarkTaskStatus",
    "BenchmarkTrialResult",
    "compute_suite_result",
    "compute_trial_result",
    "discover_suite_files",
    "load_benchmark_suite",
    "render_suite_html",
    "render_suite_json",
    "render_suite_markdown",
    "render_trial_json",
    "render_trial_markdown",
]
