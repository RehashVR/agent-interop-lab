#!/usr/bin/env python
"""Check version parity across pyproject.toml, __init__.py, and uv.lock."""
import sys
import tomllib

# Read pyproject.toml
with open('pyproject.toml', 'rb') as f:
    pt = tomllib.load(f)

pyproject_version = pt.get('project', {}).get('version')
if pyproject_version is None:
    print('ERROR: Could not find [project] version in pyproject.toml')
    sys.exit(1)

# Read __init__.py
with open('src/agent_interop_lab/__init__.py') as f:
    init_content = f.read()

import re
init_match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_content)
if init_match is None:
    print('ERROR: Could not find __version__ in src/agent_interop_lab/__init__.py')
    sys.exit(1)
init_version = init_match.group(1)

# Read uv.lock and find the [[package]] entry for agent-interop-lab
with open('uv.lock', 'rb') as f:
    lock_data = tomllib.load(f)

lock_version = None
for pkg in lock_data.get('package', []):
    if pkg.get('name') == 'agent-interop-lab':
        lock_version = pkg.get('version')
        break

if lock_version is None:
    print('ERROR: Could not find [package] entry for agent-interop-lab in uv.lock')
    sys.exit(1)

# Check version parity
errors = []
if pyproject_version != init_version:
    errors.append(f'pyproject={pyproject_version} != init__={init_version}')
if pyproject_version != lock_version:
    errors.append(f'pyproject={pyproject_version} != uv.lock={lock_version}')
if init_version != lock_version:
    errors.append(f'init__={init_version} != uv.lock={lock_version}')

if errors:
    for e in errors:
        print(f'Version mismatch: {e}')
    sys.exit(1)
else:
    print(f'Version parity OK: {pyproject_version}')