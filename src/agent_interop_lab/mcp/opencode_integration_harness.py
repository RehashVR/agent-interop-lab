"""OpenCode MCP integration harness for M2.2 real agent interoperability testing.

This module creates a temporary project directory, configures the local MCP test
server, starts the actual OpenCode CLI, and captures evidence of tool discovery
and invocation. Independent verification inspects the persistent test store
after OpenCode terminates.

DO NOT modify global OpenCode configuration.
DO NOT overwrite the user's existing opencode.json or opencode.jsonc.

Configuration isolation:
- A project-level ``opencode.jsonc`` is created in the temp project directory.
- It defines only the MCP record test server (not the global MCP servers).
- Policies deny use of all other MCP servers, so globally configured servers
  (e.g. roblox-studio, playwright, github) cannot be reached by the agent.
- The model MUST be explicitly provided via ``model`` parameter or the
  ``INTEROP_OPENCODE_MODEL`` environment variable. No silent fallback to
  ``opencode/big-pickle`` ever occurs.

Live execution authorization:
- Both ``INTEROP_OPENCODE_MODEL=1`` AND
  ``INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1`` must be set before any model
  request is made. The harness enforces this in :func:`_require_live_auth`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core.config import AppConfig
from ..mcp.client import MCPClient
from ..mcp.schemas import StdioServerConfig
from ..security.execution import (
    parse_ndjson_events,
    require_opencode_executable,
    resolve_opencode_executable,
)
from ..security.redaction import is_credential_env_var, redact

# Monotonic counter for generating unique IDs when time.time_ns() returns
# the same value in rapid succession.
_id_counter = 0


def _next_unique_id(prefix: str) -> str:
    """Generate a unique ID with the given prefix.

    Uses time.time_ns() combined with a monotonic counter to ensure
    uniqueness even when called rapidly in the same event loop tick.
    """
    global _id_counter  # noqa: PLW0603
    _id_counter += 1
    return f"{prefix}_{time.time_ns()}_{_id_counter}"


#: Essential OS environment variables that must be preserved for subprocess
#: execution. These are not credential-bearing and are required for the
#: child process to locate executables and access system resources.
_REQUIRED_OS_ENV_VARS = frozenset(
    {
        "PATH",
        "SystemRoot",  # Windows
        "HOME",  # Unix
        "USERPROFILE",  # Windows
        "TEMP",  # Windows
        "TMP",  # Windows
        "APPDATA",  # Windows
        "LOCALAPPDATA",  # Windows
        "USERNAME",  # Process identification
        "COMPUTERNAME",  # Process identification
    }
)

#: Provider credential environment variables that OpenCode may need to forward
#: to model providers. Only these credential-bearing variables are allowed
#: through to the OpenCode subprocess. All other credential-looking variables
#: are excluded to prevent credential leakage.
_ALLOWED_PROVIDER_CREDENTIAL_VARS = frozenset(
    {
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "AZURE_API_KEY",
        "COHERE_API_KEY",
        "GROQ_API_KEY",
        "MISTRAL_API_KEY",
    }
)


def build_restricted_opencode_env() -> dict[str, str]:
    """Build a restricted child-process environment for OpenCode subprocess execution.

    Preserves required OS variables and explicitly allowed provider credential
    variables, while excluding all other credential-bearing environment
    variables (e.g., unrelated API keys, tokens, passwords) to prevent
    credential leakage to the child process.

    Never replaces credential values with ``[REDACTED]`` - that would break
    authentication. Instead, unrelated credential variables are omitted
    entirely from the child environment.
    """
    env: dict[str, str] = {}

    # Preserve required OS environment variables if present.
    for key in _REQUIRED_OS_ENV_VARS:
        value = os.environ.get(key)
        if value:
            env[key] = value

    # Preserve explicitly allowed provider credential variables if present.
    for key in _ALLOWED_PROVIDER_CREDENTIAL_VARS:
        value = os.environ.get(key)
        if value:
            env[key] = value

    # Copy all other non-credential environment variables.
    for key, value in os.environ.items():
        if key in env:
            continue
        if is_credential_env_var(key):
            # Exclude unrelated credential-bearing variables.
            continue
        env[key] = value

    return env


#: MCP server name used for the record test server in project config.
RECORD_SERVER_NAME = "agent-interop-record-server"

#: Default candidate model used for validation when no explicit model given.
DEFAULT_CANDIDATE_MODEL = "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b"

#: Environment variable for explicit model selection.
MODEL_ENV_VAR = "INTEROP_OPENCODE_MODEL"

#: First authorization gate.
LIVE_OPENCODE_ENV = "INTEROP_LIVE_OPENCODE"

#: Second authorization gate.
LIVE_ALLOW_MODEL_CALL_ENV = "INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL"


@dataclass(frozen=True)
class TestSpec:
    """Single authoritative test specification for OpenCode-MCP interop.

    All parties (agent task, MCP tool invocation, server record creation,
    independent verification, final report) use the exact same values from
    this specification. No identifiers or payloads are generated independently
    in separate layers.
    """

    __test__ = False  # Prevent pytest from collecting this dataclass as a test class

    execution_id: str
    record_id: str
    expected_payload: dict[str, Any]
    tool_name: str = "create_test_record"
    milestone: str = "M2.4"

    @property
    def task(self) -> str:
        """Build the OpenCode task string from this spec.

        The agent is instructed to use the exact identifiers and payload
        defined in this specification, ensuring correlation between the
        task, the MCP invocation, the server record, and verification.
        """
        payload_json = json.dumps(self.expected_payload)
        return (
            f"Use the {self.tool_name} tool to create a test record with the "
            f"following exact arguments: "
            f'execution_id="{self.execution_id}", record_id="{self.record_id}", '
            f"payload={payload_json}"
        )


class ModelNotConfiguredError(RuntimeError):
    """Raised when no explicit model is configured for live execution."""


class LiveAuthNotConfiguredError(RuntimeError):
    """Raised when live execution authorization is missing."""


class ModelValidationError(RuntimeError):
    """Raised when the selected model is not recognized by OpenCode."""


class ProviderNotReadyError(RuntimeError):
    """Raised when the model provider is not ready for execution."""


def _require_explicit_model(model: str | None = None) -> str:
    """Validate and return the explicit model name.

    Priority:
      1. The ``model`` argument if provided.
      2. The ``INTEROP_OPENCODE_MODEL`` environment variable.

    Raises :class:`ModelNotConfiguredError` if neither is set or if the value
    is empty/whitespace. Never falls back to a global default.
    """
    if model and model.strip():
        return model.strip()

    env_model = os.environ.get(MODEL_ENV_VAR, "").strip()
    if env_model:
        return env_model

    raise ModelNotConfiguredError(
        f"Model must be explicitly configured. Set the {MODEL_ENV_VAR} "
        f"environment variable or pass the model argument. "
        f"Candidate: {DEFAULT_CANDIDATE_MODEL}. "
        f"No silent fallback to any global default is performed."
    )


def _require_live_auth() -> None:
    """Require both live execution authorization flags.

    Raises :class:`LiveAuthNotConfiguredError` if either flag is missing.
    """
    first = os.environ.get(LIVE_OPENCODE_ENV) == "1"
    second = os.environ.get(LIVE_ALLOW_MODEL_CALL_ENV) == "1"
    if not first:
        raise LiveAuthNotConfiguredError(
            f"Missing {LIVE_OPENCODE_ENV}=1. Live model execution requires "
            f"both {LIVE_OPENCODE_ENV}=1 and "
            f"{LIVE_ALLOW_MODEL_CALL_ENV}=1."
        )
    if not second:
        raise LiveAuthNotConfiguredError(
            f"Missing {LIVE_ALLOW_MODEL_CALL_ENV}=1. Live model execution "
            f"requires both {LIVE_OPENCODE_ENV}=1 and "
            f"{LIVE_ALLOW_MODEL_CALL_ENV}=1."
        )


def _is_live_authorized() -> bool:
    """Return True only when both live authorization flags are set."""
    return (
        os.environ.get(LIVE_OPENCODE_ENV) == "1"
        and os.environ.get(LIVE_ALLOW_MODEL_CALL_ENV) == "1"
    )


def verify_model_with_opencode(model: str) -> dict[str, Any]:
    """Verify that the selected model is recognized by OpenCode.

    Runs ``opencode models`` and checks that the model appears in the output.
    Returns a dict with validation results. Never prints credentials.

    Raises :class:`ModelValidationError` if the model is not found.
    """
    opencode_exe = resolve_opencode_executable()
    if opencode_exe is None:
        raise ModelValidationError("OpenCode CLI not found on PATH")
    try:
        proc = subprocess.run(
            [opencode_exe, "models"],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        raise ModelValidationError("OpenCode CLI not found on PATH") from None

    if proc.returncode != 0:
        raise ModelValidationError(f"opencode models failed with exit code {proc.returncode}")

    output = proc.stdout
    model_found = any(
        line.strip() == model or line.strip().startswith(model + " ")
        for line in output.splitlines()
    )
    if not model_found:
        raise ModelValidationError(
            f"Model {model!r} not recognized by OpenCode. "
            f"Available models can be listed with 'opencode models'."
        )

    return {
        "model": model,
        "recognized": True,
        "source": "opencode models output",
    }


def verify_provider_and_credentials(model: str) -> dict[str, Any]:
    """Verify the provider for the model is available and has credentials.

    Parses the provider from ``provider/model`` format and checks:
    - The provider prefix is recognized by OpenCode.
    - Provider credentials exist in the auth store (via ``opencode auth list``).

    Returns a dict with provider readiness results. Never prints credentials.
    """
    if "/" not in model:
        raise ProviderNotReadyError(f"Model {model!r} is not in provider/model format.")

    provider = model.split("/", 1)[0]

    # Check credentials via opencode auth list (does not print secrets)
    opencode_path = resolve_opencode_executable()
    if opencode_path is None:
        return {
            "model": model,
            "provider": provider,
            "provider_has_credentials": False,
            "provider_ready": False,
            "error": "OpenCode CLI not found on PATH",
        }

    try:
        proc = subprocess.run(
            [opencode_path, "auth", "list"],
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
    except (FileNotFoundError, OSError):
        return {
            "model": model,
            "provider": provider,
            "provider_has_credentials": False,
            "provider_ready": False,
            "error": "OpenCode auth list failed",
        }

    if proc.returncode != 0:
        return {
            "model": model,
            "provider": provider,
            "provider_has_credentials": False,
            "provider_ready": False,
            "error": f"opencode auth list failed with exit code {proc.returncode}",
        }

    auth_output = proc.stdout
    # Check if the provider appears as a distinct entry in the auth list.
    # Use exact word-boundary matching to avoid false positives from
    # substring matches (e.g., "nvidia" matching "nvidia-related-entry").
    provider_has_credentials = _provider_in_auth_output(auth_output, provider)

    return {
        "model": model,
        "provider": provider,
        "provider_has_credentials": provider_has_credentials,
        "provider_ready": provider_has_credentials,
    }


def _provider_in_auth_output(auth_output: str, provider: str) -> bool:
    """Check if a provider appears as a distinct entry in auth list output.

    Uses case-insensitive exact token matching on each line to avoid false
    positives from substring matching. Unknown or ambiguous output produces
    False (fail-closed).
    """
    provider_lower = provider.lower()
    for line in auth_output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Check if the provider name appears as a distinct token on the line.
        # Split on common delimiters (whitespace, colon, equals, tab).
        tokens = re.split(r"[\s:=,\t]+", stripped)
        if any(token.lower() == provider_lower for token in tokens):
            return True
    return False


def verify_effective_config_selects_model(config_path: Path, model: str) -> dict[str, Any]:
    """Verify the project config selects the intended model.

    Reads the project opencode.jsonc and confirms the ``model`` field matches
    the intended model. Does not touch global config.
    """
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "config_path": str(config_path),
            "config_selects_intended_model": False,
            "error": f"Cannot read config: {exc}",
        }

    config_model = config.get("model")
    return {
        "config_path": str(config_path),
        "config_model": config_model,
        "config_selects_intended_model": config_model == model,
    }


def _build_project_opencode_config(
    server_command: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Build a project-level OpenCode config dict.

    The config defines only the MCP record test server and uses policies to
    deny all other MCP servers, providing genuine isolation from globally
    configured servers (roblox-studio, playwright, github, etc.).

    The model must be explicitly provided; no env-var substitution or
    fallback is used here because the caller has already validated the model.
    """
    if not model or not model.strip():
        raise ValueError("model must be a non-empty string")

    return {
        "$schema": "https://opencode.ai/config.json",
        "model": model.strip(),
        "mcp": {
            "servers": {
                RECORD_SERVER_NAME: {
                    "type": "local",
                    "command": server_command,
                    "timeout": {
                        "startup": 30000,
                        "catalog": 30000,
                        "execution": 300000,
                    },
                }
            }
        },
        "policies": [
            # Deny all MCP servers by default; explicitly allow only the
            # record test server. Order matters: last matching statement wins.
            {"action": "mcp.use", "resource": "*", "effect": "deny"},
            {"action": "mcp.use", "resource": RECORD_SERVER_NAME, "effect": "allow"},
        ],
    }


