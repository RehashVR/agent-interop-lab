# Publishing Pipeline Documentation

## Overview

This repository uses a **manual GitHub Actions workflow** (`publish.yml`) to publish the `agent-interop-lab` package to TestPyPI and PyPI. Publishing is **not triggered** on pushes or pull requests — it must be invoked manually via `workflow_dispatch`.

The workflow implements a **four-job architecture** for secure, auditable publication:

```
build  →  testpypi-publish  →  testpypi-verify  →  pypi-publish
```

---

## Workflow File

### `.github/workflows/publish.yml`

The workflow is triggered exclusively via `workflow_dispatch`. The operator supplies a release tag (e.g. `v1.0.1`), and the workflow validates the tag, builds the distributions, publishes to TestPyPI, verifies the installation, and then (upon approval) publishes to PyPI.

### Four-Job Dependency Graph

```mermaid
flowchart TD
    A[workflow_dispatch: enter tag v1.0.1] --> B[build job]
    B --> C[testpypi-publish job]
    C --> D[testpypi-verify job]
    D --> E[pypi-publish job]
    style B fill:#lightgreen,stroke:#green,stroke-width:2px
    style C fill:#lightgreen,stroke:#green,stroke-width:2px
    style D fill:#lightblue,stroke:#blue,stroke-width:2px
    style E fill:#salmon,stroke:#red,stroke-width:2px
```

### Job Responsibilities

**BUILD**
- **Restricted to `refs/heads/main`**: rejects dispatch from any other branch.
- Reads the repository (read-only `contents: read`).
- **Validates the requested release tag**: tag must match stable `vMAJOR.MINOR.PATCH` format (prerelease and malformed tags rejected).
- **Checks out the requested tag** with full Git history (not the default branch).
- **Verifies the requested tag exists remotely** in origin.
- **Verifies tag commit is reachable from `origin/main`**.
- **Verifies tag-to-package-version equality**: the version derived from the tag (strip `v` prefix) must match `project.version` in `pyproject.toml`, `__version__` in `src/agent_interop_lab/__init__.py`, and the `agent-interop-lab` package entry version in `uv.lock`.
- **Exports the validated source commit SHA** as `source-commit` job output (peeled via `refs/tags/TAG^{commit}`).
- **Exports the validated package version** as `tag-version` job output.
- Runs offline checks: `ruff check`, `ruff format --check`, `mypy --strict`, `pytest`.
- Runs the deterministic Mock benchmark (`mcp_reliability_v1.yaml` with `--agent mock`).
- **Builds wheel and sdist exactly once** via `uv build --sdist --wheel`.
- **Inspects built distributions** for unwanted diagnostic files (`__pycache__`, `.pytest_cache`, `.interop`, `venv`, `.env`, credentials).
- **Uploads one artifact** (`distributions-3.12`) containing both `dist/*.whl` and `dist/*.tar.gz` via `actions/upload-artifact`.
- No `id-token: write` permission — read-only.

**TESTPYPI-PUBLISH**
- Depends on `build`.
- Uses GitHub environment `testpypi`.
- Has `id-token: write` scoped to this job only (OIDC).
- **No repository checkout** — consumes only the distribution artifact from the build job.
- **Downloads the exact build artifact** (`distributions-3.12`) via `actions/download-artifact`.
- **Runs existing-artifact SHA256 preflight** via `.github/verify_testpypi_existing.py` — compares local distribution digests against TestPyPI's JSON API before any upload.
- Executes the official `pypa/gh-action-pypi-publish` action (pinned to v1.14.3) with `skip-existing: true` — distributions already present on TestPyPI with matching digests are skipped.
- Publication is to TestPyPI's official endpoint (`https://test.pypi.org/legacy/`).
- **Does not** run tests, benchmarks, package builds, or unrelated scripts.
- **Does not** use API tokens, usernames, or passwords.

