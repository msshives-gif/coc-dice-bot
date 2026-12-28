"""Out-of-date screens. One revision number per investigator (docs/PULP.md "Out-of-date screens").

Every write to one investigator's own rows adds one to ``investigators.rev`` through one function
(cocbot.characters.collection.touch), as the first write of its transaction; a screen sends the number it was
drawn from (``expect_rev``) and nothing is written when the number has moved on.

"""
import re
import sqlite3
import unittest

from engine.rolling import dice
from cocbot.characters.service import InvestigatorService
from engine.errors import StaleScreen
from cocbot.occupations.service import CreationService
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService
from tests.helpers import fresh_db

ALICE = "1001"
GUILD, LOUNGE = 42, 5999
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}

class _Image:
    """A database as it stood, kept as its bytes (``Connection.serialize``) and compared by its dump.

    A dump is read from those bytes, so two equal byte strings have the same dump: equality is answered by the
    bytes when they are equal, and otherwise by the two dumps, made then and compared exactly as before. The
    verdict is the dump's in every case; only the dumps of a database that did not change are skipped. Its repr
    is the dump, so a failure shows what it showed before."""

    def __init__(self, data):
        self.data = data

    def dump(self):
        conn = sqlite3.connect(":memory:")
        try:
            conn.deserialize(self.data)
            return list(conn.iterdump())
        finally:
            conn.close()

    def __eq__(self, other):
        if not isinstance(other, _Image):
            return NotImplemented
        return self.data == other.data or self.dump() == other.dump()

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = None

    def __repr__(self):
        return repr(self.dump())


def dump(conn):
    """The database as this connection reads it (what ``list(conn.iterdump())`` read), as an _Image."""
    return _Image(conn.serialize())


def rev(conn, inv_id):
    row = conn.execute("SELECT rev FROM investigators WHERE investigator_id = ?", (inv_id,)).fetchone()
    return None if row is None else row[0]


class Fixtures:
    """Heroes in the states each writer accepts, on one in-memory database."""

    def setUp(self):
        self.fresh()

    def fresh(self):
        """A new database (each writer's case gets its own: no limit on heroes, nothing shared)."""
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv = InvestigatorService(self.conn)
        self.occ = CreationService(self.conn)
        self.pulp = PulpService(self.conn)
        self.rolls = RollService(self.conn)
        self.n = 0

    def _name(self):
        self.n += 1
        return f"Hero {self.n}"

    def draft(self, chars=True, occupation=None, ruleset="coc7e"):
        i = self.inv.create(ALICE, self._name(), ruleset)
        if chars:
            self.inv.set_characteristics(ALICE, i.id, FULL)
        if occupation:
            self.occ.set_occupation(ALICE, i.id, occupation)
        return i.id

    def pulp_draft(self, occupation=None, core_value=True):
        i = self.inv.create(ALICE, self._name(), "pulp")
        self.pulp.set_archetype(ALICE, i.id, "adventurer", "DEX")
        self.inv.set_characteristics(ALICE, i.id, dict(FULL, DEX=80) if core_value else {"STR": 60})
        if occupation:
            self.occ.set_occupation(ALICE, i.id, occupation)
        return i.id

    def finished_pulp(self, talents=(), hp=None):
        i = self.inv.create(ALICE, self._name(), "pulp")
        self.inv.set_characteristics(ALICE, i.id, FULL)
        if talents:
            self.pulp.set_creation_talents(ALICE, i.id, list(talents), allowed=len(talents))
        self.inv.finalize(ALICE, i.id)
        if hp is not None:
            self.inv.set_resources(ALICE, i.id, hp=hp, luck=50)
        self.inv.select(ALICE, i.id, everywhere=True)
        return i.id

    def archived(self):
        i = self.draft()
        self.inv.archive(ALICE, i)
        return i

    def rolled(self):
        i = self.draft(chars=False)
        self.inv.roll_characteristics(ALICE, i)
        return i

    def manual_on_occupation_draft(self):
        i = self.draft(occupation="antiquarian")
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                          "VALUES (?, 'appraise', '', 40, 'manual')", (i,))
        self.conn.commit()
        return i

    def member(self, joined=True, invited=True):
        """A finished hero and a campaign: joined (invited, then joined), or with a request waiting."""
        from cocbot.campaigns.service import CampaignService
        i = self.draft()
        self.inv.finalize(ALICE, i)
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Night", channel_id=5001, guild_id=GUILD).id
        self.camps.set_rules("100", self.cid, ruleset="coc7e")
        if invited:
            self.camps.invite("100", self.cid, ALICE)
        if joined or not invited:
            self.camps.join(ALICE, self.cid, i)
        return i

    def creation_draft(self):
        """a draft and a campaign linked in this server that it may be made for."""
        from cocbot.campaigns.service import CampaignService
        i = self.draft()
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Night", channel_id=5001, guild_id=GUILD).id
        return i

    def failed_roll(self):
        from cocbot.campaigns.checks import plan_check
        from tests.helpers import SeqRandom
        i = self.draft()
        self.inv.finalize(ALICE, i)
        self.inv.select(ALICE, i, GUILD)
        dice.set_rng(SeqRandom([0, 3]))                     # 30 against Spot Hidden 25: a failure Luck can buy
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "Spot Hidden")
        roll = self.rolls.roll_check(plan, ALICE, guild_id=GUILD, channel_id=LOUNGE)
        return i, roll.id



