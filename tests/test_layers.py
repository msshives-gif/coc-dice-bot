"""Package boundaries, engine vocabulary and file size limits."""
import ast
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys
import tokenize

from tools.imports import Index, boundary
from tools.packages import LARGE


def test_engine_and_cocbot_dependencies():
    root = Path(__file__).resolve().parents[1]
    index = Index(root, ("cocbot", "engine"))
    assert not (bad := [e for e in index.edges if boundary(e)]), bad


def test_engine_names():
    root = Path(__file__).resolve().parents[1]
    game_words = re.compile("keeper|investigator|sanity|luck|mythos|pulp", re.I)
    for path in (root / "engine").rglob("*.py"):
        with path.open("rb") as stream:
            for token in tokenize.tokenize(stream.readline):
                if token.type == tokenize.NAME:
                    assert not game_words.search(token.string), (path, token)
        tree = ast.parse(path.read_bytes())
        reserved = set()
        if path == root / "engine/launch.py":
            # Only the package names that choose() must reject may appear as literals.
            for item in ast.walk(tree):
                if isinstance(item, ast.AnnAssign) and ast.unparse(item.target) == "packages":
                    reserved.update(item.value.elts)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node in reserved or not node.value.startswith(("cocbot", "apps.")), (path, node.lineno, node.value)


def test_package_order():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "tools/layers.py", ".", "--check"], cwd=root, check=True)


def test_discord_file_size():
    root = Path(__file__).resolve().parents[1]
    sizes = {path.relative_to(root).as_posix(): len(path.read_text(encoding="utf8").splitlines())
             for folder in ("apps/discord_bot", "engine") for path in (root / folder).rglob("*.py")}
    table = (root / "CONTRIBUTING.md").read_text(encoding="utf8").split("## Where each moment of play lives")[1].split("\n## ")[0]
    listed = set(re.findall(r"(?:apps/discord_bot|engine)/[\w/]+\.py", table))
    assert not (missing := sizes.keys() - listed), sorted(missing)
    problems = []
    for path, lines in sorted(sizes.items()):
        limit = LARGE.get(path, 700)
        if lines > limit:
            problems.append(f"{path}: {lines} lines (limit {limit}), split the file by subject")
        elif path in LARGE and lines <= 700:
            problems.append(f"{path}: {lines} lines, remove from LARGE")
    for path in sorted(LARGE.keys() - sizes.keys()):
        problems.append(f"{path}: missing, remove from LARGE")
    assert not problems, '\n'.join([*problems, 'See CONTRIBUTING.md "Moving code".'])


def test_rules_file_size():
    root = Path(__file__).resolve().parents[1]
    sizes = {path.relative_to(root).as_posix(): len(path.read_text(encoding="utf8").splitlines())
             for path in (root / "cocbot").rglob("*.py")}
    sizes.pop("cocbot/catalogue.py")      # the text catalogue is data
    problems = [f"{path}: {lines} lines (limit 700), split the file by subject"
                for path, lines in sorted(sizes.items()) if lines > 700]
    assert not problems, '\n'.join([*problems, 'See CONTRIBUTING.md "Moving code".'])


def test_discord_handoffs_have_reasons():
    root = Path(__file__).resolve().parents[1]
    allowed = (root / "tools/layers_allowed.txt").read_text(encoding="utf8").splitlines()
    guide = (root / "CONTRIBUTING.md").read_text(encoding="utf8")
    documented = re.findall(r"^  - `([\w.]+ -> discord\.\w+)` \S.+$", guide, re.MULTILINE)
    assert Counter("local apps.discord_bot." + pair for pair in documented) == Counter(
        line for line in allowed if line.startswith(("local apps.discord_bot.", "top apps.discord_bot."))
    )
