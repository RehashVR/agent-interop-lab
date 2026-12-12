#!/usr/bin/env python
"""Verify the TestPyPI installation is correct."""
import agent_interop_lab, os
print("Version:", agent_interop_lab.__version__)
repo = os.path.dirname(os.path.dirname(os.path.abspath(".")))
assert not any(part == "agent-interop-lab" for part in agent_interop_lab.__file__.split(os.sep)), "Package installed from source tree"
print("Installed from site-packages: OK")
