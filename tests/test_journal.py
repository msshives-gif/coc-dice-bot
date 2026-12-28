"""Exercise the table engine in a process that cannot import the installed game."""
from pathlib import Path
import sys

import pytest

from tests import early


def _other_table(mode, env):
    result = early.run([sys.executable, "-I", "-B", "tests/journal_game.py", str(early.folder()), mode],
                       cwd=Path(__file__).resolve().parents[1], env=env, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def _start(mode):
    env = {k: v for k, v in early.environ().items() if not k.startswith(("COC_", "DISCORD_"))}
    return early.start(("journal", mode), _other_table, mode, env)


@early.ahead(_start)
@pytest.mark.parametrize("mode", ["plain", "journal"])
def test_other_table(mode):
    _start(mode).result()