class StaleScreensServiceTests(Fixtures, unittest.TestCase):
    """A service function's positional parameters keep their order and meaning; a revision goes by keyword.
    Drivers for the listed helpers no other recorded test reaches (the Mythos Knowledge paths)."""

    def pulp_campaign_member(self):
        from cocbot.campaigns.service import CampaignService
        i = self.finished_pulp()
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Masks", channel_id=5001, guild_id=GUILD).id
        self.camps.set_rules("100", self.cid, ruleset="pulp")
        self.camps.invite("100", self.cid, ALICE)
        self.camps.join(ALICE, self.cid, i)
        return i

    def test_gpt_minor_3_add_talent_takes_the_channel_where_it_did(self):
        """The sixth argument is the channel."""
        import inspect
        i = self.pulp_campaign_member()
        self.pulp.add_talent(ALICE, i, "Mythos Knowledge", "pulp", "award", 5001)
        self.assertIn("mythos_knowledge", self.inv.get(ALICE, i).talents)
        params = inspect.signature(PulpService.add_talent).parameters
        self.assertEqual(params["expect_rev"].kind, inspect.Parameter.KEYWORD_ONLY)


    def test_mythos_knowledge_at_creation_over_a_hand_entered_base_value(self):
        """PulpService._clear_base_values: a hand-entered Cthulhu Mythos equal to its base goes, so the starting
        value can be written; one revision."""
        i = self.pulp_draft()
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, "
                          "source) VALUES (?, 'cthulhu_mythos', '', 0, 'manual')", (i,))
        self.conn.commit()
        before = rev(self.conn, i)
        self.pulp.set_creation_talents(ALICE, i, ["mythos_knowledge"], allowed=1, expect_rev=before)
        self.assertEqual(rev(self.conn, i), before + 1)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM investigator_skills WHERE investigator_id = ? AND "
                                            "skill_key = 'cthulhu_mythos' AND source = 'manual'", (i,)).fetchone())

    def test_mythos_knowledge_awarded_raises_the_skill(self):
        """PulpService._apply_start: awarded to a finished hero, Cthulhu Mythos rises to its starting value."""
        i = self.finished_pulp()
        before = rev(self.conn, i)
        change = self.pulp.add_talent(ALICE, i, "mythos_knowledge", "pulp", "award", expect_rev=before)
        self.assertEqual(rev(self.conn, i), before + 1)
        self.assertTrue(change.skill_changes)
        with self.assertRaises(StaleScreen):
            self.pulp.remove_talent(ALICE, i, "mythos_knowledge", before)


# --- screens: every writing entry point ---------------------------------------------------------------------

try:
    from tests import test_specializations as spec_tests
    from tests.fakes import HAVE_DISCORD, as_discord, fake_interaction, visible_reply, on_private_button, set_input
    OWNER = spec_tests.ALICE                           # the screens' player (a Discord user id)
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

STALE_EN = ("⚠️ This screen was out of date: the investigator was changed from another panel or command after it "
            "was drawn. Nothing was saved. This is the screen as it is now; check it and try again.")
