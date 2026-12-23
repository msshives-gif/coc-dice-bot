"""Small checks only. The offline game itself is an on-demand run."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.proof import balances, casebook, compare, facts_coc, handles, inventory

try:
    import discord
except ImportError:
    discord = None


class ProofTests(unittest.TestCase):
    def test_retired_facts_must_be_unused_even_in_intermediate_rows(self):
        for path, value in (("skill/1", {"improvementMark": 1}),
                            ("participation/1", {"luck": 22}),
                            ("legacy/1", {}), ("oldSoak/1", {})):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "retired"):
                facts_coc.project_reference({"scenario": "change", "step": 2, "facts": {path: value}}, {})
        with self.assertRaisesRegex(ValueError, "events"):
            facts_coc.check_metadata("events", [(1,)], [])

    def test_same_number_can_be_a_target_or_an_amount(self):
        ids = handles.Handles()
        ids.get("hero", 8040)
        ids.get("hero", 8042)
        self.assertEqual(ids.answer("fatal.rule", "8042"), "h2")
        self.assertEqual(ids.answer("fatal.rule", "(8040, True)"), "(h1, True)")
        self.assertEqual(ids.answer("damage.armour", "2"), "2")
        self.assertEqual(ids.answer("damage.hits", "(8042, [2], None)"), "(h2, [2], None)")
        ids.get("history", 3001)
        self.assertEqual(ids.text("#14038 · CON 11/55"), "#⟨r1⟩ · CON 11/55")
        self.assertEqual(ids.text("investigator:8042"), "investigator:⟨h2⟩")

    def test_adjustment_maximum_must_match_an_endpoint(self):
        path = "hero/h1/computed"
        for label, old, new in (("HP", 24, 12), ("SAN", 94, 99)):
            field = label.lower()
            cap = field + "Max"
            seed = {path: {cap: old}, 'hero/["h1"]': {"name": "Ada", "ownerUser": "user", "hero": "h1"}}
            for shown, when in ((old, "before"), (new, "after"), (80, None)):
                check = balances.Balances(seed)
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
            inv = inventory.scan(root)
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

    def test_only_a_kind_writing_insert_satisfies_a_writer_allowance(self):
        import ast
        used = set()

        def sql(path, text):
            node = ast.Constant(text)
            node.lineno = 1
            inventory.check_sql(path, node, {}, used)
        sql("engine/table/test_sets.py", "UPDATE payments SET version=1 WHERE payment_id=?")
        self.assertEqual(used, set())
        sql("engine/table/test_sets.py", "INSERT INTO payments(kind) VALUES (?)")
        self.assertEqual(used, {("payments", "engine/table/test_sets.py")})
        for path, text in (("cocbot/x.py", "INSERT INTO main.payments(kind) VALUES (?)"),
                           ("cocbot/x.py", "UPDATE roll_events SET version=1")):
            with self.assertRaisesRegex(ValueError, "unclassified writer"):
                sql(path, text)
        inv = inventory.Inventory()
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
