"""Package boundaries, engine vocabulary and file size limits."""
import ast
from collections import Counter
from pathlib import Path
import re
import tempfile
import tokenize

from tools.imports import Index
from tools.packages import APPS, FIRST, GAMES, LARGE, RULES, UNIVERSAL_APP
from tools.selfcheck import answer, run, tree


def _private_engine_reads(source, engine, classes):
    nodes = list(ast.walk(ast.parse(source)))
    bindings = {}
    declared = set()
    problems = []

    def member(module, name):
        # A module can expose another module or a class under a different name.
        if name in engine.bindings.get(module, {}):
            return engine.resolve(f"{module}::{name}")
        child = f"{module}.{name}"
        if child in engine.paths or child in declared:
            return child

    def owner(expr):
        if isinstance(expr, ast.Name):
            return bindings.get(expr.id)
        if isinstance(expr, ast.Attribute):
            return member(owner(expr.value), expr.attr)

    for node in nodes:
        if isinstance(node, ast.Import):
            module = None
        elif isinstance(node, ast.ImportFrom) and not node.level:
            module = node.module
        else:
            continue
        for item in node.names:
            path = f"{module}.{item.name}" if module else item.name
            parts = path.split(".")
            if parts[0] != "engine":
                continue
            if any(part.startswith("_") for part in parts):
                problems.append((item.lineno, path))
            if module:
                bindings[item.asname or item.name] = member(module, item.name)
            else:
                # An explicit import declares its path, even for a module yet to be added.
                declared.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
                bindings[item.asname or "engine"] = path if item.asname else "engine"

    for node in nodes:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name):
            for target in node.targets:
                if isinstance(target, ast.Name) and node.value.id in bindings:
                    bindings[target.id] = bindings[node.value.id]
    for node in nodes:
        if isinstance(node, ast.Attribute):
            expr, name = node.value, node.attr
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
              and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)):
            expr, name = node.args[0], node.args[1].value
        else:
            continue
        if isinstance(name, str) and name.startswith("_"):
            origin = owner(expr)
            if origin in engine.paths or origin in declared or origin in classes:
                problems.append((node.lineno, ast.unparse(node)))
    return problems


def test_games_use_public_engine_names():
    """Check engine modules and classes through imports and re-exports, including local imports.

    This file-level scan sees simple name copies and literal getattr calls. It cannot
    follow general assignment aliases, dynamic lookups, instance attributes or shadowing.
    """
    root = Path(__file__).resolve().parents[1]
    engine = Index(root, folders=("engine",))
    classes = {f"{module}::{node.name}" for module, parsed in engine.trees.items()
               for node in parsed.body if isinstance(node, ast.ClassDef)}
    for plant in (
        "from engine.x import _y",
        "def local(): from engine.x import _y as public",
        "import engine.x as m; m._y",
        "import engine.x; engine.x._y",
        "from engine.discord import sheets; sheets._y",
        "from engine.discord.recovery import tasks as m; m._resource_error",
        "from engine.discord import recovery; recovery.tasks._resource_error",
        "from engine.discord.roll_posts import Posts; Posts._commit",
        "from engine.discord import roll_posts; roll_posts.Posts._commit",
        'from engine.discord import sheet_viewer as m; getattr(m, "_find")',
        "from engine.discord import sheet_viewer; x = sheet_viewer; x._pages",
    ):
        assert _private_engine_reads(plant, engine, classes), plant
    for valid in (
        "from engine.table.outcomes import refuse as _refuse",
        "from engine.discord.recovery import tasks as _tasks; _tasks.schedule",
        "from engine.discord.roll_posts import Posts; Posts.lock",
    ):
        assert not _private_engine_reads(valid, engine, classes), valid

    problems = []
    for folder in ("apps", *RULES):
        for path in (root / folder).rglob("*.py"):
            source = path.read_bytes()
            if b"engine" in source:
                for line, read in _private_engine_reads(source, engine, classes):
                    problems.append(f"{path.relative_to(root)}:{line} {read}")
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


def test_roll_references_in_text():
    """A raw row identifier in text can expose a concealed roll or point to another result."""
    root = Path(__file__).resolve().parents[1]
    other = {
        "self.user.id",  # signed-in Discord user
        "c.id", "camp.id",  # campaigns, or sheet choices
        "row.id", "character.id",  # sheet navigation and roster
        "event.id", "ev.id",  # History entries
        "inv.id", "r.inv.id", "e.investigator.id",  # investigators
        "task.id",  # extended tasks
        "mark.id",  # day markers
    }
    other_keys = {
        "card_list_line",  # combatant
        "tr3_dead_roll",  # roll_hint has already translated the reference
        "pp_table_head",  # die face
        "ext_void", "ext_preview", "ext_counted",  # task
    }
    renderers = {"render", "label", "Msg", "panel_text", "refuse", "refused", "Footer"}
    bare = re.compile(r"(?:\.id|(?:\b|_)(?:test|roll)_id|['](?:roll|test)_id[']\])$")
    problems = []
    for folder in ("engine", "apps", *RULES):
        for path in (root / folder).rglob("*.py"):
            source = path.read_text("utf8")
            if not re.search(r"\.id|test_id|roll_id|\b(?:rid|number|n)\b", source):
                continue
            for node in ast.walk(ast.parse(source)):
                aliases = []
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in renderers:
                    values = [kw.value for kw in node.keywords]
                    key = getattr(node.args[0], "value", "") if node.args else ""
                    if isinstance(key, str) and key not in other_keys:
                        aliases = [kw.value for kw in node.keywords
                                   if kw.arg in {"id", "test", "roll", "test_id", "roll_id", "rid"}
                                   or kw.arg in {"number", "n"} and ("roll" in key or "test" in key)]
                elif isinstance(node, ast.JoinedStr):
                    if path.name == "roll_talent_service.py" and any(
                            isinstance(part, ast.Constant) and "reading it back failed" in part.value
                            for part in node.values):
                        continue  # RollStored diagnostic, caught before presentation
                    values = [b.value for a, b in zip(node.values, node.values[1:])
                              if isinstance(a, ast.Constant) and a.value.endswith("#") and isinstance(b, ast.FormattedValue)]
                    if any(isinstance(p, ast.Constant) and re.search("roll|test", p.value, re.I) for p in node.values):
                        aliases = values
                else:
                    continue
                for value in values:
                    if isinstance(value, ast.Name) and (value.id == "rid" or value in aliases and value.id in {"number", "n"}):
                        problems.append(f"{path.relative_to(root)}:{node.lineno} {value.id}")
                    if isinstance(value, (ast.Name, ast.Attribute, ast.Subscript)):
                        expr = ast.unparse(value)
                        if bare.search(expr) and expr not in other and not (
                                expr == "t.id" and path.name == "extended.py"):  # extended task
                            problems.append(f"{path.relative_to(root)}:{node.lineno} {expr}")
    assert not problems, "\n".join(problems)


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