PULP_OCC = "pulp_archaeologist"


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ScreenTests(spec_tests.ScreenTests):
    """Runs only the tests defined here, not the base class's own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot.sheet import editor as views
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        self.V = views
        self.conns = []
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))

    # --- helpers ---
    def c(self):
        from engine.storage.connection import connect
        conn = connect(self.db)
        self.conns.append(conn)
        return conn

    def tearDown(self):
        for conn in self.conns:                   # before the base removes the database file
            conn.close()
        super().tearDown()

    def svc(self):
        return InvestigatorService(self.c())

    # get, rev and dump read through one connection kept for the test (made by c(), as before), not a new
    # connection per read. Outside a transaction each read sees what is committed at that moment, as a new
    # connection would (SQLite checks the file for changes at the start of every read); none of them writes, so it
    # never holds a transaction. It is dropped when the test puts the database file back (probe_edits), since a
    # file put back can carry a change counter it has seen before.
    def reader(self):
        if getattr(self, "_reader", None) is None:
            self._reader = self.c()
        return self._reader

    def drop_reader(self):
        if getattr(self, "_reader", None) is not None:
            self._reader.close()
            self._reader = None

    def get(self, a):
        return InvestigatorService(self.reader()).get(OWNER, a)

    def rev(self, a):
        return rev(self.reader(), a)

    def dump(self):
        return dump(self.reader())

    def editor(self, a):
        return self.build(lambda: self.V.render_panel(self.ctx(), a)[1])

    def form(self, make, inputs=None, **fields):
        """A form opened now (prefilled from the investigator as its button reads it); returns its submit."""
        a = self.current
        modal = self.build(lambda: make(self.get(a)))
        for name, value in fields.items():
            set_input(getattr(modal, name), value)
        for key, value in (inputs or {}).items():
            set_input(modal.inputs[key], value)
        return modal.on_submit


    def homebrew(self, a):
        from apps.discord_bot.creation.occupation_views import HomebrewModal
        view = self.step(a, "occupation")[1]
        modal = self.build(lambda: HomebrewModal(view))
        set_input(modal.name_input, "Glassblower")
        set_input(modal.credit_input, "10-40")
        set_input(modal.formula_input, "EDU*4")
        return modal.on_submit

    def homebrews(self, name):
        return self.c().execute("SELECT COUNT(*) FROM occupations WHERE source = 'homebrew' AND name_en = ?",
                                (name,)).fetchone()[0]


    def options(self, a):
        from apps.discord_bot.creation.pulp_options import render_options
        return self.build(lambda: render_options(self.ctx(), a))[1]

    def ruleset(self, a):
        from apps.discord_bot.creation.pulp_options import render_ruleset
        return self.build(lambda: render_ruleset(self.ctx(), a))[1]


    def fixture(self, kind):
        from cocbot.pulp.service import PulpService
        conn = self.c()
        inv, occ, pulp = InvestigatorService(conn), CreationService(conn), PulpService(conn)
        if kind == "plain":
            return self.hero(occupation=None)
        if kind == "campaigns":          # a draft, and a campaign of this server it may be made for
            from cocbot.campaigns.service import CampaignService
            CampaignService(conn).create("900", "Night", channel_id=7001, guild_id=spec_tests.GUILD)
            return self.hero(occupation=None)
        if kind == "archived":
            a = self.hero(occupation=None)
            inv.archive(OWNER, a)
            return a
        if kind == "rolled":
            a = inv.create(OWNER, "Ada", "coc7e").id
            inv.roll_characteristics(OWNER, a)
            return a
        if kind in ("antiquarian", "artist"):
            return self.hero(occupation=kind)
        if kind == "progress":
            a = self.hero(occupation="antiquarian")
            occ.set_slot_picks(OWNER, a, 1, ["acting"])
            return a
        if kind == "interest":
            a = self.hero(occupation="antiquarian")
            occ.allocate_batch(OWNER, a, {"listen": (None, 10)})
            return a
        if kind == "manual":
            a = self.hero(occupation="antiquarian")
            conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                         "VALUES (?, 'appraise', '', 40, 'manual')", (a,))
            conn.commit()
            return a
        if kind == "finishable":
            from cocbot.occupations.choices import choice_slots
            from cocbot import specializations as specs
            from cocbot.occupations.rules import choice_count
            a = self.hero(occupation="accountant")
            o = occ.occupation_of(inv.get(OWNER, a))
            for i in choice_slots(o):
                opts = [k for k in occ.pick_options(inv.get(OWNER, a), i, 0) if not specs.is_family(k)]
                occ.set_slot_picks(OWNER, a, i, opts[:choice_count(o.slots[i])])
            occ.allocate(OWNER, a, "credit_rating", occupation_points=40)
            return a
        if kind == "pulp_bare":
            return self.hero("pulp", occupation=None)
        if kind == "pulp":
            return self.hero("pulp", occupation=None, archetype="adventurer")
        if kind == "pulp_unrolled":
            a = inv.create(OWNER, "Ada", "pulp").id
            pulp.set_archetype(OWNER, a, "adventurer", "DEX")
            return a
        if kind == "pulp_occupation":
            return self.hero("pulp", occupation=PULP_OCC, archetype="adventurer")
        raise KeyError(kind)

    def elsewhere(self, a):
        """Another panel or command writes the investigator after the screen was drawn."""
        svc = self.svc()
        if svc.get(OWNER, a).is_archived:
            svc.restore(OWNER, a)
            svc.archive(OWNER, a)
        else:
            svc.update_bio(OWNER, a, notes="written from another panel")


    def open(self, name, a):
        self.current = a
        got = SCREENS[name][1](self, a)
        return (got[0], got[1:]) if isinstance(got, tuple) else (got, ())

    def use(self, callback, args):
        it = fake_interaction(OWNER)
        self.arun(as_discord(callback, it, *args))
        return visible_reply(it)


    def test_redelivered_selection_reports_current_choice_without_writing(self):
        svc = self.svc()
        a, b = (svc.create(OWNER, name).id for name in ("A", "B"))

        def press(key, iid, button=None):
            it = fake_interaction(OWNER)
            it.id = key
            self.arun(button(it) if button else self.cog.select.callback(self.cog, it, str(iid)))
            _, args, kw = it.response.calls[0]
            return args[0] if args else kw["content"]

        for key, editor in ((123, False), (223, True)):
            button = self.editor(b).select_button.callback if editor else None
            self.assertEqual(press(key, b, button), "Server choice **B**. `/check` → **B**")
            press(key + 1, a)
            before = self.dump()
            self.assertEqual(press(key, b, button), "Server choice **A**. `/check` → **A**")
            self.assertEqual(self.dump(), before)
            svc.clear_selection(OWNER, spec_tests.GUILD)
            before = self.dump()
            self.assertEqual(press(key, b, button), "No server choice to clear. `/check` uses base values here.")
            self.assertEqual(self.dump(), before)

    def test_bio_conflict_when_unicode_lowercase_and_sqlite_disagree(self):
        svc = self.svc()
        self.current = svc.create(OWNER, "Ä").id
        svc.create(OWNER, "ä")
        submit = self.form(lambda inv: self.V.modal(self.ctx(), inv, "bio"), name_input="ä")
        self.assertEqual(self.use(submit, ())[1][0], "⚠️ Rejected by the database: UNIQUE constraint failed: "
                                                     "investigators.owner_user_id, investigators.name")

    def test_commands_typed_fresh_proceed_after_a_change_elsewhere(self):
        a = self.hero(occupation=None)
        svc = self.svc()
        svc.finalize(OWNER, a)
        for name, run in (
                ("/character select", lambda it: self.cog.select.callback(self.cog, it, str(a))),
                ("/character skill", lambda it: self.cog.skill.callback(self.cog, it, "Spot Hidden", 60, str(a))),
                ("/character unselect", lambda it: self.cog.unselect.callback(self.cog, it)),
                ("/character archive", lambda it: self.cog.archive.callback(self.cog, it, str(a))),
                ("/character restore", lambda it: self.cog.restore.callback(self.cog, it, str(a)))):
            with self.subTest(command=name):
                self.elsewhere(a)
                before = self.rev(a)
                it = fake_interaction(OWNER)
                self.arun(run(it))
                self.assertEqual(self.rev(a), before + 1, it.response.calls)

    # --- the four reproductions -------------------------------------------------------------------------
    def interest_named(self, a, family, text, points, lang="en"):
        _, view = self.step(a, "allocation", lang=lang, picking=True, query=family.split("_")[0])
        _, _, kw = self.click(view.picker_selected, family)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, text)
        set_input(modal.points_input, points)
        return self.click(modal.on_submit)[2]

    def modal_submit(self, opener, value):
        _, (modal,), _ = self.click(opener)
        set_input(modal.points_input, value)
        return self.click(modal.on_submit)[2]

    def test_finish_confirmation_after_a_ruleset_switch_elsewhere_finishes_nothing(self):
        """Review's finish confirmation in one panel, a ruleset switch and new
        characteristics in another; the confirmation used to finish an unchecked sheet that could not be reopened."""
        from apps.discord_bot.creation.pulp_options import render_ruleset
        a = self.fixture("finishable")
        _, review = self.step(a, "review")
        _, _, kw = self.click(review._finish)
        confirm = kw["view"]
        self.assertIn("lose", confirm.finish_btn.label)
        panel_b = self.build(lambda: render_ruleset(self.ctx(), a))[1]
        self.click(panel_b._confirm)                                       # switched in panel B
        self.svc().set_characteristics(OWNER, a, dict(spec_tests.FULL, DEX=80))
        kind, _, kw = self.click(confirm._finish)
        self.assertEqual(kw["content"], STALE_EN)
        inv = self.get(a)
        self.assertEqual((inv.status, inv.creation_validated), ("draft", False))
        self.step(a)                                                       # the creation steps still open

    def test_open_bio_across_play_membership_and_selection(self):
        from cocbot.campaigns import belief
        from cocbot.campaigns.checks import plan_check
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import SeqRandom

        db = self.reader()
        heroes = InvestigatorService(db)
        campaigns = CampaignService(db)
        rolls = RollService(db)
        guild = spec_tests.GUILD
        a = heroes.create(OWNER, "Ada", "pulp").id
        heroes.set_characteristics(OWNER, a, FULL)
        heroes.finalize(OWNER, a)
        heroes.set_resources(OWNER, a, hp=15)
        heroes.select(OWNER, a, guild)

        def opened(iid=a, residence="London"):
            self.current = iid
            return self.form(lambda inv: self.V.modal(self.ctx(), inv, "bio"),
                             name_input=self.get(iid).name, residence_input=residence)

        submit = opened()
        heroes.update_bio(OWNER, a, birthplace="York")
        self.stale_save(submit)
        submit = opened()
        PulpService(db).scratch(OWNER, SeqRandom([2]), guild, LOUNGE, request_id="heal")
        self.stale_save(submit)
        other = heroes.copy(OWNER, a).id
        displaced, selected = opened(), opened(other)
        heroes.select(OWNER, other, guild)
        self.stale_save(displaced)
        self.stale_save(selected)

        cid = campaigns.create("100", "Masks", channel_id=5001, guild_id=guild).id
        campaigns.set_rules("100", cid, ruleset="pulp", luck_spending=True)
        campaigns.invite("100", cid, OWNER)
        submit = opened()
        campaigns.join(OWNER, cid, a)
        self.stale_save(submit)
        for field, value in (("hp", 16), ("mp", 8), ("san", 44), ("luck", 40)):
            with self.subTest(field=field):
                submit = opened(residence=field)
                self.assertTrue(campaigns.adjust("100", cid, a, {field: value}, confirmed=True))
                self.use(submit, ())
                self.assertEqual(self.get(a).residence, field)
        dice.set_rng(SeqRandom([0, 3]))
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        plan = plan_check(db, OWNER, guild, 5001, "Spot Hidden")
        roll = rolls.roll_check(plan, OWNER, guild_id=guild, channel_id=5001)
        submit = opened()
        rolls.spend_luck(OWNER, roll.id, "regular")
        self.use(submit, ())
        self.assertEqual((self.get(a).residence, self.get(a).luck), ("London", 35))
        belief.correct(db, "100", cid, a, "no", "correction")
        submit = opened()
        belief.convert(db, OWNER, a, 5001, "en", confirmed=belief.price(db, OWNER, a, 5001))
        self.assertTrue(self.get(a).believer)
        self.stale_save(submit)
        submit = opened()
        campaigns.leave(OWNER, cid)
        self.stale_save(submit)

    def test_stale_characteristics_form_after_a_luck_spend_writes_nothing_back(self):
        from cocbot.campaigns.checks import plan_check
        from tests.helpers import SeqRandom
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        self.current = a
        submit = self.form(lambda inv: self.V.modal(self.ctx(), inv, "chars2"))
        dice.set_rng(SeqRandom([0, 3]))                     # 30 against Spot Hidden 25
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        conn = self.c()
        plan = plan_check(conn, OWNER, spec_tests.GUILD, 5999, "Spot Hidden")
        roll = RollService(conn).roll_check(plan, OWNER, guild_id=spec_tests.GUILD, channel_id=5999)
        RollService(conn).spend_luck(OWNER, roll.id, "regular")             # Luck 50 -> 45 from a /check
        self.assertEqual(self.get(a).luck, 45)
        kind, _, kw = self.use(submit, ())                                  # the form still says 50
        self.assertTrue(kw["content"].startswith(STALE_EN))
        self.assertIn("Luck", kw["content"])
        self.assertEqual(self.get(a).luck, 45)


    # --- a screen sends the revision its unsaved values came from -------------------------------
    # Each: draw in panel A, change in panel B, navigate in A, save from A. Nothing saved, the out-of-date
    # message, and a redrawn screen with B's values and nothing left over from A.

    def stale_save(self, callback, *args):
        before = self.dump()
        kind, _, kw = self.click(callback, *args)
        self.assertEqual(kw["content"].splitlines()[0], STALE_EN)
        self.assertEqual(self.dump(), before)                              # nothing saved, anywhere
        return kw

    def accountant_with_history(self):
        a = self.hero(occupation="accountant")
        _, view = self.step(a, "choices", group=0)
        _, _, kw = self.click(view.picker_navigate, "knowledge", "", 0)
        _, _, kw = self.click(kw["view"].picker_selected_many, ["history"])
        _, _, kw = self.click(kw["view"]._save)                           # one of two saved; Save disabled again
        self.assertEqual(self.picks(a), {(6, 0): "history"})
        self.assertTrue(kw["view"].save_button.disabled)
        return a, kw["view"]

    def b_saves_medicine(self, a):
        _, panel_b = self.step(a, "choices", group=0, draft=("medicine",))
        self.click(panel_b._save)
        self.assertEqual(self.picks(a), {(6, 0): "medicine"})

    def test_picker_save_without_delivery_allows_a_private_stale_redraw(self):
        import discord
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from engine.discord import replies

        # A delivered stale redraw retires the old controls, so exercise each retry separately.
        for owner, retry in ((OWNER, "tick"), (spec_tests.BOB, "navigate")):
            with self.subTest(retry=retry):
                a = self.hero(occupation="doctor", owner=owner)
                _, group = self.step(a, "choices", user=owner, group=1, category="knowledge")
                menu = group.skill_select
                menu._values = ["history", "law"]
                it = on_private_button(fake_interaction(owner), menu)
                refused = discord.HTTPException(SimpleNamespace(status=503, reason="busy"), "unavailable")
                edit = it.edit_original_response = AsyncMock(side_effect=refused)
                fallback = it.followup.send = AsyncMock(side_effect=refused)
                rev_before = self.rev(a)
                with self.assertLogs(replies.log, "WARNING"):
                    self.arun(menu.callback(it))
                edit.assert_awaited_once()
                self.assertTrue(fallback.await_args_list[0].kwargs["ephemeral"])
                self.assertIsNotNone(fallback.await_args_list[0].kwargs["view"])
                self.assertEqual(self.rev(a), rev_before + 1)
                self.assertEqual(self.picks(a), {(6, 0): "history", (6, 1): "law"})
                saved = self.dump()
                menu._values = ["law"]
                control = menu if retry == "tick" else group.all_button
                again = on_private_button(fake_interaction(owner), control)
                self.arun(control.callback(again))
                kind, _, kw = visible_reply(again)
                self.assertEqual((kind, kw.get("content")), ("edit_message", STALE_EN))
                self.assertEqual(kw["view"].draft, ("history", "law"))
                self.assertEqual(self.dump(), saved)

    def test_expired_group_form_names_only_the_naming_form(self):
        from apps.discord_bot.recovery.screen_recovery import recover
        from engine.discord import controls, step_place

        a = self.hero(occupation="doctor")
        for lang, heading, name, repeat in (
                ("en", "☑️ Skill choices", "Name of the specialization", "Repeat any unsaved choices or entries."),
                ("zh", "☑️ 技能选择", "专精名称", "未保存的选择或输入请重做。")):
            _, group = self.step(a, "choices", lang, group=1, category="knowledge")
            search = next(x for x in group.children if str(getattr(x, "emoji", "")) == "🔎")
            _, (query,), _ = self.click(search.callback)
            group.skill_select._values = ["language_foreign"]
            _, _, kw = self.click(group.skill_select.callback)
            _, (naming,), _ = self.click(kw["view"].type_button.callback)
            for modal in (query, naming):
                with self.subTest(lang=lang, title=modal.title):
                    raw = controls.bare(modal.custom_id)
                    _, at = step_place.parse(raw, unbound=True)
                    text, _ = self.build(lambda: recover(self.db, fake_interaction(OWNER), raw.split(":"),
                                                         lang, at=at, form=True))
                    self.assertIn(heading, text)
                    self.assertIn(repeat, text)
                    self.assertEqual(name in text, modal is naming)

    def test_picker_navigation_warns_on_the_first_stale_press(self):
        """Navigation with a retry after the refusal."""
        a, panel_a = self.accountant_with_history()
        self.b_saves_medicine(a)
        panel_a.category_select._values = ["physical"]
        kw = self.stale_save(panel_a.category_select.callback)
        redrawn = kw["view"]
        self.assertEqual((redrawn.saved, redrawn.draft), (("medicine",), ("medicine",)))   # B's, nothing of A's
        self.assertEqual(redrawn.rev, self.rev(a))
        _, _, kw = self.click(redrawn.picker_navigate, "physical", "", 0)
        self.click(kw["view"].picker_selected_many, ["climb"])
        self.assertEqual(self.picks(a), {(6, 0): "medicine", (6, 1): "climb"})

    def test_picker_navigation_warns_on_stale_name_page_and_search(self):
        from cocbot.specializations import ensure
        from apps.discord_bot.creation.skill_picker_views import SkillSearchModal
        a = self.hero(occupation="accountant")
        with self.conn() as conn, conn:
            for i in range(30):
                ensure(conn, "language_foreign", f"Zone {i:02}")
        _, names = self.step(a, "choices", group=0, naming="language_foreign", draft=(), before=())
        _, group = self.step(a, "choices", group=0, category="physical", draft=("climb",))
        search = self.build(lambda: SkillSearchModal(group))
        set_input(search.query_input, "Swim")
        _, group = self.step(a, "choices", group=0, category="physical", draft=("climb",))
        self.b_saves_medicine(a)
        turn = next(x for x in names.children if getattr(x, "label", "") == "Page ▶")
        for callback in (turn.callback, search.on_submit, group.skill_select.callback):
            with self.subTest(callback=callback):
                group.skill_select._values = ["swim"]
                fresh = self.stale_save(callback)["view"]
                self.assertEqual(fresh.draft, ("medicine",))
                self.assertNotIn("before_specs", fresh.drawn[1])


    def pick_two(self, view, a, b):
        view.pick._values = [a, b]
        return self.click(view.pick.callback)[2]

    def test_reproduction_b_rearrange_keeps_the_revision_of_its_arrangement(self):
        """STR 65, APP 40, CON 70, DEX 75 rolled."""
        from apps.discord_bot.creation.arrange_views import render_arrange
        from cocbot.characters.models import CHAR_COLUMNS
        from cocbot.db import repo_investigators as repo
        from cocbot.mechanics import arrangement
        a = self.fixture("rolled")
        values = dict(self.get(a).characteristics, STR=65, APP=40, CON=70, DEX=75)
        with self.conn() as conn:                                            # the rolls of the reproduction
            repo.update(conn, a, {**{CHAR_COLUMNS[k]: v for k, v in values.items()},
                                  "char_rolls": arrangement.dump("coc7e", None, values)})
            conn.commit()
        panel_a = self.build(lambda: render_arrange(self.ctx(), a))[1]
        panel_b = self.build(lambda: render_arrange(self.ctx(), a))[1]
        self.click(self.pick_two(panel_b, "STR", "APP")["view"]._save)       # B swaps STR and APP and saves
        kw = self.pick_two(panel_a, "CON", "DEX")                           # A swaps CON and DEX
        kw = self.stale_save(kw["view"]._save)
        chars = self.get(a).characteristics
        self.assertEqual([chars[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 70, 75])
        redrawn = kw["view"]
        self.assertEqual([redrawn.pending[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 70, 75])
        self.click(self.pick_two(redrawn, "CON", "DEX")["view"]._save)      # the retry
        chars = self.get(a).characteristics
        self.assertEqual([chars[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 75, 70])


    # --- the redrawn screen is the whole screen ---------------------------------------------------
    def test_the_redrawn_deletion_confirmation_names_whom_it_deletes(self):
        """archive Ada, open the deletion, elsewhere restore, rename her Grace and archive
        her again; the stale press is refused and the confirmation drawn again names Grace, with the warning."""
        a = self.fixture("archived")
        def press(request, confirm=None):
            it = fake_interaction(OWNER)
            it.client, it.channel_id, it.id = self.bot, 444, request
            if confirm:
                on_private_button(it, confirm.children[0])
            self.arun(confirm.children[0].callback(it) if confirm else self.cog.delete.callback(self.cog, it, str(a)))
            kind, args, kwargs = it.response.calls[0]
            self.assertEqual(kind, "edit_message" if confirm else "send_message")
            return kwargs["content"] if confirm else args[0], kwargs.get("view")

        _, confirm = press(121)
        svc = self.svc()
        svc.restore(OWNER, a)
        svc.update_bio(OWNER, a, name="Grace")
        svc.archive(OWNER, a)
        warning, revised = press(122, confirm)
        self.assertIn(f"**Grace** (investigator #{a})", warning)
        self.assertIn("cannot be undone", warning)
        self.assertIsNotNone(self.rev(a))
        press(123, revised)
        self.assertIsNone(self.rev(a))

    # --- /character skill clears; its number refusals name the skill in the viewer's language --------
    def test_repeating_a_skill_value_keeps_an_open_form_valid(self):
        self.current = a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        before = self.svc().set_skill(OWNER, a, "Spot Hidden", 60)
        submit = self.form(lambda inv: self.V.modal(self.ctx(), inv, "skill"), skill_input="Spot Hidden", value_input="65")
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "Spot Hidden", 60, str(a)))
        self.assertIn("Nothing changed", it.response.calls[0][1][0])
        self.assertFalse(it.followup.calls)
        self.assertEqual(self.rev(a), before.rev)
        self.use(submit, ())
        self.assertEqual(self.get(a).skills["spot_hidden"], 65)

    def test_the_skill_command_value_is_optional_and_leaving_it_out_clears(self):
        """the command as Discord sees it, then a call without the value."""
        param = next(p for p in self.cog.skill.parameters if p.name == "value")
        self.assertFalse(param.required)
        self.assertEqual((param.min_value, param.max_value), (0, 200))
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "Language (French)", 40, str(a)))
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "language (FRENCH)", investigator=str(a)))   # value left out
        text = it.followup.calls[0][0][0]
        self.assertIn("Language (French)", text)
        self.assertIn("40 → —", text)
        self.assertNotIn("None", text)
        self.assertNotIn("language_foreign__french", self.get(a).skills)


    # --- a cancelled homebrew occupation leaves nothing ---------------------------------------------
    def test_a_cancelled_homebrew_occupation_leaves_nothing(self):
        """asked three times and cancelled each time; then confirmed once."""
        a = self.fixture("progress")
        for _ in range(3):
            kw = self.use(self.homebrew(a), ())[2]
            self.assertEqual(kw["view"].pending, ("homebrew", "Glassblower", "10-40", "EDU*4"))
            self.click(kw["view"]._back)                                      # Back to the list
        self.assertEqual(self.homebrews("Glassblower"), 0)
        self.assertEqual(self.picks(a)[(1, 0)], "acting")
        kw = self.use(self.homebrew(a), ())[2]
        self.click(kw["view"].take)
        self.assertEqual(self.homebrews("Glassblower"), 1)
        self.assertEqual(self.get(a).occupation, "Glassblower")


    def test_a_sheet_drawn_before_joining_a_campaign_is_out_of_date_after(self):
        """the sheet's buttons depend on campaign membership."""
        from cocbot.campaigns.service import CampaignService
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        channel = 5001
        from apps.discord_bot.posts.panels import Ctx
        ctx = Ctx(self.db, OWNER, spec_tests.GUILD, "en", channel)
        _, editor = self.build(lambda: self.V.render_panel(ctx, a))
        resources = self.build(lambda: self.V.modal(ctx, self.get(a), "resources")).on_submit
        self.assertFalse(editor.resources_button.disabled)
        with self.conn() as conn:
            camps = CampaignService(conn)
            cid = camps.create("100", "Night", channel_id=channel, guild_id=spec_tests.GUILD).id
            camps.set_rules("100", cid, ruleset="coc7e")
            camps.invite("100", cid, OWNER)
            camps.join(OWNER, cid, a)
        kind, _, reply = self.use(resources, ())
        self.assertIn("Night", reply["content"])
        self.assertIn("/adjust", reply["content"])
        kw = self.stale_save(editor.select_button.callback)
        self.assertTrue(kw["view"].resources_button.disabled)                  # the campaign sheet, as it is now

    def test_edit_again_after_add_skill_and_back_keeps_the_name(self):
        """Survival (Raft) with zero points, Add skill, Back, Edit again, 12."""
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "0")
        _, _, kw = self.click(kw["view"]._add)
        _, _, kw = self.click(kw["view"]._back)
        again = kw["view"].previous_button
        self.assertIn("Survival (Raft)", again.label)
        _, (modal,), _ = self.click(again.callback)
        self.assertIn("Survival (Raft)", modal.title)
        set_input(modal.points_input, "12")
        kw = self.click(modal.on_submit)[2]
        self.assertNotIn("Unknown skill", kw["content"])
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 12))


    def test_back_from_naming_abandons_the_whole_tick(self):
        """Doctor, the two-skill group, tick Language and Lore, name Arabic, Back."""
        from apps.discord_bot.creation.choices_views import ChoicesStepView
        a = self.hero(occupation="doctor")
        _, view = self.step(a, "choices", group=1, category="knowledge")
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        _, _, kw = self.click(kw["view"]._back)
        back = kw["view"]
        self.assertIsInstance(back, ChoicesStepView)
        self.assertEqual(back.draft, ())                                   # nothing from that tick
        self.assertTrue(back.save_button.disabled)                         # and no Save for half of it
        self.assertNotIn("Arabic", kw["embed"].description)
        self.assertEqual({k for (s, _), k in self.picks(a).items() if s == 6}, set())

    def test_skill_refusals_name_the_skill_in_the_viewers_language(self):
        """`/character skill` and the sheet's Skill form, typed in the other language."""
        from engine.text.preferences import set_language
        a = self.hero()
        with self.conn() as conn:
            CreationService(conn).allocate_batch(OWNER, a, {"language_foreign__french": (None, 5)},
                                                 pending=[("language_foreign__french", "language_foreign", "french")])
        self.current = a
        for lang, typed, name, other in (("en", "外语 (french)", "Language (french)", "外语"),
                                         ("zh", "Language (french)", "外语 (french)", "Language")):
            with self.subTest(lang=lang):
                with self.conn() as conn:
                    set_language(conn, OWNER, lang)
                it = fake_interaction(OWNER)
                it.locale = None
                self.arun(self.cog.skill.callback(self.cog, it, typed, 45, str(a)))
                text = it.response.calls[0][1][0]
                self.assertIn(name, text)
                self.assertNotIn(other, text)
                submit = self.form(lambda inv: self.V.modal(self.ctx(lang), inv, "skill"), skill_input=typed,
                                   value_input="45")
                kind, args_, kw = self.use(submit, ())
                body = args_[0] if args_ else kw["content"]
                self.assertIn(name, body)
                self.assertNotIn(other, body)

    def test_skill_receipt_names_a_removed_specialization_as_stored(self):
        """a blank value removing a specialization's last value; the receipt names it."""
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "Language (French)", 40, str(a)))
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "language (FRENCH)", None, str(a)))
        text = it.followup.calls[0][0][0]
        self.assertIn("Language (French)", text)
        with self.conn() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'language_foreign__french'").fetchone())

    def test_homebrew_form_asks_before_clearing_picks(self):
        from apps.discord_bot.creation.occupation_views import OccupationCardView
        a = self.fixture("progress")
        before = self.get(a).occupation_id
        submit = self.homebrew(a)
        _, _, kw = self.use(submit, ())
        view = kw["view"]
        self.assertIsInstance(view, OccupationCardView)                    # its card, saying what goes back
        self.assertIsNotNone(view.pending)
        self.assertIn("Glassblower", kw["embed"].description)
        self.assertIn("Take Glassblower and", view.take_button.label)
        self.assertEqual(self.get(a).occupation_id, before)
        self.assertEqual(self.picks(a)[(1, 0)], "acting")
        self.assertEqual(self.homebrews("Glassblower"), 0)                 # nothing made before Confirm
        self.click(view.take)
        self.assertEqual(self.get(a).occupation, "Glassblower")
        self.assertEqual(self.homebrews("Glassblower"), 1)
        self.assertEqual(self.picks(a), {})

    def test_homebrew_form_without_progress_shows_its_card_first(self):
        """A custom occupation shows its card like any other, also with nothing to return."""
        a = self.hero(occupation="antiquarian")
        _, _, kw = self.use(self.homebrew(a), ())
        self.assertIsNotNone(kw["view"].pending)
        self.assertEqual(self.homebrews("Glassblower"), 0)
        kw = self.click(kw["view"].take)[2]
        self.assertIn("Glassblower", kw["content"])
        self.assertEqual(self.get(a).occupation, "Glassblower")

    # an "Edit ... again" button (or any edit on the interest screen) is offered only when pressing it can save.

    def offered_edits(self, view):
        """The edits the interest screen offers: Edit (a skill selected) and Edit ... again."""
        out = [] if view.edit_button.disabled else [view.edit_button]
        again = getattr(view, "previous_button", None)
        return out + ([again] if again is not None and again in view.children else [])

    def probe_edits(self, view, a):
        """Press every edit the screen offers, enter 12, and put the database back as it was: each either saves
        or is answered as out of date, never as an unknown skill; the button and the form name the skill by its
        display name, never its key."""
        from apps.discord_bot.creation.allocation_views import InterestScreenView
        from cocbot.occupations.point_batches import MODE_SET
        self.assertIsInstance(view, InterestScreenView)
        for button in self.offered_edits(view):
            with self.subTest(button=button.label):
                snap, src = sqlite3.connect(":memory:"), sqlite3.connect(self.db)
                src.backup(snap)
                src.close()
                try:
                    _, (modal,), _ = self.click(button.callback)
                    # The skill expected is the one the BUTTON names to the player, looked up in storage by that
                    # name; it is not taken from the form the press returned (a press that opened another
                    # skill's form must fail here). The plain Edit button names no skill: the form's title does.
                    named = re.match(r"^Edit (.+) again$", button.label)
                    shown = named.group(1) if named else modal.title.rsplit(" = ", 1)[0]
                    self.assertTrue(modal.title.startswith(shown + " = "), (button.label, modal.title))
                    self.assertNotIn("__", button.label)
                    self.assertNotIn("__", modal.title)
                    before_all, before = self.points(a)[0], self.dump()
                    set_input(modal.points_input, "12")
                    _, args_, kw = self.click(modal.on_submit)
                    text = str(kw.get("content") or "") + (args_[0] if args_ and isinstance(args_[0], str) else "")
                    self.assertNotIn("Unknown skill", text)
                    if kw.get("content") == STALE_EN:
                        self.assertEqual(self.dump(), before)
                    else:
                        key = self.key_named(shown)                # after the save: a carried name is defined now
                        self.assertIsNotNone(key, "no skill named %r in storage after the save" % shown)
                        want = 12 if view.mode == MODE_SET else before_all.get(key, (0, 0))[1] + 12
                        after_all = self.points(a)[0]
                        self.assertEqual(after_all.get(key, (0, 0))[1], want, text)
                        changed = {k for k in set(before_all) | set(after_all)
                                   if before_all.get(k, (0, 0)) != after_all.get(k, (0, 0))}
                        self.assertLessEqual(changed, {key}, "the save changed another skill's points")
                finally:
                    self.drop_reader()             # the file is put back; the next read opens it afresh
                    dst = sqlite3.connect(self.db)
                    snap.backup(dst)
                    dst.close()
                    snap.close()

    def key_named(self, shown):
        """The key of the skill whose English name is `shown`, read straight from storage."""
        conn = sqlite3.connect(self.db)
        try:
            row = conn.execute("SELECT d.key FROM skill_defs d JOIN skill_def_i18n n ON n.skill_id = d.skill_id "
                               "WHERE n.lang = 'en' AND n.name = ?", (shown,)).fetchone()
        finally:
            conn.close()
        return row[0] if row else None

    def no_edit_again(self, view):
        again = getattr(view, "previous_button", None)
        self.assertFalse(again is not None and again in view.children, "an Edit ... again that cannot save")

    def test_gpt_minor_1_zero_points_add_skill_back_after_a_change_elsewhere(self):
        """Retry after a refusal."""
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "0")                 # Survival (Raft), zero points
        self.probe_edits(kw["view"], a)
        self.svc().update_bio(OWNER, a, notes="panel B")                      # B edits the biography
        _, _, kw = self.click(kw["view"]._add)
        _, _, kw = self.click(kw["view"]._back)
        screen = kw["view"]
        self.probe_edits(screen, a)
        _, (modal,), _ = self.click(screen.previous_button.callback)          # Edit Survival (Raft) again: 12
        set_input(modal.points_input, "12")
        kw = self.stale_save(modal.on_submit)
        self.no_edit_again(kw["view"])                                        # the key was not kept
        self.assertIsNone(kw["view"].last)
        self.probe_edits(kw["view"], a)
        self.assertEqual(self.points(a)[0], {})


    # a screen drawn again from an out-of-date sheet editor shows what the current sheet allows.
    def z5_joined_after_the_editor(self, ruleset="coc7e"):
        from cocbot.campaigns.service import CampaignService
        a = self.fixture("pulp") if ruleset == "pulp" else self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        channel = 5001
        from apps.discord_bot.posts.panels import Ctx
        ctx = Ctx(self.db, OWNER, spec_tests.GUILD, "en", channel)
        _, editor = self.build(lambda: self.V.render_panel(ctx, a))
        self.assertFalse(editor.resources_button.disabled)
        with self.conn() as conn:
            camps = CampaignService(conn)
            cid = camps.create("100", "Night", channel_id=channel, guild_id=spec_tests.GUILD).id
            camps.set_rules("100", cid, ruleset=ruleset)
            camps.invite("100", cid, OWNER)
            camps.join(OWNER, cid, a)
        return a, editor

    def test_resources_on_the_editor_drawn_before_joining(self):
        """open the editor, join the campaign, press HP·MP·SAN on the old editor."""
        a, editor = self.z5_joined_after_the_editor()
        luck = self.get(a).luck
        kind, args_, kw = self.click(editor.resources_button.callback)
        self.assertEqual((kind, kw.get("content")), ("edit_message", STALE_EN))   # no form: the sheet as it is now
        self.assertTrue(kw["view"].resources_button.disabled)
        self.assertEqual(self.get(a).luck, luck)


# The base class's own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(ScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
