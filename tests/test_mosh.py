"""Keep the selected game isolated from pytest's default installation."""
from pathlib import Path
import subprocess
import sys


def test_sheet_and_roll_boundaries():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "tests/mosh_table.py"], cwd=root, check=True, timeout=20)
