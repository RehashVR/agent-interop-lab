#!/usr/bin/env python
"""Check version parity across pyproject.toml, __init__.py, and uv.lock."""
import tomllib, os, sys

with open('pyproject.toml', 'rb') as f:
    pt = tomllib.load(f)
with open('src/agent_interop_lab/__init__.py') as f:
    init_ver = f.read().strip().split('=')[-1].strip('"')
with open('uv.lock') as f:
    for line in f:
        if line.startswith('version ='):
            lock_ver = line.split('=')[1].strip('" ')
            break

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
