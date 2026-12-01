"""Application configuration and paths."""

from __future__ import annotations

import sys
from pathlib import Path

from .exceptions import InteropError


class ConfigError(InteropError):
    """Raised when application configuration is invalid."""


class AppConfig:
    """Application-level paths and settings."""

    def __init__(self, project_root: Path | None = None) -> None:
        self.project_root = project_root or Path.cwd()
        self.interop_dir = self.project_root / ".interop"
        self.runs_dir = self.interop_dir / "runs"

    def ensure_dirs(self) -> None:
        """Create the local storage directories if they do not exist."""
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    @property
    def python_version(self) -> str:
        return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
