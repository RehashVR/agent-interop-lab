#!/usr/bin/env python
"""Inspect sdist for unwanted files."""
import tarfile, sys

tds = sys.argv[1]
with tarfile.open(tds, 'r:gz') as t:
    for n in t.getnames():
        lower = n.lower()
        parts = lower.split('/')
        if any(part == '__pycache__' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part == '.pytest_cache' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part == 'venv' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part.startswith('.env') for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part.startswith('.interop') for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part in ('id_rsa', 'id_dsa', '.credentials') for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if lower.endswith('.pyc') or lower.endswith('.pyo'):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part == 'preflight-source' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part == 'verify_testpypi_existing.py' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
        if any(part == '.preflight-tool' for part in parts):
            print(f'UNWANTED: {n}')
            sys.exit(1)
print('SDIST clean: 0 unwanted files')