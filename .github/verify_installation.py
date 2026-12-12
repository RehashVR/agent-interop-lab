#!/usr/bin/env python
"""Verify the TestPyPI installation is correct and the package is from site-packages."""

import agent_interop_lab
import os
import sysconfig

# Verify the exact expected package version
expected_version = "1.0.1"
actual_version = agent_interop_lab.__version__
assert actual_version == expected_version, \
    f'Version mismatch: expected {expected_version}, got {actual_version}'
print(f'Version OK: {actual_version}')

# Resolve the module file location
module_file = os.path.abspath(agent_interop_lab.__file__)
print(f'Module file: {module_file}')

# Confirm the module is located under sysconfig.get_paths()["purelib"]
# or the active environment's equivalent site-packages directory
purelib = sysconfig.get_paths().get("purelib", "")
is_site_packages = module_file.startswith(purelib) or \
    any(module_file.startswith(path) for path in sysconfig.get_paths().values())

if not is_site_packages:
    # Fallback: check if it's NOT under the repository source tree
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath('.git')))
    under_repo = repo_root in module_file
    if under_repo:
        msg = f'Package installed from source tree, not site-packages: {module_file}'
        print(f'FAIL: {msg}')
        sys.exit(1)
    else:
        print(f'Installed from non-standard location: {module_file}')
else:
    print('Installed from site-packages: OK')

# Reject imports from the repository source tree
repo_marker = "agent-interop-lab"
if marker in module_file:
    msg = f'Package appears to be imported from source tree: {module_file}'
    print(f'FAIL: {msg}')
    sys.exit(1)

print('Verification PASSED')