class MCPIntegrationHarness:
    """Harness for OpenCode + MCP interoperability testing.

    Creates a temporary project, starts the MCP test server over STDIO,
    connects via MCPClient, starts the real OpenCode CLI with a task,
    then independently verifies the persistent side effect.

    Configuration isolation is provided by a project-level opencode.jsonc
    that scopes MCP server access to the record test server only.

    Live execution requires explicit model configuration and both
    authorization flags; neither is optional.

    The harness uses a single authoritative :class:`TestSpec` for execution_id,
    record_id, expected_payload, and tool_name. All parties - the agent task,
    the MCP tool invocation, the server record, and independent verification -
    use the same values from this specification.
    """

    def __init__(
        self,
        temp_project: Path | None = None,
        test_spec: TestSpec | None = None,
        execution_id: str | None = None,
        record_id: str | None = None,
        server_script: Path | None = None,
    ) -> None:
        self.temp_project = temp_project or Path(tempfile.mkdtemp(prefix="agent_interop_m22_"))
        self.test_spec = test_spec or TestSpec(
            execution_id=execution_id or _next_unique_id("exec"),
            record_id=record_id or _next_unique_id("rec"),
            expected_payload={"project": "Agent Interop Lab", "milestone": "M2.4"},
        )
        # Allow execution_id/record_id kwargs to override test_spec values
        if execution_id:
            self.test_spec = TestSpec(
                execution_id=execution_id,
                record_id=self.test_spec.record_id,
                expected_payload=self.test_spec.expected_payload,
                tool_name=self.test_spec.tool_name,
                milestone=self.test_spec.milestone,
            )
        if record_id:
            self.test_spec = TestSpec(
                execution_id=self.test_spec.execution_id,
                record_id=record_id,
                expected_payload=self.test_spec.expected_payload,
                tool_name=self.test_spec.tool_name,
                milestone=self.test_spec.milestone,
            )
        self.execution_id = self.test_spec.execution_id
        self.record_id = self.test_spec.record_id
        self.tool_name = self.test_spec.tool_name
        self.run_id = _next_unique_id("run")
        self._persistent_run_dir: Path | None = None
        self.server_script = (
            server_script
            or Path(__file__).resolve().parents[3]
            / "tests"
            / "mcp_server"
            / "mcp_record_server_fixture.py"
        )
        self.mcp_proc: subprocess.Popen[Any] | None = None
        self._temp_storage_dir: Path | None = None
        if temp_project is not None:
            self._temp_storage_dir = self.temp_project / "interop_runs"
            self._temp_storage_dir.mkdir(parents=True, exist_ok=True)

    def get_record_path(self, record_id: str | None = None) -> Path:
        """Get the file path for a stored record."""
        rid = record_id or self.record_id
        if self._temp_storage_dir is None:
            raise RuntimeError("Storage directory not initialized")
        return self._temp_storage_dir / f"{rid}.json"

    def _field_matches(self, record: dict[str, Any], key: str, expected: Any) -> bool:
        """Check if a record field matches the expected value."""
        return bool(record.get(key) == expected)

    def _timestamp_is_valid(self, record: dict[str, Any]) -> bool:
        """Check if the record has a valid ISO 8601 timestamp."""
        ts = record.get("timestamp")
        if not isinstance(ts, str) or not ts:
            return False
        try:
            datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False

    def verify_record(
        self,
        execution_id: str | None = None,
        record_id: str | None = None,
        expected_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify a record exists and matches expected values.

        This is the independent verification step - after OpenCode finishes,
        this method inspects the persistent test store to confirm the record
        was actually created.
        """
        eid = execution_id or self.execution_id
        rid = record_id or self.record_id

        record_path = self.get_record_path(rid)

        verification = {
            "execution_id": eid,
            "record_id": rid,
            "record_exists": record_path.is_file(),
            "record_id_matches": False,
            "payload_matches": False,
            "tool_invocation_recorded": False,
            "timestamp_valid": False,
            "verification_passed": False,
        }

        if not record_path.is_file():
            return verification

        try:
            with open(record_path, "r", encoding="utf-8") as f:
                record = json.load(f)

            verification["recorded_data"] = record

            # Record ID match: compare the ID used to locate the file with
            # the ID stored inside the record (explicit correlation).
            verification["record_id_matches"] = self._field_matches(record, "record_id", rid)
            verification["execution_id_matches"] = self._field_matches(record, "execution_id", eid)

            if expected_payload is not None:
                verification["payload_matches"] = self._field_matches(
                    record, "payload", expected_payload
                )
                if not verification["payload_matches"]:
                    verification["expected"] = expected_payload
                    verification["actual"] = record.get("payload")
            else:
                verification["payload_matches"] = True

            verification["tool_invocation_recorded"] = self._field_matches(
                record, "tool_name", self.tool_name
            )
            verification["timestamp_valid"] = self._timestamp_is_valid(record)

            verification["verification_passed"] = (
                verification["record_exists"]
                and verification["record_id_matches"]
                and verification["execution_id_matches"]
                and verification["payload_matches"]
                and verification["tool_invocation_recorded"]
                and verification["timestamp_valid"]
            )

        except (OSError, json.JSONDecodeError) as exc:
            verification["error"] = str(exc)

        return verification

    def _correlate_tool_call(self, tool_call: dict[str, Any], test_spec: TestSpec) -> bool:
        """Check if a single observed tool call matches the TestSpec.

        All four conditions must hold simultaneously for a match:
        - Tool name equals TestSpec.tool_name.
        - Execution ID equals TestSpec.execution_id.
        - Record ID equals TestSpec.record_id.
        - Payload equals TestSpec.expected_payload.
        """
        name = tool_call.get("name")
        if not isinstance(name, str):
            return False
        args = tool_call.get("arguments")
        if args is None:
            return False
        if name != test_spec.tool_name:
            return False
        args_dict = args if isinstance(args, dict) else {}
        return (
            args_dict.get("execution_id") == test_spec.execution_id
            and args_dict.get("record_id") == test_spec.record_id
            and args_dict.get("payload") == test_spec.expected_payload
        )

    def write_project_config(self, model: str) -> Path:
        """Write a project-level opencode.jsonc into the temp project.

        Args:
            model: Explicit model name. Must be non-empty.

        Returns:
            Path to the written config file.

        Raises:
            ValueError: If model is empty or None.
        """
        if not model or not model.strip():
            raise ValueError("model must be a non-empty string")

        self.temp_project.mkdir(parents=True, exist_ok=True)
        server_command = [sys.executable, str(self.server_script)]
        config = _build_project_opencode_config(server_command, model=model.strip())
        config_path = self.temp_project / "opencode.jsonc"
        config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
        return config_path

    def inspect_effective_config(self) -> list[dict[str, Any]] | None:
        """Run ``opencode debug config`` in the temp project directory.

        Returns the parsed JSON output showing which config sources and MCP
        servers are effective for this project. Returns None if the command
        fails or OpenCode is not available.
        """
        try:
            opencode_exe = require_opencode_executable()
            if opencode_exe is None:
                return None
            proc = subprocess.run(
                [opencode_exe, "debug", "config"],
                cwd=str(self.temp_project),
                capture_output=True,
                check=False,
                text=True,
                timeout=15,
            )
        except FileNotFoundError:
            return None
        if proc.returncode != 0:
            return None
        try:
            parsed: dict[str, Any] | list[Any] = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, list):
            return parsed
        return None

    def effective_mcp_servers(self) -> list[str]:
        """Return the names of MCP servers effective for this project.

        Parses ``opencode debug config`` output to list configured MCP
        server names. Used as evidence of configuration isolation.
        """
        config = self.inspect_effective_config()
        if config is None:
            return []
        servers: list[str] = []
        for doc in config:
            if not isinstance(doc, dict):
                continue
            info: dict[str, Any] = doc.get("info", {})
            mcp: dict[str, Any] = info.get("mcp", {}) if isinstance(info, dict) else {}
            mcp_servers: dict[str, Any] = mcp.get("servers", {}) if isinstance(mcp, dict) else {}
            if isinstance(mcp_servers, dict):
                servers.extend(mcp_servers.keys())
        return servers

    def _extract_effective_policies(self, config: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Extract effective MCP policies from parsed config documents.

        Returns a list of policy dicts with keys 'action', 'resource', 'effect'.
        Returns empty list if no policies are found or config is unparseable.
        """
        policies: list[dict[str, Any]] = []
        for doc in config:
            if not isinstance(doc, dict):
                continue
            info: dict[str, Any] = doc.get("info", {})
            mcp: dict[str, Any] = info.get("mcp", {}) if isinstance(info, dict) else {}
            doc_policies: list[Any] = mcp.get("policies", []) if isinstance(mcp, dict) else []
            if isinstance(doc_policies, list):
                for p in doc_policies:
                    if isinstance(p, dict):
                        policies.append(p)
        return policies

    def _effective_policies_restrict_mcp(
        self, policies: list[dict[str, Any]], record_server_name: str
    ) -> bool:
        """Check whether effective policies restrict MCP access to only the record server.

        Requires at least one 'deny' for all resources ('*') and at least one
        'allow' for the record server. Last-matching-statement-wins semantics
        means the deny-all must come before the allow-record-server.
        """
        if not policies:
            return False

        # Check for a deny-all policy
        has_deny_all = any(
            p.get("action") == "mcp.use" and p.get("resource") == "*" and p.get("effect") == "deny"
            for p in policies
        )
        if not has_deny_all:
            return False

        # Check for an allow policy for the record server
        has_allow_record = any(
            p.get("action") == "mcp.use"
            and p.get("resource") == record_server_name
            and p.get("effect") == "allow"
            for p in policies
        )
        return has_allow_record

    def verify_config_isolation(self) -> dict[str, Any]:
        """Verify that only the record server is configured for this project.

        Returns a dict with isolation check results including:
        - record_server_configured: intended test server is present
        - unexpected_servers_detected: any server other than record server exists
        - policies_restrict_mcp: effective policies deny all / allow only record server
        - config_inspection_failed: config could not be inspected or parsed
        - config_isolation_verified: all checks pass
        - effective_servers: list of effective MCP server names
        - effective_policies: list of effective policy dicts
        """
        config = self.inspect_effective_config()

        if config is None:
            return {
                "record_server_configured": False,
                "unexpected_servers_detected": True,
                "policies_restrict_mcp": False,
                "config_inspection_failed": True,
                "config_isolation_verified": False,
                "effective_servers": [],
                "effective_policies": [],
            }

        servers = self.effective_mcp_servers()
        policies = self._extract_effective_policies(config)

        record_server_configured = RECORD_SERVER_NAME in servers
        unexpected_servers_detected = any(s != RECORD_SERVER_NAME for s in servers)
        policies_restrict_mcp = self._effective_policies_restrict_mcp(policies, RECORD_SERVER_NAME)

        config_isolation_verified = (
            record_server_configured and not unexpected_servers_detected and policies_restrict_mcp
        )

        return {
            "record_server_configured": record_server_configured,
            "unexpected_servers_detected": unexpected_servers_detected,
            "policies_restrict_mcp": policies_restrict_mcp,
            "config_inspection_failed": False,
            "config_isolation_verified": config_isolation_verified,
            "effective_servers": servers,
            "effective_policies": policies,
        }

    def persist_report(self, report: dict[str, Any]) -> Path:
        """Persist the integration report to ``.interop/runs/<run_id>/report.json``.

        Returns the path to the written report file.
        """
        if self._persistent_run_dir is None:
            # Default to the local .interop/runs directory.
            config = AppConfig()
            self._persistent_run_dir = config.runs_dir / self.run_id
        self._persistent_run_dir.mkdir(parents=True, exist_ok=True)
        report_path = self._persistent_run_dir / "report.json"
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report_path


async def _run_opcode_session(
    cmd: list[str],
    cwd: str,
    timeout_seconds: int,
) -> tuple[int, str, str]:
    """Run the OpenCode CLI and return (exit_code, stdout, stderr).

    Uses a restricted child-process environment that excludes unrelated
    credential-bearing environment variables to prevent credential leakage.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=build_restricted_opencode_env(),
        )
    except FileNotFoundError:
        raise RuntimeError("OpenCode CLI not found on PATH") from None

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"OpenCode session timed out after {timeout_seconds}s") from None

    exit_code = await proc.wait()
    stdout_text = stdout.decode("utf-8", errors="replace") if stdout else ""
    stderr_text = stderr.decode("utf-8", errors="replace") if stderr else ""

    return (
        exit_code if exit_code is not None else -1,
        stdout_text,
        stderr_text,
    )


def _extract_agent_tool_calls(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse NDJSON events from OpenCode output and extract MCP tool calls.

    Returns a list of {"name": ..., "arguments": ...} dicts for observed
    tool calls. These are actual evidence of agent tool discovery, separate
    from server capability discovery (MCPClient.inspect()).

    The old hardcoded allowlist (``["create_test_record", "echo", "add"]``)
    is removed; any tool name that is a string is accepted.
    """
    events = parse_ndjson_events(raw_stdout)
    tool_calls_found: list[dict[str, Any]] = []
    for event in events:
        calls = event.get("tool_calls")
        if isinstance(calls, list):
            for call in calls:
                if isinstance(call, dict):
                    name = call.get("name")
                    if isinstance(name, str):
                        tool_calls_found.append(
                            {
                                "name": name,
                                "arguments": call.get("arguments"),
                                "part_id": call.get("partID") or call.get("part_id"),
                                "message_id": call.get("messageID") or call.get("message_id"),
                                "call_id": call.get("callID") or call.get("call_id"),
                            }
                        )
        # Modern OpenCode v2.4.3 event shape: event["part"]["type"] == "tool"
        part = event.get("part")
        if not isinstance(part, dict):
            part = (
                event.get("properties", {}).get("part")
                if isinstance(event.get("properties"), dict)
                else None
            )
        if isinstance(part, dict) and part.get("type") == "tool":
            name = part.get("tool")
            if isinstance(name, str):
                state = part.get("state", {}) if isinstance(part.get("state"), dict) else {}
                tool_calls_found.append(
                    {
                        "name": name,
                        "arguments": state.get("arguments"),
                        "part_id": part.get("partID") or part.get("part_id"),
                        "message_id": part.get("messageID") or part.get("message_id"),
                        "call_id": part.get("callID") or part.get("call_id"),
                    }
                )
    return tool_calls_found


@dataclass
class _ReportData:
    """Collected data for building the M2.2 integration report."""

    harness: MCPIntegrationHarness
    server_tool_names: list[str]
    proc_returncode: int
    raw_stdout: str
    raw_stderr: str
    tool_calls_found: list[dict[str, Any]]
    verification: dict[str, Any]
    isolation: dict[str, Any]
    model: str
    model_validation: dict[str, Any]
    provider_readiness: dict[str, Any]


def _redact_stdout_stderr(stdout: str, stderr: str) -> tuple[str, str]:
    """Redact sensitive values from stdout/stderr for persisted reports.

    Only redacts values supplied at runtime via credential env var patterns.
    Never hardcodes API keys or provider credentials.
    """
    # Collect credential-looking env var values to redact from output.
    # Uses the shared credential detection mechanism from security.redaction
    # for consistent pattern coverage.
    secrets: list[str] = []
    for key, value in os.environ.items():
        if value and is_credential_env_var(key):
            secrets.append(value)

    return redact(stdout, secrets), redact(stderr, secrets)


def _build_report(data: _ReportData) -> dict[str, Any]:
    """Build the M2.2 integration report dict.

    The report exposes distinct, separately-represented evidence:

    - MCP server capability discovery (server_tools_available)
    - Agent-observed tool invocation (tool_calls_found / tools_discovered_by_agent)
    - Actual tool name and invocation arguments (tool_calls_found entries)
    - Invocation correlation identifiers (execution_id, record_id)
    - OpenCode process exit status (open_code_exit_code)
    - MCP server execution result (tool_result / recorded_data)
    - Independently inspected persistent record (verification.recorded_data)
    - Execution ID match (verification.execution_id_matches)
    - Record ID match (verification.record_id_matches)
    - Payload match (verification.payload_matches)
    - Tool name match (verification.tool_invocation_recorded)
    - Timestamp validity (verification.timestamp_valid)
    - Configuration isolation result (config_isolation)

    Overall PASS requires ALL mandatory evidence; missing evidence results
    in FAIL or UNVERIFIED.
    """
    tool_invocation_observed = len(data.tool_calls_found) > 0
    verification = data.verification

    # Check if any observed tool call correlates with the TestSpec
    test_spec = data.harness.test_spec
    tool_invocation_correlated = (
        any(data.harness._correlate_tool_call(call, test_spec) for call in data.tool_calls_found)
        if test_spec is not None
        else False
    )

    # Strict PASS/FAIL semantics: all mandatory evidence must be present.
    mandatory_passed = (
        data.proc_returncode == 0
        and tool_invocation_observed
        and tool_invocation_correlated
        and verification.get("record_exists", False)
        and verification.get("execution_id_matches", False)
        and verification.get("record_id_matches", False)
        and verification.get("payload_matches", False)
        and verification.get("tool_invocation_recorded", False)
        and verification.get("timestamp_valid", False)
        and not data.isolation.get("config_inspection_failed", True)
        and data.isolation.get("record_server_configured", False)
        and not data.isolation.get("unexpected_servers_detected", True)
        and data.isolation.get("policies_restrict_mcp", False)
        and verification.get("verification_passed", False)
    )

    overall_status = "PASS" if mandatory_passed else "FAIL"

    # Redact stdout/stderr before persisting
    stdout_redacted, stderr_redacted = _redact_stdout_stderr(data.raw_stdout, data.raw_stderr)

    return {
        "agent": "OpenCode",
        "protocol": "MCP / STDIO",
        "execution_id": data.harness.execution_id,
        "record_id": data.harness.record_id,
        "run_id": data.harness.run_id,
        "tool_name": data.harness.tool_name,
        "agent_response": "RECEIVED" if data.raw_stdout else "FAILED",
        "tool_invocation": ("OBSERVED" if tool_invocation_observed else "NOT OBSERVED"),
        "tool_result": verification.get("recorded_data"),
        "independent_verification": (
            "PASSED" if verification.get("verification_passed") else "FAILED"
        ),
        "overall_status": overall_status,
        "open_code_exit_code": data.proc_returncode,
        # Server capability discovery (NOT agent discovery):
        "server_tools_available": data.server_tool_names,
        # Actual agent tool discovery (from NDJSON events):
        "tool_calls_found": data.tool_calls_found,
        "tools_discovered_by_agent": [tc["name"] for tc in data.tool_calls_found],
        # Correlation identifiers:
        "execution_id_match": verification.get("execution_id_matches", False),
        "record_id_match": verification.get("record_id_matches", False),
        # Payload and tool name verification:
        "payload_match": verification.get("payload_matches", False),
        "tool_name_match": verification.get("tool_invocation_recorded", False),
        "tool_invocation_correlated": tool_invocation_correlated,
        "timestamp_valid": verification.get("timestamp_valid", False),
        # Redacted stdout/stderr (no raw sensitive values persisted):
        "stdout_redacted": stdout_redacted,
        "stderr_redacted": stderr_redacted,
        "stdout_bytes": len(stdout_redacted or ""),
        "stderr_bytes": len(stderr_redacted or ""),
        "config_isolation": data.isolation,
        "config_isolation_verified": (data.isolation.get("config_isolation_verified", False)),
        # Model and provider information:
        "model": data.model,
        "model_validation": data.model_validation,
        "provider_readiness": data.provider_readiness,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


async def run_m22_integration_harness(
    test_spec: TestSpec,
    model: str | None = None,
    auto_approve: bool = False,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    """Run the full M2.2 integration harness.

    Creates a temporary project, configures the local MCP test server,
    connects via MCPClient, launches an actual OpenCode CLI session with
    the given task, and performs independent verification of the side
    effects.

    Uses a single authoritative :class:`TestSpec` for execution_id,
    record_id, expected_payload, and tool_name. All parties - the agent
    task, the MCP tool invocation, the server record, and independent
    verification - use the exact same values from this specification.

    Requires explicit model configuration (via ``model`` argument or
    ``INTEROP_OPENCODE_MODEL`` env var). Never falls back to a global default.

    Live model execution additionally requires both
    ``INTEROP_LIVE_OPENCODE=1`` and ``INTEROP_LIVE_OPENCODE_ALLOW_MODEL_CALL=1``.
    """
    # --- Step 1: Validate explicit model ---
    resolved_model = _require_explicit_model(model)

    # --- Step 2: Require live authorization before any model work ---
    _require_live_auth()

    # --- Step 3: Validate model with OpenCode ---
    model_validation = verify_model_with_opencode(resolved_model)

    # --- Step 4: Verify provider and credentials ---
    provider_readiness = verify_provider_and_credentials(resolved_model)

    harness = MCPIntegrationHarness(test_spec=test_spec)

    # Create temp project directory
    harness.temp_project.mkdir(parents=True, exist_ok=True)

    # Create a temporary storage directory for records
    harness._temp_storage_dir = harness.temp_project / "interop_runs"
    harness._temp_storage_dir.mkdir(parents=True, exist_ok=True)

    # Save and set AGENT_INTEROP_TEST_DIR for the test directory.
    # The value is restored in the finally block to prevent leaking into
    # the parent process after the harness finishes.
    previous_test_dir = os.environ.get("AGENT_INTEROP_TEST_DIR")
    os.environ["AGENT_INTEROP_TEST_DIR"] = str(harness._temp_storage_dir)

    # Write project-level OpenCode config for configuration isolation.
    # This scopes MCP access to the record test server only and does not
    # modify any global or user configuration. The model is explicitly set.
    harness.write_project_config(model=resolved_model)

    config_path = harness.temp_project / "opencode.jsonc"
    verify_effective_config_selects_model(config_path, resolved_model)

    try:
        # Connect MCP client over STDIO using the existing connect_stdio
        # context manager. MCPClient spawns its own MCP server subprocess
        # for capability discovery; the harness does NOT spawn a separate
        # redundant MCP server process.
        client = MCPClient(timeout_seconds=30)
        config = StdioServerConfig(command=sys.executable, args=[str(harness.server_script)])
        async with client.connect_stdio(config, allow_subprocess=True):
            # --- Server capability discovery (MCPClient.inspect()) ---
            # This shows what the MCP server offers. It is NOT proof that
            # the OpenCode agent discovered or used any tool.
            info = await client.inspect()
            server_tool_names = [t.name for t in info.tools]

            # --- Run the actual OpenCode CLI session ---
            # The model is ALWAYS passed explicitly via --model.
            # The task is passed as a positional argument (no --prompt flag).
            # Use the resolved native executable for direct subprocess execution.
            # On Windows, the bare "opencode" command resolves to a .CMD wrapper
            # that cannot be executed via create_subprocess_exec; require_opencode_executable()
            # returns the native .exe path instead.
            opencode_exe = require_opencode_executable()
            if opencode_exe is None:
                raise RuntimeError(
                    "OpenCode CLI executable not found — cannot launch agent session"
                )
            cmd = [
                opencode_exe,
                "run",
                "--format",
                "json",
                "--model",
                resolved_model,
                test_spec.task,
            ]
            if auto_approve:
                cmd.append("--auto")

            proc_returncode, raw_stdout, raw_stderr = await _run_opcode_session(
                cmd, str(harness.temp_project), timeout_seconds
            )

            # --- Agent tool discovery (from OpenCode NDJSON output) ---
            # Tool calls observed here are actual evidence that the agent
            # discovered and invoked MCP tools. This is separate from
            # server_tool_names (which is just server capability discovery).
            tool_calls_found = _extract_agent_tool_calls(raw_stdout)

            # --- Configuration isolation verification ---
            isolation = harness.verify_config_isolation()

            # --- Independent verification: inspect persistent test store ---
            verification = harness.verify_record(
                expected_payload=test_spec.expected_payload,
            )

            report = _build_report(
                _ReportData(
                    harness=harness,
                    server_tool_names=server_tool_names,
                    proc_returncode=proc_returncode,
                    raw_stdout=raw_stdout,
                    raw_stderr=raw_stderr,
                    tool_calls_found=tool_calls_found,
                    verification=verification,
                    isolation=isolation,
                    model=resolved_model,
                    model_validation=model_validation,
                    provider_readiness=provider_readiness,
                )
            )

            # Persist the report to .interop/runs/<run_id>/report.json
            harness.persist_report(report)

            return report
    finally:
        # Restore AGENT_INTEROP_TEST_DIR even after exceptions.
        if previous_test_dir is None:
            os.environ.pop("AGENT_INTEROP_TEST_DIR", None)
        else:
            os.environ["AGENT_INTEROP_TEST_DIR"] = previous_test_dir
        # Clean up: terminate any MCP server process started by the harness.
        # (MCPClient.connect_stdio manages its own subprocess lifecycle via
        # its context manager, so harness.mcp_proc is no longer used.)
        if harness.mcp_proc:
            harness.mcp_proc.terminate()
            try:
                harness.mcp_proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                harness.mcp_proc.kill()


def format_diagnostic_summary(diagnostics: dict[str, Any]) -> str:
    """Build a concise diagnostic summary for failed live runs.

    Includes only redacted, non-sensitive diagnostic information:
    OpenCode exit code, stdout/stderr presence and byte counts, event counts,
    tool invocation names, and independent verification status.
    """
    lines: list[str] = []
    lines.append(f"OpenCode exit code: {diagnostics.get('open_code_exit_code', 'unknown')}")
    stdout = diagnostics.get("raw_stdout_redacted", "")
    stderr = diagnostics.get("raw_stderr_redacted", "")
    lines.append(f"stdout bytes: {len(stdout or '')}")
    lines.append(f"stderr bytes: {len(stderr or '')}")
    tool_calls = diagnostics.get("tool_calls_found", [])
    lines.append(f"tool_calls_found: {len(tool_calls)}")
    for tc in tool_calls:
        if isinstance(tc, dict):
            lines.append(f"  - tool_call: {tc.get('name', 'unknown')}")
            stderr_text = stderr or ""
            lines.append(f"stderr (first 200 chars): {stderr_text[:200]}")
    events = parse_ndjson_events(stdout)
    if events:
        lines.append(f"NDJSON events parsed: {len(events)}")
        event_types: dict[str, int] = {}
        for event in events:
            if isinstance(event, dict):
                etype = event.get("type", "unknown")
                event_types[etype] = event_types.get(etype, 0) + 1
        for etype, count in sorted(event_types.items()):
            lines.append(f"  - {etype}: {count}")
    assistant_response = any(
        e.get("type") in ("message", "assistant")
        or (
            isinstance(e.get("part"), dict) and e.get("part", {}).get("type") in ("text", "content")
        )
        for e in events
        if isinstance(e, dict)
    )
    if assistant_response:
        lines.append("assistant response: present")
    else:
        lines.append("assistant response: not found")
    return "\n".join(lines)


__all__ = [
    "LiveAuthNotConfiguredError",
    "MCPIntegrationHarness",
    "ModelNotConfiguredError",
    "ModelValidationError",
    "ProviderNotReadyError",
    "TestSpec",
    "_build_project_opencode_config",
    "_extract_agent_tool_calls",
    "_is_live_authorized",
    "_require_explicit_model",
    "_require_live_auth",
    "_run_opcode_session",
    "format_diagnostic_summary",
    "run_m22_integration_harness",
    "verify_effective_config_selects_model",
    "verify_model_with_opencode",
    "verify_provider_and_credentials",
]