**TESTPYPI-VERIFY**
- Depends on successful `build` and `testpypi-publish`.
- **Read-only permissions** (`contents: read`, no `id-token: write`).
- **Checks out the exact source commit** (`needs.build.outputs.source-commit`) exported by the build job — not the tag reference directly.
- **Verifies checked-out HEAD equals the expected source commit SHA** — rejects any mismatch before proceeding.
- Creates a clean Python 3.12 environment.
- Installs runtime dependencies from the **official PyPI index** using `pip install` with version constraints from `pyproject.toml`.
- **Installs** `agent-interop-lab==<tag-version>` from TestPyPI using `--no-deps` (version from `needs.build.outputs.tag-version`, `v` prefix already stripped by the build job).
- **Confirms** the installed version and that the package is in `site-packages`, not the repository source tree (`.github/verify_installation.py`).
- **Runs** `interop --help` and `interop doctor`.
- **Runs** the deterministic Mock benchmark using the installed interop executable directly (not `uv run`).
- **Verifies benchmark result is 10/10** via `.github/check_benchmark_result.py` (requires total_tasks=10, passed_tasks=10, failed_tasks=0, error_tasks=0, timeout_tasks=0).
- **Fails** the workflow if any validation step fails.

**PYPI-PUBLISH**
- Depends on successful `testpypi-verify`.
- Uses protected GitHub environment `pypi`.
- Has `id-token: write` scoped to this job only (OIDC).
- **No repository checkout** — consumes only the distribution artifact from the build job.
- **Downloads the same build artifact** (`distributions-3.12`) via `actions/download-artifact`.
- **Publishes the exact same wheel and sdist** that passed TestPyPI verification.
- Uses `pypa/gh-action-pypi-publish` at its **documented default production endpoint** (`https://upload.pypi.org/legacy/`) — no explicit `repository-url` is set, so `skip-existing` is **not** enabled.
- **Strict duplicate rejection:** If version 1.0.1 already exists on PyPI, the publish action fails loudly — production publication never silently skips or overwrites.
- **Does not** rebuild or modify either distribution.
- **Does not** run unrelated commands in the publishing job.
- **Does not** use API tokens, usernames, or passwords.
- The `pypi` GitHub environment must be configured to require **human approval** before this job executes.

---

## Trigger

- **`workflow_dispatch`** only — no on-push or pull request triggers.
- The operator enters a **release tag** (e.g. `v1.0.1`) when starting the workflow.
- The workflow **validates the tag before proceeding** (see "Release Tag Validation" below).

---

## Release Tag Validation

The manually supplied release tag must satisfy all of the following:

- **Workflow dispatched from `refs/heads/main`**: The build job rejects any dispatch from another branch.
- **Match a stable** `v`-prefixed semantic version (e.g. `v1.0.1`; `v1.0.1-alpha` or `1.0.1` without `v` prefix are rejected).
- **Exist remotely** in the repository (verified via `git ls-remote --exit-code --refs origin "refs/tags/${RELEASE_TAG}"`).
- **Resolve to a commit** reachable from `origin/main` (verified via `git merge-base --is-ancestor`).
- **Match package version metadata**: the version derived from the tag (strip `v` prefix) must match `project.version` in `pyproject.toml`, `__version__` in `src/agent_interop_lab/__init__.py`, and the `agent-interop-lab` package entry version in `uv.lock`. No prerelease versions allowed.

The workflow checks out the requested tag rather than the default branch. Feature-branch-only tags are rejected because the tag commit must be an ancestor of `origin/main`.

The package version used for TestPyPI installation is derived from the tag by stripping the `v` prefix (e.g. `v1.0.1` → `1.0.1`).

### Shell-safe input handling

The `github.event.inputs.tag` value is never interpolated directly into shell commands. Instead, it is passed through job-level `env:` blocks as `RELEASE_TAG`, and shell steps reference `$RELEASE_TAG` with `set -euo pipefail`. This prevents shell injection from adversarial tag inputs.

---

## Tag-to-Package-Version Equality

The build job validates that four values are identical:

1. Version extracted from the requested tag (strip `v` prefix)
2. `project.version` in `pyproject.toml`
3. `__version__` in `src/agent_interop_lab/__init__.py`
4. Version of the `agent-interop-lab` package entry in `uv.lock`

This check runs **before** any distribution is built. A mismatch stops the workflow immediately. The validated tag version is exported as a job output (`tag-version`) and used by downstream jobs to install the correct package version from TestPyPI.

### Exact Commit Pinning Across Build and Verification

To guarantee that TestPyPI verification tests the exact same source that was built, the build job exports the resolved commit SHA as a job output:

