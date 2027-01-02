"""A second test session in one interpreter starts its children afresh (tests/early.py).

The children of a session, its pool and its results belong to that session alone: a later session in the same
interpreter (`pytest.main()` called twice) must run its children again, never hand back the first session's results.
"""
from pathlib import Path
import sys

from tests import early

ROOT = Path(__file__).resolve().parents[1]

# A test whose child is started ahead, using only start() and ahead(), as the suite's tests do.
TINY_TEST = '''
from pathlib import Path
import subprocess
import sys

from tests import early

CHILD = Path(__file__).with_name("child.py")


def _child(env):
    result = subprocess.run([sys.executable, "-I", "-B", str(CHILD)], env=env, capture_output=True, timeout=30)
    assert result.returncode == 0, result


def _start():
    return early.start(("tiny",), _child, early.environ())


@early.ahead(_start)
def test_tiny():
    _start().result()
'''

# Two sessions in one interpreter, the child broken between them.
DRIVER = '''
import sys
from pathlib import Path

import pytest

folder = Path(sys.argv[1])
args = ["-q", "-p", "no:cacheprovider", "-p", "tests.conftest", "--rootdir", str(folder), str(folder / "test_tiny.py")]
(folder / "child.py").write_text("raise SystemExit(0)")
first = pytest.main(args)
(folder / "child.py").write_text("raise SystemExit(1)")
second = pytest.main(args)
print("exit codes", int(first), int(second))
'''


def _sessions(env):
    folder = early.folder()
    (folder / "test_tiny.py").write_text(TINY_TEST, encoding="utf8")
    (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf8")
    return early.run([sys.executable, "-B", "-X", "utf8", "-c", DRIVER, str(folder)], cwd=ROOT,
                     env=env, encoding="utf8", errors="replace", timeout=60)


def _start():
    return early.start("two pytest sessions", _sessions, early.environ())


@early.ahead(_start)
def test_a_second_session_runs_its_children_again():
    result = _start().result()
    assert result.stdout.splitlines()[-1:] == ["exit codes 0 1"], result.stdout + result.stderr
