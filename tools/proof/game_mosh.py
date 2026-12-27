"""Offline Mothership adapter. Only the invented fixture is installed here."""
import re
import shutil
from collections import Counter
from functools import partial

if __package__:
    from . import casebook, games, inventory as scan, journal_adapter as adapter, journal_facts as journal
else:
    import casebook
    import games
    import inventory as scan
    import journal_adapter as adapter
    import journal_facts as journal

NAME, LABEL, CASE_PREFIX = "mosh", "Mothership", "mosh_"
PACK = games.GAMES[NAME]
UI = (PACK.discord + ".", "engine.discord.")
PACKAGES = ("engine.", PACK.rules + ".", PACK.discord + ".")
HANDLES = {"sheet": "sheet", "roll": "roll", "number": "roll"}
ACTIONS = True
FOUR_WAYS = False
QUESTIONS = ("sheet/delete//delete/False/delete:",)
links, registration, spec, classes = adapter.links, adapter.registration, adapter.spec, adapter.classes
actor, restart, tolerate = adapter.actor, adapter.restart, adapter.tolerate
randomness, Setup, Mixin = adapter.randomness, adapter.Setup, adapter.Mixin
shift = partial(adapter.shift, sections_with_ids=("mosh_skills", "mosh_conditions"))


class Hooks:
    @staticmethod
    def populate(r):
        r.CONTENT = r.folder / "mosh-content.json"
        shutil.copyfile(r.source / "tests/mosh_fixture.json", r.CONTENT)

    @staticmethod
    def load(r):
        r.seed = lambda db: {}


def open_tree(root, install):
    return adapter.open_table(NAME, Hooks, install)


def header(r):
    return dict(game=NAME, content=adapter.content_digest(r.CONTENT))


def cases(r, exclusions=()):
    return casebook.selected(casebook.discover(belongs=games.claimed(CASE_PREFIX)), exclusions)


def absent(g, group, number):
    if number < g.r.FIRST:
        return True
    table, column = {"roll": ("tests", "test_id"), "sheet": ("characters", "character_id")}[group]
    if not g.db.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (number,)).fetchone():
        raise ValueError("Use a small number for an absent record")
    return False


def suggestion(ids, option, choice):
    value = ids.get("sheet", choice.value) if option == "sheet" else choice.value
    return dict(label=ids.text(choice.name), value=value)


def prepare(g, instructions):
    for (op,) in instructions:
        if op != "invalid_content":
            raise ValueError(op)
        check_invalid(g.r)


def check_invalid(r):
    import json
    from moshbot.content import read_file
    path = r.folder / "invalid.json"
    bad = json.loads(r.CONTENT.read_text(encoding="utf-8"))
    bad["skills"][0]["bonus"] = True
    path.write_text(json.dumps(bad), encoding="utf-8")
    try:
        read_file(path)
    except SystemExit as error:
        if "skills[0].bonus" in str(error):
            return
        raise
    raise AssertionError("Startup accepted a broken skill")


SCHEMA = journal.SCHEMA | {
    "mosh_sheets": ("sheet", "character_id finished career health max_health wounds max_wounds stress minimum notes"),
    "mosh_scores": ("score", "character_id code score"),
    "mosh_skills": ("skill", "skill_id character_id code"),
    "mosh_conditions": ("condition", "condition_id character_id code note"),
}
LINKS = journal.LINKS | {"condition_id": "condition", "skill_id": "skill"}
KNOWN = (("characters", "character_id", "sheet"), ("tests", "test_id", "roll"),
         ("mosh_skills", "skill_id", "skill"), ("mosh_conditions", "condition_id", "condition"))


