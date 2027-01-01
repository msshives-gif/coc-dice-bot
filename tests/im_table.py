"""Offline IM journal scenarios. Run by test_im with a temporary installation."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from itertools import count
import json
import os
import sqlite3
from pathlib import Path
from string import Formatter
import sys
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Import the sibling helper directly. Initializing the tests package would load CoC.
sys.path.insert(1, str(Path(__file__).resolve().parent))
from engine.launch import choose
from imbot.game import GAME

assert not {"discord", "engine.config", "cocbot"}.intersection(sys.modules)
root = Path(sys.argv[1])
fixture = Path(__file__).with_name("im_fixture.json")
settings = root / "settings"
settings.write_text(f"DISCORD_TOKEN=offline\nIM_APPLICATION_ID=432\nIM_CONTENT_FILE={fixture}\n", encoding="utf8")

def temporary_connection(conn, path):
    conn.execute("PRAGMA synchronous = OFF")


game = replace(GAME, env_file=str(settings), data_dir=str(root), db_default=str(root / "main.db"),
               schema=replace(GAME.schema, functions=("__main__:temporary_connection",)))
choose(game)
game.resolve_startup()

from engine.bootstrap import bootstrap
from engine.config import checked_input_path
from engine.storage.connection import connect, get_conn
from engine.table import actions, action_preview, contracts as c, records as r, results
from engine.table.confirmation import Button, OfferButton
from engine.table.roster import roster
from engine.text.i18n import render
from engine.text.preferences import language_from_locale
from imbot.catalogue import ENGLISH
from imbot import advancement, experience, talent_requests, talent_sheet, talents, xp_sheet
from imbot.sheet import balance
from imbot.rules import PROFILE
from helpers import check_orphan_upgrade, fixed_database_path


check_orphan_upgrade(unittest.TestCase(), "INSERT INTO im_sheets(character_id,fate_total,fate_now) VALUES({},1,1)",
                     "im_sheets rowid=998 -> characters", through=19)
with get_conn() as db:
    bootstrap(db)
    assert not db.execute("SELECT * FROM posts").fetchall()
    assert bootstrap(db) == []
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='investigators'").fetchone()
assert not {"cocbot", "apps.discord_bot"}.intersection(sys.modules)
from engine.discord import cards, decisions, decision_types
from fakes import fake_interaction
from imbot.subjects import _choice_label

# A long sheet name in a suggestion is cut by the one rule: never inside a number.
assert _choice_label("S" * 50, "T" * 43 + "123456" + "T" * 21, 44).endswith(" · " + "T" * 43 + "… (44)")


def _display(tx, state, viewer, place, size, lang):
    """The game's card for one viewer, as the engine draws it."""
    return cards.draw(c.show_result(tx, state, viewer, place, size), lang)

A, B, C = "101", "202", "303"
CHANNEL = "909"
ids = count()


def request(viewer, action=None):
    return r.Request(str(next(ids)), viewer.user, CHANNEL, action or r.Action("roll", viewer.character))


