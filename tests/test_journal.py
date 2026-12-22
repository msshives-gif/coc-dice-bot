"""Exercise the table engine in a process that cannot import the installed game."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest


@pytest.mark.parametrize("mode", ["plain", "journal"])
def test_other_table(mode):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_"))}
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run([sys.executable, "-I", "-B", "tests/journal_game.py", folder, mode],
                                cwd=Path(__file__).resolve().parents[1], env=env,
                                capture_output=True, encoding="utf-8", timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
