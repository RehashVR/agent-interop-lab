"""Benchmark data models for Agent Interop Lab.

Defines structured models for benchmark suites, tasks, trials, and results.
All models follow existing project conventions (Pydantic v2, typed fields,
explicit validation, no automatic fallback to opaque defaults).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, cast

from pydantic import BaseModel, Field, field_validator


class BenchmarkCategory(str, Enum):
    """Benchmark task categories."""

    TOOL_DISCOVERY = "tool_discovery"
    ARGUMENT_CONSTRUCTION = "argument_construction"
    STRUCTURED_JSON_PAYLOAD = "structured_json_payload"
    SEQUENTIAL_WORKFLOW = "sequential_workflow"
    TOOL_RESULT_INTERPRETATION = "tool_result_interpretation"
    SIDE_EFFECT_VERIFICATION = "side_effect_verification"
    INVALID_ARGUMENTS_ERROR_HANDLING = "invalid_arguments_error_handling"
    TOOL_FAILURE_RECOVERY = "tool_failure_recovery"
    MULTI_STEP_WORKFLOW = "multi_step_workflow"
    UNKNOWN_TOOL_HANDLING = "unknown_tool_handling"


class BenchmarkTaskStatus(str, Enum):
    """Status of a benchmark task within a trial."""

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    TIMEOUT = "timeout"
    SKIPPED = "skipped"


class ExpectedToolInvocation(BaseModel):
    """An expected tool invocation for a benchmark task.

    Used to define what tool the agent should invoke, with what arguments,
    and on which MCP server. Multiple expected invocations can be defined
    for tasks that require sequential tool calls.
    """

    tool_name: str
    tool_server: str | None = None
    expected_arguments: dict[str, Any] | None = None
    # If True, the invocation must occur; if False, it's optional.
    required: bool = True


class BenchmarkTask(BaseModel):
    """A single benchmark task definition.

    Each task defines a deterministic agent behavior to measure, the
    expected tool invocations and side effects, and the assertions used
    to evaluate success.
    """

    id: str
    description: str
    instructions: str
    category: BenchmarkCategory = BenchmarkCategory.TOOL_DISCOVERY
    timeout_seconds: int = Field(default=60, ge=1)

    # Expected MCP tool invocation evidence (new explicit format)
    expected_invocations: list[ExpectedToolInvocation] = Field(default_factory=list)

    # Legacy fields (kept for backward compatibility)
    expected_tool_name: str | None = None
    expected_tool_server: str | None = None
    expected_arguments: dict[str, Any] | None = None
    require_tool_invocation: bool = False

    # Expected side effects (independent verification)
    expected_side_effect: str | None = None
    expected_payload: dict[str, Any] | None = None

    # MCP server requirements
    required_mcp_tools: list[str] = Field(default_factory=list)
    mcp_isolation_required: bool = False

    @field_validator("expected_invocations", mode="before")
    @classmethod
    def _normalize_expected_invocations(cls, value: Any) -> list[ExpectedToolInvocation]:
        """Accept both dict and ExpectedToolInvocation objects."""
        if isinstance(value, list):
            result: list[ExpectedToolInvocation] = []
            for item in value:
                if isinstance(item, dict):
                    result.append(ExpectedToolInvocation.model_validate(item))
                elif isinstance(item, ExpectedToolInvocation):
                    result.append(item)
            return result
        return cast(list[ExpectedToolInvocation], value)

    @field_validator("id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("task id must not be empty")
        return value


class BenchmarkSuite(BaseModel):
    """A versioned benchmark suite.

    A suite groups related benchmark tasks that share a common scenario
    and evaluation criteria. Suite definitions are versioned so that
    results can be compared across runs of the same version.
    """

    id: str
    version: str = "1.0.0"
    description: str = ""
    tasks: list[BenchmarkTask] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("suite id must not be empty")
        return value

    @field_validator("tasks")
    @classmethod
    def _non_empty_tasks(cls, value: list[BenchmarkTask]) -> list[BenchmarkTask]:
        if not value:
            raise ValueError("benchmark suite must contain at least one task")
        return value


class BenchmarkTrialResult(BaseModel):
    """The outcome of a single trial execution.

    Retains complete per-trial evidence so results can be audited
    independently of any aggregate summary.
    """

    trial_id: str
    suite_id: str
    task_id: str
    task_category: str
    agent: str
    model: str
    cli_version: str | None = None
    adapter_version: str | None = None
    workspace: str | None = None
    mcp_server_config: dict[str, Any] | None = None
    mcp_isolation_verified: bool = False
    permission_policy: str = "manual"
    execution_timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    duration_seconds: float | None = None

    # Execution evidence
    exit_code: int | None = None
    assistant_response_status: str = "not_received"
    assistant_response: str | None = None
    tool_invocations: list[dict[str, Any]] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)

    # Independent verification
    verification_passed: bool = False
    verification_detail: str | None = None

    # Raw events (sanitized)
    raw_events: list[dict[str, Any]] = Field(default_factory=list)

    status: BenchmarkTaskStatus = BenchmarkTaskStatus.ERROR
    error: str | None = None


class BenchmarkResult(BaseModel):
    """Aggregate result of a benchmark trial or suite.

    Retains complete per-trial results. Does not reduce outcomes to a
    single opaque score without also exposing the underlying measurements.
    """

    suite_id: str
    suite_version: str
    task_id: str
    agent: str
    model: str
    cli_version: str | None = None
    adapter_version: str | None = None
    mcp_isolation_verified: bool = False
    permission_policy: str = "manual"

    # Task outcome
    task_success: bool = False
    task_category: str = ""

    # Scoring metrics (None when not applicable / unavailable)
    tool_selection_accuracy: float | None = None
    argument_accuracy: float | None = None
    mcp_execution_success_rate: float | None = None
    side_effect_verification_rate: float | None = None

    # Latency
    mean_latency_seconds: float | None = None
    median_latency_seconds: float | None = None
    min_latency_seconds: float | None = None
    max_latency_seconds: float | None = None

    # Counts
    invocation_count: int = 0
    failure_count: int = 0
    timeout_count: int = 0
    incomplete_invocation_count: int = 0

    # Optional provider usage / cost (never fabricated)
    token_usage: dict[str, Any] | None = None
    estimated_cost_usd: float | None = None

    failure_category: str | None = None
    classification: str = "untested"

    # Reference to underlying trial evidence
    trial_results: list[BenchmarkTrialResult] = Field(default_factory=list)

    @field_validator("classification")
    @classmethod
    def _validate_classification(cls, value: str) -> str:
        allowed = {"untested", "passed", "failed", "error", "timeout", "partial"}
        if value not in allowed:
            raise ValueError(f"classification must be one of {sorted(allowed)}")
        return value


class BenchmarkSuiteResult(BaseModel):
    """Aggregate result of running a complete benchmark suite."""

    suite_id: str
    suite_version: str
    suite_name: str
    agent: str
    model: str
    mcp_isolation_verified: bool = False
    permission_policy: str = "manual"

    trial_results: list[BenchmarkTrialResult] = Field(default_factory=list)

    # Aggregate metrics
    total_tasks: int = 0
    completed_tasks: int = 0
    passed_tasks: int = 0
    failed_tasks: int = 0
    error_tasks: int = 0
    timeout_tasks: int = 0

    # Aggregate scores
    mean_task_success_rate: float | None = None
    mean_tool_selection_accuracy: float | None = None
    mean_argument_accuracy: float | None = None
    mean_mcp_execution_success_rate: float | None = None
    mean_side_effect_verification_rate: float | None = None
    mean_latency_seconds: float | None = None

    failure_category: str | None = None
    classification: str = "untested"

    @field_validator("classification")
    @classmethod
    def _validate_classification(cls, value: str) -> str:
        allowed = {"untested", "passed", "failed", "error", "timeout", "partial"}
        if value not in allowed:
            raise ValueError(f"classification must be one of {sorted(allowed)}")
        return value


__all__ = [
    "BenchmarkCategory",
    "BenchmarkResult",
    "BenchmarkSuite",
    "BenchmarkSuiteResult",
    "BenchmarkTask",
    "BenchmarkTaskStatus",
    "BenchmarkTrialResult",
    "ExpectedToolInvocation",
]
