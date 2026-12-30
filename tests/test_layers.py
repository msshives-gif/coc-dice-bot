"""Package boundaries, engine vocabulary and file size limits."""
import ast
from collections import Counter
from pathlib import Path
import re
import tempfile
import tokenize

from tests import early, source_scan
from tools.packages import APPS, FIRST, GAMES, LARGE, RULES, UNIVERSAL_APP
from tools.selfcheck import answer, run, tree


@early.ahead(source_scan.start)
def test_games_use_public_engine_names():
    """Check engine modules and classes through imports and re-exports, including local imports.

    This file-level scan sees simple name copies and literal getattr calls. It cannot
    follow general assignment aliases, dynamic lookups, instance attributes or shadowing.
    """
    findings = source_scan.start().result()
    for plant, violations in findings["forbidden"].items():
        assert violations, plant
    for valid, violations in findings["allowed"].items():
        assert not violations, valid
    problems = findings["reads"]
    assert not problems, problems


def test_engine_names():
    root = Path(__file__).resolve().parents[1]
    for key, game in GAMES.items():
        assert isinstance(game.words, tuple) and game.words and all(word.strip() for word in game.words), (
            f"Add words for {key} in tools/packages.py")
    words = "|".join(re.escape(word) for game in GAMES.values() for word in game.words)
    game_words = re.compile(rf"\b(?:{words})\b", re.I)
    # Split lowerCamelCase and capital runs such as IDField at their word breaks.
    case_change = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
    stored = {
        "investigator_id": "sheet_outbox column in engine/schema/014_history.sql:121, needs a migration to rename",
    }
    for path in (root / "engine").rglob("*.py"):
        with path.open("rb") as stream:
            for token in tokenize.tokenize(stream.readline):
                if token.type == tokenize.NAME:
                    name = case_change.sub(" ", token.string.replace("_", " "))
                    assert not game_words.search(name), (path, token)
        tree = ast.parse(path.read_bytes())
        docstrings = {
            item.body[0].value for item in ast.walk(tree)
            if isinstance(item, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and ast.get_docstring(item, clean=False) is not None
        }
        reserved = set()
        if path == root / "engine/launch.py":
            # Only the package names that choose() must reject may appear as literals.
            for item in ast.walk(tree):
                if isinstance(item, ast.AnnAssign) and ast.unparse(item.target) == "packages":
                    reserved.update(item.value.elts)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node in reserved or not node.value.startswith((*RULES, "apps.")), (path, node.lineno, node.value)
                if node not in docstrings and node.value not in stored:
                    assert not game_words.search(node.value.replace("_", " ")), (path, node.lineno, node.value)


@early.ahead(source_scan.start)
def test_roll_references_in_text():
    """A raw row identifier in text can expose a concealed roll or point to another result."""
    problems = source_scan.start().result()["rolls"]
    assert not problems, "\n".join(problems)


def test_source_scan_distinguishes_package_from_sibling_module(tmp_path, monkeypatch):
    initializer = "engine/discord/__init__.py"
    tree(tmp_path, {
        "engine/discord.py": "",
        initializer: 'def show(row): return f"Roll #{row.roll_id}"\nclass Spend(ui.View): pass\n',
    })
    monkeypatch.setattr(source_scan, "ROOT", tmp_path)
    findings = source_scan.scan()
    assert findings["rolls"] == [f"{Path(initializer)}:1 row.roll_id"]
    assert findings["bases"] == [(initializer, 2, "Spend", ["View"])]


def test_package_order():
    """A type-only game import still crosses the boundary. Selfcheck scans the checkout."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        tree(root, {"engine/rolling/dice.py": "if TYPE_CHECKING:\n    import cocbot"})
        ok, detail = answer("layers", run("layers.py", root, "--check"), 1,
                            "forbidden import: engine.rolling.dice -> cocbot")
        assert ok, detail


def test_discord_file_size():
    root = Path(__file__).resolve().parents[1]
    sizes = {path.relative_to(root).as_posix(): len(path.read_text(encoding="utf8").splitlines())
             for folder in (*APPS, UNIVERSAL_APP, "engine") for path in (root / folder).rglob("*.py")}
    table = (root / "CONTRIBUTING.md").read_text(encoding="utf8").split("## Where each moment of play lives")[1].split("\n## ")[0]
    listed = set(re.findall(r"(?:apps|engine)/[\w/]+\.py", table))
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
             for game in RULES for path in (root / game).rglob("*.py")}
    sizes.pop(FIRST.rules + "/catalogue.py")      # the text catalogue is data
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
