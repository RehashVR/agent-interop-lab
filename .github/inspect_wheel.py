#!/usr/bin/env python
"""Inspect wheel for unwanted files."""
import zipfile, sys

whl = sys.argv[1]
with zipfile.ZipFile(whl, 'r') as z:
    for n in z.namelist():
        if '__pycache__' in n or '.pytest_cache' in n or 'venv' in n.lower():
            sys.exit(1)
print('Wheel clean: 0 unwanted files')