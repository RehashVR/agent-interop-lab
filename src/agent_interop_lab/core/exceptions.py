"""Domain exceptions for Agent Interop Lab."""


class InteropError(Exception):
    """Base exception for all Agent Interop Lab errors."""


class WorkflowError(InteropError):
    """Raised when a workflow definition is invalid or cannot be loaded."""


class ValidationError(WorkflowError):
    """Raised when workflow schema validation fails."""


class AdapterError(InteropError):
    """Base exception for adapter failures."""


class AdapterUnavailableError(AdapterError):
    """Raised when an adapter is not available in the environment."""


class AdapterTimeoutError(AdapterError):
    """Raised when an adapter execution exceeds its timeout."""


class AdapterExecutionError(AdapterError):
    """Raised when an adapter execution fails with a non-zero exit or equivalent."""


class MCPError(InteropError):
    """Base exception for MCP client failures."""


class MCPAuthorizationError(MCPError):
    """Raised when an MCP operation requires explicit user authorization."""


class ReportError(InteropError):
    """Raised when report generation fails."""


class StorageError(InteropError):
    """Raised when result storage or retrieval fails."""


class SecurityError(InteropError):
    """Raised when a security policy is violated."""
