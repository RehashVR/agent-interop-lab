"""MockAdapter — deterministic, API-key-free adapter for offline testing."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Literal, cast

from ..adapters.base import (
    Adapter,
    AdapterResult,
    AgentExecutionResult,
    AgentRunRequest,
    NormalizedToolInvocation,
    ToolCall,
)


class MockAdapter(Adapter):
    """Deterministic adapter that returns a canned response.

    Safe to run without any credentials or network access. Useful for
    testing the engine, assertions, storage, and reporting offline.

    For benchmark tasks, parses the prompt for expected tool invocations
    and simulates them deterministically.

    Important: The Mock adapter does NOT perform real MCP tool execution
    or persistent side-effect verification. It only simulates tool
    invocations for testing the scoring engine. Metrics that require
    real MCP execution or independent verification are set to None.
    """

    name = "mock"

    def __init__(
        self,
        response: str | None = None,
        benchmark_mode: bool = False,
    ) -> None:
        self._response = response or "interop demo passed"
        self._benchmark_mode = benchmark_mode

    def is_available(self) -> bool:
        return True

    async def run(
        self,
        prompt: str,
        timeout_seconds: int,
    ) -> AdapterResult:
        # Simulate a small deterministic execution delay.
        await asyncio.sleep(0.01)

        if self._benchmark_mode:
            # Parse expected tool calls from prompt and simulate them.
            tool_calls = self._parse_expected_tool_calls(prompt)
            output = self._build_benchmark_output(prompt, tool_calls)
            adapter_tool_calls = [
                ToolCall(name=tc.get("name", "unknown"), arguments=tc.get("arguments"))
                for tc in tool_calls
            ]
            return AdapterResult(
                adapter=self.name,
                output=output,
                duration_seconds=0.01,
                exit_code=0,
                tool_calls=adapter_tool_calls,
            )

        return AdapterResult(
            adapter=self.name,
            output=self._response,
            duration_seconds=0.01,
            exit_code=0,
        )

    async def run_request(self, request: AgentRunRequest) -> AgentExecutionResult:
        """Execute a standardized :class:`AgentRunRequest` through the mock.

        Returns a normalized :class:`AgentExecutionResult`.
        """
        await asyncio.sleep(0.01)

        if self._benchmark_mode:
            tool_calls = self._parse_expected_tool_calls(request.task)
            invocations = self._build_normalized_invocations(tool_calls, request.run_id)
            output = self._build_benchmark_output(request.task, tool_calls)
            status: Literal["success", "failure", "error", "timeout"] = "success"

            # Add benchmark diagnostics for scoring
            # Mock adapter simulates MCP tool execution but does NOT perform
            # independent side-effect verification. Metrics requiring real
            # verification are left as None for the scoring engine to handle.
            diagnostics = self._compute_diagnostics(tool_calls)

            return AgentExecutionResult(
                agent=self.name,
                exit_code=0,
                session_id=request.run_id,
                assistant_response_status="received",
                assistant_response=output,
                duration_seconds=0.01,
                provider_event_count=len(tool_calls),
                tool_invocations=invocations,
                diagnostics=diagnostics,
                status=status,
                raw_events=[],
            )

        # Non-benchmark mode
        return AgentExecutionResult(
            agent=self.name,
            exit_code=0,
            session_id=request.run_id,
            assistant_response_status="received",
            assistant_response=self._response,
            duration_seconds=0.01,
            provider_event_count=0,
            tool_invocations=[],
            diagnostics={},
            status="success",
            raw_events=[],
        )

    def _normalize_json_string(self, s: str) -> str:
        """Convert single-quoted JSON-like strings to valid JSON."""
        result = []
        in_double_quote = False
        in_single_quote = False
        i = 0
        while i < len(s):
            c = s[i]
            if c == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
                result.append(c)
            elif c == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
                result.append('"')
            else:
                result.append(c)
            i += 1
        return "".join(result)

    def _safe_json_loads(self, s: str) -> dict[str, Any] | None:
        """Safely parse JSON, handling single-quoted strings."""
        try:
            return cast(dict[str, Any], json.loads(s))
        except json.JSONDecodeError:
            try:
                normalized = self._normalize_json_string(s)
                return cast(dict[str, Any], json.loads(normalized))
            except json.JSONDecodeError:
                return None

    def _parse_expected_tool_calls(self, prompt: str) -> list[dict[str, Any]]:
        """Parse expected tool calls from the benchmark task prompt.

        The prompt contains lines like:
        - "Use the MCP tool 'create_test_record' to..."
        - "Expected arguments: {\"tool\": \"create_test_record\", \"server\": \"...\", ...}"
        - "Expected payload: {...}"
        """
        tool_calls: list[dict[str, Any]] = []

        # Find all "Use the MCP tool 'X' to" patterns
        tool_name_matches = list(re.finditer(r"Use the MCP tool '([^']+)'", prompt))

        # Find all "Expected arguments:" patterns
        # Stop at next "Expected", "Use the MCP tool", or end of string
        args_matches = list(
            re.finditer(
                r"Expected arguments:\s*(\{.*?\})"
                r"(?:\n(?:Expected|Use the MCP tool)|\Z)",
                prompt,
                re.DOTALL,
            )
        )

        # Match each tool name with its corresponding arguments
        for i, tool_match in enumerate(tool_name_matches):
            tool_name = tool_match.group(1)
            args = None

            # Find the corresponding args match (next one after this tool name)
            if i < len(args_matches):
                args_match = args_matches[i]
                raw_args = self._safe_json_loads(args_match.group(1))
                if raw_args is not None:
                    # Keep all fields including server for scoring comparison
                    args = raw_args

            if args is not None:
                # Keep server field for scoring comparison
                tool_calls.append(
                    {
                        "name": tool_name,
                        "arguments": args,
                    }
                )
            else:
                # Tool name found but no args - use empty dict
                tool_calls.append(
                    {
                        "name": tool_name,
                        "arguments": {},
                    }
                )

        # Also check for "Expected arguments:" patterns without preceding tool name
        # (for backward compatibility)
        if not tool_calls:
            for args_match in args_matches:
                args = self._safe_json_loads(args_match.group(1))
                if args is not None:
                    tool_name = args.get("tool") or "create_test_record"
                    # Keep server for scoring comparison
                    tool_calls.append(
                        {
                            "name": tool_name,
                            "arguments": args,
                        }
                    )

        # Also check for "Expected payload:" which may contain tool call info
        if not tool_calls:
            payload_match = re.search(
                r"Expected payload:\s*(\{.*?\})(?:\nExpected|\Z)", prompt, re.DOTALL
            )
            if payload_match:
                payload = self._safe_json_loads(payload_match.group(1))
                if payload is not None:
                    if "execution_id" in payload or "record_id" in payload:
                        inferred_name = "create_test_record"
                        tool_calls.append(
                            {
                                "name": inferred_name,
                                "arguments": {
                                    "execution_id": payload.get("execution_id", "bench_exec"),
                                    "record_id": payload.get("record_id", "bench_rec"),
                                    "payload": {
                                        k: v
                                        for k, v in payload.items()
                                        if k not in ("execution_id", "record_id")
                                    },
                                },
                            }
                        )

        return tool_calls

    def _build_normalized_invocations(
        self,
        tool_calls: list[dict[str, Any]],
        run_id: str,
    ) -> list[NormalizedToolInvocation]:
        """Build NormalizedToolInvocation objects from parsed tool calls."""
        invocations: list[NormalizedToolInvocation] = []
        for i, tc in enumerate(tool_calls):
            invocations.append(
                NormalizedToolInvocation(
                    agent=self.name,
                    provider_tool_name=tc.get("name", "unknown"),
                    normalized_tool_name=tc.get("name", "unknown"),
                    call_id=f"{run_id}_call_{i}",
                    message_id=f"{run_id}_msg_{i}",
                    session_id=run_id,
                    status="completed",
                    safe_arguments=tc.get("arguments"),
                    raw_event_type="mock_benchmark",
                    raw_event={"tool_call": tc},
                )
            )
        return invocations

    def _build_benchmark_output(self, prompt: str, tool_calls: list[dict[str, Any]]) -> str:
        """Build a benchmark-appropriate response."""
        if tool_calls:
            parts = ["Benchmark task executed successfully."]
            for tc in tool_calls:
                args_json = json.dumps(tc.get("arguments", {}))
                parts.append(f"Invoked tool: {tc.get('name')} with arguments: {args_json}")
            return "\n".join(parts)
        return self._response

    def _compute_diagnostics(self, tool_calls: list[dict[str, Any]]) -> dict[str, float | None]:
        """Compute benchmark diagnostics for scoring.

        The Mock adapter simulates MCP tool execution but does NOT perform
        independent side-effect verification. Metrics that require real
        verification (side_effect_verification_rate) are left as None.

        Tool selection accuracy and argument accuracy are computed by the
        scoring engine based on the task's expected_invocations.
        """
        diagnostics: dict[str, float | None] = {}

        # MCP execution success rate: 1.0 if tool calls were made without error
        diagnostics["mcp_execution_success_rate"] = 1.0 if tool_calls else 0.0

        # Side-effect verification: NOT available for Mock adapter
        # (requires real MCP test store persistence and independent verification)
        diagnostics["side_effect_verification_rate"] = None

        # Tool selection accuracy and argument accuracy are computed by
        # the scoring engine based on expected_invocations from the task definition.
        # We do NOT compute them here from prompt parsing.

        return diagnostics


class BenchmarkMockAdapter(MockAdapter):
    """Mock adapter pre-configured for benchmark execution."""

    def __init__(self, response: str | None = None) -> None:
        super().__init__(response=response, benchmark_mode=True)


__all__ = [
    "BenchmarkMockAdapter",
    "MockAdapter",
]
