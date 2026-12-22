"""Offline checks for the shared controls and their installation requirements."""
import ast
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from string import Formatter
import subprocess
import sys
import tempfile

from engine.text import i18n, neutral
from tests.helpers import fresh_db

ROOT = Path(__file__).resolve().parents[1]


def test_private_screens():
    _exercise()


def test_roll_screens():
    _exercise("rolls")


def _exercise(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_", "PLEAT_"))}
    with tempfile.TemporaryDirectory() as folder:
        run = subprocess.run([sys.executable, "-I", "-B", "tests/screen_game.py", folder, *args], cwd=ROOT, env=env,
                             capture_output=True, encoding="utf8", timeout=30)
        assert run.returncode == 0, run.stdout + run.stderr


def test_preference_columns():
    with closing(fresh_db()) as installed, closing(sqlite3.connect(":memory:")) as db:
        db.executescript((ROOT / "engine/schema/002_preferences.sql").read_text(encoding="utf8"))
        sql = "PRAGMA table_info(user_preferences)"
        assert db.execute(sql).fetchall() == list(map(tuple, installed.execute(sql)))


def _params(template):
    return {name for _, name, _, _ in Formatter().parse(template) if name is not None}


def test_engine_wording():
    keys = set()
    for path in (ROOT / "engine").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Call) and node.args:
                name = ast.unparse(node.func).split(".")[-1]
                if name in ("render", "label", "Msg") and isinstance(node.args[0], ast.Constant):
                    keys.add(node.args[0].value)
            if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
                if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "render"
                       and n.args and ast.unparse(n.args[0]) == ast.unparse(node.target) for n in ast.walk(node)):
                    keys.update(n.value for n in node.iter.elts if isinstance(n, ast.Constant))
    assert not keys - neutral.ENGLISH.keys()
    for code, default in neutral.ENGLISH.items():
        for text in i18n.CATALOG.get(code, ()):
            assert _params(text) == _params(default), code
