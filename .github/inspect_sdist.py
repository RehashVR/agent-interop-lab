#!/usr/bin/env python
"""Inspect sdist for unwanted files."""
import tarfile, sys
tds = '${{ steps.build.outputs.sdist-path }}'
with tarfile.open(tds, 'r:gz') as t:
    for n in t.getnames():
        if '__pycache__' in n or '.pytest_cache' in n or 'venv' in n.lower() or 'interop' in n:
            print(f'UNWANTED: {n}')
            sys.exit(1)
print('SDIST clean: 0 unwanted files')
