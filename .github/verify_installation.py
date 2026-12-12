#!/usr/bin/env python
"""Verify the TestPyPI installation is correct and the package is from site-packages."""

import os
import sys
import sysconfig
from pathlib import Path

# Expected package version from environment variable (set by workflow from validated tag)
expected_version = os.environ.get("EXPECTED_VERSION")
if not expected_version:
    print("ERROR: EXPECTED_VERSION environment variable not set")
    sys.exit(1)

import agent_interop_lab

actual_version = agent_interop_lab.__version__
assert actual_version == expected_version, \
    f'Version mismatch: expected {expected_version}, got {actual_version}'
print(f'Version OK: {actual_version}')

# Resolve the module file location using pathlib
module_path = Path(agent_interop_lab.__file__).resolve()
print(f'Module file: {module_path}')

# Confirm the module is under the active environment's purelib or platlib
paths = sysconfig.get_paths()
purelib = Path(paths.get("purelib", "")).resolve()
platlib = Path(paths.get("platlib", "")).resolve()

is_site_packages = False
if purelib:
    try:
        module_path.relative_to(purelib)
        is_site_packages = True
    except ValueError:
        pass
if platlib:
    try:
        module_path.relative_to(platlib)
        is_site_packages = True
    except ValueError:
        pass

if not is_site_packages:
    msg = f'Package not installed from site-packages: {module_path}'
    print(f'FAIL: {msg}')
    sys.exit(1)
else:
    print('Installed from site-packages: OK')

# Reject imports from the repository source tree using pathlib containment
repo_path = Path.cwd().resolve()
try:
    module_path.relative_to(repo_path)
    print(f'FAIL: Package installed from source tree: {module_path}')
    sys.exit(1)
except ValueError:
    print('Package not from source tree: OK')

print('Verification PASSED')