"""Local-first JSON result storage under .interop/runs/."""

from __future__ import annotations

from pathlib import Path

from ..core.config import AppConfig
from ..core.exceptions import StorageError
from ..core.results import RunResult


class LocalStorage:
    """Stores and retrieves RunResult records as JSON files."""

    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    def save(self, result: RunResult) -> Path:
        """Persist a RunResult and return the path it was written to."""
        path = self.runs_dir / f"{result.run_id}.json"
        try:
            path.write_text(result.to_json(), encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"Failed to write result to {path}: {exc}") from exc
        return path

    def load(self, run_id: str) -> RunResult:
        """Load a RunResult by run id."""
        path = self.runs_dir / f"{run_id}.json"
        if not path.is_file():
            raise StorageError(f"No result found for run id {run_id!r}")
        try:
            data = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"Failed to read result {path}: {exc}") from exc
        try:
            return RunResult.from_json(data)
        except Exception as exc:
            raise StorageError(f"Invalid result JSON in {path}: {exc}") from exc

    def list(self) -> list[Path]:
        """List all stored result files, newest first."""
        if not self.runs_dir.is_dir():
            return []
        files = sorted(
            self.runs_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return files

    def latest(self) -> Path | None:
        """Return the most recent result file, or None if none exist."""
        files = self.list()
        return files[0] if files else None


def default_storage(project_root: Path | None = None) -> LocalStorage:
    """Build the default LocalStorage using the standard .interop/runs/ path."""
    config = AppConfig(project_root)
    config.ensure_dirs()
    return LocalStorage(config.runs_dir)
