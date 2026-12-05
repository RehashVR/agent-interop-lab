"""Benchmark execution engine.

Orchestrates benchmark trials across agent adapters:

1. Loads a benchmark suite.
2. Selects an agent adapter.
3. Creates an isolated trial workspace.
4. Configures the controlled MCP environment.
5. Executes the same task through the selected adapter.
6. Captures provider-specific and normalized evidence.
7. Performs independent verification.
8. Calculates raw metrics.
9. Persists the trial report.
10. Aggregates results across trials.

Sequential execution by default to avoid resource contention between trials.
Parallel execution only through an explicit option with isolated workspaces
and independent MCP stores.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from ..adapters.base import Adapter, AgentRunRequest
from ..adapters.claude_code import ClaudeCodeAdapter
from ..adapters.codex import CodexAdapter
from ..adapters.mock import BenchmarkMockAdapter
from ..adapters.opencode import OpenCodeAdapter
from ..core.config import AppConfig
from ..core.exceptions import AdapterUnavailableError
from ..mcp.opencode_integration_harness import MCPIntegrationHarness
from .models import (
    BenchmarkSuite,
    BenchmarkSuiteResult,
    BenchmarkTask,
    BenchmarkTaskStatus,
    BenchmarkTrialResult,
    ExpectedToolInvocation,
)
from .scoring import compute_suite_result


class BenchmarkOrchestratorError(Exception):
    """Raised when benchmark execution cannot proceed."""


class BenchmarkOrchestrator:
    """Orchestrates benchmark trials across agent adapters."""

    def __init__(
        self,
        allow_subprocess_servers: bool = False,
        live_authorized: bool = False,
    ) -> None:
        self.allow_subprocess_servers = allow_subprocess_servers
        self.live_authorized = live_authorized
        self.config = AppConfig()
        self.config.ensure_dirs()
        self.benchmarks_dir = self.config.interop_dir / "benchmarks"
        self.benchmarks_dir.mkdir(parents=True, exist_ok=True)

    def _select_adapter(self, adapter_name: str) -> Adapter:
        if adapter_name == "mock":
            return BenchmarkMockAdapter()
        if adapter_name == "opencode":
            return OpenCodeAdapter()
        if adapter_name == "claude_code":
            return ClaudeCodeAdapter()
        if adapter_name == "codex":
            return CodexAdapter()
        raise BenchmarkOrchestratorError(f"Unknown adapter '{adapter_name}'")

    async def run_trial(
        self,
        suite: BenchmarkSuite,
        task: BenchmarkTask,
        adapter: Adapter,
        trial_index: int = 0,
        repetition: int = 0,
    ) -> BenchmarkTrialResult:
        """Execute a single benchmark trial and return its result.

        Each trial creates an isolated temp project directory, configures
        the controlled MCP record server, executes the task through the
        adapter, performs independent verification, and persists evidence.
        """
        trial_id = f"{suite.id}-{task.id}-{adapter.name}-{trial_index}-{repetition}"

        # Create temp project directory.
        temp_project = Path(tempfile.mkdtemp(prefix=f"bench-{task.id}-"))
        try:
            return await self._run_trial_in_project(
                suite=suite,
                task=task,
                adapter=adapter,
                trial_id=trial_id,
                temp_project=temp_project,
            )
        finally:
            # Clean up temp project but preserve persistent evidence already
            # written to .interop/benchmarks/<run_id>/.
            self._cleanup_temp_project(temp_project)

    async def _run_trial_in_project(
        self,
        suite: BenchmarkSuite,
        task: BenchmarkTask,
        adapter: Adapter,
        trial_id: str,
        temp_project: Path,
    ) -> BenchmarkTrialResult:
        """Execute a single trial within a temp project directory."""
        start = time.monotonic()

        # Create harness for MCP server management.
        harness = MCPIntegrationHarness(temp_project=temp_project)
        harness.temp_project.mkdir(parents=True, exist_ok=True)

        # Create workspace-level persistent run directory.
        harness._persistent_run_dir = self.benchmarks_dir / trial_id
        harness._persistent_run_dir.mkdir(parents=True, exist_ok=True)

        # Configure MCP record server.
        harness._temp_storage_dir = temp_project / "interop_runs"
        harness._temp_storage_dir.mkdir(parents=True, exist_ok=True)

        # Build the task prompt from task instructions + expected fields.
        prompt = self._build_task_prompt(task)

        # Build agent run request.
        request = self._build_agent_request(
            task=task,
            prompt=prompt,
            resolved_model=None,  # No live model by default
            timeout_seconds=task.timeout_seconds,
            run_id=trial_id,
        )

        # Execute through adapter.
        tool_invocations: list[dict[str, Any]] = []
        exit_code: int | None = None
        assistant_response_status = "not_received"
        assistant_response: str | None = None
        diagnostics: dict[str, Any] = {}
        raw_events: list[dict[str, Any]] = []
        status = BenchmarkTaskStatus.ERROR
        error: str | None = None

        try:
            adapter_result = await adapter.run_request(request)
            duration = time.monotonic() - start

            tool_invocations = [
                {
                    "name": inv.provider_tool_name,
                    "arguments": inv.safe_arguments,
                    "call_id": inv.call_id,
                    "message_id": inv.message_id,
                }
                for inv in adapter_result.tool_invocations
            ]

            exit_code = adapter_result.exit_code
            assistant_response_status = adapter_result.assistant_response_status
            assistant_response = adapter_result.assistant_response
            diagnostics = adapter_result.diagnostics
            raw_events = adapter_result.raw_events

            if adapter_result.status == "success":
                status = BenchmarkTaskStatus.PASSED
            elif adapter_result.status == "timeout":
                status = BenchmarkTaskStatus.TIMEOUT
            elif adapter_result.status == "error":
                status = BenchmarkTaskStatus.ERROR
            else:
                status = BenchmarkTaskStatus.FAILED

        except Exception as exc:  # pragma: no cover - defensive
            duration = time.monotonic() - start
            status = BenchmarkTaskStatus.ERROR
            error = str(exc)
            diagnostics = {"error": str(exc), "error_type": exc.__class__.__name__}

        # Independent verification: inspect persistent test store.
        verification_passed = False
        verification_detail = None
        try:
            verification = harness.verify_record(
                expected_payload=task.expected_payload,
            )
            verification_passed = verification.get("verification_passed", False)
            verification_detail = verification.get("error")
        except Exception as exc:  # pragma: no cover - defensive
            verification_detail = str(exc)

        # Build trial result.
        trial = BenchmarkTrialResult(
            trial_id=trial_id,
            suite_id=suite.id,
            task_id=task.id,
            task_category=task.category,
            agent=adapter.name,
            model=diagnostics.get("model", "unknown"),
            cli_version=None,
            adapter_version=None,
            workspace=str(temp_project),
            mcp_server_config=None,
            mcp_isolation_verified=adapter.mcp_isolation_verified
            if hasattr(adapter, "mcp_isolation_verified")
            else False,
            permission_policy=request.permission_policy,
            duration_seconds=duration,
            exit_code=exit_code,
            assistant_response_status=assistant_response_status,
            assistant_response=assistant_response,
            tool_invocations=tool_invocations,
            diagnostics=diagnostics,
            verification_passed=verification_passed,
            verification_detail=verification_detail,
            raw_events=raw_events,
            status=status,
            error=error,
        )

        # Persist trial report.
        self._persist_trial_report(trial, suite)

        return trial

    def _build_task_prompt(self, task: BenchmarkTask) -> str:
        """Build the task prompt from task instructions."""
        prompt_parts = [task.instructions]

        # Include expected invocations in prompt for Mock adapter parsing
        if task.expected_invocations:
            for inv in task.expected_invocations:
                # Include tool name explicitly for the Mock adapter's regex
                prompt_parts.append(f"Use the MCP tool '{inv.tool_name}' to")
                # Include tool name and arguments in a format the Mock adapter can parse
                if inv.expected_arguments is not None:
                    # Separate metadata (tool, server) from actual tool arguments
                    # to avoid nested JSON in the regex parsing
                    args_for_tool = {
                        k: v
                        for k, v in inv.expected_arguments.items()
                        if k not in ("payload",)  # Exclude nested payload objects
                    }
                    if inv.tool_server:
                        args_for_tool["server"] = inv.tool_server
                    # Note: tool name is provided via "Use the MCP tool 'X' to" line
                    prompt_parts.append(f"Expected arguments: {json.dumps(args_for_tool)}")

        # Legacy fields for backward compatibility
        if task.expected_arguments:
            prompt_parts.append(f"Expected arguments: {json.dumps(task.expected_arguments)}")
        if task.expected_payload:
            prompt_parts.append(f"Expected payload: {json.dumps(task.expected_payload)}")

        return "\n".join(prompt_parts)

    def _build_agent_request(
        self,
        task: BenchmarkTask,
        prompt: str,
        resolved_model: str | None,
        timeout_seconds: int,
        run_id: str,
    ) -> AgentRunRequest:
        """Build an AgentRunRequest from task data."""
        return AgentRunRequest(
            task=prompt,
            workspace=str(Path(tempfile.mkdtemp())),
            model=resolved_model or "",
            timeout_seconds=task.timeout_seconds,
            permission_policy="manual",
            mcp_config=None,
            run_id=run_id,
        )

    def _cleanup_temp_project(self, temp_project: Path) -> None:
        """Clean up temp project directory without deleting persistent evidence."""
        if temp_project.exists():
            shutil.rmtree(temp_project, ignore_errors=True)

    def _persist_trial_report(
        self,
        trial: BenchmarkTrialResult,
        suite: BenchmarkSuite,
    ) -> Path:
        """Persist trial report to .interop/benchmarks/<run_id>/."""
        trial_dir = self.benchmarks_dir / trial.trial_id
        trial_dir.mkdir(parents=True, exist_ok=True)
        path = trial_dir / "trial.json"
        try:
            path.write_text(trial.model_dump_json(indent=2), encoding="utf-8")
        except OSError as exc:
            raise BenchmarkOrchestratorError(
                f"Failed to write trial report to {path}: {exc}"
            ) from exc
        return path

    async def run_suite(
        self,
        suite: BenchmarkSuite,
        agent_name: str,
        model: str | None = None,
        repetition: int = 1,
        parallel: bool = False,
    ) -> BenchmarkSuiteResult:
        """Run a complete benchmark suite against one agent.

        Runs each task `repetition` times. Sequential by default; parallel
        execution only through explicit option with isolated workspaces.
        """
        adapter = self._select_adapter(agent_name)
        if not adapter.is_available():
            raise AdapterUnavailableError(
                f"Adapter '{agent_name}' is not available in this environment"
            )

        trial_results: list[BenchmarkTrialResult] = []

        if parallel:
            # Parallel execution with isolated workspaces.
            tasks_to_run = []
            for task in suite.tasks:
                for rep in range(repetition):
                    tasks_to_run.append((task, rep))
            results = await asyncio.gather(
                *[
                    self.run_trial(suite, task, adapter, i, rep)
                    for i, (task, rep) in enumerate(tasks_to_run)
                ]
            )
            trial_results = list(results)
        else:
            # Sequential execution (default).
            for task in suite.tasks:
                for rep in range(repetition):
                    trial_index = len(trial_results)
                    trial = await self.run_trial(suite, task, adapter, trial_index, rep)
                    trial_results.append(trial)

        # Build task expectations mapping for scoring
        task_expectations: dict[str, list[ExpectedToolInvocation]] = {}
        for task in suite.tasks:
            if task.expected_invocations:
                task_expectations[task.id] = task.expected_invocations

        return compute_suite_result(
            suite_id=suite.id,
            suite_version=suite.version,
            suite_name=suite.id,
            trial_results=trial_results,
            task_expectations=task_expectations,
        )
