"""Offline checks for the shared controls and their installation requirements."""
import ast
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from string import Formatter
import subprocess
import sys
import tempfile

from engine.text import i18n, neutral

ROOT = Path(__file__).resolve().parents[1]


def test_screens():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_", "PLEAT_"))}

    def exercise(*args):
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run([sys.executable, "-I", "-B", "tests/screen_game.py", folder, *args],
                                 cwd=ROOT, env=env, capture_output=True, encoding="utf8", timeout=30)
            assert run.returncode == 0, run.stdout + run.stderr

    with ThreadPoolExecutor(max_workers=1) as worker:
        private = worker.submit(exercise)
        exercise("rolls")
        private.result()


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
