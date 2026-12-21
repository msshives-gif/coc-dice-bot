"""A module patch must still reach a lookup of the patched name."""
from pathlib import Path
import subprocess
import sys


def test_patch_targets():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "tools/patch_targets.py", "."], cwd=root, check=True)
