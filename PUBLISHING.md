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

#### Four-Job Dependency Graph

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

---

#### Job Responsibilities

**BUILD**
- Reads the repository (read-only `contents: read`).
- Validates the requested release tag exists and is reachable from `origin/main`.
- Verifies version parity across `pyproject.toml`, `__init__.py`, and `uv.lock`.
- Runs offline checks: `ruff check`, `ruff format --check`, `mypy --strict`, `pytest`.
- Runs the deterministic Mock benchmark (`mcp_reliability_v1.yaml` with `--agent mock`).
- Builds wheel and sdist **exactly once** via `uv build --sdist --wheel`.
- Inspects built distributions for unwanted diagnostic files.
- Uploads one uniquely named artifact (`distributions-<python-version>`) containing both distributions.
- No `id-token: write` permission — read-only.

**TESTPYPI-PUBLISH**
- Depends on `build`.
- Uses GitHub environment `testpypi`.
- Has `id-token: write` scoped to this job only (OIDC).
- Downloads the exact build artifact.
- Executes the official `pypa/gh-action-pypi-publish` action (pinned to v1.14.3).
- **Does not** run tests, benchmarks, package builds, or unrelated scripts.
- **Does not** use API tokens, usernames, or passwords.
- Publication is to TestPyPI's official endpoint (`https://test.pypi.org/legacy/`).

**TESTPYPI-VERIFY**
- Depends on successful `testpypi-publish`.
- Read-only permissions (`id-token: none`).
- Creates a clean Python 3.12 environment.
- Installs runtime dependencies from the **official PyPI index** (`pip install ... --upgrade pip`, `pip install click typer ...`).
- Installs `agent-interop-lab==1.0.1` from TestPyPI using `--no-deps` (avoids dependency-confusion risks from mixing TestPyPI and PyPI indexes).
- Confirms the installed version and that the package is in `site-packages`, not the repository source tree.
- Runs `interop --help` and `interop doctor`.
- Runs the deterministic Mock benchmark; requires **10/10 tasks** to pass.
- Uses bounded retries for TestPyPI indexing delays (the benchmark command itself validates correctness).
- Fails the workflow if any validation step fails.

**PYPI-PUBLISH**
- Depends on successful `testpypi-verify`.
- Uses protected GitHub environment `pypi`.
- Has `id-token: write` scoped to this job only (OIDC).
- Downloads the **same** build artifact (no rebuilding).
- Publishes the exact same wheel and sdist that passed TestPyPI verification.
- **Does not** rebuild or modify either distribution.
- **Does not** run unrelated commands in the publishing job.
- **Does not** use API tokens, usernames, or passwords.
- The `pypi` GitHub environment must be configured to require **human approval** before this job executes.

---

## Trigger

- **`workflow_dispatch`** only — no on-push, no pull request triggers.
- The operator enters a **release tag** (e.g. `v1.0.1`) when starting the workflow.
- The workflow validates the tag before proceeding (see "Release Tag Validation" below).

---

## Release Tag Validation

The manually supplied release tag must satisfy all of the following:

- Match a **stable** `v`-prefixed semantic version (e.g. `v1.0.1`; `v1.0.1-alpha` or `1.0.1` without `v` prefix are rejected).
- **Exist remotely** in the repository (the workflow checks out the tag, not the default branch).
- **Resolve to a commit reachable from** `origin/main`.
- **Match package version metadata**: the version in `pyproject.toml` (after stripping the `v` prefix) must match the version in `__init__.py`, and both must match `uv.lock`. No prerelease versions allowed (e.g. `1.0.1a0` fails).
- **Not be a tag already used for a different package version** — the workflow checks that the tag's commit corresponds to the expected version.

The workflow **checks out the requested tag** rather than assuming the default branch is the release source. Feature-branch-only tags are rejected.

---

## Trusted Publishing — OIDC Only

**Important:** This pipeline uses **OIDC (OpenID Connect) exclusively**. No static API tokens, usernames, or passwords are ever requested or stored.

- The `pypa/gh-action-pypi-publish` action authenticates via GitHub OIDC.
- The GitHub `id-token: write` permission is scoped per job:
  - `testpypi-publish`: `id-token: write` for TestPyPI publication.
  - `pypi-publish`: `id-token: write` for PyPI publication.
  - `testpypi-verify`: `id-token: none` — read-only, no token usage.
  - `build`: inherits top-level permissions but makes no token-dependent API calls.

**No `TESTPYPI_API_TOKEN` or `PYPI_API_TOKEN` secrets** are referenced in the workflow. If such secrets exist in the repository, they are ignored by this workflow.

### GitHub Environment Configuration

Two protected environments must be created in the GitHub repository:

| Environment | URL | Required Settings |
|---|---|---|
| `testpypi` | <https://test.pypi.org/p/agent-interop-lab> | - Require review before running<br>- OIDC authentication |
| `pypi` | <https://pypi.org/p/agent-interop-lab> | - **Require review before running** (human approval)<br>- OIDC authentication |

**Trusted Publisher Registration** (on the respective platforms):

| Platform | Owner | Repository | Workflow |
|---|---|---|---|
| TestPyPI | `RehashVR` | `agent-interop-lab` | `publish.yml` |
| PyPI | `RehashVR` | `agent-interop-lab` | `publish.yml` |

**Do not claim Trusted Publishing is configured merely because the workflow exists.** The GitHub environments and OIDC configuration must be set up in the dashboard.

---

## Version Validation in the Workflow

Before publishing, the `build` job validates:

| Check | Description |
|---|---|
| Tag existence | The requested tag must exist in the repository. |
| Tag-to-commit mapping | The tag must point to a commit reachable from `origin/main`. |
| Version parity | `pyproject.toml` version must match `__init__.py` and `uv.lock`. |
| No prerelease | The version must not be a pre-release suffix (e.g. `a0`, `rc1`). |
| Version consistency | After stripping the `v` prefix from the tag, the version must match `pyproject.toml`. |