class Handles(journal.Handles):
    ROW_GROUPS = {"mosh_skills": "skill", "mosh_conditions": "condition"}
    JSON_LINKS = journal.Handles.JSON_LINKS | {"confirm_question": "question", "close_question": "question"}

    def text(self, value):
        if isinstance(value, str):
            def label(match):
                for _, _, group in KNOWN:
                    if handle := self.numbers.get(group, {}).get(int(match[2])):
                        return f"{match[1]}⟨{handle}⟩"
                return match[0]
            return re.sub(r"(#|number:|sheet:)(\d{4,})", label, value)
        return super().text(value)

    def nested(self, obj, key="", table=""):
        # A confirmation address binds raw IDs. Replay verifies it by pressing the actual control.
        if key == "button" and isinstance(obj, str) and re.fullmatch(r"c:delete::\S+", obj):
            return "⟨confirmation⟩"
        if isinstance(obj, dict) and obj.get("row") and obj.get("key") in ("condition", "skill"):
            obj = dict(obj, row=self.get(obj["key"], obj["row"]))
        return super().nested(obj, key, table)


class Reader(journal.Reader):
    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)

    def read(self):
        for table, column, group in KNOWN:
            for number, in self.db.execute(f"SELECT {column} FROM {table} ORDER BY {column}"):
                self.ids.get(group, number)
        return super().read()


class facts:
    readonly = staticmethod(journal.readonly)
    schema = staticmethod(lambda db: journal.schema(db, SCHEMA))
    Reader = Reader


def check_reference(row, counts):
    """No retired facts."""


class Inventory(scan.Inventory):
    FOLDERS = (PACK.app, PACK.rules, "engine")
    UI_PATHS = (PACK.app + "/", "engine/discord/")
    FORM_MODULES = UI
    SQL_WRITERS = scan.JOURNAL_WRITERS
    CALLS = ("event",)

    def game_call(self, n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        if fn == "event" and target.endswith(".journal.event"):
            for kind in scan.literals(n.args[0]):
                self.add("event", "history." + kind, loc)


def inventory(root, tree, r):
    inv = Inventory.scan_tree(root)
    inv.commands(tree, root)
    texts = inv.items["text"]
    for key in list(texts):
        if not scan.has_text(r, key):
            del texts[key]
    for key in r.i18n.CATALOG.keys() - texts.keys():
        raise ValueError(f"Missing text definition {key}")
    with r.prepared_db(r.seed) as (uri, _), journal.readonly(uri, r) as db:
        journal.describe(inv, root, facts.schema(db), ("moshbot/schema", "engine/schema"))
        scan.check_writers(db, inv)
    inv.finish()
    return inv


class Balances:
    """Compare displayed counters to the saved sheet after each step."""
    def __init__(self, seed, report=None):
        import json
        from pathlib import Path
        fixture = json.loads((Path(__file__).resolve().parents[2] / "tests/mosh_fixture.json").read_text(encoding="utf-8"))
        self.scores = {s["name"]: s["code"] for group in ("stats", "saves") for s in fixture[group]}
        self.state, self.count, self.receipts = dict(seed), Counter(), set()

    def check(self, row):
        self.state.update(row["facts"])
        for msg in row["messages"]:
            text = msg.get("content") or ""
            match = re.search(r"^#⟨(s\d+)⟩ · ", text, re.M)
            if not match:
                continue
            saved = self.state[f'sheet/["{match[1]}"]']
            for label, code in self.scores.items():
                if value := re.search(rf"^{re.escape(label)} · (-?\d+)$", text, re.M):
                    self.count[code] += 1
                    fact = self.state[f'score/["{match[1]}","{code}"]']
                    if fact["score"] != int(value[1]):
                        raise ValueError(f"{label} disagrees with sheet")
            for label, key in (("Stress", "stress"), ("Minimum Stress", "minimum"),
                               ("Health", "health"), ("Wounds", "wounds")):
                if value := re.search(rf"^{label} · (\d+)$", text, re.M):
                    self.count[key] += 1
                    if int(value[1]) != saved[key]:
                        raise ValueError(f"{label} disagrees with sheet")
