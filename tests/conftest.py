"""Shared pytest setup: lets the tests import pihole-sync's modules by name.

sync.py imports its siblings by name. Python puts a script's own directory on
its import path, which is how that works in the pod; here pytest is the script.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "base" / "pihole-sync"))
