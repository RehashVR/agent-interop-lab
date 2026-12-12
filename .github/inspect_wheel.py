#!/usr/bin/env python
"""Inspect wheel for unwanted files."""
import zipfile, sys
whl = '${{ steps.build.outputs.wheel-path }}'
with zipfile.ZipFile(whl, 'r') as z:
    for n in z.namelist():
        if '__pycache__' in n or '.pytest_cache' in n or 'venv' in n.lower() or 'interop' in n:
            print(f'UNWANTED: {n}')
            sys.exit(1)
print('Wheel clean: 0 unwanted files')