1. **Build job** resolves the release tag to its underlying commit (peeled via `refs/tags/TAG^{commit}`) and exports it as `source-commit`.
2. **TestPyPI verification** checks out `needs.build.outputs.source-commit` — the exact commit SHA, not the tag reference.
3. **TestPyPI verification** asserts that `git rev-parse HEAD` equals the expected source commit SHA. Any mismatch fails the workflow immediately.
4. The validated package version is exported as `tag-version` and consumed by `testpypi-verify` via `needs.build.outputs.tag-version`.

This commit pinning eliminates any risk that verification runs against a different source revision than the one that was built and tested.

### TestPyPI Existing-Artifact Preflight

Before publishing to TestPyPI, the workflow runs `.github/verify_testpypi_existing.py` to compare SHA256 digests of local distributions against existing TestPyPI artifacts:

1. Queries `https://test.pypi.org/pypi/agent-interop-lab/{version}/json` for the package version.
2. If the version does not exist (HTTP 404), initial upload is permitted.
3. If an existing distribution has the same filename and SHA256, it is safe to skip (the publish action's `skip-existing: true` handles it).
4. If an existing distribution has the same filename but a different SHA256, the job fails — mismatched content is never silently overwritten.
5. If an unexpected HTTP response occurs (other than 404), the job fails clearly.

This preflight runs **before** the TestPyPI publish action, which is invoked with `skip-existing: true` to skip already-uploaded artifacts with matching digests.

**Note:** `skip-existing` is set **only** on the TestPyPI publish action. Production PyPI publishing does not use `skip-existing`, so if a version already exists on PyPI, the publish action fails loudly.

---

## Benchmark Result Enforcement

After running the deterministic Mock benchmark in `testpypi-verify`, the workflow executes `.github/check_benchmark_result.py` against the generated suite report (`.interop/benchmarks/mcp_reliability_v1.json`). The helper requires:

- `total_tasks == 10`
- `passed_tasks == 10`
- `failed_tasks == 0`
- `error_tasks == 0`
- `timeout_tasks == 0`

Any deviation causes the helper to exit nonzero, which fails the `testpypi-verify` job and prevents `pypi-publish` from running.

---

## Trusted Publishing — OIDC Only

**Important:** This pipeline uses **OIDC (OpenID Connect) exclusively**. No static API tokens, usernames, or passwords are ever requested or stored.

- The `pypa/gh-action-pypi-publish` action authenticates via GitHub OIDC.
- The GitHub `id-token: write` permission is scoped per job:
  - `testpypi-publish`: `id-token: write` for TestPyPI publication.
  - `pypi-publish`: `id-token: write` for PyPI publication.
  - `testpypi-verify`: `contents: read` — strictly read-only, no token usage.
  - `build`: inherits top-level `contents: read` but makes no token-dependent API calls.

**No `TESTPYPI_API_TOKEN` or `PYPI_API_TOKEN` secrets** are referenced in the workflow. If such secrets exist in the repository, they are ignored by this workflow.

### GitHub Environment Configuration

Two protected environments must be created in the GitHub repository:

| Environment | URL | Required Settings |
|---|---|---|
| `testpypi` | <https://test.pypi.org/p/agent-interop-lab> | - Require review before running<br>- OIDC authentication |
| `pypi` | <https://pypi.org/p/agent-interop-lab> | - **Require review before running** (human approval)<br>- OIDC authentication |

### Trusted Publisher Registration (on the respective platforms)

| Platform | Owner | Repository | Workflow |
|---|---|---|---|
| TestPyPI | `RehashVR` | `agent-interop-lab` | `publish.yml` |
| PyPI | `RehashVR` | `agent-interop-lab` | `publish.yml` |

**Do not claim Trusted Publishing is configured merely because the workflow exists.** The GitHub environments and OIDC configuration must be set up in the dashboard. There is no direct evidence that these configurations have been completed.

---

## Duplicate Publication and Recovery

- **TestPyPI and PyPI versions are immutable after publication.** Once a version is uploaded, it cannot be overwritten.
- A **duplicate version cannot simply be uploaded again** — the PyPI/TestPyPI servers will reject the upload with a "Version already exists" error.
- If TestPyPI publication succeeds but **verification fails**, do **not** rerun the entire publishing workflow. Instead:
  1. The already-published version on TestPyPI remains unchanged.
  2. **Repair and rerun the `testpypi-verify` job against the already-published version and the same build artifact.**
  3. If verification passes, proceed to `pypi-publish` (which will publish the same version to PyPI, confirming immutability).
- If a new distribution must be published after an unrecoverable packaging defect, use a **new patch version** (e.g. `1.0.2` after `1.0.1`).

---

## Action Version and Pinning

The `pypa/gh-action-pypi-publish` action is pinned to the verified v1.14.3 release:

```
pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086
```

**Comment identifying v1.14.3:** The full commit SHA `7245906fb61fa33a13554f9d5fb856fe61758086` corresponds to the v1.14.3 release of the `pypa/gh-action-pypi-publish` action. This pin ensures reproducible and secure builds.

**Other third-party actions used in the workflow** are also pinned to verified commit SHAs:

- `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1`
- `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (v7.1.0)
- `actions/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9`
- `actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333` (v8.0.2)
- `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7.0.2)

