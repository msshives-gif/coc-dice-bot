"""python tools/selfcheck.py [--quick]

Run small good and broken examples in temporary folders. Check exit codes
and diagnostic text so a crash cannot pass for a rejection. Unless --quick,
also run the current checker on the original moves exported by git archive.
A source download or shallow clone may lack some or all of the history.
Exit 1 for any wrong answer. Skipped history is reported separately.
"""
import argparse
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
            result = subprocess.run(["git", "archive", "--format=zip", rev,
                                     "apps", "cocbot", "scripts", "tests", "tools"],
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
    yield check("honest move", {a: text}, {b: text}, "0 differences", move, 0)
    yield check("changed body", {a: text}, {b: text.replace("1.2", "2.2")}, "changed", move)
    yield check("deleted import", {a: text}, {b: body}, "unbound", move)
    dep = "def hold(): pass\n"
    local = "def f():\n    from cocbot.b import hold\n    hold()\n"
    top = "from cocbot.b import hold\ndef f():\n    hold()\n"
    yield check("missing local name", {a: local, b: dep}, {a: local.replace("bot.b", "bot.a"), b: dep},
                "cocbot/a.py:2 local import hold")
    yield check("below use", {a: local, b: dep},
                {a: "def f():\n    hold()\n    from cocbot.b import hold\n", b: dep}, "below use")
    branch = ("def f(flag):\n    if flag:\n        import math\n        pass\n"
              "    else:\n        import math\n        pass\n    return math.pi\n")
    yield check("partial lift", branch, "import math\n" + branch.replace("        import math\n", "", 1),
                "remaining local binding")
    guard = "def f():\n    try:\n        import math\n        return math.pi\n    except ImportError: pass\n"
    yield check("import guard", guard, "import math\n" + guard.replace("        import math\n", ""),
                "import left try guard")
    yield check("third party", "def f():\n    import pypdf\n    return pypdf\n",
                "import pypdf\ndef f():\n    return pypdf\n", "third-party import")
    cycle = "import cocbot.a\n" + dep
    yield check("cycle", {a: local, b: cycle}, {a: top, b: cycle}, "top-level import cycle")
    patch = {"tests/t.py": "from unittest.mock import patch\npatch('cocbot.b.hold')\n", b: dep}
    yield check("patched origin", {a: local, **patch}, {a: top, **patch}, "unstable origin")
    yield check("stale exports", {a: "__all__ = ['roll']\n" + text},
                {a: "__all__ = ['roll']\n", b: text}, "unresolved __all__", move)
    doc = 'def roll():\n    "old"\n    pass\n'
    yield check("docstring", doc, doc.replace("old", "new"), "changed")
    command = "@tree.command()\n" + doc
    yield check("callback", command, command.replace("old", "new"), "command", f"~ {a}::roll docstring")
    method = "    def ask(self): return 1\n"
    cls, other = "class A:\n    pass\n", "class B:\n    pass\n"
    caller = "def caller(a): return a.ask()\n"
    yield check("wrong class", cls + method + other + caller, cls + other + method + caller,
                "cannot resolve a.ask", f"{a}::A.ask -> {a}::B.ask")
    explicit = "def caller(a): return A.ask(a)\n"
    yield check("updated class", cls + method + other + explicit,
                cls + other + method + explicit.replace("A.ask", "B.ask"),
                "0 differences", f"{a}::A.ask -> {a}::B.ask", 0)
    yield check("out of class", cls + method + caller, cls + method.strip() + "\n" + caller,
                "cannot resolve a.ask", f"{a}::A.ask -> {a}::ask")
    bare = "def caller(a): return ask(a)\n"
    yield check("into class", cls + method.strip() + "\n" + bare, cls + method + bare,
                "unbound", f"{a}::ask -> {a}::A.ask")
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
        return [dict(scenario=name, step=1), dict(scenario=name, step=2),
                dict(scenario=name, step="state", rows={"events": {"1": {"kind": "a", "id": 1}}})]

    a, b = scenario("a"), scenario("b")
    original = a + b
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
        def compare(label, rows, code, *checks, allow=False):
            options = ["--allow", "events.kind"] if allow else []
            result = run(f"replay/{tool}.py", left, save("right", rows), *options)
            return answer(tool + " " + label, result, code, *checks)

        yield compare("identical", original, 0)
        yield compare("missing scenario", a, 1)
        yield compare("scenario order", b + a, 1)
        yield compare("missing step", a[1:] + b, 1)
        yield compare("duplicate step", a[:1] + original, 1, "duplicate")
        yield compare("step order", [a[1], a[0], a[2]] + b, 1)
        yield compare("missing state", a[:-1] + b, 1)
        yield compare("duplicate state", a + [a[-1]] + b, 1, "duplicate")
        yield compare("state value", changed, 1, "events")
        yield compare("extra row", extra, 1, "events")
        if tool == "cmp_tables":
            yield compare("allowed", changed, 0, 'allowed events.kind: "a" -> "b": 2', allow=True)
            yield compare("other column", mixed, 1, "unexpected", allow=True)
            yield compare("added row despite allowance", extra, 1, allow=True)


def catalogues(root):
    def catalogue(folder, pairs):
        return tree(root / folder, {"cocbot/__init__.py": "", "cocbot/i18n.py": f"CATALOG = {pairs!r}"})

    pairs = {"first": ("one", "一"), "second": ("two", "二")}
    left = catalogue("old", pairs)
    for label, right, alias, code in [
        ("identical", pairs, "", 0),
        ("changed text", {**pairs, "first": ("one", "二")}, "", 1),
        ("missing key", {"first": pairs["first"]}, "", 1),
        ("wrong alias", pairs, "first -> second", 1),
    ]:
        path = root / "aliases"
        path.write_text(alias, encoding="utf-8")
        yield answer("catalogue " + label, run("catalogue_same.py", left, catalogue("new", right), path), code,
                     "differences")


def imports(root):
    for label, back, code in [("acyclic", "", 0), ("cycle", "import cocbot.a", 1)]:
        src = tree(root, {"cocbot/a.py": "import cocbot.b", "cocbot/b.py": back})
        yield answer("imports " + label, run("imports.py", src), code, "top_cycles")


def layers(root):
    # Use an independent map and baseline, even when run from a real checkout.
    root.mkdir()
    for file in ("imports.py", "layers.py", "packages.py"):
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
    old = src / "cocbot/old.py"
    top = "import cocbot.sheet.edit\n"
    local = "def f():\n    import cocbot.sheet.edit\n"
    old.write_text(top)
    yield check("new top", 1, "new: top")
    old.write_text(local)
    yield check("new local", 1, "new: local")
    old.write_text(top + local)
    yield check("measure", 0, "1 top-level back-edges, 1 function-level pairs", mode="")
    yield check("write", 0, mode="--write-allowed")
    yield check("listed", 0)
    old.write_text("")
    yield check("stale", 1, "stale: top", "stale: local")
    tree(src, {"cocbot/unknown.py": ""})
    yield check("unmapped", 1, "unknown.py", mode="")
    old.unlink()
    yield check("missing file", 1, "mapped file does not exist: cocbot/old.py", mode="")


def patches(root):
    src = tree(root, {"cocbot/game.py": "def roll(): pass\ndef play(roll): roll()\n",
                      "tests/t.py": "", "tools/t.py": ""})
    for i, expr in enumerate(("patch('cocbot.game.roll')", "patch.object(g, 'roll')",
                              "monkeypatch.setattr(g, 'roll', fake)", "monkeypatch.setattr('cocbot.game.roll', fake)",
                              "setattr(g, 'roll', fake)", "g.roll = fake")):
        path = src / ("tools/t.py" if i % 2 else "tests/t.py")
        path.write_text("import cocbot.game as g\n" + expr)
        yield answer("patch " + expr, run("patch_targets.py", src), 1, "no global read", "cocbot.game.roll")
        path.write_text("")
    tree(src, {"tests/t.py": "patch('cocbot.gone.roll')\npatch('cocbot.game.gone')"})
    yield answer("patch missing", run("patch_targets.py", src), 1, "missing module", "missing name")
    tree(src, {"tests/t.py": "patch('cocbot.game.roll')\npatch(target)",
               "cocbot/game.py": "def roll(): pass\ndef play(): roll()"})
    yield answer("patch honest", run("patch_targets.py", src), 0, "inspect", "cocbot.game.roll")


def rehome(root):
    old, new = "cocbot/game.py", "cocbot/play/game.py"
    caller = "cocbot/caller.py"
    files = {old: "score = 1\n", caller: "import cocbot.game\nvalue = cocbot.game.score\n",
             "tests/example.py": 'filter_name = "cocbot.game"\n'}
    before = tree(root / "before", files)
    after = tree(root / "after", files)
    manifest = root / "manifest"
    manifest.write_text(f"{old}::score -> {new}::score\n")
    yield answer("rehome definition", run("rehome.py", manifest, "--apply", cwd=after),
                 2, "only whole-module moves")
    manifest.write_text(f"{old} -> {new}\n")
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
        for group in (moves, recordings, catalogues, imports, layers, patches, rehome):
            try:
                for result in group(Path(folder) / group.__name__):
                    record(result)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                record((False, f"FAIL {group.__name__}: {exc}"))
    if not args.quick:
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
