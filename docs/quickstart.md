# Quickstart

## Install

```powershell
# Clone / create the repo, then:
uv sync --extra dev
```

This installs the package and dev dependencies into `.venv`.

## Verify the CLI

```powershell
uv run interop --help
uv run interop --version
uv run interop doctor
```

## Run the demo workflow

```powershell
uv run interop run examples/workflows/mock-demo.yaml
uv run interop report latest
```

## Generate an HTML report

```powershell
uv run interop report latest --format html --out report.html
```

See `docs/workflow-format.md` for the full workflow schema and `docs/adapters.md`
for adapter details once available.
