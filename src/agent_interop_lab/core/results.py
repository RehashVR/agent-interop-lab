"""Result datamodels for workflow executions."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class AssertionResult(BaseModel):
    """The outcome of evaluating a single assertion."""

    type: str
    value: Any
    passed: bool
    detail: Optional[str] = None


class FailureCategory(str, Enum):
    """Classification of why a run did not complete successfully."""

    assertion_failure = "assertion_failure"
    adapter_error = "adapter_error"
    timeout = "timeout"
    validation_error = "validation_error"
    authorization_error = "authorization_error"
    unknown = "unknown"


class Metrics(BaseModel):
    """Measured execution metrics. Unavailable fields are omitted or None."""

    task_completed: Optional[bool] = None
    assertion_pass_rate: Optional[float] = None
    execution_duration_seconds: Optional[float] = None
    tool_calls_observed: Optional[int] = None
    token_usage: Optional[dict[str, Any]] = None
    estimated_cost_usd: Optional[float] = None
    failure_category: Optional[FailureCategory] = None
    timeout_occurred: bool = False


class RunResult(BaseModel):
    """A complete workflow execution record, stored as JSON."""

    run_id: str = Field(default_factory=lambda: str(uuid4()))
    schema_version: int = 1
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    workflow_id: str
    workflow_name: str
    adapter: str
    agent_id: Optional[str] = None

    interop_version: str
    python_version: str

    prompt_stored: bool = False
    prompt: Optional[str] = None

    timeout_seconds: int
    assertions: list[AssertionResult] = []
    metrics: Metrics = Field(default_factory=Metrics)
    error: Optional[str] = None
    error_type: Optional[str] = None

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)

    @classmethod
    def from_json(cls, data: str) -> "RunResult":
        return cls.model_validate_json(data)
