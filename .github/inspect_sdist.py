#!/usr/bin/env python
"""Inspect sdist for unwanted files."""
import tarfile, sys

tds = sys.argv[1]
with tarfile.open(tds, 'r:gz') as t:
    for n in t.getnames():
        if '__pycache__' in n or '.pytest_cache' in n or 'venv' in n.lower():
            sys.exit(1)
print('SDIST clean: 0 unwanted files')