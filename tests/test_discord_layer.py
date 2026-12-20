"""Discord-layer integration tests with mocked interactions.

These exercise the real slash-command callbacks, modals and views against a
real (temporary) database, replacing only the Discord network objects.
They are skipped automatically if discord.py is not installed.
"""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace

try:
    import discord  # noqa: F401
    HAVE_DISCORD = True
except ImportError:  # pragma: no cover
    HAVE_DISCORD = False

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001


class FakeResponse:
    def __init__(self):
        self.calls = []
        self._done = False

    def is_done(self):
        return self._done

    async def _record(self, kind, *args, **kwargs):
        assert not self._done, "interaction responded to twice"
        self._done = True
        self.calls.append((kind, args, kwargs))

    async def send_message(self, *a, **k):
        await self._record("send_message", *a, **k)

    async def send_modal(self, modal):
        await self._record("send_modal", modal)

    async def edit_message(self, *a, **k):
        await self._record("edit_message", *a, **k)

    async def defer(self, *a, **k):
        await self._record("defer", *a, **k)


class FakeFollowup:
    def __init__(self):
        self.calls = []

    async def send(self, *a, **k):
        self.calls.append((a, k))


def fake_interaction(user_id, guild_id=GUILD, name="Player"):
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id, display_name=name),
        guild_id=guild_id,
        response=FakeResponse(),
        followup=FakeFollowup(),
    )


async def as_discord(callback, interaction, *args):
    """Run a component's or form's callback as discord.py does for a stale screen: StaleScreen raised by the
    callback goes to the on_error of the view or form it belongs to (discord.ui.View._scheduled_task and
    Modal._scheduled_task send every exception there; the shared out-of-date handler is reached that way).
    Any other exception still reaches the test, as before."""
    from cocbot.characters.service import StaleScreen
    try:
        await callback(interaction, *args)
    except StaleScreen as e:
        owner = getattr(callback, "__self__", None) or getattr(callback, "parent", None)   # parent: a @button
        if isinstance(owner, discord.ui.Modal):
            await owner.on_error(interaction, e)
        elif isinstance(owner, discord.ui.View):
            await owner.on_error(interaction, e, None)
        else:
            raise