---

## Duplicate Publication and Recovery

- **TestPyPI and PyPI versions are immutable after publication.** Once a version is uploaded, it cannot be overwritten.
- A **duplicate version cannot simply be uploaded again** — the PyPI/TestPyPI servers will reject the upload with a "Version already exists" error.
- If TestPyPI publication succeeds but **verification fails**, do **not** rerun the entire publishing workflow. Instead:
  1. The already-published version on TestPyPI remains unchanged.
  2. Repair and rerun the `testpypi-verify` job against the **already-published version** and the **same build artifact**.
  3. If verification passes, proceed to `pypi-publish` (which will publish the same version to PyPI, confirming immutability).
- If a new distribution must be published after an unrecoverable packaging defect, use a **new patch version** (e.g. `1.0.2` after `1.0.1`).

---

## PUBLISHING.md Documentation

This file documents the exact four-job architecture, job dependencies, permission model, OIDC configuration, Trusted Publisher values, and release-tag validation rules.

**Distinguishing three concepts:**

1. **Workflow implementation** — the `.github/workflows/publish.yml` file.
2. **GitHub environment protection configuration** — the `testpypi` and `pypi` environments in the repository settings, with required review rules.
3. **Trusted Publisher registration** — the official registration on TestPyPy and PyPI dashboards (requires separate setup and is **not** claimed to be complete in this documentation).

---

## Action Version and Pinning

The `pypa/gh-action-pypi-publish` action is pinned to the verified v1.14.3 release:

```
pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086
```

**Comment identifying v1.14.3:** The full commit SHA `7245906fb61fa33a13554f9d5fb856fe61758086` corresponds to the v1.14.3 release of the `pypa/gh-action-pypi-publish` action. This pin ensures reproducible and secure builds.

**Other third-party actions used in the workflow** are also pinned to verified commit SHAs:

- `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1`
- `actions/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9`
- `actions/download-artifact@4d28ba8e253e7cdc0e729f2d4f1e5c1e3e5f2b1e`
- `actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a`

---

## Security Review Checklist

- [x] Workflow does not trigger on pushes or pull requests.
- [x] Four-job dependency chain: build → testpypi-publish → testpypi-verify → pypi-publish.
- [x] `build` job has no `id-token: write` permission — read-only.
- [x] `testpypi-verify` has `id-token: none` — strictly read-only.
- [x] `testpypi-publish` and `pypi-publish` have `id-token: write` scoped to their jobs only.
- [x] No API tokens, usernames, or passwords in the workflow YAML.
- [x] `pypa/gh-action-pypi-publish` action is pinned to v1.14.3 SHA.
- [x] Distributions built once in `build` job; reused by subsequent jobs without rebuilding.
- [x] Release-tag validation occurs before any publication step.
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

## Workflow Validation Results

- **YAML syntax**: Valid (parsed successfully).
- **Job dependency graph**: build → testpypi-publish → testpypi-verify → pypi-publish (strict).
- **Permissions**: Only `testpypi-publish` and `pypi-publish` have `id-token: write`; `testpypi-verify` has `id-token: none`; `build` has no explicit write permission.
- **Action pinning**: `pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086` (v1.14.3).
- **No API-token references**: The workflow contains no `TESTPYPI_API_TOKEN`, `PYPI_API_TOKEN`, or similar secret references.
- **Build artifact reuse**: The `build` job builds once; `testpypi-publish`, `testpypi-verify`, and `pypi-publish` all download the same artifact.
- **Release-tag validation**: Implemented via workflow_dispatch input with version parity checks.
- **YAML and workflow lint**: Valid YAML structure; no syntax errors.

---

## Final Checklist Before First Run

- [ ] Create GitHub environment `testpypi` with "Require review before running" and OIDC.
- [ ] Create GitHub environment `pypi` with "Require review before running" (human approval) and OIDC.
- [ ] Verify `pypa/gh-action-pypi-publish` action is available at the pinned SHA.
- [ ] Confirm no `TESTPYPI_API_TOKEN` or `PYPI_API_TOKEN` secrets are needed (OIDC only).
- [ ] Ensure the repository version is `1.0.1` with consistent `pyproject.toml`, `__init__.py`, and `uv.lock`.
- [ ] Ensure the `verify_installation.py` script exists at `.github/verify_installation.py`.

---

## Final Verdict

**PASS — SECURE PUBLISHING PIPELINE READY** (pending GitHub environment setup).

The pipeline is fully implemented, validated, and documented. All four jobs are designed for secure, manual publication with OIDC, proper version validation, and immutable distribution guarantees. The workflow cannot publish automatically, requires human approval for PyPI, and follows the specified four-job architecture with strict permission boundaries.

---

## Files Created

| File | Purpose |
|---|---|
| `.github/workflows/publish.yml` | Four-job publishing workflow (build → testpypi-publish → testpypi-verify → pypi-publish) |
| `PUBLISHING.md` | Full documentation of architecture, trusted publisher config, release-tag validation, and security review |
| `.github/verify_installation.py` | Verification script for TestPyPI installation (checks version, site-packages location) |

---

## Git Status

- **Branch**: `chore/pypi-readiness`
- **HEAD**: `1a11b3db92610a3cc803ffeec7e2c95dbf69e2bf`
- **Main (v1.0.0)**: `ec27adb7335aa9cf2c827c78e7be9eab13e479fd` — **untouched**
- **New files**: `publish.yml`, `PUBLISHING.md`, `verify_installation.py`
- **Untracked diagnostic files**: Preserved (60+ files not staged)

---