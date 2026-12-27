"""Small checks only. The offline game itself is an on-demand run."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tools.proof import balances_coc, casebook, compare, facts_coc, facts_im, handles_coc, inventory, inventory_coc

try:
    import discord
except ImportError:
    discord = None


class ProofTests(unittest.TestCase):
    def test_answered_removal_requires_its_receipt(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE characters(character_id, revision);
            CREATE TABLE receipts(request, outcome, created_at, confirmation);
            CREATE TABLE questions(question_id, kind, status, answer, snapshot, user_id, answered_by);
            INSERT INTO characters VALUES (1, 2);
        """)
        snapshot = dict(asker="section_remove", button="c:remove", terms=dict(
            do="change", character=1, token="editor_revision", screen=dict(section="gear", row=2),
            change=dict(kind="remove", character=1, data=dict(section="gear", row=2))))
        db.execute("INSERT INTO questions VALUES (7,'confirm','answered','123',?,'8','8')", (json.dumps(snapshot),))
        reader = facts_coc.Reader(db, None, None, {})
        with self.assertRaisesRegex(ValueError, "removal.*receipt"):
            reader.check_journal()
        saved = dict(status="done", confirm_question=7, redraw=["section:gear", "row:0"], tests=[], contests=[],
                     events=[], made=dict(character=None, rows={}))
        db.execute("INSERT INTO receipts VALUES ('123',?,42,'c:remove')", (json.dumps(saved),))
        reader.check_journal()

    def test_retired_facts_must_be_unused_even_in_intermediate_rows(self):
        for path, value in (("skill/1", {"improvementMark": 1}),
                            ("participation/1", {"luck": 22}),
                            ("legacy/1", {}), ("oldSoak/1", {})):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "retired"):
                facts_coc.project_reference({"scenario": "change", "step": 2, "facts": {path: value}}, {})
        with self.assertRaisesRegex(ValueError, "events"):
            facts_coc.check_metadata("events", [(1,)], [])

    def test_same_number_can_be_a_target_or_an_amount(self):
        ids = handles_coc.Handles()
        ids.get("hero", 8040)
        ids.get("hero", 8042)
        self.assertEqual(ids.answer("fatal.rule", "8042"), "h2")
        self.assertEqual(ids.answer("fatal.rule", "(8040, True)"), "(h1, True)")
        self.assertEqual(ids.answer("damage.armour", "2"), "2")
        self.assertEqual(ids.answer("damage.hits", "(8042, [2], None)"), "(h2, [2], None)")
        ids.get("history", 3001)
        self.assertEqual(ids.text("#14038 · CON 11/55"), "#⟨r1⟩ · CON 11/55")
        self.assertEqual(ids.text("investigator:8042"), "investigator:⟨h2⟩")

    def test_arrangement_link_follows_the_campaign_but_keeps_the_discord_address(self):
        ids = handles_coc.Handles()
        ids.get("campaign", 3038)
        ids.get("campaign", 3039)

        def snapshot(campaign, channel="3039", guild="3038"):
            return ids.snapshot({"link": [campaign, channel, guild]}, {"kind": "creation.arrange"})

        expected = {"link": ["c2", "3039", "3038"]}
        self.assertEqual(snapshot(3039), expected)
        self.assertNotEqual(snapshot(3038), expected)
        self.assertNotEqual(snapshot(3039, channel="3038"), expected)
        self.assertNotEqual(snapshot(3039, guild="3039"), expected)

        # Earlier tapes stored the unshifted fixture number here, even though the decision had a handle.
        fact = dict(kind="creation.arrange", campaign="c2", snapshot={"link": [2, "3039", "3038"]})
        facts_coc.project_reference({"facts": {'decision/["q1"]': fact}}, {})
        self.assertEqual(fact["snapshot"], expected)
        fact["snapshot"]["link"][0] = 1
        with self.assertRaisesRegex(ValueError, "different campaign"):
            facts_coc.project_reference({"facts": {'decision/["q1"]': fact}}, {})

    def test_build_and_claim_follow_the_hero_only(self):
        ids = handles_coc.Handles()
        ids.get("hero", 10002)
        ids.get("hero", 10003)
        for group in ("build", "buildPress"):
            self.assertEqual(ids.field(group, "character_id", 10003, {}, {}), "h2")
            self.assertEqual(ids.field(group, "character_id", 10002, {}, {}), "h1")
        for column in ("run", "guild", "channel", "message", "presser"):
            self.assertEqual(ids.field("build", column, "10003", {}, {}), "10003")
        self.assertEqual(ids.field("buildPress", "request", "10003", {}, {}), "10003")
        self.assertEqual(ids.field("build", "screen", 10003, {}, {}), 10003)

        # Older tapes use the unshifted character number in both the key and the value.
        facts = {"build/[2]": dict(character=2, run="2"), 'buildPress/["2"]': dict(character=2, run="2"),
                 "build/[1]": None}
        facts_coc.project_reference({"facts": facts}, {})
        self.assertEqual(facts, {'build/["h2"]': dict(character="h2", run="2"),
                                 'buildPress/["2"]': dict(character="h2", run="2"), 'build/["h1"]': None})
        with self.assertRaisesRegex(ValueError, "different character"):
            facts_coc.project_reference({"facts": {"build/[2]": dict(character=1, run="2")}}, {})
        facts['buildPress/["2"]']["character"] = 1
        with self.assertRaisesRegex(ValueError, "different character"):
            facts_coc.project_reference({"facts": facts}, {})

    def test_adjustment_maximum_must_match_an_endpoint(self):
        path = "hero/h1/computed"
        for label, old, new in (("HP", 24, 12), ("SAN", 94, 99)):
            field = label.lower()
            cap = field + "Max"
            seed = {path: {cap: old}, 'hero/["h1"]': {"name": "Ada", "ownerUser": "user", "hero": "h1"}}
            for shown, when in ((old, "before"), (new, "after"), (80, None)):
                check = balances_coc.Balances(seed)
                text = f"**Ada** · {label} 6 → 5 of {shown} (-1), Max {label} {old} → {new}"
                row = dict(facts={path: {field: 5, cap: new}}, messages=[dict(post="m1", content=text)])
                if when:
                    check.check(row)
                    self.assertEqual(check.count["adjust.maximum." + when], 1)
                else:
                    with self.assertRaisesRegex(ValueError, "maximum"):
                        check.check(row)

    def test_case_names_are_local_to_a_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            script = "async def play(g): pass\ndef register(add):\n    add('same', play)\n"
            for module in ("second", "first"):
                (folder / f"{module}.py").write_text(script, encoding="utf8")
            self.assertEqual([c[0] for c in casebook.discover(folder)], ["first.same", "second.same"])
            (folder / "first.py").write_text(script + "    add('same', play)\n", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "duplicate case first.same"):
                casebook.discover(folder)

    @unittest.skipIf(discord is None, "Discord not installed")
    def test_new_registration_control_and_question(self):
        # Copy an actual source file and give the disposable package a tiny
        # registration module. No bot configuration or database is imported.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "apps/discord_bot"
            folder.mkdir(parents=True)
            shutil.copyfile("apps/discord_bot/posts/questions.py", folder / "questions.py")
            path = folder / "sample.py"
            path.write_text(
                "import discord\n"
                "@discord.app_commands.command(name='sample', description='sample')\n"
                "async def demo(i, clue: str):\n"
                "    button = discord.ui.Button(label='Find')\n"
                "    i.ask(db, 'find.clue', 'opener')\n", encoding="utf8")
            spec = importlib.util.spec_from_file_location("sample", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            inv = inventory_coc.Inventory.scan_tree(root)
            tree = discord.app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
            tree.add_command(module.demo)
            inv.commands(tree, root)
            self.assertIn("sample", inv.items["command"])
            self.assertIn("sample.clue", inv.items["option"])
            self.assertIn("sample.demo.button", inv.items["button"])
            self.assertIn("find.clue", inv.items["question"])
            inv.scan("engine/discord/prompt.py", "import discord\nclass Ask(discord.ui.Modal): pass\n"
                     "send = discord.ui.Button()")
            inv.finish()
            self.assertIn("prompt.Ask", inv.items["form"])
            self.assertIn("prompt.send", inv.items["button"])
            with self.assertRaisesRegex(ValueError, "unclassified"):
                inv.scan("engine/discord/prompt.py", "import discord\nB = discord.ui.Button")
            with self.assertRaisesRegex(ValueError, "unclassified"):
                inv.scan("apps/discord_bot/new.py", "offer.ask(db, generate_kind(), actor)")
            with self.assertRaisesRegex(ValueError, "unclassified"):
                inv.scan("cocbot/new.py", "svc._log(campaign, actor, dynamic())")
            with self.assertRaisesRegex(ValueError, "unclassified History writer"):
                inv.scan("cocbot/new.py", "from cocbot.db import history\nhistory.append(c, 1, 2, 3, 'k', 'f', 0, 1, '')")

    def test_history_constants_belong_to_the_module_the_writer_uses(self):
        inv = inventory_coc.Inventory()
        inv.scan("cocbot/event_kinds.py", "from engine.table.campaign_events import JOIN, LEAVE as EXIT\n"
                 "JOIN = 'local_join'")
        inv.scan("engine/table/campaign_events.py", "JOIN = 'join'\nLEAVE = 'leave'")
        inv.scan("cocbot/play.py", "from cocbot import event_kinds as ek\n"
                 "self._log(cid, actor, ek.JOIN)\nself._log(cid, actor, ek.EXIT)")
        inv.finish()
        self.assertIn("cocbot/play.py:2", inv.items["event"]["history.local_join"]["at"])
        self.assertNotIn("cocbot/play.py:2", inv.items["event"]["history.join"]["at"])
        self.assertIn("cocbot/play.py:3", inv.items["event"]["history.leave"]["at"])

    def test_history_cannot_borrow_a_missing_constant(self):
        for module, missing in (("engine.table import campaign_events", "GAME_DAY"),
                                ("cocbot import event_kinds", "JOIN")):
            with self.subTest(module):
                inv = inventory_coc.Inventory()
                inv.scan("cocbot/event_kinds.py", "GAME_DAY = 'game_day'")
                inv.scan("engine/table/campaign_events.py", "JOIN = 'join'")
                with self.assertRaisesRegex(ValueError, missing):
                    inv.scan("engine/table/write.py", f"from {module} as ek\nself._log(cid, actor, ek.{missing})")
                    inv.finish()

    def test_refusal_mapping_credits_the_guard_site(self):
        inv = inventory_coc.Inventory()
        inv.scan("cocbot/catalogue.py", "WORDS = {'same_name': (), 'unused': ()}")
        inv.scan("cocbot/coc.py", "from engine.game import Texts\n"
                 "texts = Texts(refusals={'duplicate': 'same_name', 'other': 'unused'})")
        inv.scan("engine/table/write.py", "raise InvalidState(Msg(refusals.key('duplicate')))")
        inv.finish()
        self.assertEqual(inv.items["text"]["same_name"].get("guards"), ["engine/table/write.py:1"])
        self.assertNotIn("guards", inv.items["text"]["unused"])

    def test_inventory_reads_field_types_screen_kinds_and_screen_leaves(self):
        inv = inventory_coc.Inventory()
        # A field's type binds no component; a component bound to a name is still refused.
        inv.scan("engine/discord/pair.py", "import discord\nclass Guard:\n    accept: discord.ui.Button\n")
        with self.assertRaisesRegex(ValueError, "unclassified component alias"):
            inv.scan("engine/discord/pair.py", "import discord\nB: type = discord.ui.Button\n")
        # A creation screen's stored kind is its waiting_kind literal, or the default creation_views.declare reads.
        inv.scan("apps/discord_bot/creation/creation_views.py",
                 "def draw(view):\n    declare(view, 1, 'age', {}, getattr(view, 'waiting_kind', 'sheet.step'))\n"
                 "def declare(view, iid, step, state, kind):\n    target.declare(db, kind, 'opener')\n")
        inv.scan("apps/discord_bot/creation/wait.py",
                 "class A:\n    waiting_kind = 'sheet.wait'\n    typed: str = 'x'\n    def f(self, q):\n"
                 "        self.waiting, self.waiting_kind = self, 'sheet.later'\n        self.waiting_kind = q['kind']\n"
                 "        self.waiting_kind: str = 'sheet.typed'\n")
        self.assertLessEqual({"sheet.step", "sheet.wait", "sheet.later", "sheet.typed"}, set(inv.items["question"]))
        self.assertNotIn("x", inv.items["question"])
        for refused in ("class A:\n    waiting_kind = KIND\n", "class A:\n    waiting_kind: str = KIND\n"):
            with self.subTest(refused), self.assertRaisesRegex(ValueError, "unclassified expression KIND"):
                inv.scan("apps/discord_bot/creation/wait.py", refused)
        with self.assertRaisesRegex(ValueError, "unclassified waiting kind"):
            inv.scan("apps/discord_bot/creation/creation_views.py", "def draw(view, kind):\n"
                     "    declare(view, 1, 'age', {}, kind)\n")
        # Recovery alone hands a restored screen back its saved kind.
        restore = "from apps.discord_bot.creation.creation_views import declare\ndeclare(view, iid, step, state, q['kind'])\n"
        inv.scan("apps/discord_bot/recovery/step_questions.py", restore)
        with self.assertRaisesRegex(ValueError, "unclassified waiting kind"):
            inv.scan("apps/discord_bot/recovery/other.py", restore)
        # A named screen's own _leave names no event; the roster's _leave must name one wherever it is called.
        inv.scan("apps/discord_bot/creation/choices_views.py", "class V:\n    def go(self, cb):\n"
                 "        return self._leave(cb, 'x')\n")
        with self.assertRaisesRegex(ValueError, "unclassified event"):
            inv.scan("cocbot/campaigns/service.py", "self._leave(1, 2, 3, dynamic(), None)")

    def test_both_games_inventories_scan_this_checkout(self):
        # record_all.py starts with the inventory, which refuses code it cannot classify: a landing it refuses
        # stops every new reference, while replaying an old one still works. The two run side by side.
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        results = {}
        with tempfile.TemporaryDirectory() as tmp:
            runs = {game: subprocess.Popen(
                [sys.executable, "-W", "ignore", "tools/proof/inventory.py", ".", str(Path(tmp) / game), "--game", game],
                cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
                for game in ("coc", "im")}
            try:
                for game, run in runs.items():
                    output = run.communicate(timeout=120)[0].strip()
                    results[game] = run.returncode, output.splitlines()[-1] if output else ""
            finally:    # nothing left writing in the folder when it is removed
                for game, run in runs.items():
                    if game not in results:
                        run.kill()
                        run.communicate()
        for game, (code, last) in results.items():
            self.assertEqual(code, 0, f"--game {game}: {last}")

    def test_only_a_kind_writing_insert_satisfies_a_writer_allowance(self):
        import ast
        used = set()

        def sql(path, text):
            node = ast.Constant(text)
            node.lineno = 1
            inventory.check_sql(path, node, {}, used, inventory_coc.SQL_WRITERS)
        sql("engine/table/test_sets.py", "UPDATE payments SET version=1 WHERE payment_id=?")
        self.assertEqual(used, set())
        sql("engine/table/test_sets.py", "INSERT INTO payments(kind) VALUES (?)")
        self.assertEqual(used, {("payments", "engine/table/test_sets.py")})
        for path, text in (("cocbot/x.py", "INSERT INTO main.payments(kind) VALUES (?)"),
                           ("cocbot/x.py", "UPDATE roll_events SET version=1")):
            with self.assertRaisesRegex(ValueError, "unclassified writer"):
                sql(path, text)
        inv = inventory_coc.Inventory()
        with self.assertRaisesRegex(ValueError, "unclassified History writer"):
            inv.scan("cocbot/db/other.py", "from . import history\nhistory.append(c, 1, 2, 3, 'k', 'f', 0, 1, '')")

    def test_coverage_never_credits_the_generic_error_line_as_a_refusal(self):
        import gzip
        from tools.proof import coverage
        index = {"refusal": {"actions.LostTransaction": {"at": [], "uses": 0}}, "text": {}}
        rows = [dict(format=1), dict(seed="en"),
                dict(scenario="x", fixture="en", standard=False, language="en", sheets=False, recovery=False),
                dict(scenario="x", step=1, input={}, coverage=[["raised", "refusal:actions.LostTransaction"]],
                     messages=[dict(content="⚠️ Something went wrong. Please try again.")]),
                dict(end="x", steps=1), dict(scenarios=1, steps=1)]
        with tempfile.TemporaryDirectory() as tmp:
            tape = Path(tmp, "t.gz")
            with gzip.open(tape, "wt", encoding="utf8") as out:
                out.writelines(json.dumps(r) + "\n" for r in rows)
            with self.assertRaisesRegex(ValueError, "generic error line"):
                coverage.report(index, [tape], Path(tmp, "c.gz"))

    def test_a_bare_defer_is_no_answer_unless_the_press_marked_a_selection(self):
        from types import SimpleNamespace
        source = Path("tools/proof/play.py").read_text("utf8")
        namespace = {}
        start = source.index("def answered(")
        exec(source[start:source.index("\n\n\n", start)], namespace)   # the guard alone, without the offline game
        answered = namespace["answered"]
        defer = [{"kind": "defer", "private": False}]
        press = SimpleNamespace(pressed=SimpleNamespace(extras={}))
        self.assertFalse(answered(press, defer))
        self.assertTrue(answered(press, defer + [{"kind": "followup"}]))
        press.pressed.extras["delivery"] = SimpleNamespace(selection=True)
        self.assertTrue(answered(press, defer))
        self.assertFalse(answered(press, []))

    def test_an_intention_may_not_change_who_sees_a_message(self):
        base = dict(scenario="R.rolls.concealed.old", step=1, actor="keeper", language="en", occurrence=[1])
        compare.Compare([dict(base, field="/messages", before={"missing": True},
                              after={"to": "keeper", "private": True, "content": "x"})])   # a private answer
        for change in (dict(base, field="/messages/private", before=True, after=False),
                       dict(base, field="/messages/to", before="keeper", after="everyone"),
                       dict(base, field="/messages", before={"missing": True},
                            after={"to": "everyone", "private": False, "content": "x"})):
            with self.assertRaisesRegex(ValueError, "who can see|someone else"):
                compare.Compare([change])

    def test_public_edit_cannot_hide_an_audience_change(self):
        base = dict(scenario="answer", actor="player", language="en", input={"channel": 17})
        edit = dict(post="m1", channel=17, kind="edit", private=False, to="everyone", content="Done")
        private = dict(edit, post="m2", private=True, to="player", content="Saved")
        change = dict(scenario="answer", actor="player", language="en", step=2, field="/messages/edit",
                      occurrence=[1], before={"missing": True}, after=edit)
        expected = dict(base, step=2, messages=[private])
        for original, reply, valid in ((edit, private, True), (private, private, False),
                                       (edit, dict(private, private=False, to="everyone"), False)):
            check = compare.Compare([change], lambda line: None)
            first = dict(base, step=1, messages=[dict(original, kind="channel")])
            check.check(first, first)
            check.check(expected, dict(expected, messages=[edit, reply]))
            self.assertEqual(check.finish(), not valid)

    def test_notice_must_repeat_a_public_edit_in_this_channel(self):
        step = dict(scenario="share", actor="gm", language="en", step=2)
        edit = dict(post="m1", channel=17, kind="edit", private=False, to="everyone", content="Shown")
        notice = dict(edit, kind="channel", post="m2", embeds=[], files=[], tags=[], controls=[], mentions={"parse": []})
        for original, valid in ((edit, True), (dict(edit, private=True, to="gm"), False),
                                (dict(edit, content="Other"), False), (dict(edit, channel=18), False)):
            change = dict(step, field="/messages/notice", occurrence=[2], before={"missing": True}, after=notice)
            check = compare.Compare([change], lambda line: None)
            expected = dict(step, input={"channel": 17}, messages=[original])
            check.check(expected, dict(expected, messages=[original, notice]))
            self.assertEqual(check.finish(), not valid)

    def test_event_kinds_come_from_a_check_or_a_refusing_trigger(self):
        # A moved table once left the recorder with no list to read. A missing list must stop it.
        trigger = ("CREATE TRIGGER roll_payment BEFORE INSERT ON payments BEGIN SELECT RAISE(ABORT,'x') WHERE "
                   "{} OR NEW.version IS NOT 2; END")
        self.assertEqual(inventory.allowed_kinds(trigger.format("NEW.kind IS NOT 'luck_spent'"), "t"), ["luck_spent"])
        self.assertEqual(inventory.allowed_kinds(trigger.format("NEW.kind NOT IN ('a', 'b')"), "t"), ["a", "b"])
        table = "CREATE TABLE p (kind TEXT CHECK (kind IN ('a', 'b')), n INT, CHECK (kind = 'a' OR n > 0))"
        self.assertEqual(inventory.allowed_kinds(table, "t"), ["a", "b"])
        for partial in ("CREATE TRIGGER t BEFORE INSERT ON payments BEGIN SELECT NEW.kind IS NOT 'one'; END",
                        trigger.format("NEW.kind NOT IN ('one', upper('two'), 'three')"),
                        trigger.format("NEW.version IS NOT 2"),
                        "CREATE TABLE p (kind TEXT CHECK (kind IN ('a') OR kind = 'b'))"):
            with self.assertRaises(ValueError, msg=partial):     # a guard not parsed whole stops the inventory
                inventory.allowed_kinds(partial, "t")

    def test_intention_matches_only_one_actor_and_occurrence(self):
        ctx = dict(scenario="example", step=2, actor="hero", language="en")
        before = dict(messages=[dict(content="yes"), dict(content="yes")])
        after = dict(messages=[dict(content="yes"), dict(content="no")])
        allow = dict(ctx, field="/messages/content", occurrence=[2], before="yes", after="no")
        log = []
        check = compare.Compare([allow], log.append)
        check.check(before, after, dict(ctx, actor="keeper"))
        self.assertEqual(json.loads(log[0])["occurrence"], [2])
        self.assertTrue(check.finish())
        self.assertEqual(len(check.unused), 1)
        check = compare.Compare([allow], log.append)
        check.check(before, after, ctx)
        self.assertFalse(check.finish())
        check.check(before, after, ctx)
        self.assertTrue(check.finish())

    def test_the_second_games_reader_stops_on_a_table_or_field_it_does_not_classify(self):
        # A slice that adds a table (its vehicles, say) must classify it before its tape can be read.
        import sqlite3

        def database(extra="", drop=None, widen=None):
            db = sqlite3.connect(":memory:")
            for table, (group, cols) in facts_im.SCHEMA.items():
                if table != drop:
                    names = cols.split() + (["weight"] if table == widen else [])
                    db.execute(f"CREATE TABLE {table} ({names[0]} PRIMARY KEY, {', '.join(names[1:])})")
            if extra:
                db.execute(f"CREATE TABLE {extra} (gear_id INTEGER PRIMARY KEY)")
            return db

        self.assertEqual(set(facts_im.schema(database())), set(facts_im.SCHEMA))
        for kwargs, why in ((dict(extra="im_vehicles"), r"unclassified or missing tables \['im_vehicles'\]"),
                            (dict(drop="im_conditions"), r"unclassified or missing tables \['im_conditions'\]"),
                            (dict(widen="im_sheets"), "unclassified fields in im_sheets")):
            with self.subTest(**kwargs), self.assertRaisesRegex(ValueError, why):
                facts_im.schema(database(**kwargs))

    def test_every_reason_a_question_is_given_is_a_declared_kind(self):
        # A question the second game's code can ask, for a reason no declared kind gives, has no scenario: coverage
        # cannot see it, so this reads the reasons the code passes (Need((...)) and reasons.append(...)).
        import ast
        from tools.proof import games
        root = Path(__file__).resolve().parents[1]
        given = set()
        for path in [*(root / "imbot").glob("*.py"), root / "engine" / "discord" / "sheets.py"]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Need" and node.args:
                    if isinstance(node.args[0], ast.Tuple):
                        given.update(e.value for e in node.args[0].elts if isinstance(e, ast.Constant))
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                        and getattr(node.func.value, "id", None) == "reasons" and node.args
                        and isinstance(node.args[0], ast.Constant)):
                    given.add(node.args[0].value)
        declared = {reason for kind in games.load("im").QUESTIONS for reason in kind.split("/")[3].split("+")}
        self.assertTrue(given)
        self.assertEqual(sorted(given - declared), [])

    def test_every_adapter_supplies_the_contract_games_py_documents(self):
        # A third game is added by its own files; the driver and player read these names without checking first.
        from tools.proof import games
        need = ("NAME", "LABEL", "CASE_PREFIX", "open_tree", "registration", "header", "cases", "spec", "classes",
                "facts", "check_reference", "inventory", "Mixin", "Setup", "prepare", "randomness", "HANDLES", "absent",
                "suggestion", "links", "Balances", "shift", "UI", "PACKAGES", "ACTIONS", "FOUR_WAYS", "QUESTIONS", "actor", "restart",
                "tolerate")
        self.assertEqual(set(games.NAMES), {"coc", "im"})
        for name in games.NAMES:
            game = games.load(name)
            with self.subTest(game=name):
                self.assertEqual(game.NAME, name)
                self.assertEqual([n for n in need if not hasattr(game, n)], [])
                self.assertEqual([n for n in ("readonly", "schema", "Reader") if not hasattr(game.facts, n)], [])

    def test_the_five_ways_count_each_control_and_each_way_once(self):
        # The light review's holes: a fresh restart credited both restart ways; a control shown under one identity
        # passed through another with its caption; an invitation's poster counted as its person; no records passed.
        from tools.proof import coverage

        def shown(post, action, label, person, index=0):
            return ("offered", "control:" + json.dumps([post, 1, index, action, label, person]))

        def press(step, actor, post, action, mode="press", show=()):
            return {"step": step, "actor": actor, "messages": [],
                    "input": {mode: {"post": post, "edition": 1, "index": 0, "type": "button", "label": "Go"}},
                    "coverage": [*show, ("attempted", "action:" + action)]}

        def ways(rows):
            attempts = coverage.Attempts()
            attempts.scenario()
            for row in rows:
                attempts.row("s", row)
            return attempts
        public, private = "rolls.press,custom=jr:c", "rolls.press,custom=jr:p"
        fresh_only = ways([press(1, "hero", "m1", public, show=[shown("m1", public, "Go", "hero")]),
                           press(2, "hero", "m2", public, "dead", show=[shown("m2", public, "Go", "hero")])])
        self.assertEqual(set(fresh_only.ways[public, "Go"]), {"its person", "fresh after a restart"})
        one_copy = ways([press(1, "peer", "m1", public, show=[shown("m1", public, "Go", "hero"),
                                                              shown("m2", private, "Go", "hero")])])
        self.assertEqual(sorted(set(one_copy.shown) - set(one_copy.ways)), [(private, "Go")])
        invite = ways([press(1, "hero", "m1", "answer", show=[shown("m1", "answer", "Go", "!hero")]),
                       press(2, "peer", "m1", "answer")])
        self.assertEqual(set(invite.ways["answer", "Go"]), {"someone else", "its person"})
        with self.assertRaisesRegex(ValueError, "no control was recorded"):
            coverage.Attempts().report(True)
        # A greyed control cannot be attempted where it is greyed, and one only ever greyed is never covered.
        greyed = [("greyed",) + shown("m1", public, "Go", "hero")[1:]]
        with self.assertRaisesRegex(ValueError, "shown greyed"):
            ways([press(1, "hero", "m1", public, show=greyed)])
        with self.assertRaisesRegex(ValueError, "1 only ever greyed"):
            ways([{"step": 1, "actor": "hero", "messages": [], "input": {}, "coverage": greyed}]).report(True)

    def test_missing_null_and_boolean_are_distinct(self):
        ctx = dict(scenario="new", step=1, actor="hero", language="en")
        allow = dict(ctx, field="/messages", occurrence=[1], before={"missing": True}, after={"content": "yes", "to": "hero", "private": True})
        check = compare.Compare([allow], lambda _: None)
        check.check(dict(messages=[]), dict(messages=[allow["after"]]), ctx)
        self.assertFalse(check.finish())
        with self.assertRaises(ValueError):
            compare.Compare([dict(allow, before={"missing": 1})])
        changes = list(compare.differences({"x": None, "style": 1}, {"style": True}))
        self.assertEqual({d[0] for d in changes}, {"/x", "/style"})
        filled = dict(ctx, field="/facts/sheet/rolls", occurrence=[], before=None, after={"dice": [87, 8]})
        check = compare.Compare([filled], lambda _: None)
        check.check({"facts": {"sheet": {"rolls": None}}}, {"facts": {"sheet": {"rolls": {"dice": [87, 9]}}}}, ctx)
        self.assertEqual((check.count, len(check.unused)), (1, 1))
        with self.assertRaises(ValueError):
            compare.Compare([dict(filled, field="/messages/embeds")])
