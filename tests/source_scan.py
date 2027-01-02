"""One source pass for layer checks, question bases and help captions.

Keep the engine index and one game or app tree at a time. Return plain
findings to the tests, including when just one test starts the child.
"""
import ast
import json
from pathlib import Path
import re
import sys
import tokenize

from cocbot.catalogue import CATALOG
from engine.text import neutral
from tests import early
from tools.imports import Index
from tools.packages import RULES

ROOT = Path(__file__).resolve().parents[1]


def start():
    return early.start("source scan", _run, early.environ())


def _run(env):
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
            "from tests.source_scan import scan; print(json.dumps(scan()))")
    result = early.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(ROOT)],
                       cwd=ROOT, env=env, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def scan():
    engine = Index(ROOT, folders=("engine",))
    # A package initializer and a sibling module can share a dotted name.
    indexed = {path: engine.trees[module] for module, path in engine.paths.items()}
    classes = {f"{module}::{node.name}" for module, parsed in engine.trees.items()
               for node in parsed.body if isinstance(node, ast.ClassDef)}

    def violations(code):
        return private_reads(list(ast.walk(ast.parse(code))), engine, classes)

    forbidden = (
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
    )
    allowed = (
        "from engine.table.outcomes import refuse as _refuse",
        "from engine.discord.recovery import tasks as _tasks; _tasks.schedule",
        "from engine.discord.roll_posts import Posts; Posts.lock",
    )

    reads, rolls, bases, captions = [], [], [], set()
    unkeyed = []
    vocabulary, wording = {}, set()
    for folder in ("engine", "apps", *RULES):
        for path in (ROOT / folder).rglob("*.py"):
            name = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8-sig")
            tree = indexed[name] if name in indexed else ast.parse(text, filename=name)
            nodes = list(ast.walk(tree))
            if folder == "engine":
                vocabulary[name] = engine_vocabulary(path, nodes)
                wording.update(wording_keys(nodes))
            if "Waiting(" in text or "WaitingQuestion(" in text or "waiting_feed.on_" in text:
                for node in nodes:
                    if isinstance(node, ast.Call) and ast.unparse(node.func) in (
                            "Waiting", "WaitingQuestion", "console_text.Waiting", "waiting_feed.on_event", "waiting_feed.on_roll"):
                        if not any(k.arg in ("key", "decision", "question_id") and not (
                                isinstance(k.value, ast.Constant) and not k.value.value) for k in node.keywords):
                            unkeyed.append(f"{name}:{node.lineno}")
            if folder != "engine" and "engine" in text:
                for line, read in private_reads(nodes, engine, classes):
                    reads.append(f"{name}:{line} {read}")
            if re.search(r"\.id|test_id|roll_id|\b(?:rid|number|n)\b", text):
                rolls.extend(roll_references(path, nodes))
            if name.startswith(("apps/discord_bot/", "engine/discord/")):
                for node in nodes:
                    if isinstance(node, ast.ClassDef):
                        parents = [ast.unparse(base).split(".")[-1] for base in node.bases]
                        bases.append((name, node.lineno, node.name, parents))
            if folder == "apps" or path.parent == ROOT / "engine/discord" or name == "cocbot/rolls/offers.py":
                captions.update(caption_keys(nodes))
    return dict(reads=reads, rolls=rolls, bases=bases, captions=sorted(captions), unkeyed=unkeyed,
                vocabulary=vocabulary, wording=list(wording),
                forbidden={code: violations(code) for code in forbidden},
                allowed={code: violations(code) for code in allowed})


def engine_vocabulary(path, nodes):
    """Keep every name and literal with its location. The layer test owns the checks."""
    with path.open("rb") as stream:
        names = [(token.start, token.string) for token in tokenize.tokenize(stream.readline)
                 if token.type == tokenize.NAME]
    docstrings = {
        item.body[0].value for item in nodes
        if isinstance(item, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and ast.get_docstring(item, clean=False) is not None
    }
    reserved = set()
    if path == ROOT / "engine/launch.py":
        for item in nodes:
            if isinstance(item, ast.AnnAssign) and ast.unparse(item.target) == "packages":
                reserved.update(item.value.elts)
    strings = [(node.lineno, node.value, node in reserved, node in docstrings)
               for node in nodes if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    return names, strings


def wording_keys(nodes):
    for node in nodes:
        if isinstance(node, ast.Call) and node.args:
            name = ast.unparse(node.func).split(".")[-1]
            if name in ("render", "label", "Msg") and isinstance(node.args[0], ast.Constant):
                yield node.args[0].value
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "render"
                   and n.args and ast.unparse(n.args[0]) == ast.unparse(node.target) for n in ast.walk(node)):
                yield from (n.value for n in node.iter.elts if isinstance(n, ast.Constant))


def private_reads(nodes, engine, classes):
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


def roll_references(path, nodes):
    problems = []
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
    for node in nodes:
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
                problems.append(f"{path.relative_to(ROOT)}:{node.lineno} {value.id}")
            if isinstance(value, (ast.Name, ast.Attribute, ast.Subscript)):
                expr = ast.unparse(value)
                if bare.search(expr) and expr not in other and not (
                        expr == "t.id" and path.name == "extended.py"):  # extended task
                    problems.append(f"{path.relative_to(ROOT)}:{node.lineno} {expr}")
    return problems


# The calls that caption a control: i18n's capped label, and the app's button helpers built on it.
CONTROL_TEXT = {k: (v, neutral.CHINESE[k]) for k, v in neutral.ENGLISH.items() if k in neutral.CHINESE} | CATALOG
CAPTIONERS = ("label", "lbl", "_label", "btn", "_btn", "_button")


def caption_keys(nodes):
    keys = set()
    for function in nodes:
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        # One traversal supplies the calls and all possible values for a variable caption.
        literals = set()
        variable = False
        for call in ast.walk(function):
            if isinstance(call, ast.Constant) and call.value in CONTROL_TEXT:
                literals.add(call.value)
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, "id", getattr(call.func, "attr", None))
            if name == "Offer" and len(call.args) > 4:
                caption = call.args[4]
                if isinstance(caption, ast.Call) and getattr(caption.func, "id", None) == "Msg":
                    if caption.args and isinstance(caption.args[0], ast.Constant):
                        keys.add(caption.args[0].value)
            if name in CAPTIONERS:
                for arg in call.args:
                    if isinstance(arg, ast.Constant) and arg.value in CONTROL_TEXT:
                        keys.add(arg.value)
                    elif isinstance(arg, ast.Name):
                        variable = True
        if variable:
            keys |= literals
    return keys