def dice(face):
    def throw(n, sides):
        assert (n, sides) == (2, 10) and face is not None
        return [face // 10 or 10, face % 10 or 10]
    return throw


def seal(outcome):
    assert outcome.status == "needs", outcome
    return Button.decode(Button.shown(outcome.confirmation).encode())


class Table(unittest.TestCase):
    def setUp(self):
        self.path = root / (self._testMethodName+".db")
        self.path.write_bytes((root / "main.db").read_bytes())
        self.enterContext(fixed_database_path(self.path))
        self.tx = connect(self.path)
        self.addCleanup(self.tx.close)
        self.a = self.create(A, 38)

    def create(self, owner, value=None):
        req = request(r.Viewer(owner), r.Action("start"))
        result = actions.run(self.path, req, lambda call: c.start_sheet(call, "Blue", "im", limit=5))
        viewer = r.Viewer(owner, result.made.character)
        if value:
            self.edit(viewer, **{"stat:Sp": value})
            ask = self.finish(viewer)
            assert self.finish(viewer, seal(ask)).status == "done"
        return viewer

    def finish(self, who, button=None):
        req = request(who, r.Action("finish", who.character))
        return actions.run(self.path, req, c.finish_sheet, confirm=button, clock=lambda: 100,
                           preview=lambda ctx: action_preview.preview_input(ctx, c.finish_sheet, req.expect))

    def edit(self, who, kind="edit", data=None, confirm=None, receipt=None, row=None, reason="", **values):
        """A form's edits; `row` binds them to a section row, as Edit on that row does."""
        fields = tuple(c.Edit(k, "set" if v != "" else "clear", str(v), row) for k, v in values.items())
        change = c.Change(kind, who.character, fields, reason, data or {})
        writer = partial(c.make_change, change=change)
        req = request(who, change.action())
        if receipt is not None:
            req = replace(req, request=receipt)
        return actions.run(self.path, req, writer, confirm=confirm, clock=lambda: 100,
                           preview=lambda ctx: action_preview.preview_input(ctx, writer, ctx.request.expect))

    def remove(self, who, row):
        """Remove a specialisation, confirming the question it asks first (as every row's Remove does)."""
        data = {"section": "special", "row": row}
        asked = self.edit(who, "remove", data)
        return self.edit(who, "remove", data, seal(asked)) if asked.status == "needs" else asked

    def start(self, who, face, subject="Spark", contest=None, value=None, now=100, confirm=None,
              req=None, **opts):
        if req is None:
            req = request(who, r.Action("roll", who.character, number=value,
                                        typed_name=subject if who.character is None else None))
        return actions.start_test(self.path, req, subject, opts, contest=contest, clock=lambda: now,
                                  dice=dice(face), confirm=confirm)

    def roll(self, *args, **kwargs):
        outcome = self.start(*args, **kwargs)
        assert outcome.status == "done", outcome
        return r.About("test", outcome.tests[0])

    def state(self, about, now=105):
        return results.position(self.tx, about, now)

    def offers(self, who, about, now=105):
        return {q.key: q for q in results.offers_for(self.tx, about, who, "channel", now, CHANNEL)}

    def press(self, who, about, key, number=None, face=None, now=105, confirm=None, req=None):
        if isinstance(key, str):
            key = OfferButton.shown(about, self.offers(who, about, now)[key])
            key = OfferButton.decode(key.encode())
        return actions.answer(self.path, req or request(who), about, key, r.Answer(choice=r.number_choice(number)),
                              confirm=confirm, dice=dice(face), clock=lambda: now)

    def show(self, about, who=None):
        display = c.show_result(self.tx, self.state(about), who or self.a, "private", "full")
        return "\n".join(display.lines)

    def test_guided(self):
        # Core pp. 48, 50, 55, 74, 90. Re-key the all-random award and duty using the invented amounts.
        req = request(self.a, r.Action("start", data={"values": {"guided": True}}))
        n = actions.run(self.path, req, lambda call: c.start_sheet(call, "Plum", "im", limit=5)).made.character
        who = r.Viewer(A, n)

        def one(sql):
            return self.tx.execute(sql, (n,)).fetchone()[0]

        def act(step, key, choice="", *, fail="", detail="", **values):
            change = c.Change("step", n, tuple(c.Edit(k, "set", v) for k, v in values.items()), "",
                              dict(step=step, control=key, choice=choice, detail=detail))
            writer = partial(c.make_change, change=change)
            answer = actions.run(self.path, request(who, change.action()), writer, dice=lambda count, sides: [2]*count)
            if fail in ("exception", "discard"):
                assert answer.status == "needs" and answer.need.reasons == (fail,), answer
            elif fail:
                assert answer.status == "refused" and answer.why.code == fail, answer
            else:
                assert answer.status == "done", answer
            return one("SELECT coalesce(sum(xp),0) FROM im_steps WHERE character_id=?")

        act("scores", "roll")
        assert act("scores", "keep") == 31
        assert act("scores", "redo_grant") == 0
        assert act("scores", "arrange", numbers="23 23 23 23 23 23 23 23 23") == 14
        act("scores", "redo_grant")
        act("scores", "roll")
        assert act("scores", "keep") == 0
        act("scores", "redo_grant")
        act("scores", "buy", numbers="7 7 7 7 7 7 7 7 7")
        assert act("origin", "roll_core") == 13
        assert act("origin", "redo_grant") == 0
        act("origin", "choose_core", "reed-bank")
        act("origin", "stat", "Ti")
        act("origin", "apply")
        act("role", "choose", "rover", fail="build_input")
        assert act("faction", "roll_core") == 43
        act("faction", "duty", "reed-cutter")
        act("faction", "apply")
        assert one("SELECT solars FROM im_sheets WHERE character_id=?") == 93
        assert one("SELECT score FROM im_characteristics WHERE short_name='Ec' AND character_id=?") == 28
        assert one("SELECT score FROM im_characteristics WHERE short_name='Ti' AND character_id=?") == 28
        assert act("role", "patron", "caller", detail="patron") == 70
        act("role", "skill", "Kiting")
        act("role", "skill", "Kiting")
        act("role", "talent", "deep_pockets")
        act("role", "spec", "Kiting:Tails")
        act("role", "spec", "Whistling:Lilt")
        act("role", "apply", fail="exception")
        assert act("role", "redo_grant") == 43
        act("role", "choose", "rover")
        assert act("role", "apply") == 43
        # Core pp. 81, 88, 90, 132. One limited purchase across sections. The kit is free.
        assert one("SELECT loaded FROM im_weapons WHERE character_id=?") == 3
        assert one("SELECT spares FROM im_weapons WHERE character_id=?") == 1
        act("kit", "buy", "gear:kettle:9:Dear")
        act("kit", "buy", "weapons:pinwheel:41:Dear", fail="exception")
        for _ in range(2):
            act("kit", "buy", "weapons:catapult:30:Plentiful")
        act("kit", "buy", "weapons:catapult:30:Plentiful", fail="build_money")
        assert one("SELECT solars FROM im_sheets WHERE character_id=?") == 24
        act("faction", "redo_grant", fail="discard")
        act("kit", "redo")
        assert one("SELECT solars FROM im_sheets WHERE character_id=?") == 93
        assert one("SELECT count(*) FROM im_weapons WHERE character_id=?") == 1
        for step in ("kit", "story", "answers"):
            act(step, "done")
        act("final", "hand", "left")
        act("final", "done")
        act("review", "finish", fail="build_input")
        act("xp", "talent", talent="Deep Pockets", option="", subject="")
        assert one("SELECT xp_spent FROM im_sheets WHERE character_id=?") == 0
        act("xp", "save")
        assert one("SELECT xp_spent FROM im_sheets WHERE character_id=?") == 43
        assert one("SELECT count(*) FROM im_talents WHERE character_id=? AND source='xp'") == 1
        act("xp", "redo")
        assert one("SELECT count(*) FROM im_xp_active WHERE character_id=?") == 0
        assert act("faction", "redo_grant") == 0
        assert not one("SELECT count(*) FROM im_talents WHERE character_id=?")
        assert act("faction", "choose", "pipers") == 0
        act("faction", "duty", "box")
        for skill in ("Kiting", "Kiting", "Whistling", "Whistling"):
            act("faction", "skill", skill)
        act("faction", "talent", "canvas")
        act("faction", "details", option="Blue Weft")
        act("faction", "kit", "Silk cord")
        act("faction", "kit", "Tin cup")
        act("faction", "details", subject="Cloud, Bell")
        act("faction", "apply")
        assert one("SELECT solars FROM im_sheets WHERE character_id=?") == 6
        assert one("SELECT score FROM im_characteristics WHERE short_name='Ti' AND character_id=?") == 32
        assert one("SELECT score FROM im_characteristics WHERE short_name='Ec' AND character_id=?") == 24
        assert act("scores", "redo_grant") == 0
        act("scores", "buy", numbers="Tide: 7\nSp: 7\nEc: 7\nBl: 7\nFl: 7\nMi: 7\nPe: 7\nDa: 7\nDu: 7")
        act("review", "continue")
        assert c.creation_state(self.tx, n).next == "entry"
        assert self.finish(who).status == "done"

    def test_taking(self):
        a = self.a

        def take(name, **values):
            return self.edit(a, data={"form": "take_talent"}, talent_name=name, **values)

        def remove(number):
            data = dict(section="talents", row=number)
            ask = self.edit(a, "remove", data)
            result = self.edit(a, "remove", data, seal(ask))
            assert result.status == "done"
            return " ".join(c.tell(self.tx, result, a, "private"))

        # The old text already counted the grant. Keep bracketed names and separators intact.
        self.edit(a, talents="Canvas (A, B);Bright Threads,One,Two", fate_total=6, fate_now=2)
        assert take("#2").status == "refused"
        assert take("#2", talent_source="creation").status == "done"
        assert balance(self.tx, 1)[:2] == (6, 2)
        assert self.tx.execute("SELECT talents FROM im_sheets").fetchone()[0] == "Canvas (A, B);One,Two"
        remove(1)
        # pp. 88, 108. Only a full, nonempty pool gains available points.
        for left, after in ((0, 0), (2, 2), (3, 6)):
            self.edit(a, fate_now=left)
            assert take("Bright Threads", talent_source="creation").status == "done"
            assert balance(self.tx, 1)[:2] == (6, after)
            remove(talents.rows(self.tx, 1)[0]["talent_id"])
            assert balance(self.tx, 1)[:2] == (3, max(0, after - 3))
        # At the floor an untouched, spent or burned grant leaves the same empty balance.
        assert take("Bright Threads", talent_source="creation").status == "done"
        for total, available in ((3, 3), (3, 0), (0, 0)):
            self.edit(a, fate_total=total, fate_now=available)
            message = remove(talents.rows(self.tx, 1)[0]["talent_id"])
            assert balance(self.tx, 1)[:2] == (0, 0)
            if not available:
                assert f"total short by {3-total}, available short by 3" in message and "Fate form" in message
            added = take("Bright Threads", talent_source="creation")
            assert balance(self.tx, 1)[:2] == (3, 0)
            assert "Fate form" in " ".join(c.tell(self.tx, added, a, "private"))
        remove(talents.rows(self.tx, 1)[0]["talent_id"])
        self.edit(a, talents="")
        assert take("Reed Gate", talent_option="Golden Reed", talent_subject="West").status == "done"
        self.roll(a, 34, "Cadence (West)")
        assert "Reed Gate" in self.start(a, None, "Cadence (East)").need.text
        remove(talents.rows(self.tx, 1)[0]["talent_id"])
        assert self.start(a, None, "Cadence (West)").need.reasons == ("restricted",)

        # pp. 92, 102. Parent and specialist advances add on a test only.
        self.edit(a, **{"steps:Whistling": 3, "steps:Kiting": 3})
        assert take("Knotter", talent_source="role").status == "done"
        sheet = talents.Sheet.read(self.tx, 1)
        row, = sheet.held
        assert row["waived"] and sheet.warnings(row)
        for increase in (dict(skill="Kiting", specialisation="Tails", advances=2), {"steps:Carving": 1}):
            self.edit(a, **increase)
            assert not talents.Sheet.read(self.tx, 1).warnings(dict(row, waived=0))
            self.edit(a, row=1, advances=0)
        self.edit(a, **{"steps:Whistling": 0})
        assert talents.Sheet.read(self.tx, 1).warnings(dict(row, waived=0))

        # p. 108. A matching test offers the bonus once. A later score change cannot rewrite it.
        other = self.roll(a, 21, "Kiting")
        assert "talent_0" not in self.offers(a, other)
        roll = self.roll(a, 21, "Whistling")
        assert self.offers(a, roll)["talent_0"].label.startswith("+3 SL")
        self.edit(a, **{"stat:Sp": 60})
        waiting = self.roll(a, 33, "Whistling")
        assert self.press(a, roll, "talent_0").status == "done"
        declined = []
        results.offers_for(self.tx, waiting, a, "channel", 105, CHANNEL, declined=declined)
        assert any(o.key == "talent_0" and o.unavailable for o in declined)
        assert self.state(roll).result.detail.final.n == 4
        assert "talent_0" not in self.offers(a, roll)
        assert self.press(a, roll, "correct", number=1).status == "done"
        assert self.state(roll).result.detail.final.n == 5
        assert talents.rows(self.tx, 1)[0]["used"]
        assert take("Flying Colours").status == "done"
        self.edit(a, **{"steps:Whistling": 2})
        unlimited = self.roll(a, 21, "Kiting")
        ask = self.edit(a, "session")
        assert self.edit(a, "session", confirm=seal(ask)).status == "done"
        assert not talents.rows(self.tx, 1)[0]["used"]
        assert "talent_0" in self.offers(a, unlimited)
        assert "talent_0" not in self.offers(a, waiting)

    def test_text(self):
        for locale in ("de", "zh-CN", None):
            lang = language_from_locale(locale)
            assert lang == "en"
            for key, template in ENGLISH.items():
                fields = {field: 2 for _, field, _, _ in Formatter().parse(template) if field}
                assert render(key, lang, **fields).strip()
        from engine.table import typed_box
        names = {"s:one": "Craft", "s:two": "Craft 2", "s:three": "#Match", "s:four": "Craft: Blue"}
        text = typed_box.lines(zip(typed_box.display(names).values(), (1, 3, 4, 2)))
        assert "s:three: 4" in text
        assert typed_box.read(text, names, largest=4).entries == {"s:one": 1, "s:two": 3, "s:three": 4, "s:four": 2}
        bad = typed_box.read("Craft 2\nCraft: 3.5\nCraft – 3\nCraft: 0x10\nCraft: 2 4", names, largest=99)
        assert not bad.entries and [code for _, _, code in bad.unread] == ["separator"] + ["no_number"] * 4
        with self.assertRaises(ValueError):
            typed_box.read("Craft: 1", names, aliases={"craft": "s:two"}, largest=4)
        old = "s:two: 3\nCraft: Blue: 1\nMatch: 2"
        assert typed_box.add(old, names, aliases={"match": "s:three"}) == old + "\nCraft:"
        assert typed_box.add("Craft: Blue: 1", ["Craft"], vocabulary=names) == "Craft: Blue: 1\nCraft:"
        limits = {"s:one": c.Bounds(-2, 4), "s:two": c.Bounds(0, 4)}
        bad = typed_box.read("Craft: +99\nCraft 2: -2\nCraft: 999999999999999999999", names, largest=4, bounds=limits)
        assert [code for _, _, code in bad.unread] == ["signed", "range", "range"]
        assert bad.details[2] == {"low": 0, "high": 4} and bad.details[3] == {"low": -2, "high": 4}
        assert typed_box.read("Craft: 9", names, largest=4).details[1] == {"largest": 4}
        assert typed_box.read("Craft: -2", names, largest=4, bounds=limits).entries == {"s:one": -2}
        assert c.check_options()[0].default == "Cloudy"
        for form in c.sheet_forms():
            assert c.name_of(self.tx, "form", form.key, 1, self.a, "private")
            keys = form.box or tuple(f.key for f in form.fields)
            items = c.read_values(self.tx, 1, keys, self.a, "private", "edit").items
            assert all(any(v.key == k and v.row is None for v in items) for k in keys)
            assert all(c.name_of(self.tx, "value", k, 1, self.a, "private") for k in keys)
        assert c.restore_screen(self.tx, "edit", "2", self.a, "private").state["index"] == 2

    def test_input_paths(self):
        outside = root / "outside"
        outside.write_text("{}", encoding="utf8")
        with patch.dict(os.environ, COC_ENV_FILE=str(outside), COC_DB_PATH=str(root / "old.db")):
            for path in (outside, root / "old.db", fixture.parent / ".." / "data" / "book.json"):
                with self.assertRaisesRegex(SystemExit, "IM_CONTENT_FILE"):
                    checked_input_path(path, "IM_CONTENT_FILE")
        assert checked_input_path(outside, "IM_CONTENT_FILE") == outside.resolve()
        alias = root / "linked"
        alias.hardlink_to(outside)
        with self.assertRaisesRegex(SystemExit, "IM_CONTENT_FILE"):
            checked_input_path(alias, "IM_CONTENT_FILE")

    def agree(self, who, kind="edit", data=None, **kwargs):
        ask = self.edit(who, kind, data, **kwargs)
        return self.edit(who, kind, data, seal(ask), **kwargs)

    def test_ledger(self):
        who = self.a
        self.agree(who, "xp_award", {"amount": 12})
        self.agree(who, "xp_award", {"amount": 19})
        assert self.edit(who, "refund", {"row": 1}).status == "refused"
        assert self.edit(who, "xp_manual", {"amount": 16}, reason=" ").status == "refused"
        self.agree(who, "xp_manual", {"amount": 16}, reason="Ribbon")
        assert "Ribbon" in self.edit(who, "refund", {"row": 2}).why
        self.agree(who, "xp_manual", {"amount": 3}, reason="Thread")
        self.agree(who, "refund", {"row": 3})
        self.agree(who, "refund", {"row": 2})
        assert tuple(self.tx.execute("SELECT xp_earned,xp_spent,talents FROM im_sheets").fetchone()) == (12, 3, "")
        assert self.edit(who, "refund", {"row": 3}).status == "refused"
        assert self.edit(who, "refund", {"row": 5}).status == "refused"
        assert not self.tx.execute("SELECT * FROM im_advances").fetchone()

    def test_prerequisites(self):
        who = self.a
        self.agree(who, "xp_award", {"amount": 83})
        self.agree(who, data={"form": "spend"}, xp_name="Kiting")
        self.agree(who, data={"form": "spend"}, xp_name="Piping", xp_spec="Tune", xp_topic="Wind")
        assert "Wind" in self.edit(who, "refund", {"row": 2}).why
        self.agree(who, "refund", {"row": 3})
        self.agree(who, "refund", {"row": 2})
        self.edit(who, **{"steps:Kiting": 1})
        self.edit(who, skill="Piping", specialisation="Tune", subject="Rain", advances=2)
        assert "Rain" in self.edit(who, **{"steps:Kiting": 0}).why
        self.edit(who, skill="Whistling", specialisation="Lilt", advances=1)
        row = self.tx.execute("SELECT specialisation_id FROM im_specialisations WHERE name='Lilt'").fetchone()[0]
        self.edit(who, skill="Drumming", specialisation="Beats", advances=1)
        assert "Beats" in self.remove(who, row).why
        assert "Beats" in self.edit(who, row=row, specialisation="Whirl").why
        assert self.tx.execute("SELECT advances FROM im_specialisations WHERE name='Lilt'").fetchone()[0] == 1

    def test_experience(self):
        who = self.a
        spend = {"form": "spend"}
        self.edit(who, **{"stat:Sp": 37, "steps:Kiting": 2})
        # pp. 91–92. Start with granted training. After two purchases the parent is full.
        assert self.state(self.roll(who, 33, "Kiting")).result.detail.target == 47
        ask = self.edit(who, "xp_award", {"amount": 63})
        assert "available 63 XP" in ask.need.text
        assert self.tx.execute("SELECT xp_earned FROM im_sheets").fetchone()[0] == 0
        self.edit(who, "xp_award", {"amount": 63}, seal(ask), receipt="7000")
        assert self.edit(who, "xp_award", {"amount": 63}, receipt="7000").status == "replayed"
        for price in (23, 37):
            prompt = self.edit(who, data=spend, xp_name="Kiting")
            assert f"**{price} XP**" in prompt.need.text
            self.edit(who, data=spend, xp_name="Kiting", confirm=seal(prompt))
        assert self.edit(who, data=spend, xp_name="Kiting").status == "refused"
        assert self.edit(who, **{"steps:Kiting": 1}).status == "refused"
        assert self.edit(who, "refund", {"row": 2}).status == "refused"
        assert self.edit(who, data=spend, xp_name="Sp").status == "refused"
        details = dict(xp_name="Kiting", xp_spec="Tails", xp_discount="6", xp_boon="School")
        prompt = self.edit(who, data=spend, **details)
        assert "9 XP less 6 XP" in prompt.need.text
        button = seal(prompt)
        saved = self.edit(who, data=spend, confirm=button, **details)
        assert self.edit(who, data=spend, confirm=button, **details).status == "replayed"
        assert self.state(self.roll(who, 33, "Kiting (Tails)")).result.detail.target == 62
        assert not c.tell(self.tx, saved, who, "channel")
        assert dict(self.tx.execute("SELECT target,bought FROM im_advances")) == {
            "steps:Kiting": 2, "spec:Kiting:Tails:": 1}
        clone = actions.run(self.path, request(who), lambda call: c.copy_sheet(call, "Red", limit=4))
        undo = {"row": 4}
        for viewer in (r.Viewer(A, clone.made.character), who):
            ask = self.edit(viewer, "refund", undo)
            assert "**3 XP**" in ask.need.text
            assert self.edit(viewer, "refund", undo, seal(ask)).status == "done"
            assert self.edit(viewer, "refund", undo).status == "refused"
            assert tuple(self.tx.execute("SELECT xp_earned,xp_spent FROM im_sheets WHERE character_id=?",
                                         (viewer.character,)).fetchone()) == (63, 60)
        assert not self.tx.execute("SELECT 1 FROM im_specialisations").fetchone()
        assert self.tx.execute("SELECT event_id FROM event_reversals").fetchone()[0] == saved.events[0]

    def buy(self, who, entry=None, confirm=None, face=50, **form):
        """Take on the XP section's talent list, or its option form, as the shared picker sends them."""
        if entry:
            change = c.Change("take", who.character, (), "", {"section": "xp", "list": "xp_talents", "entry": entry})
        else:
            change = c.Change("edit", who.character, tuple(c.Edit(k, "set", v) for k, v in form.items()), "",
                              {"form": "xp_talent"})
        writer = partial(c.make_change, change=change)
        return actions.run(self.path, request(who, change.action()), writer, confirm=confirm, clock=lambda: 100,
                           dice=lambda n, sides: [face] * n,
                           preview=lambda ctx: action_preview.preview_input(ctx, writer, ctx.request.expect))

    def spent(self):
        return tuple(self.tx.execute("SELECT xp_earned,xp_spent FROM im_sheets WHERE character_id=1").fetchone())

    def test_talent_purchase(self):
        # Core pp. 90, 102: one price per new talent, requirements met. The fixture's price is 43.
        a = self.a
        self.agree(a, "xp_award", {"amount": 42})
        assert "costs 43 XP. You have 42" in self.buy(a, "tide_chart").why
        self.agree(a, "xp_award", {"amount": 44})
        first, second = self.buy(a, "tide_chart"), self.buy(a, "tide_chart")
        assert "**43 XP**" in first.need.text and "86 → 43" in first.need.text and "0 → 1" in first.need.text
        done = self.buy(a, "tide_chart", seal(first))
        assert done.status == "done" and self.spent() == (86, 43)
        assert self.buy(a, "tide_chart", seal(first)).status == "replayed"
        # The other copy quoted the first taking at 86 available: it cannot buy a second one on those terms.
        assert self.buy(a, "tide_chart", seal(second)).status != "done" and self.spent() == (86, 43)
        rows = talents.rows(self.tx, 1)
        assert [(r["entry"], r["source"], bool(r["parent_id"])) for r in rows] == [
            ("tide_chart", "xp", False), ("deep_pockets", "random", True)]
        told = " ".join(c.tell(self.tx, done, a, "private"))
        assert "43 XP" in told and "Tide Chart" in told and "Deep Pockets" in told
        assert "50" in " ".join(c.tell(self.tx, done, a, "channel"))  # the table roll on gain is public
        # Remove on the Talents page cannot undo a paid taking; the XP log's Take back does, once.
        removing = self.edit(a, "remove", {"section": "talents", "row": rows[0]["talent_id"]})
        assert removing.why.code == "xp_talent_paid"
        entry, = self.tx.execute("SELECT max(entry) FROM im_xp_log").fetchone()
        back = self.edit(a, "refund", {"row": entry})
        assert "Take back for **43 XP**" in back.need.text
        assert self.edit(a, "refund", {"row": entry}, seal(back)).status == "done"
        assert self.spent() == (86, 0) and not talents.rows(self.tx, 1)
        assert self.edit(a, "refund", {"row": entry}, seal(back)).status == "replayed"
        assert self.edit(a, "refund", {"row": entry}).status == "refused" and self.spent() == (86, 0)
        assert self.tx.execute("SELECT count(*) FROM event_reversals").fetchone()[0] == 1

    def test_talent_purchase_refusals(self):
        a = self.a
        self.agree(a, "xp_award", {"amount": 200})
        refused = {name: self.buy(a, name).why.code for name in ("bright_threads", "knot_reader", "harbour")}
        assert refused == {"bright_threads": "xp_talent_creation", "knot_reader": "xp_talent_requirement",
                           "harbour": "xp_talent_requirement"}
        assert "Whistling" in self.buy(a, "knot_reader").why
        # An option is asked on the form; the same option again is a duplicate (Canvas takes distinct options).
        assert self.buy(a, "canvas").why.code == "talent_option"
        assert self.buy(a, None, xp_talent_name="Canvas", talent_option="Nope").why.code == "talent_option"
        assert self.buy(a, None, xp_talent_name="Unheard of").why.code == "xp_talent_unknown"
        ask = self.buy(a, None, xp_talent_name="canvas", talent_option="blue weft")
        assert "Canvas · Blue Weft" in ask.need.text
        assert self.buy(a, None, confirm=seal(ask), xp_talent_name="canvas", talent_option="blue weft").status == "done"
        assert self.buy(a, None, xp_talent_name="Canvas", talent_option="Blue Weft").why.code == "talent_duplicate"
        assert self.buy(a, "sun_sail").why.code == "talent_excluded"
        # Creation or with the GM's permission (p. 110): the player's Confirm says the GM allows it, and the log
        # line keeps that.
        ask = self.buy(a, "lantern_keeper")
        assert "GM allows it" in ask.need.text and "permission" in ask.need.text
        assert self.buy(a, "lantern_keeper", seal(ask)).status == "done"
        assert self.tx.execute("SELECT note FROM im_xp_log ORDER BY entry DESC").fetchone()[0] == "allowed by the GM"
        assert [r["source"] for r in talents.rows(self.tx, 1)] == ["xp", "xp"]
        card = "\n".join(talent_sheet.pick_card(self.tx, "xp_talents", "lantern_keeper", 1, a).lines)
        assert "No requirements" not in card and "GM’s permission" in card, card  # greyed: still the GM's to allow
        self.agree(a, "xp_award", {"amount": 43})
        assert self.buy(a, "harbour").status == "needs"  # Canvas is held now
        assert self.spent() == (243, 86)

    def agree_buy(self, who, entry=None, face=50, **form):
        done = self.buy(who, entry, seal(self.buy(who, entry, face=face, **form)), face=face, **form)
        assert done.status == "done", done
        return done

    def entry(self, target, character=1):
        return self.tx.execute("SELECT max(entry) FROM im_xp_active WHERE character_id=? AND target=?",
                               (character, target)).fetchone()[0]

    def log(self):
        return {row.id: row for row in xp_sheet.page(self.tx, 1, "T", (), "", ()).sections[0].rows}

    def test_take_back_dependents(self):
        # Core pp. 90, 102, T4: a prerequisite cannot be taken back while a talent bought in play needs it.
        a = self.a
        self.agree(a, "xp_award", {"amount": 900})
        self.agree_buy(a, xp_talent_name="Canvas", talent_option="Blue Weft")
        self.agree_buy(a, "harbour")
        canvas = self.entry("talent:canvas")
        refused = self.edit(a, "refund", {"row": canvas})
        assert refused.why.code == "xp_dependency" and "Harbour" in refused.why and "Canvas" in refused.why
        assert "refund" in self.log()[canvas].greyed and "Harbour" in self.log()[canvas].line
        for _ in range(3):
            self.agree(a, data={"form": "spend"}, xp_name="Whistling")
        self.agree(a, data={"form": "spend"}, xp_name="Carving")
        self.agree_buy(a, "knot_reader")
        carving = self.entry("steps:Carving")
        assert self.edit(a, "refund", {"row": carving}).why.code == "xp_dependency"
        self.agree(a, "refund", {"row": self.entry("talent:knot_reader")})
        assert self.edit(a, "refund", {"row": carving}).status == "needs"
        # A later taking of a talent it granted blocks a Take back before any price, and says where it is.
        self.agree_buy(a, "tide_chart")
        assert self.edit(a, data={"form": "take_talent"}, talent_name="Deep Pockets",
                         talent_source="play gm").status == "done"
        tide = self.entry("talent:tide_chart")
        refused = self.edit(a, "refund", {"row": tide})
        assert refused.status == "refused" and "Deep Pockets" in refused.why and "Talents" in refused.why
        assert "refund" in self.log()[tide].greyed
        later = max(row["talent_id"] for row in talents.rows(self.tx, 1))
        self.agree(a, "remove", {"section": "talents", "row": later})
        assert "Deep Pockets" in self.edit(a, "refund", {"row": tide}).need.text  # the linked grant it removes
        # Later takings of both talents in the group: the newest by row, not the highest taking number.
        self.tx.executemany("INSERT INTO im_talents(character_id,entry,taking,source,waived) VALUES(1,?,?,'play',0)",
                            [("deep_pockets", 2), ("deep_pockets", 3), ("tide_chart", 2)])
        self.tx.commit()
        newest = max(row["talent_id"] for row in talents.rows(self.tx, 1))
        assert f"#{newest} Tide Chart" in self.edit(a, "refund", {"row": tide}).why

    def test_take_back_suggestion(self):
        # The award's withdrawal names what is in the way, not a purchase that cannot be taken back.
        a = self.a
        self.agree(a, "xp_award", {"amount": 43})
        self.agree_buy(a, "tide_chart")
        self.edit(a, data={"form": "take_talent"}, talent_name="Deep Pockets", talent_source="play gm")
        refused = self.edit(a, "refund", {"row": self.entry("")})
        assert "Deep Pockets" in refused.why

    def test_take_back_identity(self):
        # Take back acts on the taking its own purchase added. A sheet as a rollback to the earlier build leaves it:
        # the paid row removed by hand, then a free one of the same talent recorded with source xp.
        a = self.a
        self.agree(a, "xp_award", {"amount": 43})
        self.agree_buy(a, xp_talent_name="Woven Path", talent_subject="First")
        entry = self.entry("talent:woven_path")
        clone = actions.run(self.path, request(a), lambda call: c.copy_sheet(call, "Red", limit=4))
        copy = r.Viewer(A, clone.made.character)
        self.agree(copy, "refund", {"row": entry})  # a copy remaps the ids and still finds its own taking
        assert not talents.rows(self.tx, copy.character) and len(talents.rows(self.tx, 1)) == 1
        first, = talents.rows(self.tx, 1)
        self.tx.execute("DELETE FROM im_talents WHERE talent_id=?", (first["talent_id"],))
        self.tx.commit()
        assert self.edit(a, data={"form": "take_talent"}, talent_name="Woven Path", talent_subject="Other",
                         talent_source="xp").status == "done"
        other, = talents.rows(self.tx, 1)
        refused = self.edit(a, "refund", {"row": entry})
        assert refused.status == "refused" and f"#{first['talent_id']}" in refused.why
        assert talents.rows(self.tx, 1) == [other] and self.spent() == (43, 43)
        assert "refund" in self.log()[entry].greyed
        assert self.edit(a, "remove", {"section": "talents", "row": other["talent_id"]}).status == "needs"

    def test_talent_list_limits(self):
        # Limits that do not depend on the choice grey the entry before any option is asked (core pp. 102, 114).
        blank = self.create(B)
        card = talent_sheet.pick_card(self.tx, "xp_talents", "woven_path", blank.character, blank)
        reason = next(e.disabled for e in talent_sheet.pick_list(self.tx, "xp_talents", blank.character, blank).entries
                      if e.key == "woven_path")
        assert "Spark bonus" in " ".join(card.lines) and "Spark" in reason and "talent" in reason
        a = self.a  # Spark 38: Woven Path is capped at 3
        self.agree(a, "xp_award", {"amount": 900})
        for subject in ("A", "B", "C"):
            self.agree_buy(a, xp_talent_name="Woven Path", talent_subject=subject)
        for option in ("Blue Weft", "Ochre Weft"):
            self.agree_buy(a, xp_talent_name="Canvas", talent_option=option)
        listed = {e.key: e.disabled for e in talent_sheet.pick_list(self.tx, "xp_talents", 1, a).entries}
        assert listed["woven_path"] and listed["canvas"] and not listed["pollen"]
        b = self.create(B, 38)
        self.tx.executemany("INSERT INTO im_talents(character_id,entry,taking,source,waived) VALUES(?,?,?,?,0)",
                            [(b.character, "pollen", n, "play") for n in range(1, talents.LIMIT + 1)])
        self.tx.commit()
        picks = talent_sheet.pick_list(self.tx, "xp_talents", b.character, b)
        assert "bright_threads" in {e.key for e in picks.hidden} - {e.key for e in picks.entries}
        # An option that takes a subject of the player's own is never used up: a new subject is a new choice.
        with patch.dict(talents.content().talents.options["canvas"]["Ochre Weft"]["effects"], {"topic": True}):
            listed = {e.key: e.disabled for e in talent_sheet.pick_list(self.tx, "xp_talents", 1, a).entries}
            assert not listed["canvas"], listed["canvas"]

    def test_talent_repeats(self):
        # No XP for no new benefit (T5); a stated ceiling counts every taking, whatever its source (T6, p. 114).
        a = self.a
        self.agree(a, "xp_award", {"amount": 900})
        self.agree_buy(a, "deep_pockets")
        assert self.buy(a, "deep_pockets").why.code == "xp_talent_same"
        self.edit(a, data={"form": "take_talent"}, talent_name="Woven Path", talent_subject="A")
        for subject in ("B", "C"):
            self.agree_buy(a, xp_talent_name="Woven Path", talent_subject=subject)
        assert self.buy(a, xp_talent_name="Woven Path", talent_subject="D").why.code == "xp_talent_cap_reached"
        self.agree_buy(a, "pollen")
        assert self.buy(a, "pollen").status == "needs"  # a talent that stacks can be bought again
        # Later takings stand in the way of its Take back: the message names the newest, the one removable first.
        for _ in range(2):
            self.edit(a, data={"form": "take_talent"}, talent_name="Pollen", talent_source="play")
        newest = max(r["talent_id"] for r in talents.rows(self.tx, 1) if r["entry"] == "pollen")
        refused = self.edit(a, "refund", {"row": self.entry("talent:pollen")})
        assert f"#{newest} Pollen" in refused.why, refused.why

    def test_talent_unchecked_requirement(self):
        a = self.a
        self.agree(a, "xp_award", {"amount": 43})
        assert self.buy(a, "guild_seal").why.code == "xp_blank"  # Tide is blank on this sheet
        self.edit(a, **{"stat:Ti": 35})
        entry = next(e for e in talent_sheet.pick_list(self.tx, "xp_talents", 1, a).entries if e.key == "guild_seal")
        assert "GM to check" in entry.line and not entry.disabled
        card = "\n".join(talent_sheet.pick_card(self.tx, "xp_talents", "guild_seal", 1, a).lines)
        assert "GM to check" in card and "No requirements" not in card
        ask = self.buy(a, "guild_seal")
        assert "Confirm only if your GM has checked this" in ask.need.text and "allow" not in ask.need.text
        done = self.buy(a, "guild_seal", seal(ask))
        assert "Fate total" in " ".join(c.tell(self.tx, done, a, "private"))  # as on the Talents page
        note, = self.tx.execute("SELECT note FROM im_xp_log ORDER BY entry DESC").fetchone()
        assert "player" in note
        self.agree(a, "refund", {"row": self.entry("talent:guild_seal")})
        with patch.object(talents, "UNCHECKED", "refuse"):
            assert self.buy(a, "guild_seal").why.code == "xp_talent_unchecked"

    def test_approval_stays_with_the_requested_checks_and_seat(self):
        self.agree(self.a, "xp_award", {"amount": 129})
        table = roster(self.tx)
        cid = table.create(C, "Ferry", CHANNEL).id

        def join():
            table.invite(C, cid, A)
            table.join(A, cid, self.a.character)

        def approve(number):
            it = fake_interaction(int(C))
            it.channel_id, it.client = int(CHANNEL), SimpleNamespace(db_path=self.path)
            asyncio.run(decisions.press(it, self.path, number, "approve"))
            assert self.spent() == (129, 43)
            assert not talent_requests.waiting(self.tx, 1)

        join()
        data = talents.content().talents
        alternative = ["any", ["min", "Sp", 30], ["influence", "Reed Guild", 4]]
        with patch.dict(data.entries["harbour"], requirements=alternative), patch.dict(
                data.levels["harbour"][2], requirements=["manual", "Festival permission"]):
            self.agree_buy(self.a, "harbour")
            self.agree_buy(self.a, "harbour")
            key = talent_requests.waiting(self.tx, 1)["harbour"]
            self.edit(self.a, **{"stat:Sp": 20})
            now = talent_requests.review(self.tx, decision_types.read_in(self.tx, key)).split("**Now**")[-1]
            assert "Reed Guild" in now and "GM to check" in now and "Sp · 20" in now
            approve(key)
            home = c.sheet_view(self.tx, 1, "", self.a, "private")
            assert "Reed Guild" in home.lines[0] and "fresh request" in home.lines[0]

            self.agree_buy(self.a, "harbour")
            key = talent_requests.waiting(self.tx, 1)["harbour"]
            with patch.object(table, "_before_leave"):  # earlier writer
                table.leave(A, cid)
            join()
            approve(key)
            assert "Request cancelled" in c.sheet_view(self.tx, 1, "", self.a, "private").lines[0]

    def test_talent_manual_reminders(self):
        a = self.a
        self.agree(a, "xp_award", {"amount": 86})
        ask = self.buy(a, "sun_sail")
        assert "Notes" in ask.need.text
        assert "Notes" in " ".join(c.tell(self.tx, self.buy(a, "sun_sail", seal(ask)), a, "private"))
        back = self.edit(a, "refund", {"row": self.entry("talent:sun_sail")})
        assert "Notes" in back.need.text
        self.edit(a, "refund", {"row": self.entry("talent:sun_sail")}, seal(back))
        self.agree_buy(a, "tide_chart", face=95)  # a result the GM settles, entered by hand if at all
        assert "by hand" in self.edit(a, "refund", {"row": self.entry("talent:tide_chart")}).need.text

    def test_advance_load(self):
        # p. 122. The extra point increases carrying capacity. Only the load change is public.
        who = self.a
        self.edit(who, **{"stat:Ti": 39, "stat:Bl": 30})
        self.edit(who, data={"form": "money"}, sundries=7)
        self.agree(who, "xp_award", {"amount": 25})
        args = dict(data={"form": "spend"}, xp_name="Ti")
        result = self.edit(who, confirm=seal(self.edit(who, **args)), **args)
        public = " ".join(c.tell(self.tx, result, who, "channel"))
        assert "Inky" in public and "XP" not in public
        assert "11 XP" in " ".join(c.tell(self.tx, result, who, "private"))
        ask = self.edit(who, "refund", {"row": 2})
        result = self.edit(who, "refund", {"row": 2}, seal(ask))
        assert "Inky" in " ".join(c.tell(self.tx, result, who, "channel"))
        assert self.tx.execute("SELECT 1 FROM im_conditions WHERE load=1").fetchone()

    def test_sheet(self):
        who = self.create(B)
        ask = self.finish(who)
        assert ask.need.shown == {"count": 9}
        assert self.edit(who, **{"stat:Sp": 101}).status == "refused"
        changed = self.edit(who, **{"stat:Sp": 65, "dominant_hand": "left", "talents": "Tune"})
        assert changed.status == "needs" and "60" in changed.need.text
        changed = self.edit(who, confirm=seal(changed), **{"stat:Sp": 65, "dominant_hand": "left", "talents": "Tune"})
        assert changed.status == "done"
        fresh = self.finish(who, seal(ask))
        assert fresh.need.shown == {"count": 8}
        self.finish(who, seal(fresh))
        assert "Tide" in self.start(who, None, "Chiming").why
        assert "Chiming" in self.start(who, None, "Lilt").why
        assert self.edit(who, **{"steps:Whistling": 5}).status == "refused"
        assert self.edit(who, skill="Piping", specialisation="Tune").status == "refused"
        assert self.edit(who, skill="Piping", specialisation="Tune", subject="Wind", advances=5).status == "refused"
        for subject in ("Wind", "Rain"):
            assert self.edit(who, skill="Piping", specialisation="Tune", subject=subject, advances=2).status == "done"
        assert self.edit(who, skill="pIPING ", specialisation="tune", subject=" WIND ").status == "refused"
        assert self.start(who, None, "Tune").need.reasons == ("restricted",)
        rules = c.rules_in_force(self.tx, None, who.character)
        item, = c.suggest_subjects(self.tx, "rain", who, "private", who.character, rules, "check")
        assert item.shown == 75 and "Piping" in item.label
        original = self.roll(who, 66, item.key)
        self.edit(who, **{"stat:Sp": 40, "steps:Piping": 1})
        assert self.state(original).result.detail.target == 75
        assert self.state(self.roll(who, 22, "Rain")).result.detail.target == 55
        assert self.state(self.roll(who, 22, "Piping")).result.detail.target == 45
        self.edit(who, row=int(item.key.split(":")[1]), advances=3)
        assert self.state(self.roll(who, 22, "Rain")).result.detail.target == 60
        assert self.edit(who, skill="Piping", specialisation="Invented", advances=1).status == "done"
        assert self.edit(who, **{"stat:Sp": ""}).status == "done"
        assert "Spark" in self.start(who, None, "Rain").why
        copy = actions.run(self.path, request(who), lambda call: c.copy_sheet(call, "Red", limit=4))
        mapping = copy.made.rows["im_specialisations"]
        assert len(mapping) == 3 and not mapping.keys() & set(mapping.values())
        clone = r.Viewer(B, copy.made.character)
        self.remove(clone, next(iter(mapping.values())))
        self.edit(clone, **{"stat:Sp": 45})
        assert self.state(self.roll(clone, 11, "Rain")).result.detail.target == 65
        assert self.start(who, None, "Rain").status == "refused"
        page = c.sheet_view(self.tx, clone.character, "", clone, "private")
        assert any("Rain" in str(c.sheet_view(self.tx, clone.character, k, clone, "private")) for k in page.pages)
        self._admit_copy(clone)  # only the copy is protected from deletion
        actions.run(self.path, request(who), c.forget_sheet)
        assert self.state(original).result.detail.number == 66
        assert not self.offers(who, original)
        assert not self.tx.execute("PRAGMA foreign_key_check").fetchall()

    def _admit_copy(self, clone):
        """Approval must check readiness again, even when the application was valid."""
        from engine.errors import InvalidState
        table = roster(self.tx)
        cid = table.create(C, "Ferry", CHANNEL).id
        sheet = clone.character
        assert table.join(clone.user, cid, sheet) == "requested"
        for variant, finished in (("combatant", 1), ("im", 0)):
            self.tx.execute("UPDATE characters SET variant=? WHERE character_id=?", (variant, sheet))
            self.tx.execute("UPDATE im_sheets SET finished=? WHERE character_id=?", (finished, sheet))
            assert sheet not in {c.id for c in table.choices(clone.user)}
            with self.assertRaises(InvalidState):
                table.approve(C, cid, clone.user)
        self.tx.execute("UPDATE im_sheets SET finished=1 WHERE character_id=?", (sheet,))
        self.tx.commit()
        table.approve(C, cid, clone.user)
        refusal = actions.run(self.path, request(clone, r.Action("delete", sheet)), c.forget_sheet)
        assert refusal.status == "refused" and "/campaign leave" in str(refusal.why)
        # The pre-campaign bot has no cleanup guard. Its DELETE must not orphan a player.
        with self.assertRaises(sqlite3.IntegrityError):
            self.tx.execute("DELETE FROM characters WHERE character_id=?", (sheet,))
        self.tx.rollback()
        assert table.participations(sheet)[0].id == cid

    def test_secret_readers(self):
        """Exercise the registered projections, including the fallback for an unknown rules version."""
        tx, owner, gm = self.tx, self.a, r.Viewer(C)
        table = roster(tx)
        cid = table.create(C, "Ferry", CHANNEL).id
        table.invite(C, cid, A)
        table.join(A, cid, owner.character)
        req = replace(request(gm, r.Action("roll", owner.character)), campaign=cid)
        result = self.start(gm, 86, "Kiting", req=req, concealed=True, difficulty="Stormy", modifier=731)
        about = r.About("test", result.tests[0])
        state = self.state(about)
        assert "Stormy" in self.show(about, gm)
        assert results.refusal_result(tx, state) is None
        for viewer in (owner, r.Viewer(B)):
            assert not results.recent(tx, viewer.user, CHANNEL, per_channel=True)
            for place in ("private", "channel"):
                assert not results.offers_for(tx, about, viewer, place, 105, CHANNEL)
                assert not c.offers_for(tx, state, viewer, place, 105)
                for size in ("full", "post", "line"):
                    for reading in (state, replace(state, reads=()), replace(state, reads=(), histories=())):
                        card = c.show_result(tx, reading, viewer, place, size)
                        assert card == r.Display(render("jr_missing"), 0, (), (), "")
                assert c.tell(tx, result, viewer, place) in ((), (render("action_saved"),))
        assert c.tell(tx, result, gm, "channel") == ("The GM rolled a test for **Blue**.",)
        home = c.sheet_view(tx, owner.character, "", owner, "private")
        assert "GM rolled a test" in str(home.lines) and "GM rolled a test" in str(home.sections)
        for page in home.pages:
            shown = str(c.sheet_view(tx, owner.character, page, owner, "private"))
            assert "Stormy" not in shown and "731 (modifier)" not in shown

    def test_cast_award_is_bound_to_the_sheets_and_their_current_gm(self):
        other = self.create(B, 44)
        table = roster(self.tx)
        cid = table.create(C, "Ferry", CHANNEL).id
        for player in (self.a, other):
            table.invite(C, cid, player.user)
            table.join(player.user, cid, player.character)
        change = c.Change("gm", None, (), "Rescue", dict(operation="xp_award", amount=19, linked=True))
        write = partial(c.make_change, change=change)

        def award(button=None):
            req = replace(request(r.Viewer(C), change.action()), campaign=cid)
            return actions.run(self.path, req, write, confirm=button,
                               preview=lambda ctx: action_preview.preview_input(ctx, write, ctx.request.expect))

        # The second sheet can no longer accept the amount. No entry on the first.
        button = seal(award())
        with self.tx:
            self.tx.execute("UPDATE im_sheets SET xp_earned=? WHERE character_id=?", (2**63-2, other.character))
        assert award(button).status == "refused"
        assert xp_sheet.totals(self.tx, self.a.character)[0] == 0
        with self.tx:
            self.tx.execute("UPDATE im_sheets SET xp_earned=0 WHERE character_id=?", (other.character,))
        button = seal(award())
        assert award(button).status == "done"
        assert award(button).status == "replayed"
        for player in (self.a, other):
            assert xp_sheet.totals(self.tx, player.character)[0] == 19
            # Bypass the grey button. The journal itself must still enforce this.
            assert self.edit(player, "refund", {"row": 1}).status == "refused"
            home = c.sheet_view(self.tx, player.character, "", player, "private")
            assert "Rescue" in home.lines[0] and f"<@{C}>" in home.lines[0]

    def test_finish_complete_and_restriction(self):
        who = self.create(B)
        self.edit(who, **{k.key: 45 for k in c.value_list() if k.kind == "stat"})
        assert self.finish(who).status == "done"
        assert self.start(who, None, "Tune").need.reasons == ("restricted",)
        assert self.start(who, None, "Drumming").need.reasons == ("restricted",)
        ask = self.start(who, None, "Beats", choose=33)
        assert ask.need.reasons == ("restricted", "burn")
        for wrong in (replace(request(who), channel="12"), replace(request(who), actor=C)):
            assert self.start(who, None, "Beats", choose=33, confirm=seal(ask), req=wrong).status == "refused"
        assert balance(self.tx, who.character) == (3, 3, 0)
        test = self.roll(who, None, "Beats", choose=33, confirm=seal(ask))
        assert "manifesting" in self.show(test, who)
        self.edit(who, **{"steps:Drumming": 1})
        assert self.state(self.roll(who, 47, "Drumming")).result.passed
        self.edit(who, skill="Drumming", specialisation="Beats", advances=1)
        assert self.state(self.roll(who, 51, "Beats")).result.passed

    def test_points(self):
        who = self.a
        assert balance(self.tx, 1) == (3, 3, 0)
        change = self.edit(who, fate_now=4, fate_extra=1, fate_total=2)
        assert balance(self.tx, 1) == (2, 2, 1)
        assert "reduced" in " ".join(c.tell(self.tx, change.events, who, "private"))
        assert self.edit(who, "fate_other", {"use": "Chorus"}).status == "refused"
        song = {"use": "Chorus", "source": "extra"}
        paid = self.edit(who, "fate_other", song, receipt="sing")
        assert self.edit(who, "fate_other", song, receipt="sing").status == "replayed"
        assert "Sing together." in c.tell(self.tx, paid, who, "private")
        assert balance(self.tx, 1) == (2, 2, 0)
        ask = self.edit(who, "fate_other", {"use": "Anthem"})
        self.edit(who, "fate_other", {"use": "Anthem"}, seal(ask), receipt="anthem")
        assert self.edit(who, "fate_other", {"use": "Anthem"}, seal(ask), receipt="anthem").status == "replayed"
        assert balance(self.tx, 1) == (1, 1, 0)
        test = self.roll(who, 81, buy=1)
        assert not ({"add_now", "burn", "reroll_now"} & self.offers(who, test).keys())
        assert self.start(who, None, choose=1).status == "refused"
        self.edit(who, fate_extra=1)
        assert set(self.offers(who, test)) == {"keep", "correct", "add_extra"}
        assert self.edit(r.Viewer(B, 1), "session").status == "refused"
        ask = self.edit(who, "session")
        self.edit(who, "session", confirm=seal(ask))
        assert balance(self.tx, 1) == (1, 1, 1)
        self.press(who, test, "add_now")
        assert balance(self.tx, 1) == (1, 0, 1)
        self.edit(who, fate_now=0, fate_extra=0, fate_total=0)
        assert balance(self.tx, 1) == (0, 0, 0)

    def test_sources_and_retries(self):
        a = self.a
        self.edit(a, fate_total=8, fate_now=8, fate_extra=2)
        for options in (dict(choose=5, buy=1), dict(choose=5, buy_extra=1), dict(buy=1, no_spend=True),
                        dict(advantage=-1), dict(choose=0), dict(choose=101), dict(buy=9), dict(modifier=True)):
            assert self.start(a, None, **options).status == "refused"
        req = request(a)
        t = self.roll(a, 94, "Kiting", req=req, buy=2, buy_extra=1, disadvantage=2, added=-1)
        assert self.start(a, None, req=req).status == "replayed"
        assert balance(self.tx, 1) == (8, 6, 1)
        assert self.state(t).result.detail.number == 49
        assert self.show(t).count("Spent") == 3
        offers = self.offers(a, t)
        assert set(offers) == {"reroll_now", "reroll_extra", "add_now", "add_extra", "burn", "keep", "correct"}
        self.press(a, t, "keep")
        assert self.state(t).result.detail.number == 94
        self.press(a, t, "reverse")
        assert self.state(t).result.detail.number == 49
        assert self.press(a, t, offers["add_now"]).status == "refused"
        for key, face in (("add_now", None), ("reroll_extra", 83), ("add_now", None)):
            req = request(a)
            quote = self.offers(a, t)[key]
            done = self.press(a, t, quote, face=face, req=req)
            assert done.status == "done"
            repeat = self.press(a, t, quote, req=req)
            assert repeat.status == "replayed" and repeat.events == done.events
        assert balance(self.tx, 1) == (8, 4, 0)
        self.press(a, t, "keep")
        state = self.state(t)
        assert state.test.history[-1].rereads == 5
        assert state.result.detail.number == 83 and state.result.detail.final.score == -4
        assert not any(k.startswith("reroll") for k in self.offers(a, t))
        self.press(a, t, "correct", -2, now=120)
        assert self.state(t).result.detail.final.score == -5
        assert self.state(t).result.detail.added == (("typed", -2), ("fate", 1), ("fate", 1))
        assert self.state(t).last_roll_or_choice_at == 105
        assert self.press(a, t, "burn", 101).status == "refused"
        ask = self.press(a, t, "burn", 44)
        button = seal(ask)
        req = request(a)
        self.press(a, t, button, 44, confirm=button, req=req)
        assert self.press(a, t, button, 44, confirm=button, req=req).status == "replayed"
        assert self.state(t).result.detail.number == 44
        assert self.state(t).result.detail.final.score == -1
        assert set(self.offers(a, t)) == {"add_now", "correct"}
        assert "Fumble" in self.show(t)
        self.press(a, t, "correct", -1)
        assert str(self.state(t).result.detail.final) == "+0"
        self.press(a, t, "add_now")
        assert str(self.state(t).result.detail.final) == "+1"
        assert balance(self.tx, 1) == (7, 2, 0)

    def test_transferred_sheet_cannot_pay_for_someone_elses_roll(self):
        a = self.a
        test = self.roll(a, 87)
        burn = self.offers(a, test)["burn"]
        self.press(a, test, burn, 7, confirm=seal(self.press(a, test, burn, 7)))
        quote = self.offers(a, test)["add_now"]
        shown = OfferButton.shown(test, quote)
        with self.tx:
            self.tx.execute("UPDATE characters SET owner=?, revision=revision+1 WHERE character_id=?", (B, a.character))
        owner = r.Viewer(B, a.character)
        before = balance(self.tx, a.character)
        with self.subTest("draw"):
            assert "add_now" not in self.offers(owner, test)
        with self.subTest("old button"):
            assert self.press(owner, test, shown).why == "unavailable"
            assert self.press(a, test, shown).why == "unavailable"
        assert balance(self.tx, a.character) == before and self.state(test).test.version == 2
        # Even a writer supplying its own current quote must pass the same audience check.
        reads = self.state(test).reads
        direct = replace(request(owner, r.Action("answer", a.character, test.id, "add_now")), expect=r.Expect(reads))
        refused = actions.run(self.path, direct, self.fail, quote=lambda _: replace(quote, reads=reads), clock=lambda: 105)
        assert refused.why == "unavailable"

    def test_offer_refusal_order(self):
        a = self.a
        test = self.roll(a, 87)
        for key, value, wording in (("burn", 2**63, "1–100"), ("correct", -2**63-1, "added")):
            with self.subTest(key=key):
                assert self.press(a, test, key, 7, req=replace(request(a), campaign=4)).why == "unsupported_authority"
                assert self.press(a, test, key, 7, req=replace(request(a), channel="912")).why == "channel"
                wrong = replace(request(a), actor=B, channel="912")
                assert self.press(a, test, key, 7, req=wrong).why == "unavailable"
            with self.subTest(number=value):
                assert wording in self.press(a, test, key, value).why

    def test_limits(self):
        a = self.a
        t = self.roll(a, 99, no_spend=True, advantage=1)
        assert set(self.offers(a, t)) == {"correct", "burn"}
        assert "Automatic Fumble" in self.show(t)
        u = self.roll(a, 100, modifier=70)
        assert "add_now" not in self.offers(a, u)
        v = self.roll(a, 46, modifier=6, added=-1)
        self.press(a, v, "add_now")
        assert str(self.state(v).result.detail.final) == "+0"
        self.press(a, v, "correct", 0)
        assert str(self.state(v).result.detail.final) == "+1"
        w = self.roll(a, 11, difficulty="stormy", modifier=2, advantage=2)
        assert self.state(w).result.detail.target == 37
        assert "keep" not in self.offers(a, w)
        assert "keep" not in self.offers(a, self.roll(a, 15, disadvantage=1))
        ordinary = self.roll(a, 91, advantage=1)
        self.press(a, ordinary, "keep")
        self.press(a, ordinary, "reverse")
        assert self.state(ordinary).result.detail.number == 19

    def test_repeat_payment(self):
        a = self.a
        self.edit(a, fate_extra=1)
        t = self.roll(a, 71)
        for key, face in (("reroll_now", 85), ("add_extra", None)):
            req = request(a)
            offer = self.offers(a, t)[key]
            assert self.press(a, t, offer, req=req, face=face).status == "done"
            assert self.press(a, t, offer, req=req).status == "replayed"
        assert self.state(t).result.detail.number == 85
        assert balance(self.tx, 1) == (3, 2, 0)
        burn = seal(self.start(a, None, choose=5))
        req = request(a)
        choice = self.roll(a, None, choose=5, req=req, confirm=burn)
        assert self.start(a, None, choose=5, req=req, confirm=burn).status == "replayed"
        assert balance(self.tx, 1) == (2, 1, 0)
        assert self.state(choice).result.detail.number == 5

    def test_requote(self):
        a = self.a
        first, second = self.roll(a, 71), self.roll(a, 81)
        quote = self.offers(a, second)["add_now"]
        self.press(a, first, "add_now")
        assert self.press(a, second, replace(quote, price=())).why == "out_of_date"
        assert self.press(a, second, quote).status == "done"
        assert balance(self.tx, 1) == (3, 1, 0)
        assert self.state(second).result.detail.bought == 1

    def test_stale_selection_and_data(self):
        a = self.a
        draft = actions.run(self.path, request(self.a, r.Action("start", data={"values": {"guided": True}})),
                            lambda call: c.start_sheet(call, "Ripple", "im", limit=5)).made.character
        other = self.create(B)
        prepared = r.Subject("stat", "stat:Sp", "Spark", 90, {})
        test = self.roll(a, 41, prepared)
        assert self.state(test).result.detail.target == 38
        self.edit(a, **{"stat:Sp": ""})
        assert "Spark" in self.start(a, None, prepared).why
        self.tx.execute("UPDATE tests SET rules_version=2 WHERE test_id=?", (test.id,))
        assert not self.offers(a, test)
        assert self.state(test).result.passed == "waiting"
        text = self.show(test)
        assert "installed rules" in text and "4 / 1" in text
        # An older release can edit a guided draft. Preserve the sheet and let other players start.
        self.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (draft,))
        bootstrap(self.tx)
        fallback = c.creation_state(self.tx, draft)
        assert fallback.next == "entry" and "XP from rolled steps" in str(fallback.notes[0])
        assert not c.creation_state(self.tx, other.character).notes
        # Applied rows on a draft still have to match the catalogue at startup.
        self.tx.execute("INSERT INTO im_skills VALUES (?,'Vanished',2)", (draft,))
        with self.assertRaisesRegex(SystemExit, "skills.name.*Vanished"):
            bootstrap(self.tx)

    def test_post_levels(self):
        def drawn(about):
            embed = _display(self.tx, self.state(about), r.Viewer(""), "channel", "post", "en")
            return [s for s in embed.description.splitlines() if "typed" in s]

        for face, expected in ((46, "-0"), (41, "+0"), (17, "+3"), (65, "-2")):
            single = self.roll(self.a, face, modifier=6)
            pair = self.roll(self.a, face, modifier=6, contest="open")
            self.roll(r.Viewer(B), face, "Glimmer", value=44, contest=self.state(pair).contest.id)
            for about, count in ((single, 1), (pair, 2)):
                lines = drawn(about)
                assert len(lines) == count and all(line.startswith(expected+" SL,") and
                                                   f"**{expected} SL ·" in line for line in lines), lines
            assert "Blue" in self.show(single) and "<@101>" in self.show(single)

    def test_access_and_kind(self):
        a = self.a
        assert self.start(a, None, "Rhythm").need.text.count("Guild only.") == 1
        self.edit(a, skill="Drumming", specialisation="Beats", advances=1)
        self.roll(a, 22, "Beats")
        self.edit(a, **{"steps:Drumming": 1})
        assert self.start(a, None, "Rhythm").need.text.count("Guild only.") == 1
        self.edit(a, skill="Drumming", specialisation="Custom", subject="Oak")
        self.roll(a, 22, "Oak")
        assert self.edit(a, row=2, subject="-").status == "done"
        assert self.tx.execute("SELECT subject FROM im_specialisations WHERE specialisation_id=2").fetchone()[0] == ""
        assert self.start(a, None, "Oak").status == "refused"
        self.roll(a, 22, "Custom")
        self.edit(a, row=1, advances=0)
        notice = self.start(a, None, "Beats").need.text
        assert "Ask the guild" in notice and "Guild only." not in notice
        for key, label in (("attack", "Attack"), ("manifesting", "manifesting"), ("ordinary", "Double")):
            post = self.show(self.roll(r.Viewer(B), 33, value=44, kind=key))
            assert label in post and ("Critical" in post) == (key != "ordinary")
        assert "difficulty" in self.start(a, None, difficulty="Fog").why
        assert "no longer" in self.remove(a, 88).why
        self.edit(a, fate_now=0, fate_extra=1)
        assert "buy_extra" in self.start(a, None, buy=1).why

    def test_switches(self):
        a = self.a
        alternatives = {1: False, 2: "floor", 3: "sum", 5: True, 6: False, 7: False, 8: False, 9: False,
                        11: 1, 12: 1, 13: 2, 14: False, 15: True, 16: False, 17: False, 18: True,
                        19: False, 20: True, 21: "first", 24: 7, 25: 7, 27: False}
        for n, value in alternatives.items():
            with self.subTest(ruling=n), patch.dict(PROFILE, {"R"+str(n): value}):
                self.edit(a, fate_now=4, fate_total=4, fate_extra=1)
                expected = (4, 4, 1)
                if n in (1, 2, 3, 5, 6):
                    face, opts, level = {
                        1: (96, {"added": 10}, "+4"), 2: (50, {"modifier": -45}, "-6"),
                        3: (4, {"added": -5}, "+0"), 5: (33, {}, "+0"), 6: (33, {}, "+0"),
                    }[n]
                    if n == 6:
                        self.edit(a, **{"steps:Drumming": 1})
                        level = "+1"
                    t = self.roll(a, face, "Drumming" if n == 6 else "Spark", **opts)
                    if n == 3:
                        assert "add_now" not in self.offers(a, t)
                    if n in (5, 6):
                        assert ("Critical" in self.show(t)) == (n == 5)
                elif n in (7, 8, 9):
                    t = self.roll(a, 41, modifier=3 if n == 7 else 7, contest="open")
                    self.roll(r.Viewer(B), {7: 46, 8: 41, 9: 16}[n], value=44, contest=self.state(t).contest.id)
                    assert self.state(t).comparison.winner == "second"
                    if n == 9:
                        assert "burn" not in self.offers(a, t)
                    level = "+0"
                elif n == 11:
                    assert self.start(a, None, buy=2).status == "refused"
                    assert balance(self.tx, 1) == expected
                    continue
                elif n in (12, 13, 14, 21, 24, 25, 27):
                    t = self.roll(a, 81, added=1, contest="open" if n == 25 else None)
                    level = "-4"
                    if n in (12, 13, 14):
                        key = "add_now" if n == 12 else "reroll_now"
                        assert self.press(a, t, key, face=74).status == "done"
                        expected = (4, 3, 1)
                        level = "-3" if n == 12 else "-4" if n == 14 else "-3"
                        assert (key in self.offers(a, t)) == (n == 13)
                    elif n == 21:
                        assert "add_extra" not in self.offers(a, t)
                    elif n == 24:
                        assert not self.offers(a, t, 108)
                    elif n == 25:
                        assert self.state(t, 108).comparison.state == "expired"
                    else:
                        self.edit(a, "session", confirm=seal(self.edit(a, "session")))
                        assert "add_now" not in self.offers(a, t)
                else:
                    if n in (19, 20):
                        self.edit(a, fate_now=0)
                    options = {"choose": 19, "disadvantage": 1, "contest": "open"}
                    if n == 18:
                        options["buy_extra"] = 1
                        assert not next(x for x in c.check_options() if x.key == "choose").conflicts
                    if n == 17:
                        options["choose"] = 81
                    t = self.roll(a, None, confirm=seal(self.start(a, None, **options)), **options)
                    assert self.state(t).comparison.promised == ("first",)
                    expected = {18: (3, 3, 0), 19: (3, 0, 1), 20: (4, 0, 0)}.get(n, (3, 3, 1))
                    level = "-6" if n == 15 else "+2"
                    if n == 15:
                        assert "19 → 91" in self.show(t) and "burn" not in self.offers(a, t)
                    if n == 16:
                        assert "add_now" not in self.offers(a, t)
                    if n == 17:
                        assert self.press(a, t, "reroll_now", face=22).status == "done"
                        level, expected = "+1", (3, 2, 1)
                assert balance(self.tx, 1) == expected
                assert str(self.state(t).result.detail.final) == level
            # Reopening after the active policy changed must give the same verdict.
            if n != 11:
                assert str(self.state(t).result.detail.final) == level
                if n == 8:
                    assert "higher unmodified value" in self.show(t)
                if n == 15:
                    assert "burn" not in self.offers(a, t)

    def test_deadlines(self):
        a, b = self.a, self.create(B, 47)
        t = self.roll(a, 81, contest="open")
        match = r.About("contest", 1)
        assert self.offers(b, match, 1900)["answer"].until == 1900
        self.press(a, t, "reroll_now", face=52, now=1900)
        assert self.state(match, 1900).result.state == "open"
        late = self.state(match, 1901).result
        assert late.state == "expired" and late.winner is late.margin is late.sides[1] is None
        assert self.start(b, None, contest=1, now=1901).why == "expired"
        assert not self.offers(b, match, 1901)
        burn = self.offers(a, t, 3700)["burn"]
        assert burn.until == 3700
        assert self.press(a, t, burn, 5, now=3701).status == "refused"
        ask = self.press(a, t, burn, 5, now=3700)
        assert self.press(a, t, burn, 5, now=3701, confirm=seal(ask)).why == "expired"
        assert self.press(a, t, burn, 5, now=3700, confirm=seal(ask)).status == "done"
        assert self.state(match, 3701).result.promised == ("first",)
        post = _display(self.tx, self.state(match, 3701), r.Viewer(""), "channel", "post", "en")
        assert "stands alone" in post.description and "promised" not in post.description
        t = self.roll(a, 69, contest="open")
        self.roll(b, 11, contest=2, now=1900)
        assert self.offers(a, t, 3700)["add_now"].until == 3700
        assert not self.offers(a, t, 3701)

    def test_same_second(self):
        a = self.a
        with patch.dict(PROFILE, R27=False):
            for before in (0, 1, 2):
                tests = [self.roll(a, 63) for _ in range(before)]
                self.edit(a, "session", confirm=seal(self.edit(a, "session")))
                tests.extend(self.roll(a, 74) for _ in range(2-before))
                assert ["add_now" in self.offers(a, t) for t in tests] == (
                    [True, True], [False, True], [False, False])[before]

    def test_profile_evolution(self):
        t = self.roll(self.a, 97, added=12)
        for profile in ({"R8": False}, {"R99": "old", "R1": True}, {"R99": 0, "R1": False}):
            with self.tx:
                self.tx.execute("UPDATE test_versions SET record=json_set(record, '$.profile', json(?))",
                                (json.dumps(profile),))
            with patch.dict(PROFILE, R1=False):
                assert self.state(t).result.passed == (profile.get("R1") is False)
        with self.tx:
            self.tx.execute("UPDATE test_versions SET record=json_set(record, '$.profile.R1', 'yes')")
        assert not self.state(t).reads

    def test_hidden_history(self):
        a, b = self.a, self.create(B, 40)
        first = self.roll(a, 82, contest="open")
        second = self.roll(b, 74, contest=1)
        self.press(a, first, "reroll_now", face=86)
        self.press(b, second, "reroll_now", face=71)
        with self.tx:
            self.tx.execute("UPDATE tests SET rules_version=777 WHERE test_id=2")
        for viewer, private in ((a, "8 / 2"), (b, "7 / 4"), (r.Viewer(C), "")):
            text = self.show(first, viewer)
            assert "8 / 6" in text and "7 / 1" in text
            assert [face for face in ("8 / 2", "7 / 4") if face in text] == ([private] if private else [])
        public = _display(self.tx, self.state(first), a, "channel", "post", "en").description
        assert "8 / 2" not in public and "7 / 4" not in public
        line = _display(self.tx, self.state(second), b, "private", "line", "en").description
        assert len(line.splitlines()) == 1 and "Unsupported" in line

    def test_topics(self):
        a = self.a
        for i in range(3):
            for text in ("Tune", "Piping (Tune)", "Tune (West)", "Piping (Tune · West)"):
                ask = self.start(a, None, text)
                assert ask.need.subject.value == 38 and "Ask the guild" in ask.need.text
                if "West" in text:
                    assert "West" in self.show(self.roll(a, 51, text, confirm=seal(ask)))
            if i < 2:
                name = ("East", "South")[i]
                self.edit(a, skill="Piping", specialisation="Tune", subject=name, advances=i+1)
                for text in (f"Tune ({name})", f"Tune ({name} )", f"tune ( {name.upper()} )",
                             f"Piping (Tune ·  {name.lower()} )"):
                    result = self.roll(a, 41, text)
                    assert self.state(result).result.detail.target == (43, 48)[i]
                    assert f"Piping (Tune · {name})" in self.show(result)
        for key, label in (("skill:Kiting", "Kiting"), ("row:1", "Piping (Tune · East)")):
            post = self.show(self.roll(r.Viewer(A), 17, key, value=55))
            assert label in post and key not in post
        assert self.start(r.Viewer(B), None, "row:1", value=55).status == "refused"

        # Converting the last old name keeps the separator but ends the training exception.
        self.edit(a, skill="Piping", specialisation="Cadence", subject="West", advances=1)
        self.edit(a, talents="Bright Threads,,")
        self.roll(a, 41, "Cadence (West)")
        assert self.edit(a, data={"form": "take_talent"}, talent_name="#1", talent_source="creation").status == "done"
        assert self.tx.execute("SELECT talents FROM im_sheets").fetchone()[0] == ","
        assert self.start(a, None, "Cadence (West)").need.reasons == ("restricted",)

    def test_automatic(self):
        for face, modifier, added, text in ((3, -70, 0, "01–05 always passes."), (97, 70, 0, "96–00 always fails."),
                                            (4, 0, -8, "01–05 always passes."), (99, 0, 9, "96–00 always fails.")):
            post = self.show(self.roll(self.a, face, modifier=modifier, added=added))
            assert text in post and "before SL adjustments" not in post
        assert "01–05" not in self.show(self.roll(self.a, 4))
        with patch.dict(PROFILE, R1=False):
            changed = self.roll(self.a, 97, modifier=70, added=1)
            low = self.roll(self.a, 3, modifier=-70, added=-1)
        assert "before SL adjustments" in self.show(changed) and self.state(changed).result.passed
        assert "before SL adjustments" in self.show(low) and not self.state(low).result.passed

    def test_messages(self):
        a = self.a
        def receipt(result):
            return " ".join(c.tell(self.tx, result, a, "private"))

        assert "1–100" in self.edit(a, **{"stat:Sp": 0}).why
        assert "0–4 advances for Kiting" in self.edit(a, **{"steps:Kiting": 5}).why
        why = self.edit(a, skill="Piping", specialisation="Tune", advances=5).why
        assert "0–4 advances." in why and "Nothing on this form was saved." in why
        assert "needs a subject" in self.edit(a, skill="Piping", specialisation="Tune", subject="-").why
        assert "blank" in self.edit(a, skill="Kiting", specialisation="Tails", subject="Tail").why
        for name, subject in (("Tip:Arc", ""), ("Tune", "A:B")):
            refused = self.edit(a, skill="Piping", specialisation=name, subject=subject)
            assert refused.status == "refused" and "colons" in refused.why
        for name, subject in (("Solo", "-"), ("Duet", "")):
            note = receipt(self.edit(a, skill="Piping", specialisation=name, subject=subject))
            assert "custom specialisation" in note and "Subject" not in note
        self.edit(a, row=1, subject="Oak")
        # An edit reads as one sentence, as an addition does (ui-im-6, finding 3).
        changed = receipt(self.edit(a, row=1, subject="-"))
        assert "Changed specialisation #1: Piping (Solo), Subject Oak → —." in changed, changed
        assert self.tx.execute("SELECT subject FROM im_specialisations").fetchone()[0] == ""
        assert "Removed specialisation #1." in receipt(self.remove(a, 1))
        row = self.tx.execute("SELECT * FROM im_characteristics").fetchone()
        assert "short_name" in row.keys() and (row["short_name"], row["score"]) == ("Sp", 38)
        assert "/rolls" in receipt(self.edit(a, fate_extra=1))
        assert "/rolls" not in receipt(self.edit(a, "session", confirm=seal(self.edit(a, "session"))))
        assert "/rolls" not in receipt(self.edit(a, fate_total=5))
        assert "/rolls" in receipt(self.edit(a, fate_now=4))
        assert "/rolls" in receipt(self.edit(a, "session", confirm=seal(self.edit(a, "session"))))
        for k in ("advantage", "disadvantage", "buy", "buy_extra"):
            assert "0 to 100" in self.start(a, None, **{k: -1}).why
        for first, second in (("buy", "choose"), ("buy_extra", "no_spend")):
            why = self.start(a, None, **{first: 1, second: True if second == "no_spend" else 4}).why
            assert first in why and second in why
        assert "needs a sheet" in self.start(r.Viewer(B), None, value=33, choose=4).why
        assert "1000" in self.start(r.Viewer(B), None, value=1001).why
        for option, value in (("added", -101), ("advantage", 101), ("modifier", 1001)):
            assert option in self.start(a, None, **{option: value}).why
        assert "added" in self.press(a, self.roll(a, 44), "correct", 101).why
        self.edit(a, fate_now=0)
        assert "cannot be burned" in self.start(a, None, choose=4).why
        assert "cannot be burned" in self.edit(a, "fate_other", {"use": "Anthem"}).why
        assert "Choose Extra" in self.edit(a, "fate_other", {"use": "Chorus", "source": "now"}).why
        draft = self.create(A)
        done = self.finish(draft, seal(self.finish(draft)))
        assert "Sheet finished." in receipt(done)

    def test_two_burns(self):
        a, b = self.a, self.create(B, 38)
        ask = self.start(a, None, choose=4, contest="open")
        first = self.roll(a, None, choose=4, contest="open", confirm=seal(ask))
        match = r.About("contest", 1)
        assert self.state(match).result.promised == ("first",)
        second = self.roll(b, 5, contest=1)
        duel = self.state(match).result
        assert (duel.winner, duel.margin) == ("first", 1)
        assert duel.sides[1].passed and duel.sides[1].counts_as_failed
        ask = self.press(b, second, "burn", 4)
        self.press(b, second, "burn", 4, confirm=seal(ask))
        final = self.state(match).result
        assert final.promised == ("first", "second") and final.winner == "gm"
        assert "GM" in self.show(first)
        assert not any(s.counts_as_failed for s in final.sides)

    def test_typed_sides(self):
        a, b = r.Viewer(B), r.Viewer(C)
        first = self.roll(a, 64, "Red", value=44, advantage=1, contest="open")
        second = self.roll(b, 74, "Blue", value=44, advantage=1, contest=1)
        for who, test, face in ((a, first, 64), (b, second, 74)):
            assert set(self.offers(who, test)) == {"correct", "keep"}
            self.press(who, test, "keep")
            assert self.state(test).result.detail.number == face
            self.press(who, test, "reverse")
        self.press(a, first, "correct", 1)
        assert self.state(first).comparison.winner == "first"
        assert self.start(a, None, value=39, buy=1).status == "refused"

    def test_recompare(self):
        a, b = self.a, self.create(B, 60)
        t = self.roll(a, 35, modifier=16, contest="open")
        u = self.roll(b, 29, contest=1)
        assert self.state(t).comparison.margin == 2
        assert self.state(t).result.counts_as_failed
        stale = seal(self.press(a, t, "burn", 1))
        self.press(b, u, "add_now")
        assert self.press(a, t, stale, 1, confirm=stale).why == "out_of_date"
        old = seal(self.press(a, t, "burn", 1))
        self.roll(a, 17, buy=1)
        assert self.press(a, t, old, 1, confirm=old).why == "out_of_date"
        self.press(a, t, "reroll_now", face=12)
        assert self.state(u).comparison.margin == 1
        assert "add_now" in self.offers(b, u)
        old_add = self.offers(b, u)["add_now"]
        prompt = self.press(a, t, "burn", 1)
        self.press(a, t, "burn", 1, confirm=seal(prompt))
        assert self.press(b, u, old_add).why == "out_of_date"
        self.press(b, u, "add_now")
        assert self.state(u).comparison.winner == "first" and self.state(u).comparison.margin == 1
        assert not self.state(u).result.closed
        assert "12" not in self.show(u, b)
        assert "12" in self.show(u, a)

    def test_contest_edges(self):
        a, b = self.a, self.create(B, 44)
        first = self.roll(a, 41, modifier=6, contest="open")
        second = self.roll(b, 46, contest=1)
        assert self.state(first).comparison.by == "zero"
        self.press(a, first, "correct", -1)
        self.press(b, second, "correct", -3)
        assert self.state(first).comparison.winner == "first"
        assert "reroll_now" in self.offers(a, first)
        self.press(b, second, "correct", -1)
        assert self.state(first).comparison.winner == "gm"
        self.roll(a, 17, contest="open")
        u = self.roll(b, 25, contest=2)
        assert self.state(u).comparison.by == "skill"

    def test_competing(self):
        a, b = self.a, self.create(B, 47)
        first = self.roll(a, 52, contest="open")
        contest = r.About("contest", 1)
        invitation = self.offers(b, contest)["answer"]
        gate = Barrier(2, timeout=5)

        def answer(i):
            gate.wait()
            if i:
                return self.start(b, 27, contest=1, buy=1)
            return actions.start_test(self.path, request(b), "Spark", {"buy": 1}, contest=1,
                                      shown=invitation, clock=lambda: 101, dice=dice(27))

        with ThreadPoolExecutor(2) as workers:
            done, late = sorted(workers.map(answer, range(2)), key=lambda out: out.status)
            assert late.why == "already_answered" and late.current == self.state(contest).result
            assert balance(self.tx, b.character) == (3, 2, 0)
            second = r.About("test", done.tests[0])
            pairs = [(a, first), (b, second)]
            options = [self.offers(who, test)["add_now"] for who, test in pairs]

            def change(i):
                gate.wait()
                return self.press(*pairs[i], options[i])

            done, late = sorted(workers.map(change, range(2)), key=lambda out: out.status)
            assert done.status == "done" and late.why == "out_of_date"
        assert self.tx.execute("SELECT count(*) FROM events WHERE pays IS NOT NULL").fetchone()[0] == 2

    def test_rollback(self):
        def crash(count, sides):
            raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            actions.start_test(self.path, request(self.a), "Spark", {"buy": 2}, dice=crash)
        assert balance(self.tx, 1) == (3, 3, 0)
        assert not self.tx.execute("SELECT 1 FROM tests").fetchall()
        assert not self.tx.execute("SELECT 1 FROM events WHERE pays IS NOT NULL").fetchall()
        test = self.roll(self.a, 26, buy=2)
        row = self.tx.execute("SELECT price,paid_by FROM test_versions").fetchone()
        assert json.loads(row[0]) == [{"fate_now": -1}]*2 and len(json.loads(row[1])) == 2
        assert self.state(test).result.detail.target == 48

    def test_consequences(self):
        t = self.roll(self.a, 51, contest="open")
        b = self.create(B, 44)
        u = self.roll(b, 26, contest=1)
        refs = (r.Version("test", t.id, 1), r.Version("test", u.id, 1))

        def log(causes=(), undo=None):
            def writer(call):
                call.journal.event("sample", call.character, causes=causes, reverts=undo)
                return r.Outcome("done")
            return actions.run(self.path, request(self.a), writer).events[0]

        one, two = log(refs), log(refs[:1])
        assert not self.offers(self.a, t) and not self.offers(b, u)
        log(undo=one)
        assert self.offers(b, u) and not self.offers(self.a, t)
        log(undo=two)
        assert self.offers(self.a, t)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