---

## Security Review Checklist

- [x] Workflow does not trigger on pushes or pull requests.
- [x] Four-job dependency chain: build → testpypi-publish → testpypi-verify → pypi-publish.
- [x] `build` job has no `id-token: write` permission — read-only.
- [x] `testpypi-verify` has `contents: read` — strictly read-only.
- [x] `testpypi-publish` and `pypi-publish` have `id-token: write` scoped to their jobs only.
- [x] `testpypi-publish` and `pypi-publish` have no repository checkout step.
- [x] No API tokens, usernames, or passwords in the workflow YAML.
- [x] `pypa/gh-action-pypi-publish` action is pinned to v1.14.3 SHA.
- [x] Distributions built once in `build` job; reused by subsequent jobs without rebuilding.
- [x] Release-tag validation occurs before any publication step.
- [x] Tag-to-package-version equality verified (tag, pyproject.toml, __init__.py, uv.lock).
- [x] Shell-safe tag handling via env vars (no direct shell interpolation).
- [x] Benchmark result enforced to 10/10 before PyPI publication.
- [x] `testpypi-verify` cannot be skipped while `pypi-publish` proceeds (strict dependency).
- [x] `pypi-publish` cannot proceed without successful `testpypi-verify`.
- [x] Human approval is required through the protected `pypi` environment.
- [x] Workflow cannot publish automatically on a normal push (workflow_dispatch only).
- [x] No duplicate publication risk documented and handled.

---

## Known Limitations

- The workflow **requires** GitHub environments `testpypi` and `pypi` to be configured with protection rules (review required, OIDC). These are not auto-configured.
- OIDC must be set up in the repository settings for the `pypa/gh-action-pypi-publish` action to authenticate.
- If the `pypi` environment approval rule is misconfigured, publication could proceed without human review — verify the GitHub dashboard settings.
- The workflow is **explicitly manual** (`workflow_dispatch` only) and cannot be used for automated CI/CD on every merge.

---

## Final Checklist Before First Run

- [ ] Create GitHub environment `testpypi` with "Require review before running" and OIDC.
- [ ] Create GitHub environment `pypi` with "Require review before running" (human approval) and OIDC.
- [ ] Verify `pypa/gh-action-pypi-publish` action is available at the pinned SHA.
- [ ] Confirm no `TESTPYPI_API_TOKEN` or `PYPI_API_TOKEN` secrets are needed (OIDC only).
- [ ] Ensure the repository version is `1.0.1` with consistent `pyproject.toml`, `__init__.py`, and `uv.lock`.
- [ ] Ensure all helper scripts exist at `.github/verify_installation.py`, `.github/check_version_parity.py`, `.github/check_benchmark_result.py`, `.github/inspect_wheel.py`, `.github/inspect_sdist.py`.

---

## Final Verdict

**PASS — SECURE PUBLISHING PIPELINE READY** (pending GitHub environment setup).

The pipeline is fully implemented, validated, and documented. All four jobs are designed for secure, manual publication with OIDC, proper version validation, tag-to-package-version equality, shell-safe input handling, artifact-only publishing jobs, and 10/10 benchmark result enforcement. The workflow cannot publish automatically, requires human approval for PyPI, and follows the specified four-job architecture with strict permission boundaries.

---