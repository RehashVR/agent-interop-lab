#!/usr/bin/env python
"""Check version parity across tag, pyproject.toml, __init__.py, and uv.lock.

Usage:
    python .github/check_version_parity.py <expected_version>

The expected version is the package version derived from the validated
release tag (e.g. v1.0.1 -> 1.0.1). All four values must match:
  - version from release tag (passed as argument)
  - project.version in pyproject.toml
  - __version__ in src/agent_interop_lab/__init__.py
  - version of agent-interop-lab package entry in uv.lock
"""
import re
import sys
import tomllib


def read_pyproject_version():
    with open('pyproject.toml', 'rb') as f:
        data = tomllib.load(f)
    version = data.get('project', {}).get('version')
    if version is None:
        print('ERROR: Could not find [project] version in pyproject.toml')
        sys.exit(1)
    return version


def read_init_version():
    with open('src/agent_interop_lab/__init__.py') as f:
        content = f.read()
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', content)
    if match is None:
        print('ERROR: Could not find __version__ in src/agent_interop_lab/__init__.py')
        sys.exit(1)
    return match.group(1)


def read_uv_lock_version():
    with open('uv.lock', 'rb') as f:
        data = tomllib.load(f)
    for pkg in data.get('package', []):
        if pkg.get('name') == 'agent-interop-lab':
            version = pkg.get('version')
            if version is None:
                print('ERROR: agent-interop-lab package entry in uv.lock has no version')
                sys.exit(1)
            return version
    print('ERROR: Could not find [package] entry for agent-interop-lab in uv.lock')
    sys.exit(1)


def main():
    if len(sys.argv) != 2:
        print('ERROR: Expected exactly one argument: <expected_version>')
        print('Usage: python .github/check_version_parity.py <expected_version>')
        sys.exit(1)

    expected_version = sys.argv[1]
    if not expected_version:
        print('ERROR: Expected version must not be empty')
        sys.exit(1)

    pyproject_version = read_pyproject_version()
    init_version = read_init_version()
    lock_version = read_uv_lock_version()

    errors = []
    if expected_version != pyproject_version:
        errors.append(f'tag={expected_version} != pyproject={pyproject_version}')
    if expected_version != init_version:
        errors.append(f'tag={expected_version} != init__={init_version}')
    if expected_version != lock_version:
        errors.append(f'tag={expected_version} != uv.lock={lock_version}')
    if pyproject_version != init_version:
        errors.append(f'pyproject={pyproject_version} != init__={init_version}')
    if pyproject_version != lock_version:
        errors.append(f'pyproject={pyproject_version} != uv.lock={lock_version}')
    if init_version != lock_version:
        errors.append(f'init__={init_version} != uv.lock={lock_version}')

    if errors:
        print('Version mismatch:')
        for e in errors:
            print(f'  {e}')
        sys.exit(1)
    else:
        print(f'Version parity OK: {expected_version}')


if __name__ == '__main__':
    main()