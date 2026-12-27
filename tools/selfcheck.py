"""python tools/selfcheck.py [--quick]

Run small good and broken examples in temporary folders. Check exit codes
and diagnostic text so a crash cannot pass for a rejection. Unless --quick,
also check the current checkout and the original moves exported by git archive.
A source download or shallow clone may lack some or all of the history.
Exit 1 for any wrong answer. Skipped history is reported separately.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

TOOLS = Path(__file__).resolve().parent
HISTORY = (
    ("u12", "760bda6", "55aa276", 22),
    ("u3", "f00d874", "a9bb30d", 10),
    ("u4", "ab7a4ce", "a425c92", 56),
    ("u5", "a306384", "04e903c", 20),
    ("u6", "04e903c", "c4ea663", 12),
    ("lift", "c4ea663", "45d1c8b", 0),
)


def run(tool, *args, cwd=None):
    return subprocess.run([sys.executable, "-B", "-X", "utf8", TOOLS / tool, *args],
                          capture_output=True, encoding="utf-8", timeout=120, cwd=cwd)


def answer(case, result, expected, *messages):
    output = result.stdout + result.stderr
    missing = [s for s in messages if s not in output]
    ok = result.returncode == expected and not missing and "Traceback (most recent call last)" not in output
    detail = "" if ok else f" expected {expected}, missing {missing}, output {output[-450:].strip()!r}"
    return ok, f"{'PASS' if ok else 'FAIL'} {case} {result.returncode}{detail}"


def tree(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")
    return root


def history(pair):
    case, src, dst, count = pair
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for rev in (src, dst):
            if not shutil.which("git") or subprocess.run(
                    ["git", "cat-file", "-e", rev + "^{commit}"], cwd=TOOLS,
                    capture_output=True, timeout=15).returncode:
                return None, f"SKIP {case} git or commit {rev} unavailable"
            result = subprocess.run(["git", "archive", "--format=zip", rev, "--",
                                     ":(glob)**/*.py", ":(exclude,glob)**/.env*", ":(exclude)data/sheets"],
                                    cwd=TOOLS.parent, capture_output=True, check=True, timeout=30)
            with zipfile.ZipFile(io.BytesIO(result.stdout)) as archive:
                archive.extractall(root / rev, [p for p in archive.namelist() if p.endswith(".py")])
        manifest = [TOOLS / "selfcheck/manifests" / (case + ".manifest")] if count else []
        result = run("moved.py", root / src, root / dst, *manifest)
        summary = f"{count} declared, 0 differences"
        checks = ["\n" + summary + ","]
        if not count:
            checks.append("Lifted imports: 1382\n")
        if case == "u12":
            checks.extend(["lift from try apps/discord_bot/opposed_views.py::start_opposed:62 args_pick",
                           "OpposedModal._answer:394 PickNeeded"])
        label = f"{case} {summary}" if count else f"Lifted imports: 1382, {summary}"
        return answer(label, result, 0, *checks)


def moves(root):
    a, b = "cocbot/a.py", "cocbot/b.py"
    manifest = root / "moves"
    report = root / "lifts.json"

    def check(case, old, new, message, declaration="", code=1):
        before = tree(root / case / "before", old if isinstance(old, dict) else {a: old})
        after = tree(root / case / "after", new if isinstance(new, dict) else {a: new})
        manifest.write_text(declaration, encoding="utf-8")
        result = run("moved.py", before, after, manifest, "--json", report)
        return answer("moved " + case, result, code, message)

    body = "def roll(): return math.ceil(1.2)\n"
    text = "import math\n" + body
    move = f"{a}::roll -> {b}::roll"
    yield check("honest move", {a: text}, {b: text}, "1 declared, 0 differences,", move, 0)
    yield check("changed body", {a: text}, {b: text.replace("1.2", "2.2")}, f"changed {move}\n", move)
    yield check("deleted import", {a: text}, {b: body}, f"binding {move} math.ceil: math::ceil -> unbound math.ceil", move)
    dep = "def hold(): pass\n"
    local = "def f():\n    from cocbot.b import hold\n    hold()\n"
    top = "from cocbot.b import hold\ndef f():\n    hold()\n"
    yield check("missing local name", {a: local, b: dep}, {a: local.replace("bot.b", "bot.a"), b: dep},
                "cocbot/a.py:2 local import hold: expected cocbot.b::hold, got ['cocbot.a::hold']")
    yield check("below use", {a: local, b: dep},
                {a: "def f():\n    hold()\n    from cocbot.b import hold\n", b: dep},
                "cocbot/a.py:3 local import hold below use on line 2")
    branch = ("def f(flag):\n    if flag:\n        import math\n        pass\n"
              "    else:\n        import math\n        pass\n    return math.pi\n")
    yield check("partial lift", branch, "import math\n" + branch.replace("        import math\n", "", 1),
                "lifted import cocbot/a.py::f:3 math: remaining local binding in f")
    guard = "def f():\n    try:\n        import math\n        return math.pi\n    except ImportError: pass\n"
    yield check("import guard", guard, "import math\n" + guard.replace("        import math\n", ""),
                "lifted import cocbot/a.py::f:3 math: import left try guard")
    yield check("third party", "def f():\n    import pypdf\n    return pypdf\n",
                "import pypdf\ndef f():\n    return pypdf\n", "lifted import cocbot/a.py::f:2 pypdf: third-party import pypdf")
    cycle = "import cocbot.a\n" + dep
    yield check("cycle", {a: local, b: cycle}, {a: top, b: cycle},
                "lifted import cocbot/a.py::f:2 hold: top-level import cycle through cocbot.b")
    patch = {"tests/t.py": "from unittest.mock import patch\npatch('cocbot.b.hold')\n", b: dep}
    yield check("patched origin", {a: local, **patch}, {a: top, **patch},
                "lifted import cocbot/a.py::f:2 hold: unstable origin cocbot.b::hold")
    yield check("stale exports", {a: "__all__ = ['roll']\n" + text},
                {a: "__all__ = ['roll']\n", b: text}, "cocbot/a.py:1 unresolved __all__ cocbot.a.roll", move)
    doc = 'def roll():\n    "old"\n    pass\n'
    yield check("docstring", doc, doc.replace("old", "new"), f"changed {a}::roll\n")
    command = "@tree.command()\n" + doc
    yield check("callback", command, command.replace("old", "new"),
                f"{a}::roll: Discord uses the callback docstring", f"~ {a}::roll docstring")
    method = "    def ask(self): return 1\n"
    cls, other = "class A:\n    pass\n", "class B:\n    pass\n"
    caller = "def caller(): return A().ask()\n"
    yield check("wrong class", cls + method + other + caller, cls + other + method + caller,
                "\ncocbot/a.py:6 cannot resolve A().ask after moving cocbot.a::A.ask", f"{a}::A.ask -> {a}::B.ask")
    for label, body, line, receiver in [
        ("super", "class S(A):\n    def go(self): return super().ask()", 7, "super()"),
        ("classmethod", "class S(A):\n    @classmethod\n    def go(cls): return cls().ask()", 8, "cls()"),
        ("local instance", "def go():\n    x = A()\n    return x.ask()", 8, "x"),
        ("branch rebind", "def go(c):\n    x = A()\n    if c:\n        x = B()\n    return x.ask()", 10, "x"),
    ]:
        yield check(label, cls + method + other + body, cls + other + method + body,
                    f"\n{a}:{line} cannot resolve {receiver}.ask after moving cocbot.a::A.ask",
                    f"{a}::A.ask -> {a}::B.ask")
    explicit = "def caller(a): return A.ask(a)\n"
    yield check("updated class", cls + method + other + explicit,
                cls + other + method + explicit.replace("A.ask", "B.ask"),
                "1 declared, 0 differences,", f"{a}::A.ask -> {a}::B.ask", 0)
    yield check("out of class", cls + method + caller, cls + method.strip() + "\n" + caller,
                "\ncocbot/a.py:4 cannot resolve A().ask after moving cocbot.a::A.ask", f"{a}::A.ask -> {a}::ask")
    unrelated = "class C:\n" + method + "def caller(a): return a.ask()\n"
    yield check("unknown receiver", {a: cls + method + other, b: unrelated},
                {a: cls + other + method, b: unrelated},
                "\ncocbot/b.py:3 cannot resolve a.ask", f"{a}::A.ask -> {a}::B.ask")
    lookup = method.replace("ask(self)", "get(self, key)")
    dictionary = "def caller(d): return d.get('k')\n"
    yield check("dictionary", cls + lookup + other + dictionary, cls + other + lookup + dictionary,
                "\ncocbot/a.py:6 cannot resolve d.get", f"{a}::A.get -> {a}::B.get")
    subclass = "class B(A):\n    pass\n"
    inherited = "def caller(): return B().ask()\n"
    yield check("destination constructor", cls + method + subclass + inherited,
                cls + subclass + method + inherited,
                "\ncocbot/a.py:6 cannot resolve B().ask", f"{a}::A.ask -> {a}::B.ask")
    bare = "def caller(a): return ask(a)\n"
    yield check("into class", cls + method.strip() + "\n" + bare, cls + method + bare,
                f"binding {a}::caller ask: cocbot.a::ask -> unbound ask", f"{a}::ask -> {a}::A.ask")
    field = cls + "    def __init__(self): self.old = 0\n"
    yield check("instance rename", field, field.replace("old", "new"),
                "renamed instance attribute cannot be declared", f"{a}::A.old -> {a}::A.new", 2)
    source = ("class Refused(Exception): pass\nfrom cocbot.b import first\n"
              "def f():\n    try:\n        from cocbot.b import hold\n"
              "        hold()\n    except Refused: pass\n")
    target = source.replace("from cocbot.b import first", "from cocbot.c import first, hold").replace(
        "        from cocbot.b import hold\n", "")
    defs = "def first(): pass\n" + dep
    status = check("project guard", {a: source, b: defs}, {a: target, "cocbot/c.py": defs},
                   "hold catches Refused", "\n".join(f"{b}::{n} -> cocbot/c.py::{n}" for n in ("first", "hold")), 0)
    if status[0] and [x.get("guard") for x in json.loads(report.read_text())] != [["Refused"]]:
        status = False, "FAIL moved project guard missing JSON handlers"
    yield status


def recordings(root):
    root.mkdir()
    def scenario(name):
        return [dict(scenario=name, step=1, messages=[{"content": "hit"}, {"content": "damage"}]),
                dict(scenario=name, step=2),
                dict(scenario=name, step="state", rows={"events": {"1": {"kind": "a", "id": 1}}})]

    a, b = scenario("a"), scenario("b")
    original = a + b
    message = scenario("a") + b
    message[0]["messages"][0]["content"] = "miss"
    later = scenario("a") + b
    later[0]["messages"][1]["content"] = "healing"
    changed = scenario("a") + scenario("b")
    for i in (2, 5):
        changed[i]["rows"]["events"]["1"]["kind"] = "b"
    extra = scenario("a") + b
    extra[2]["rows"]["events"]["2"] = {}
    mixed = scenario("a") + b
    mixed[2]["rows"]["events"]["1"] = {"kind": "b", "id": True}

    def save(name, rows):
        path = root / name
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    left = save("left", original)
    for tool in ("diff", "cmp_tables"):
        def compare(label, rows, code, *checks, allow=None):
            options = ["--allow", allow] if allow else []
            result = run(f"replay/{tool}.py", left, save("right", rows), *options)
            return answer(tool + " " + label, result, code, *checks)

        exact = tool == "diff"
        yield compare("identical", original, 0, "0 differences across 0 records in 0 scenarios (6 vs 6 records)"
                      if exact else "records 6 6 only a [] only b []")
        yield compare("missing scenario", a, 1, "b  /  step 1\n  step removed" if exact else
                      "records 6 3 only a [('b', 1), ('b', 2), ('b', 'state')] only b []")
        yield compare("scenario order", b + a, 1, "a  /  step 1\n  record moved from line 1 to 4"
                      if exact else "record 1: ('a', 1) -> ('b', 1)")
        yield compare("missing step", a[1:] + b, 1, "a  /  step 1\n  step removed"
                      if exact else "records 6 5 only a [('a', 1)] only b []")
        yield compare("duplicate step", a[:1] + original, 1, "line 2: duplicate scenario and step ('a', 1)")
        yield compare("step order", [a[1], a[0], a[2]] + b, 1, "a  /  step 1\n  record moved from line 1 to 2"
                      if exact else "record 1: ('a', 1) -> ('a', 2)")
        yield compare("missing state", a[:-1] + b, 1, "missing final state for a")
        yield compare("duplicate state", a + [a[-1]] + b, 1, "line 4: duplicate scenario and step ('a', 'state')")
        unexpected = "a unexpected state change in events"
        yield compare("state value", changed, 1, 'events row 1 kind changed from "a" to "b"' if exact else unexpected)
        yield compare("extra row", extra, 1, "events row 2 added {}" if exact else unexpected)
        if exact:
            yield compare("message text", message, 1, 'a  /  step 1\n  message 1 content changed from "hit" to "miss"')
            yield compare("later message text", later, 1,
                          'a  /  step 1\n  message 2 content changed from "damage" to "healing"')
        else:
            yield compare("allowed", changed, 0, 'allowed events.kind: "a" -> "b": 2', allow="events.kind")
            yield compare("other column", mixed, 1, unexpected, allow="events.kind")
            yield compare("added row despite allowance", extra, 1, unexpected, allow="events.kind")
            yield compare("unused allowance", original, 1, "unused --allow events.kind", allow="events.kind")
            yield compare("wildcard", original, 2, "unsupported wildcard: events.*", allow="events.*")


def catalogues(root):
    def catalogue(folder, pairs):
        files = {"cocbot/__init__.py": "", "cocbot/i18n.py": ""}
        module = "i18n" if folder == "old" else "catalogue"
        files[f"cocbot/{module}.py"] = f"CATALOG = {pairs!r}"
        return tree(root / folder, files)

    pairs = {"first": ("one", "一"), "second": ("two", "二")}
    left = catalogue("old", pairs)
    for label, right, alias, code, message in [
        ("identical", pairs, "", 0, "2 -> 2 keys, 0 differences,"),
        ("changed text", {**pairs, "first": ("one", "二")}, "", 1, "changed first zh"),
        ("missing key", {"first": pairs["first"]}, "", 1, "missing second (was second)"),
        ("wrong alias", pairs, "first -> second", 1, "conflicting text for first and second -> second"),
    ]:
        path = root / "aliases"
        path.write_text(alias, encoding="utf-8")
        yield answer("catalogue " + label, run("catalogue_same.py", left, catalogue("new", right), path), code,
                     message)


def imports(root):
    for label, back, code in [("acyclic", "", 0), ("cycle", "import cocbot.a", 1)]:
        src = tree(root, {"cocbot/a.py": "import cocbot.b", "cocbot/b.py": back})
        cycles = "[['cocbot.a', 'cocbot.b']]" if back else "[]"
        yield answer("imports " + label, run("imports.py", src), code, f"top_cycles {cycles}\n")


def layers(root):
    # Use an independent map and baseline, even when run from a real checkout.
    root.mkdir()
    for file in ("imports.py", "layers.py", "packages.py", "moved.py", "bindings.py"):
        shutil.copyfile(TOOLS / file, root / file)
    with (root / "packages.py").open("a", encoding="utf-8") as f:
        f.write('\nINTENDED = {"cocbot/old.py": "db"}\n')
    script = root / "layers.py"
    src = tree(root / "src", {"cocbot/old.py": "", "cocbot/sheet/edit.py": "import cocbot.old",
                              "cocbot/play/rolls/run.py": "import cocbot.play.luck.cost",
                              "cocbot/play/luck/cost.py": "import cocbot.old",
                              "apps/discord_bot/posts/post.py": "import cocbot.sheet.edit"})
    baseline = root / "layers_allowed.txt"
    baseline.write_text("")
    def check(label, code, *messages, mode="--check"):
        return answer("layers " + label, run(script, src, mode) if mode else run(script, src), code, *messages)

    yield check("honest", 0, "0 top-level back-edges, 0 function-level pairs")
    tree(src, {"engine/rolling/dice.py": "import random",
               "engine/discord/post.py": "import discord\nfrom engine.rolling import dice"})
    yield check("engine dependencies", 0, "0 top-level back-edges, 0 function-level pairs")
    dice = src / "engine/rolling/dice.py"
    for label, code, target in [
        ("top", "import cocbot.old", "cocbot.old"),
        ("local", "def roll():\n    from apps.discord_bot.posts import post", "apps.discord_bot.posts.post"),
        ("other game", "import othergame.rules", "othergame.rules"),
        ("type only", "if TYPE_CHECKING:\n    import cocbot", "cocbot"),
        ("discord", "import discord", "discord"),
    ]:
        dice.write_text(code)
        yield check("engine " + label, 1, "forbidden import: engine.rolling.dice -> " + target)
    dice.write_text("import cocbot.old")
    yield check("engine write refused", 1, "forbidden import: engine.rolling.dice -> cocbot.old",
                mode="--write-allowed")
    dice.write_text("")
    baseline.write_text("local engine.rolling.dice -> rules.db\n")
    yield check("engine exception", 1, "no layer exceptions for engine: local engine.rolling.dice -> rules.db")
    baseline.write_text("")
    old = src / "cocbot/old.py"
    top = "import cocbot.sheet.edit\n"
    local = "def f():\n    import cocbot.sheet.edit\n"
    old.write_text(top)
    yield check("new top", 1, "new: top cocbot.old -> cocbot.sheet.edit cocbot=cocbot")
    old.write_text(local)
    yield check("new local", 1, "new: local cocbot.old -> rules.sheet")
    old.write_text(top + local)
    yield check("measure", 0, "1 top-level back-edges, 1 function-level pairs", mode="")
    counts = "1 top-level back-edges, 1 function-level pairs"
    yield check("write", 0, counts, mode="--write-allowed")
    yield check("listed", 0, counts)
    manifest = root / "moves"
    manifest.write_text("cocbot/sheet/old.py::arrangement -> cocbot/sheet/edit.py::arr\n"
                        "cocbot/db/start.py -> cocbot/old.py\n")
    baseline.write_text("top cocbot.db.start -> cocbot.sheet.old arrangement=cocbot.sheet.old::arrangement\n"
                        "local cocbot.db.start -> rules.sheet\n")
    renamed = "from cocbot.sheet.edit import arr\n" + local
    old.write_text(renamed)
    options = script, src, "--check", "--manifest", manifest
    yield answer("layers declared moves", run(*options), 0,
                 "moved: top cocbot.old -> cocbot.sheet.edit arr=cocbot.sheet.edit::arr",
                 "moved: local cocbot.old -> rules.sheet")
    old.write_text(renamed + "from cocbot.sheet.edit import cost\n")
    yield answer("layers new alongside move", run(*options), 1,
                 "new: top cocbot.old -> cocbot.sheet.edit cost=cocbot.sheet.edit::cost")
    old.write_text("")
    yield check("stale", 1, "stale: top cocbot.db.start -> cocbot.sheet.old arrangement=cocbot.sheet.old::arrangement",
                "stale: local cocbot.db.start -> rules.sheet")
    # One stale line for each new one. Counts alone cannot catch a bad match.
    baseline.write_text("top cocbot.creation.start -> cocbot.sheet.edit arr=cocbot.sheet.edit::arr\n"
                        "local cocbot.creation.start -> rules.sheet\n")
    manifest.write_text("cocbot/creation/start.py -> cocbot/old.py\n")
    old.write_text(renamed)
    yield answer("layers importer package", run(*options), 1, "new: top cocbot.old -> cocbot.sheet.edit",
                 "new: local cocbot.old -> rules.sheet", "stale: local cocbot.creation.start -> rules.sheet")
    baseline.write_text("top cocbot.old -> cocbot.sheet.edit arr=cocbot.sheet.edit::arr\n")
    manifest.write_text("cocbot/sheet/edit.py::arr -> cocbot/reports/edit.py::arr\n")
    tree(src, {"cocbot/reports/edit.py": "arr = 1\n"})
    old.write_text("from cocbot.reports.edit import arr\n")
    yield answer("layers target package", run(*options), 1, "new: top cocbot.old -> cocbot.reports.edit",
                 "stale: top cocbot.old -> cocbot.sheet.edit")
    tree(src, {"cocbot/unknown.py": ""})
    yield check("unmapped", 1, "missing or invalid package: cocbot/unknown.py", mode="")
    old.unlink()
    yield check("missing file", 1, "mapped file does not exist: cocbot/old.py", mode="")


def patches(root):
    root.mkdir()
    for file in ("imports.py", "packages.py", "bindings.py", "patch_targets.py"):
        shutil.copyfile(TOOLS / file, root / file)
    script = root / "patch_targets.py"
    baseline = root / "patch_targets_allowed.txt"
    baseline.write_text("")
    src = tree(root / "src", {"cocbot/game.py": "def roll(): pass\ndef play(roll): roll()\n",
                      "tests/t.py": "", "tools/t.py": ""})
    for i, expr in enumerate(("patch('cocbot.game.roll')", "patch.object(g, 'roll')",
                              "monkeypatch.setattr(g, 'roll', fake)", "monkeypatch.setattr('cocbot.game.roll', fake)",
                              "setattr(g, 'roll', fake)", "g.roll = fake")):
        path = src / ("tools/t.py" if i % 2 else "tests/t.py")
        path.write_text("import cocbot.game as g\n" + expr)
        yield answer("patch " + expr, run(script, src), 1,
                     f"no global read {path.relative_to(src).as_posix()}:2 cocbot.game.roll")
        path.write_text("")
    tree(src, {"tests/t.py": "patch('cocbot.gone.roll')\npatch('cocbot.game.gone')"})
    yield answer("patch missing", run(script, src), 1, "missing module tests/t.py:1 cocbot.gone.roll",
                 "missing name tests/t.py:2 cocbot.game.gone")
    patch = "patch('cocbot.game.roll')\n"
    baseline.write_text("tests/t.py cocbot.game.roll\n")
    tree(src, {"tests/t.py": patch * 2})
    yield answer("patch second site", run(script, src), 1,
                 "allowed tests/t.py:1 cocbot.game.roll", "no global read tests/t.py:2 cocbot.game.roll")
    tree(src, {"tests/t.py": ""})
    yield answer("patch stale", run(script, src), 1, "stale: tests/t.py cocbot.game.roll")
    baseline.write_text("")
    tree(src, {"tests/t.py": "import cocbot.game as g\npatch.dict(g.__dict__, {'roll': fake})\n"
                             "patch.multiple('cocbot.game', roll=fake)\n"})
    yield answer("patch bulk", run(script, src), 0, "tests/t.py:2 inspect", "tests/t.py:3 inspect")
    for label, reader in [
        ("module read", "from cocbot import game\ngame.roll()"),
        ("local import", "def play():\n    from cocbot.game import roll\n    roll()"),
        ("assignment", "from cocbot import game\nroll = game.roll\ndef play(): return roll()"),
        ("default", "from cocbot import game\ndef play(r=game.roll): return r()"),
        ("dictionary", "from cocbot import game\nTABLE = {'r': game.roll}\ndef play(): return TABLE['r']()"),
        ("class body", "from cocbot import game\nclass K:\n    r = staticmethod(game.roll)\ndef play(): return K.r()"),
    ]:
        tree(src, {"tests/t.py": patch, "cocbot/user.py": reader})
        yield answer("patch " + label, run(script, src), 1, "no global read tests/t.py:1 cocbot.game.roll")
    local = "def never():\n    from cocbot.game import roll\n    return roll()\n"
    for label, test, tool in [
        ("mock assertion", patch + "g.roll.assert_called_once()", ""),
        ("wraps", "patch.object(g, 'roll', wraps=g.roll)", ""),
        ("tool import", patch, local),
    ]:
        tree(src, {"cocbot/user.py": "", "tests/t.py": "import cocbot.game as g\n" + test, "tools/t.py": tool})
        yield answer("patch " + label, run(script, src), 1, "no global read tests/t.py:2 cocbot.game.roll")
    tree(src, {"tests/t.py": patch, "tools/t.py": "",
               "cocbot/user.py": "from cocbot.game import roll\ndef play(): return roll()"})
    for label, reader in [
        ("module", "from cocbot import game\ndef z(): return game.roll()"),
        ("local", local),
        ("dead", "import cocbot.game\nif False: cocbot.game.roll()"),
    ]:
        tree(src, {"cocbot/other.py": reader})
        yield answer("patch cached " + label, run(script, src), 1, "no global read tests/t.py:1 cocbot.game.roll")
    tree(src, {"cocbot/other.py": ""})
    tree(src, {"cocbot/user.py": ""})
    tree(src, {"tests/t.py": "patch('cocbot.game.roll')\npatch(target)",
               "cocbot/game.py": "def roll(): pass\ndef play(): roll()"})
    yield answer("patch honest", run(script, src), 0, "tests/t.py:2 inspect", "ok tests/t.py:1 cocbot.game.roll")


def luck(root):
    # Exercise the same visitor as pytest without editing or running application code.
    sys.path.insert(0, str(TOOLS.parent))
    sys.modules["dotenv"] = None
    from tests.test_event_kinds import LuckCalls

    field = ("class K:\n    def go(self, kind):\n        self.service._apply(1, 2, kind)\n"
             "    def __init__(self): self.service = PulpService(conn)")
    subclass = "from cocbot.pulp.service import PulpService\nKIND = 'bad'\nclass MyPulp(PulpService):\n"
    for label, source, failure in [
        ("attribute", "self.service._apply(1, 2, 'bad')", "1 _apply: bad"),
        ("run", "self.pulp._run(1, 2, 3, kind='bad')", "1 _run: bad"),
        ("context", "with cm(conn) as ps:\n    ps._apply(1, 2, 'bad')", "2 _apply: bad"),
        ("field", field, "3 _apply: expected literal kind"),
        ("alias", "from cocbot.pulp.service import PulpService as PS\np = PS(conn)\np._apply(1, 2, kind)",
         "3 _apply: expected literal kind"),
        ("closure", "def go():\n    ps = PulpService(conn)\n    def inner(): ps._apply(1, 2, kind)",
         "3 _apply: expected literal kind"),
        ("service context", "with PulpService(conn) as ps:\n    ps._run(1, 2, 3, kind=k)",
         "2 _run: expected literal kind"),
        ("unrelated", "def go(self, k): self._apply(1, 2, k)", "1 _apply: expected literal kind"),
        ("valid keyword", "self.pulp._run(1, 2, 3, kind='scratch')", None),
        ("partial keyword", "partial(ps._apply, kind='bad')(1, 2, 3, 4)", "1 _apply: bad"),
        ("subclass self", subclass + "    def go(self): self._apply(1, 2, KIND)", "4 _apply: expected literal kind"),
        ("subclass instance", subclass + "    pass\np = MyPulp(conn)\np._apply(1, 2, KIND)",
         "6 _apply: expected literal kind"),
        ("subclass literal", subclass + "    def go(self): self._apply(1, 2, 'bad')", "4 _apply: bad"),
    ]:
        expected = "newmod.py:" + failure if failure else None
        calls = LuckCalls("newmod.py")
        actual = None
        try:
            calls.visit(ast.parse(source))
        except AssertionError as exc:
            actual = str(exc)
        if not failure and actual is None and "scratch" not in calls.actions:
            actual = "missed valid keyword kind"
        ok = actual is None if not failure else (
            actual is not None and actual.startswith(expected + ". Rename the method")
            and actual.endswith("LUCK_EXEMPTIONS in tests/test_event_kinds.py."))
        detail = "" if ok else f" expected {expected!r}, got {actual!r}"
        yield ok, ("PASS" if ok else "FAIL") + " luck " + label + detail


def rehome(root):
    old, new = "cocbot/game.py", "cocbot/play/game.py"
    caller = "cocbot/caller.py"
    files = {"apps/__init__.py": "", old: "score = 1\n", caller: "import cocbot.game\nvalue = cocbot.game.score\n",
             "tests/example.py": 'filter_name = "cocbot.game"\n'}
    before = tree(root / "before", files)
    after = tree(root / "after", files)
    manifest = root / "manifest"
    blocked = tree(root / "blocked", {"apps/__init__.py": "", old: "score = 1\n",
                                      "tools/layers_allowed.txt": "local cocbot.game -> rules.db\n"})
    manifest.write_text(f"{old} -> engine/game.py\n")
    yield answer("rehome engine exception", run("rehome.py", manifest, cwd=blocked),
                 2, "no layer exceptions for engine: local engine.game -> rules.db")
    manifest.write_text(f"{old}::score -> {new}::score\n")
    yield answer("rehome definition", run("rehome.py", manifest, "--apply", cwd=after),
                 2, "only whole-module moves")
    manifest.write_text(f"{old} -> {new}\n")
    command = f"python {old}\n"
    example = tree(root / "entry", {**files, "docs/audit/history.md": command})
    yield answer("rehome audit paper", run("rehome.py", manifest, cwd=example), 0, "check by hand")
    tree(example, {"docs/run.md": command})
    yield answer("rehome documented start", run("rehome.py", manifest, cwd=example),
                 2, f"script or start command: docs/run.md:1 {old}")
    result = run("rehome.py", manifest, "--apply", cwd=after)
    yield answer("rehome move", result, 0, "check by hand", "tests/example.py:1 cocbot.game")
    expected = "import cocbot.play.game\nvalue = cocbot.play.game.score\n"
    ok = ((after / caller).read_text() == expected
          and (after / "tests/example.py").read_text() == files["tests/example.py"])
    yield ok, ("PASS" if ok else "FAIL") + " rehome qualified use and untouched filter"
    yield answer("rehome proof", run("moved.py", before, after, manifest), 0, "1 declared, 0 differences")
    yield answer("rehome repeat", run("rehome.py", manifest, "--apply", cwd=after), 0, "nothing to do")
    (after / "cocbot/play/__init__.py").write_text("import sys\n")
    yield answer("rehome active initializer", run("moved.py", before, after, manifest),
                 1, "added module cocbot/play/__init__.py")

    old, new = "cocbot/p/old.py", "cocbot/q/old.py"
    manifest.write_text(f"{old} -> {new}\n")
    files = {"apps/__init__.py": "", old: "x = 1\n", "cocbot/p/__init__.py": "", "cocbot/__init__.py": "",
             caller: "import importlib\ndef g(): return importlib.import_module('cocbot.p.old')\n"}
    before = tree(root / "literal-old", files)
    after = tree(root / "literal-new", files)
    preview = tree(root / "preview", {**files, "AGENTS.md": "keep"})
    result = run("rehome.py", manifest, "--json", "AGENTS.md", cwd=preview)
    yield answer("rehome protect file", result, 2, "refused: not a rehome plan: AGENTS.md")
    ok = (preview / "AGENTS.md").read_text() == "keep"
    yield ok, ("PASS" if ok else "FAIL") + " rehome preview preserves existing file"
    tree(preview, {"cocbot/p/__init__.py": "__all__ = ['old']\n"})
    yield answer("rehome exports", run("rehome.py", manifest, cwd=preview), 0,
                 "check by hand\ncocbot/p/__init__.py:1 __all__ old")
    tree(preview, {caller: "import cocbot.p.old\nx = cocbot.p.other.x\n",
                   "cocbot/p/__init__.py": "from . import other\n", "cocbot/p/other.py": "x = 2\n"})
    yield answer("rehome sibling", run("rehome.py", manifest, cwd=preview), 2,
                 "cocbot/caller.py:2", "cocbot.p.other.x")
    for label, stmt in [("alias", "import cocbot.p.old as o"), ("from", "from cocbot.p import old")]:
        tree(preview, {caller: f"import cocbot\n{stmt}\nx = cocbot.p.other.x\n"})
        yield answer("rehome sibling " + label, run("rehome.py", manifest, cwd=preview), 2,
                     "cocbot/caller.py:3 plain import may stop loading cocbot.p.other.x")
    plan = after / "plan.json"
    run("rehome.py", manifest, "--json", plan, cwd=after).check_returncode()
    result = run("rehome.py", manifest, "--apply", "--json", plan, cwd=after)
    yield answer("rehome reuse plan", result, 0, "import_module cocbot/caller.py:2 'cocbot.p.old' -> 'cocbot.q.old'")
    ok = not (after / "cocbot/p").exists()
    yield ok, ("PASS" if ok else "FAIL") + " rehome remove empty folder"
    yield answer("moved module string", run("moved.py", before, after, manifest), 0,
                 "cocbot/caller.py::g", "cocbot.p.old -> cocbot.q.old", "1 declared, 0 differences,")
    tree(after, {caller: files[caller].replace("p.old", "q.other")})
    yield answer("moved unrelated string", run("moved.py", before, after, manifest), 1, "changed cocbot/caller.py::g")
    manifest.write_text(f"cocbot/venv/old.py -> {new}\n")
    tree(preview, {"cocbot/venv/old.py": "x = 1\n"})
    yield answer("rehome skipped", run("rehome.py", manifest, cwd=preview), 2,
                 "refused: skipped module path cocbot/venv/old.py")
    nested = tree(root / "nested", {"apps/__init__.py": "", "cocbot/p/sub/__init__.py": "",
                                    "cocbot/p/sub/old.py": "x = 1\n"})
    manifest.write_text(f"cocbot/p/sub/old.py -> {new}\n")
    result = run("rehome.py", manifest, "--apply", cwd=nested)
    ok = result.returncode == 0 and (nested / new).is_file() and not (nested / "cocbot/p").exists()
    yield ok, ("PASS" if ok else "FAIL") + " rehome remove unmarked parent"
    audit = tree(nested / "docs/audit", {"tools/helper.py": "def h(): pass", "tools/user.py": "from tools.helper import h"})
    manifest.write_text("tools/helper.py -> tools/sub/helper.py\n")
    yield answer("rehome audit folder", run("rehome.py", manifest, "--apply", cwd=audit), 2,
                 "refused: run in the top folder of the checkout")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    results = []
    def record(result):
        status, line = result
        results.append(status)
        print(line, flush=True)

    with tempfile.TemporaryDirectory() as folder:
        for group in (moves, recordings, catalogues, imports, layers, patches, luck, rehome):
            try:
                for result in group(Path(folder) / group.__name__):
                    record(result)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                record((False, f"FAIL {group.__name__}: {exc}"))
    if not args.quick:
        for tool, flags in (("owners.py", ()), ("transaction_writers.py", ()),
                            ("layers.py", ("--check",)), ("patch_targets.py", ())):
            try:
                record(answer("checkout " + tool, run(tool, TOOLS.parent, *flags), 0))
            except (OSError, subprocess.SubprocessError) as exc:
                record((False, f"FAIL checkout {tool}: {exc}"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [(case, pool.submit(history, case)) for case in HISTORY]
            for case, job in jobs:
                try:
                    record(job.result())
                except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
                    record((False, f"FAIL {case[0]}: {exc}"))
    print(f"{len(results)} cases: {results.count(True)} passed, {results.count(False)} failed, "
          f"{results.count(None)} skipped")
    return int(False in results)


if __name__ == "__main__":
    sys.exit(main())
