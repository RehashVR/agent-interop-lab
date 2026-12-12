#!/usr/bin/env python
"""Check version parity across pyproject.toml, __init__.py, and uv.lock."""
import tomllib, os, sys, re

with open('pyproject.toml', 'rb') as f:
    pt = tomllib.load(f)

with open('src/agent_interop_lab/__init__.py') as f:
    init_content = f.read().strip()
# Extract version using regex for robustness
init_ver = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_content)
if init_ver is None:
    print('ERROR: Could not find __version__ in __init__.py')
    sys.exit(1)
init_ver = init_ver.group(1)

# Parse uv.lock: find the [[package]] section for agent-interop-lab
with open('uv.lock') as f:
    lock_content = f.read()

# Find the package entry for agent-interop-lab
lock_ver = None
in_package = False
pkg_name = None
for line in lock_content.splitlines():
    stripped = line.strip()
    if stripped == '[[package]]':
        in_package = True
        pkg_name = None
        continue
    if in_package:
        if stripped.startswith('name ='):
            pkg_name = stripped.split('=', 1)[1].strip().strip('"')
        elif stripped.startswith('version =') and pkg_name == 'agent-interop-lab':
            lock_ver = stripped.split('=', 1)[1].strip().strip('"')
            # Once we find the version, we can stop checking this package
            # but we need to handle leaving the [[package]] section
            # Set a flag or just continue - the next [[package]] will reset

# Check version parity
errors = []
if pt['project']['version'] != init_ver:
    errors.append(f'pyproject={pt["project"]["version"]} != init__={init_ver}')
if pt['project']['version'] != lock_ver:
    errors.append(f'pyproject={pt["project"]["version"]} != uv.lock={lock_ver}')
if init_ver != lock_ver:
    errors.append(f'init__={init_ver} != uv.lock={lock_ver}')

if errors:
    for e in errors:
        print(f'Version mismatch: {e}')
    sys.exit(1)
else:
    print('Version parity OK:', pt['project']['version'])