def set_input(text_input, value):
    # TextInput.value is read-only in discord.py; tests set the backing field.
    text_input._value = value


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordLayerTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.main import CocBot, register_commands
        from apps.discord_bot.characters_cog import CharacterCog
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn

        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        from tests.helpers import fresh_db
        fresh_db(self.db).close()          # a copy of the suite's one bootstrapped database, not a rebuild
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass  # never logged in; nothing to close
        self.loop.close()
        self.tmp.cleanup()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        """discord.ui views/modals need a running event loop at construction."""
        async def _make():
            return factory()
        return self.arun(_make())

    def sub(self, name):
        return self.cog.app_command.get_command(name)

    def create(self, user, name, guild=GUILD):
        from apps.discord_bot.views import BioModal
        it = fake_interaction(user, guild)
        self.arun(self.sub("create").callback(self.cog, it))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, BioModal)
        set_input(modal.name_input, name)
        for ti in (modal.occupation_input, modal.age_input, modal.residence_input, modal.birthplace_input):
            set_input(ti, "")
        submit = fake_interaction(user, guild)
        self.arun(modal.on_submit(submit))
        kind, _, kwargs = submit.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(kwargs["ephemeral"])
        return kwargs["view"]  # EditorView

    def check(self, user, text, bp=0, guild=GUILD):
        it = fake_interaction(user, guild)
        cmd = self.bot.tree.get_command("check")
        self.arun(cmd.callback(it, text, bp))
        return it.response.calls[0]

    def test_create_edit_and_check_flow(self):
        from apps.discord_bot.views import CharacteristicsModal, SkillModal

        panel = self.create(ALICE, "Ada")
        # first investigator auto-selected here
        # fill characteristics through the modal
        modal = self.build(lambda: CharacteristicsModal(panel.ctx, panel.inv, ("STR", "CON", "SIZ", "DEX", "APP")))
        for k, v in zip(("STR", "CON", "SIZ", "DEX", "APP"), ("60", "55", "65", "70", "50")):
            set_input(modal.inputs[k], v)
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        self.assertEqual(it.response.calls[0][0], "edit_message")

        skill = self.build(lambda: SkillModal(panel.ctx, panel._fresh()))     # as the Skill button opens it
        set_input(skill.skill_input, "Spot Hidden")
        set_input(skill.value_input, "80")
        it = fake_interaction(ALICE)
        self.arun(skill.on_submit(it))

        kind, _, kwargs = self.check(ALICE, "spot hidden")
        self.assertEqual(kind, "send_message")
        embed = kwargs["embed"]
        self.assertIn("Spot Hidden (trained)", embed.title)
        self.assertIn("`80`", embed.description)
        self.assertIn("Ada", embed.footer.text)

        kind, _, kwargs = self.check(ALICE, "dodge")
        self.assertIn("`35`", kwargs["embed"].description)

    def test_two_users_do_not_interfere(self):
        self.create(ALICE, "Ada")
        self.create(BOB, "Bram")
        _, _, a = self.check(ALICE, "listen")
        _, _, b = self.check(BOB, "listen")
        self.assertIn("Ada", a["embed"].footer.text)
        self.assertIn("Bram", b["embed"].footer.text)

    def test_numeric_and_bonus_penalty_checks_still_work(self):
        kind, _, kwargs = self.check(BOB, "60", bp=2)
        self.assertEqual(kind, "send_message")
        self.assertIn("Bonus Dice (2)", kwargs["embed"].description)
        kind, _, kwargs = self.check(BOB, "60", bp=-1)
        self.assertIn("Penalty Dice (1)", kwargs["embed"].description)
        kind, _, kwargs = self.check(BOB, "1000")
        self.assertTrue(kwargs["ephemeral"])

    def test_panel_rejects_other_users(self):
        panel = self.create(ALICE, "Ada")
        it = fake_interaction(BOB)
        allowed = self.arun(panel.interaction_check(it))
        self.assertFalse(allowed)
        self.assertTrue(it.response.calls[0][2]["ephemeral"])

    def test_select_command_and_list(self):
        self.create(ALICE, "Ada")
        self.create(ALICE, "Harvey")
        it = fake_interaction(ALICE)
        self.arun(self.sub("select").callback(self.cog, it, "Harvey", False))
        self.assertIn("Harvey", it.response.calls[0][1][0])
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Harvey", kwargs["embed"].footer.text)

        it = fake_interaction(ALICE)
        self.arun(self.sub("list").callback(self.cog, it, False))
        embed = it.response.calls[0][2]["embed"]
        self.assertIn("⭐ **Harvey**", embed.description)

        # Bob cannot select Alice's investigator by name
        it = fake_interaction(BOB)
        self.arun(self.sub("select").callback(self.cog, it, "Harvey", False))
        self.assertIn("no investigator named", it.response.calls[0][1][0])

    def test_list_paginates_many_archived(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.connection import get_conn
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            for n in range(35):
                inv = svc.create(ALICE, f"Inv {n:02d} " + "x" * 50, occupation="y" * 100)
                if n >= 5:
                    svc.archive(ALICE, inv.id)
        it = fake_interaction(ALICE)
        self.arun(self.sub("list").callback(self.cog, it, True))
        _, _, kwargs = it.response.calls[0]
        embed, view = kwargs["embed"], kwargs["view"]
        self.assertLessEqual(len(embed.description), 4096)
        self.assertLessEqual(len(embed), 6000)
        self.assertIn("Page 1/4", embed.footer.text)
        nxt = [c for c in view.children if getattr(c, "label", "") == "Next ▶"][0]
        it2 = fake_interaction(ALICE)
        self.arun(nxt.callback(it2))
        embed2 = it2.response.calls[0][2]["embed"]
        self.assertIn("Page 2/4", embed2.footer.text)
        self.assertLessEqual(len(embed2), 6000)

    def test_select_everywhere_reports_server_override_and_unselect(self):
        self.create(ALICE, "Ada")      # auto-selected for this server
        self.create(ALICE, "Bram")
        it = fake_interaction(ALICE)
        self.arun(self.sub("select").callback(self.cog, it, "Bram", True))
        msg = it.response.calls[0][1][0]
        self.assertIn("default everywhere", msg)
        self.assertIn("still applies here", msg)
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Ada", kwargs["embed"].footer.text)

        it = fake_interaction(ALICE)
        self.arun(self.sub("unselect").callback(self.cog, it, False))
        self.assertIn("now uses **Bram**", it.response.calls[0][1][0])
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Bram", kwargs["embed"].footer.text)

    # --- Milestone 2: occupation creation through the Discord UI ------------------

    def _draft_with_characteristics(self, user=ALICE, name="Ada"):
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.connection import get_conn
        panel = self.create(user, name)
        with get_conn(self.db) as conn:
            InvestigatorService(conn).set_characteristics(user, panel.inv.id, {
                "STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50})
        return panel.inv.id

    def take_by_command(self, inv_id, occupation):
        """/character occupation, then its card's Take; the Take's reply."""
        it = fake_interaction(ALICE)
        self.arun(self.sub("occupation").callback(self.cog, it, occupation, str(inv_id)))
        card = it.response.calls[0][2]["view"]
        it = fake_interaction(ALICE)
        self.arun(card.take(it))
        return it.response.calls[0][2]

    def _occupation_id(self, key):
        from cocbot.db.connection import get_conn
        with get_conn(self.db) as conn:
            return conn.execute("SELECT occupation_id FROM occupations WHERE key=?", (key,)).fetchone()[0]

    def test_creation_requires_characteristics(self):
        panel = self.create(ALICE, "Ada")
        it = fake_interaction(ALICE)
        self.arun(panel.creation_button.callback(it))
        kind, args, kwargs = it.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertIn("characteristics", args[0])
        self.assertTrue(kwargs["ephemeral"])

    def test_full_occupation_creation_flow(self):
        from apps.discord_bot.creation_views import (
            AllocationStepView, ChoicesStepView, ReviewStepView, render_step,
        )
        from apps.discord_bot.occupation_views import OccupationStepView
        from apps.discord_bot.views import Ctx, EditorView, render_panel

        inv_id = self._draft_with_characteristics()
        ctx = Ctx(self.db, ALICE, GUILD)
        panel = self.build(lambda: render_panel(ctx, inv_id)[1])
        it = fake_interaction(ALICE)
        self.arun(panel.creation_button.callback(it))
        kind, _, kw = it.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIsInstance(kw["view"], OccupationStepView)
        self.assertIn("Occupation", kw["embed"].title)
        self.assertLessEqual(len(kw["embed"]), 6000)

        # occupation: its card, then Take -> choices
        it = fake_interaction(ALICE)
        self.arun(kw["view"].look(it, self._occupation_id("accountant")))
        kw = it.response.calls[0][2]
        it = fake_interaction(ALICE)
        self.arun(kw["view"].take(it))
        kw = it.response.calls[0][2]
        self.assertIn("Accountant", kw["content"])
        it = fake_interaction(ALICE)                   # lane U3: "any 2 skills" is on its group's own panel
        self.arun(kw["view"].picker_buttons[0].callback(it))
        kw = it.response.calls[0][2]
        self.assertIsInstance(kw["view"], ChoicesStepView)

        # two "any" picks -> allocation
        it = fake_interaction(ALICE)
        self.arun(kw["view"].apply_pick(it, "psychology"))
        kw = it.response.calls[0][2]
        it = fake_interaction(ALICE)
        self.arun(kw["view"].apply_pick(it, "charm"))
        kw = it.response.calls[0][2]
        alloc = kw["view"]
        self.assertIsInstance(alloc, AllocationStepView)

        # occupation points through the one box (lane U4): a refused line -> a preview that cannot be saved
        kw, modal = self._box(alloc, "occupation", lambda t: t.replace("Accounting: 0", "Accounting: 60")
                              .replace("Law: 0", "Law: 200"))
        self.assertIn("300 left", modal.title)
        self.assertIn("Law would be 205", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        # edited again and saved as one batch, with the changes and the balance listed
        kw, _ = self._box(kw["view"], "occupation", lambda t: t.replace("Law: 200", "Law: 20"), edit=True)
        self.assertIn("Accounting 5 → 65 (+60 occupation)", kw["embed"].description)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Saved.**", kw["content"])
        self.assertIn("**Occupation** 80 of 300 · 220 left", kw["content"])

        # Credit Rating via the slash command (the same preview), then review and finish
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "credit_rating", 40, None, str(inv_id)))
        kw = self._press(it.response.calls[0][2]["view"].save_button)
        self.assertIn("Credit Rating 0 → 40 (+40 occupation)", kw["content"])
        embed, review = self.build(lambda: render_step(ctx, inv_id, "review"))
        self.assertIsInstance(review, ReviewStepView)
        # passes, with notes (unspent points, age): amber, not the green tick (lane U, item U4)
        self.assertIn("🟠 **Nothing stops Finish.**", embed.description)
        self.assertNotIn("✅", embed.description)
        # unspent points: first click asks for confirmation, second click finishes
        self.assertIn("unspent", review.finish_btn.label)
        it = fake_interaction(ALICE)
        self.arun(review._finish(it))
        kw = it.response.calls[0][2]
        self.assertIn("Click again", kw["content"])
        self.assertTrue(kw["view"].confirm)
        it = fake_interaction(ALICE)
        self.arun(kw["view"]._finish(it))
        kind, _, kw = it.response.calls[0]
        self.assertIn("is created", kw["content"])
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Created (occupation rules checked)", kw["embed"].description)

        # /check uses the allocated value (5 base + 60)
        _, _, kw = self.check(ALICE, "accounting")
        self.assertIn("`65`", kw["embed"].description)

    def test_occupation_command_autocomplete_and_confirmation(self):
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        choices = self.arun(self.cog.occupation_autocomplete(it, "会计"))
        self.assertTrue(any("Accountant" in c.name for c in choices))
        self.assertLessEqual(len(choices), 25)

        self.take_by_command(inv_id, "accountant")          # lane U2: the command shows the card; Take sets it
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "law", 30, None, str(inv_id)))
        self._press(it.response.calls[0][2]["view"].save_button)
        # changing now: the card says what goes back, and its Take button says so too
        it = fake_interaction(ALICE)
        self.arun(self.sub("occupation").callback(self.cog, it, "antiquarian", str(inv_id)))
        kw = it.response.calls[0][2]
        self.assertEqual(kw["view"].take_button.label, "Take Antiquarian and return 30 points")
        returned = [f.value for f in kw["embed"].fields if f.name == "Taking it returns"]
        self.assertIn("30 occupation points spent: Law 30", returned[0])
        from cocbot.db.connection import get_conn
        with get_conn(self.db) as conn:
            self.assertEqual(conn.execute("SELECT occupation FROM investigators WHERE investigator_id=?",
                                          (inv_id,)).fetchone()[0], "Accountant")
        # Bob cannot use Alice's investigator
        it = fake_interaction(BOB)
        self.arun(self.sub("occupation").callback(self.cog, it, "antiquarian", str(inv_id)))
        self.assertIn("not found", it.response.calls[0][1][0].lower())

    def _accountant_ready_but_for(self, inv_id):
        from apps.discord_bot.creation_views import creation
        from apps.discord_bot.views import Ctx
        with creation(Ctx(self.db, ALICE, GUILD)) as (_, svc):
            svc.set_occupation(ALICE, inv_id, "accountant")
            svc.set_pick(ALICE, inv_id, 6, 0, "psychology")
            svc.set_pick(ALICE, inv_id, 6, 1, "charm")
            svc.allocate(ALICE, inv_id, "credit_rating", occupation_points=40)

    def test_skill_command_cannot_bypass_creation_rules(self):
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        for skill, value in (("cthulhu_mythos", 30), ("occult", 150), ("listen", 60)):
            it = fake_interaction(ALICE)
            self.arun(self.sub("skill").callback(self.cog, it, skill, value, str(inv_id)))
            kind, args, kw = it.response.calls[0]
            self.assertIn("skill points", args[0])
            self.assertTrue(kw["ephemeral"])
        # the editor routes Finish to Review and disables manual skill entry
        from apps.discord_bot.views import Ctx, render_panel
        panel = self.build(lambda: render_panel(Ctx(self.db, ALICE, GUILD), inv_id)[1])
        self.assertTrue(panel.skill_button.disabled)
        self.assertEqual(panel.finish_button.label, "Review & finish")

    def test_hand_entered_values_must_be_reconciled_in_review(self):
        from apps.discord_bot.creation_views import ReviewStepView, render_step
        from apps.discord_bot.views import Ctx
        inv_id = self._draft_with_characteristics()
        # M1-style entries made before choosing an occupation
        for skill, value in (("cthulhu_mythos", 30), ("listen", 60)):
            it = fake_interaction(ALICE)
            self.arun(self.sub("skill").callback(self.cog, it, skill, value, str(inv_id)))
        self._accountant_ready_but_for(inv_id)
        ctx = Ctx(self.db, ALICE, GUILD)
        embed, review = self.build(lambda: render_step(ctx, inv_id, "review"))
        self.assertIsInstance(review, ReviewStepView)
        self.assertTrue(review.finish_btn.disabled)
        self.assertTrue(any(f.name == "Hand-entered values to reconcile" for f in embed.fields))
        self.assertIn("Cthulhu Mythos is 30", embed.description)
        values = [o.value for o in review.reconcile_select.options]
        self.assertIn("discard:cthulhu_mythos", values)
        self.assertIn("convert:listen", values)

        it = fake_interaction(ALICE)
        self.arun(review.apply_reconcile(it, "convert:cthulhu_mythos"))          # refused
        self.assertIn("discard", it.response.calls[0][1][0])
        it = fake_interaction(ALICE)
        self.arun(review.apply_reconcile(it, "discard:cthulhu_mythos"))
        review2 = it.response.calls[0][2]["view"]
        it = fake_interaction(ALICE)
        self.arun(review2.apply_reconcile(it, "convert:listen"))
        kw = it.response.calls[0][2]
        self.assertFalse(kw["view"].finish_btn.disabled)
        self.assertFalse(any(f.name == "Hand-entered values to reconcile" for f in kw["embed"].fields))
        # /check now uses the converted value
        _, _, ck = self.check(ALICE, "listen")
        self.assertIn("`60`", ck["embed"].description)

    def test_formula_choice_select(self):
        from apps.discord_bot.creation_views import AllocationStepView, render_step
        from apps.discord_bot.views import Ctx
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        self.take_by_command(inv_id, "private_investigator")
        ctx = Ctx(self.db, ALICE, GUILD)
        embed, view = self.build(lambda: render_step(ctx, inv_id, "allocation"))
        self.assertIsInstance(view, AllocationStepView)
        labels = {o.value: o.label for o in view.stat_select.options}
        self.assertEqual(labels["DEX"], "DEX×2 = 140 (suggested)")
        self.assertEqual(labels["STR"], "STR×2 = 120")
        it = fake_interaction(ALICE)
        self.arun(view.choose_stat(it, "STR"))
        kw = it.response.calls[0][2]
        self.assertIn("STR", kw["content"])
        self.assertIn("270", kw["embed"].description)      # EDU 75×2 + STR 60×2

    # --- M2 UX polish ---------------------------------------------------------------------------

    def _alloc_view(self, inv_id, ctx=None, **state):
        from apps.discord_bot.creation_views import render_step
        from apps.discord_bot.views import Ctx
        return self.build(lambda: render_step(ctx or Ctx(self.db, ALICE, GUILD), inv_id, "allocation", **state))

    def _box(self, view, pool, change, edit=False):
        """Open a pool's box (lane U4; from a preview: Edit again), change its text, submit it: (reply, form)."""
        from apps.discord_bot.points_views import PointsBoxModal
        if edit:
            it = fake_interaction(ALICE)
            self.arun(view.edit_button.callback(it))
            modal = it.response.calls[0][1][0]
        else:
            modal = self.build(lambda: PointsBoxModal(view, pool))
        set_input(modal.box, change(modal.box.default))
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        return it.response.calls[0][2], modal

    def _press(self, button):
        it = fake_interaction(ALICE)
        self.arun(button.callback(it))
        return it.response.calls[0][2]

    def _submit(self, modal, values):
        for key, (ti, _) in modal.inputs.items():
            set_input(ti, values.get(key, ""))
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        return it.response.calls[0][2]

    def test_points_box_reads_generously_and_saves_nothing_until_asked(self):
        """Lane U4: a box line is a skill and a number in any of the usual spellings, a specialization named in
        full is defined by the save; a line it cannot read is listed, not guessed at; submitting saves nothing."""
        from cocbot.db.connection import get_conn
        from cocbot.occupations.service import load_points
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        _, view = self._alloc_view(inv_id)
        typed = "listen=40\n图书馆使用：30\nArt/Craft (Pottery) 20\nLisen 5\n# a note\n\nSpot Hidden +5"
        kw, _ = self._box(view, "interest", lambda t: typed)
        desc = kw["embed"].description
        for line in ("Listen 20 → 60 (+40 interest)", "Library Use 20 → 50 (+30 interest)",
                     "Art/Craft (Pottery) 5 → 25 (+20 interest)", "Line 4 “Lisen 5”: no skill has that name.",
                     "Line 7 “Spot Hidden +5”: write the points"):
            self.assertIn(line, desc)
        self.assertTrue(kw["view"].save_button.disabled)
        with get_conn(self.db) as conn:
            self.assertEqual(load_points(conn, inv_id), {"credit_rating": (40, 0)})      # nothing saved
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'art_craft__pottery'").fetchone())
        kw, modal = self._box(kw["view"], "interest", lambda t: t.replace("\nLisen 5", "").replace("\nSpot Hidden +5", ""),
                              edit=True)
        self.assertEqual(modal.box.default, typed)                        # Edit again: what was typed
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Personal interest** 90 of 160", kw["content"])
        with get_conn(self.db) as conn:
            self.assertEqual(load_points(conn, inv_id)["art_craft__pottery"], (0, 20))

    def test_points_box_moves_points_when_the_pool_is_spent(self):
        """One box is checked as a whole (lane U4): with the pool spent, points move from one skill to another."""
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)          # Credit Rating 40 occupation points
        _, view = self._alloc_view(inv_id)
        spend = {"Accounting: 0": "Accounting: 70", "Law: 0": "Law: 70", "Library Use: 0": "Library Use: 70",
                 "Listen: 0": "Listen: 50"}

        def spend_all(text):
            for old, new in spend.items():
                text = text.replace(old, new)
            return text
        kw, _ = self._box(view, "occupation", spend_all)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Occupation** 300 of 300 · 0 left ✓", kw["content"])
        kw, modal = self._box(kw["view"], "occupation", lambda t: t.replace("Accounting: 70", "Accounting: 40")
                              .replace("Persuade: 0", "persuade=30"))
        self.assertIn("Accounting: 70", modal.box.default)               # the box opens with what is saved
        self.assertIn("0 left", modal.title)
        self.assertIn("Accounting 75 → 45 (-30 occupation)", kw["embed"].description)
        self.assertIn("Persuade 10 → 40 (+30 occupation)", kw["embed"].description)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Saved.**", kw["content"])
        self.assertIn("**Occupation** 300 of 300 · 0 left ✓", kw["content"])

    def test_choice_picker_categories_search_and_navigation(self):
        """Grouped choices: tick skills across categories and search, then save the group once."""
        from apps.discord_bot.creation_views import ChoicesStepView, SkillSearchModal, render_step
        from apps.discord_bot.views import Ctx
        from cocbot.db.connection import get_conn
        from cocbot.occupations.service import load_picks
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        view = self.take_by_command(inv_id, "accountant")["view"]
        it = fake_interaction(ALICE)                   # lane U3: "any 2 skills" is on its group's own panel
        self.arun(view.picker_buttons[0].callback(it))
        view = it.response.calls[0][2]["view"]
        self.assertIsInstance(view, ChoicesStepView)
        # "any 2 skills": too many for one menu -> category select first, no skill menu yet
        self.assertTrue(hasattr(view, "category_select"))
        self.assertFalse(hasattr(view, "skill_select"))
        self.assertLessEqual(len(view.category_select.options), 25)
        self.assertTrue(view.save_button.disabled)                 # nothing to save yet
        # pick a category: a multi-select allowing up to 2
        it = fake_interaction(ALICE)
        self.arun(view.picker_navigate(it, category="social", query="", page=0))
        kw = it.response.calls[0][2]
        view = kw["view"]
        keys = [o.value for o in view.skill_select.options]
        self.assertIn("charm", keys)
        self.assertNotIn("credit_rating", keys)                    # never selectable as a choice
        self.assertEqual(view.skill_select.max_values, 2)
        self.assertIn("Category: **Social**", kw["embed"].description)
        self.assertIn("0/2 choices made · 2 remaining", kw["embed"].description)
        # tick Charm: shown as selected but not saved
        it = fake_interaction(ALICE)
        self.arun(view.picker_selected_many(it, ["charm"]))
        kw = it.response.calls[0][2]
        self.assertIn("Selected (1/2): Charm", kw["embed"].description)
        self.assertIn("Not saved yet", kw["embed"].description)
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {})
        # search (Chinese) keeps the selection; Charm is shown ticked
        modal = self.build(lambda: SkillSearchModal(kw["view"]))
        set_input(modal.query_input, "魅惑")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        kw = it.response.calls[0][2]
        self.assertEqual([(o.value, o.default) for o in kw["view"].skill_select.options], [("charm", True)])
        modal = self.build(lambda: SkillSearchModal(kw["view"]))
        set_input(modal.query_input, "psych")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        view = it.response.calls[0][2]["view"]
        self.assertEqual([o.value for o in view.skill_select.options][:1], ["psychology"])
        # the second tick fills the group and returns no points: saved at once -> allocation (lane U, U3)
        it = fake_interaction(ALICE)
        self.arun(view.picker_selected_many(it, ["psychology"]))
        self.assertIn("All occupation skills chosen", it.response.calls[0][2]["content"])
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm", (6, 1): "psychology"})
        # come back: saved choices are pre-ticked; swap Charm for Dodge
        _, view = self.build(lambda: render_step(Ctx(self.db, ALICE, GUILD), inv_id, "choices", group=0))
        self.assertEqual(view.draft, ("charm", "psychology"))
        it = fake_interaction(ALICE)
        self.arun(view.picker_navigate(it, category="social", query="", page=0))
        social = it.response.calls[0][2]["view"]
        still_ticked = [o.value for o in social.skill_select.options if o.default and o.value != "charm"]
        it2 = fake_interaction(ALICE)
        self.arun(social.picker_selected_many(it2, still_ticked))                  # untick Charm only
        it3 = fake_interaction(ALICE)
        self.arun(it2.response.calls[0][2]["view"].picker_navigate(it3, category="physical", query="", page=0))
        it4 = fake_interaction(ALICE)
        self.arun(it3.response.calls[0][2]["view"].picker_selected_many(it4, ["dodge"]))   # full again: saved
        self.assertIn("Saved: Psychology, Dodge", it4.response.calls[0][2]["content"])
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "psychology", (6, 1): "dodge"})

    def test_interest_picker_opens_points_modal(self):
        from apps.discord_bot.creation_views import InterestPickerView, InterestPointsModal
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        _, view = self._alloc_view(inv_id)
        it = fake_interaction(ALICE)
        self.arun(view._other(it))
        picker = it.response.calls[0][2]["view"]
        self.assertIsInstance(picker, InterestPickerView)
        it = fake_interaction(ALICE)
        self.arun(picker.picker_navigate(it, category="physical", query="", page=0))
        picker = it.response.calls[0][2]["view"]
        self.assertIn("climb", [o.value for o in picker.skill_select.options])
        it = fake_interaction(ALICE)
        self.arun(picker.picker_selected(it, "climb"))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, InterestPointsModal)
        self.assertIn("160 left", modal.points_input.label)
        set_input(modal.points_input, "30")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        kw = it.response.calls[0][2]
        content = kw["content"]
        self.assertIn("Climb: Personal interest 0 → 30 (+30)", content)
        self.assertIn("personal interest 130", content)
        # back in personal-interest management, with Climb selected
        from apps.discord_bot.creation_views import InterestScreenView
        self.assertIsInstance(kw["view"], InterestScreenView)
        self.assertEqual(kw["view"].selected, "climb")

    def test_language_command_and_chinese_wizard(self):
        from apps.discord_bot.views import Ctx
        inv_id = self._draft_with_characteristics()
        cmd = self.bot.tree.get_command("language")
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, None))
        self.assertIn("English", it.response.calls[0][1][0])
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, SimpleNamespace(value="zh")))
        self.assertIn("简体中文", it.response.calls[0][1][0])
        # the cog now builds a Chinese context for Alice, but not for Bob
        self.assertEqual(self.cog.ctx(fake_interaction(ALICE)).lang, "zh")
        self.assertEqual(self.cog.ctx(fake_interaction(BOB)).lang, "en")
        kw = self.take_by_command(inv_id, "会计师")
        self.assertIn("职业已设为 **会计师**", kw["content"])
        self.assertIn("第 4/6 步：技能选择", kw["embed"].title)      # lane AG: the Age step is step 2
        self.assertEqual(kw["view"].picker_buttons[0].label, "选择：任意 2 项其他技能")
        # Chinese errors
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "climb", 10, None, str(inv_id)))
        kw = it.response.calls[0][2]                       # the preview, with the refusal (lane U4)
        self.assertIn("职业点数只能分配给本职技能和信誉", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        # bilingual
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, SimpleNamespace(value="both")))
        embed, _ = self._alloc_view(inv_id, Ctx(self.db, ALICE, GUILD, "both"))
        self.assertIn("Skill points", embed.title)
        self.assertIn("技能点数", embed.title)


if __name__ == "__main__":
    unittest.main()
