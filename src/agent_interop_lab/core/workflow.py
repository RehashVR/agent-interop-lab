"""Workflow model, versioned schema, and validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)
from pydantic import (
    ValidationError as PydanticValidationError,
)

from .exceptions import ValidationError, WorkflowError

SCHEMA_VERSION = 1

KNOWN_ADAPTERS = {"mock", "opencode", "claude_code", "codex"}


class AgentConfig(BaseModel):
    adapter: str

    @field_validator("adapter")
    @classmethod
    def _validate_adapter(cls, value: str) -> str:
        if value not in KNOWN_ADAPTERS:
            raise ValidationError(
                f"Unknown adapter '{value}'. Known adapters: {sorted(KNOWN_ADAPTERS)}"
            )
        return value


class TaskConfig(BaseModel):
    prompt: str


class AssertionConfig(BaseModel):
    type: str
    value: Any

    @field_validator("type")
    @classmethod
    def _validate_type(cls, value: str) -> str:
        known = {
            "output_contains",
            "output_regex",
            "file_exists",
            "file_contains",
            "json_value_equals",
        }
        if value not in known:
            raise ValidationError(f"Unknown assertion type '{value}'. Known types: {sorted(known)}")
        return value


class Workflow(BaseModel):
    schema_version: int = Field(ge=1)
    id: str
    name: str
    description: str = ""
    agent: AgentConfig
    task: TaskConfig
    timeout_seconds: int = Field(default=60, ge=1)
    assertions: list[AssertionConfig] = []

    @model_validator(mode="before")
    @classmethod
    def _check_schema_version(cls, data: Any) -> Any:
        if isinstance(data, dict):
            version = data.get("schema_version")
            if version is not None and version != SCHEMA_VERSION:
                raise ValidationError(
                    f"Unsupported schema_version {version!r}. Supported version: {SCHEMA_VERSION}"
                )
        return data

    @field_validator("id", "name")
    @classmethod
    def _non_empty(cls, value: str, info: Any) -> str:
        if not value or not value.strip():
            field_name = getattr(info, "field_name", "field")
            raise ValidationError(f"Workflow field '{field_name}' must not be empty")
        return value


def load_workflow(path: str | Path) -> Workflow:
    """Load and validate a workflow from a YAML file.

    Raises WorkflowError if the file cannot be read or parsed, and
    ValidationError if the workflow does not conform to the schema.
    """
    workflow_path = Path(path)
    if not workflow_path.is_file():
        raise WorkflowError(f"Workflow file not found: {workflow_path}")
    try:
        text = workflow_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise WorkflowError(f"Cannot read workflow file {workflow_path}: {exc}") from exc

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise WorkflowError(f"Invalid YAML in workflow file {workflow_path}: {exc}") from exc

    if data is None:
        raise WorkflowError(f"Workflow file {workflow_path} is empty")

    try:
        return Workflow.model_validate(data)
    except Exception as exc:
        # Pydantic v2 ValidationError -> re-raise as our ValidationError with context
        if isinstance(exc, PydanticValidationError):
            raise ValidationError(
                f"Workflow validation failed for {workflow_path}:\n{exc}"
            ) from exc
        raise
