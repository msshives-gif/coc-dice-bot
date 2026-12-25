"""Pulp at the table in Discord (mocked interactions against a real temporary database).

Expected values: the book's worked examples (pages cited; rules as listed in docs/PULP.md) and the
formulas in docs/PULP.md, each beside a control (a standard 7e hero, a campaign rule turned off,
a replayed interaction, a player instead of the Keeper). Skipped without discord.py.
"""
import asyncio
import itertools
import os
import random
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from engine.rolling import dice
from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE as MAX
from tests.helpers import SeqRandom, prepared_db
from tests.fakes import HAVE_DISCORD, FakeFollowup, FakeResponse, visible_reply, with_edits

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, check_default_variant, register_commands

KEEPER, ALICE, BOB = 300000000000000001, 111111111111111111, 222222222222222222
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
# Pulp HP (CON 55 + SIZ 65) / 5 = 24; standard 7e HP (55 + 65) / 10 = 12; Luck 50
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
_ids = itertools.count(10_000)


def it(user_id, channel_id=LOUNGE, interaction_id=None, message=None):
    return with_edits(SimpleNamespace(id=interaction_id or next(_ids), user=SimpleNamespace(id=user_id, display_name="User"),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=message, namespace=SimpleNamespace()))


def choice(value):
    return SimpleNamespace(value=value, name=str(value))


def feed(*values):
    dice.set_rng(SeqRandom(values))


def text_of(call):
    kind, args, kw = call
    if args and isinstance(args[0], str):
        return args[0]
    if kw.get("content"):
        return kw["content"]
    if kw.get("embed") is not None:
        return kw["embed"].description or ""
    return ""


def heroes(conn):
    from cocbot.characters.service import InvestigatorService
    from cocbot.pulp.service import PulpService
    svc = InvestigatorService(conn)
    ada = svc.create(ALICE, "Ada", ruleset="pulp")
    PulpService(conn).set_archetype(ALICE, ada.id, "beefcake")
    svc.set_characteristics(ALICE, ada.id, FULL)
    ada_id = svc.finalize(ALICE, ada.id).id
    svc.select(ALICE, ada_id, GUILD)
    bob = svc.create(BOB, "Bob", ruleset="coc7e")
    svc.set_characteristics(BOB, bob.id, FULL)
    bob_id = svc.finalize(BOB, bob.id).id
    svc.select(BOB, bob_id, GUILD)
    return ada_id, bob_id


def masks(conn, ada_id, pulp=True):
    from cocbot.campaigns.service import CampaignService
    svc = CampaignService(conn)
    camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
    svc.set_rules(KEEPER, camp.id, ruleset="pulp" if pulp else "coc7e", allow_other_ruleset=not pulp)
    svc.invite(KEEPER, camp.id, ALICE)
    svc.join(ALICE, camp.id, ada_id)
    return camp.id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpDiscordTests(unittest.TestCase):
    # These tests keep a real file, with SQLite's file locks. The classes elsewhere that borrow this set-up
    # do not have the attribute and get the in-memory copy (tests/helpers.py::prepared_db).
    real_file = True

    def setUp(self, seed=heroes):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.play.luck.pulp_cog import PulpCog

        self.enterContext(mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ""}))
        self.db, ids = self.enterContext(prepared_db(seed, in_memory=not getattr(self, "real_file", False)))
        self.ada_id, self.bob_id, *self.campaign_ids = ids
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        self.pulp = PulpCog(self.bot, self.db)
        for cog in (self.campaign_cog, self.keeper_cog, self.pulp):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    # --- helpers ---------------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def inv(self, iid=None):
        with self.conn() as c:
            from cocbot.db import repo_investigators as repo
            return repo.get(c, iid or self.ada_id)

    def set_res(self, uid=ALICE, iid=None, **values):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_resources(uid, iid or self.ada_id, **values)

    def give(self, key, kind="pulp", source="award"):
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            PulpService(c).add_talent(ALICE, self.ada_id, key, kind, source)

    def pulp_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.pulp.app_command.get_command(name)
        self.arun(cmd.callback(self.pulp, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def keeper_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.keeper_cog.app_command.get_command(name)
        self.arun(cmd.callback(self.keeper_cog, interaction, *args, **kwargs))
        return visible_reply(interaction)

    def confirm(self, prompt_call, uid=ALICE, interaction_id=None, channel=LOUNGE):
        """Press Confirm on a prompt by calling the button's callback directly. This shows what the
        callback and the service do with a press, including a second press: the stored result, nothing
        charged twice. It does not show what Discord does: once the view has stopped, the real dispatcher
        no longer routes presses to it, so a live second press gets Discord's "interaction failed" instead
        (a known limit, docs/PULP.md section 7)."""
        press = it(uid, channel, interaction_id=interaction_id)
        self.arun(prompt_call[2]["view"].confirm_button.callback(press))
        return press

    def spend(self, name, *args, uid=ALICE, channel=LOUNGE):
        """Run a /pulp Luck command and confirm it: (prompt text, press)."""
        call = self.pulp_cmd(name, it(uid, channel), *args)
        self.assertIn("view", call[2], text_of(call))
        return text_of(call), self.confirm(call, uid, channel=channel)

    def public(self, press):
        """The single public post of a confirmed action."""
        self.assertEqual(len(press.followup.calls), 1)
        a, k = press.followup.calls[0]
        self.assertFalse(k.get("ephemeral", False))
        return a[0]

    def check(self, uid, text, ones, *tens, bp=0, talents=True, channel=LOUNGE):
        feed(ones, *tens)
        interaction = it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, bp, None, talents))
        return interaction.response.calls[0][2]

    def campaign(self, pulp=True, **rules):
        """Campaign "Masks" at TABLE with Ada joined; Pulp rules set through /keeper rules."""
        with self.conn() as c:
            cid = masks(c, self.ada_id, pulp)
        if pulp or rules:
            self.keeper_cmd("rules", it(KEEPER, TABLE), None, None, None, True,
                            ruleset=choice("pulp" if pulp else "coc7e"), **rules)
        return cid

    def campaign_values(self, cid):
        with self.conn() as c:
            return c.execute("SELECT luck, hp_current FROM investigators WHERE investigator_id=?",
                             (self.ada_id,)).fetchone()

    def rolls_detail(self, uid, roll_id):
        interaction = it(uid)
        self.arun(self.bot.tree.get_command("rolls").callback(interaction, roll_id))
        kw = interaction.response.calls[0][2]
        return next(f.value for f in kw["embed"].fields if f.name == "📈")

    # --- 1. /check talent dice (docs/PULP.md 1.8; plan.md decision) --------------------------------------
    def test_check_adds_unconditional_talent_die_and_lists_reminders(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
        self.give("keen_vision")
        self.give("night_vision")
        kw = self.check(ALICE, "spot_hidden", 3, 7, 2)            # ones 3; tens 7 and 2: 73, 23 -> 23
        desc = kw["embed"].description
        self.assertIn("🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot.", desc)     # talent tags
        self.assertIn("✋ Manual · **Night Vision**: In darkness, Spot Hidden", desc)
        self.assertIn("## 🎲 `23`", desc)
        self.assertIn("not earned — the roll used a bonus die", desc)
        with self.conn() as c:
            row = c.execute("SELECT bonus_penalty, natural FROM rolls ORDER BY roll_id DESC").fetchone()
        self.assertEqual(tuple(row), (1, 23))                         # the dice actually rolled
        # control: talents off rolls one die; the lines still show, the die says why it was not added
        kw = self.check(ALICE, "spot_hidden", 3, 7, talents=False)
        self.assertIn("✋ Manual · **Keen Vision**: Bonus die on Spot Hidden rolls. Not added: talent dice are off",
                      kw["embed"].description)
        self.assertNotIn("🤖", kw["embed"].description)
        with self.conn() as c:
            row = c.execute("SELECT bonus_penalty, natural FROM rolls ORDER BY roll_id DESC").fetchone()
        self.assertEqual(tuple(row), (0, 73))
        # a subject the talent does not cover: no die, no line
        kw = self.check(ALICE, "STR", 3, 7)
        self.assertNotIn("bonus die", kw["embed"].description)

    def test_check_talent_die_respects_the_dice_limit(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
        self.give("keen_vision")
        kw = self.check(ALICE, "spot_hidden", 3, *([7] * (MAX + 1)), bp=MAX)   # already at the limit: stays
        self.assertIn(f"most bonus dice allowed ({MAX})", kw["embed"].description)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0], MAX)
        kw = self.check(ALICE, "spot_hidden", 3, 7, bp=-1)            # -1 + 1 = 0: one tens die
        self.assertIn("**Keen Vision**: +1 bonus die", kw["embed"].description)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0], 0)


    # --- 2. Luck on a roll under Pulp (2.1, 2.8, 2.10, 2.20) ----------------------------------------------
    def test_p60_dodge_example_and_pulp_prompt(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Dodge", 35)
        self.set_res(luck=56)
        kw = self.check(ALICE, "dodge", 3, 6)                          # natural 63 against Dodge 35
        click = it(ALICE)
        self.arun(kw["view"].luck_button.callback(click))
        pkw = click.response.calls[0][2]
        self.assertIn("forfeits its improvement", pkw["embed"].description)
        labels = [b.label for b in pkw["view"].option_buttons]
        self.assertIn("Extreme: −56 Luck", labels)                     # p. 60: 56 Luck buys 07
        from tests.fakes import on_private_button
        button = pkw["view"].option_buttons[labels.index("Extreme: −56 Luck")]
        press = on_private_button(it(ALICE), button)
        self.arun(button.callback(press))
        self.assertIn("63 → 07", press.response.calls[0][2]["content"])
        self.assertEqual(self.inv().luck, 0)
        self.assertIn("Luck spent (Pulp Cthulhu p. 62)", self.rolls_detail(ALICE, 1))

    def test_improvement_wording_for_an_upgraded_natural_success(self):
        """A natural success that Luck only upgraded. Pulp: no check, reason = Luck spent.
        Standard 7e: no check either (Keeper Rulebook p. 99), reason = Luck spent."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
            InvestigatorService(c).set_skill(BOB, self.bob_id, "Spot Hidden", 60)
        for uid in (ALICE, BOB):
            kw = self.check(uid, "spot_hidden", 0, 4, talents=False)  # natural 40: Regular success
            click = it(uid)
            self.arun(kw["view"].luck_button.callback(click))
            pkw = click.response.calls[0][2]
            self.assertIn("forfeits", pkw["embed"].description)     # the prompt warns in both
            self.arun(pkw["view"].option_buttons[0].callback(it(uid)))   # Hard: 10 Luck
        self.assertIn("Luck spent (Pulp Cthulhu p. 62)", self.rolls_detail(ALICE, 1))
        self.assertNotIn("reached with Luck", self.rolls_detail(ALICE, 1))
        self.assertIn("Luck was spent on this roll (Keeper Rulebook p. 99)", self.rolls_detail(BOB, 2))


    # --- 3. /pulp Luck spends (2.2-2.6, talents) ------------------------------------------------------------
    def test_scratch_confirm_post_and_replay(self):
        self.set_res(hp=10)
        call = self.pulp_cmd("scratch", it(ALICE))
        prompt = text_of(call)
        self.assertTrue(call[2]["ephemeral"])
        self.assertIn("It's Only a Scratch", prompt)
        self.assertIn("Luck 50 − 20 = 30", prompt)
        self.assertIn("HP 10 + 1D6 (at most 24)", prompt)
        self.assertEqual((self.inv().luck, self.inv().hp), (50, 10))    # nothing before Confirm
        feed(4)
        press = self.confirm(call)
        self.assertIn("result is posted", press.response.calls[0][2]["content"])
        post = self.public(press)
        self.assertIn("Luck 50 → 30 of 99 (-20)", post)
        self.assertIn("HP 10 → 14 of 24 (+4)", post)
        self.assertEqual((self.inv().luck, self.inv().hp), (30, 14))
        # the same interaction again: stored result, nothing changes, nothing posted
        replay = self.confirm(call, interaction_id=press.id)
        self.assertIn("already done", replay.response.calls[0][2]["content"])
        self.assertEqual(replay.followup.calls, [])
        self.assertEqual((self.inv().luck, self.inv().hp), (30, 14))
        # Cancel changes nothing
        call = self.pulp_cmd("scratch", it(ALICE))
        cancel = it(ALICE)
        self.arun(call[2]["view"].cancel_button.callback(cancel))
        self.assertIn("Cancelled", cancel.response.calls[0][2]["content"])
        self.assertEqual(self.inv().luck, 30)


    def test_cheat_death_spends_every_point(self):
        self.set_res(hp=0, luck=45)
        call = self.pulp_cmd("cheat_death", it(ALICE))
        prompt = text_of(call)
        self.assertIn("**every** Luck point", prompt)
        self.assertIn("Luck 45 − 45 = 0", prompt)
        feed(3)
        post = self.public(self.confirm(call))
        self.assertIn("3 + 1", post)
        self.assertIn("HP 0 → 4 of 24 (+4)", post)
        self.assertEqual((self.inv().luck, self.inv().hp), (0, 4))
        self.set_res(luck=29)                                          # p. 61: needs at least 30
        call = self.pulp_cmd("cheat_death", it(ALICE))
        self.assertNotIn("view", call[2])
        self.assertIn("at least 30 Luck", text_of(call))


    def test_p61_sanity_examples(self):
        prompt, press = self.spend("sanity", 8, 0)                     # loss 8 costs 16, becomes 4
        self.assertIn("a loss of 8 costs 16 Luck", prompt)
        self.assertIn("becomes 4", prompt)
        self.assertIn("8 → **4**", self.public(press))
        self.assertEqual(self.inv().luck, 34)
        self.assertEqual(self.inv().san, 41)                           # the bot subtracts the 4
        self.give("resilient")
        self.set_res(luck=50)
        prompt, press = self.spend("sanity", 20, 5)                    # 20 -> 10 for 40, Resilient 5 for 5
        self.assertIn("a loss of 20 costs 40 Luck", prompt)
        self.assertIn("10 − 5 = 5", prompt)
        self.assertIn("Luck 50 − 45 = 5", prompt)
        self.assertIn("20 → **5**", self.public(press))
        self.assertEqual(self.inv().luck, 5)


    def test_talent_luck(self):
        self.give("tough_guy")
        self.give("keen_vision")
        auto = self.arun(self.pulp._talent_luck_choices(it(ALICE), ""))
        self.assertEqual([c.value for c in auto], ["tough_guy"])        # only talents with a Luck cost
        prompt, press = self.spend("talent_luck", "tough_guy")
        self.assertIn("the bot takes the Luck: 50 − 10 = 40", prompt)
        self.assertIn("Tough Guy", self.public(press))
        self.assertEqual(self.inv().luck, 40)
        call = self.pulp_cmd("talent_luck", it(ALICE), "keen_vision")
        self.assertNotIn("view", call[2])
        self.assertIn("no fixed Luck cost", text_of(call))
        self.give("iron_liver")
        _, press = self.spend("talent_luck", "iron_liver")
        self.assertIn("difficulty", self.public(press))
        self.assertIn("penalty die", self.public(press))

    def test_p62_recover_outside_and_inside_a_campaign(self):
        self.set_res(luck=4)
        feed(36, 3, 7)                                                 # p. 62: Luck 4, roll 36: 2D10+10
        i = it(ALICE)
        text = text_of(self.pulp_cmd("recover", i))
        self.assertIn("1D100 rolled 36 against Luck 4 — higher", text)
        self.assertIn("2D10+10: 3 + 7 + 10", text)
        self.assertIn("Luck 4 → 24 of 99 (+20)", i.followup.calls[0][0][0])
        self.assertEqual(self.inv().luck, 24)
        self.campaign()
        call = self.pulp_cmd("recover", it(ALICE, TABLE))
        self.assertIn("/keeper luck_recovery", text_of(call))
        self.assertEqual(self.inv().luck, 24)

    def test_p66_wound_examples_are_read_only(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, {**FULL, "SIZ": 55})   # max 22
        self.set_res(hp=8)
        self.assertIn("**Dying.**", text_of(self.pulp_cmd("wound", it(ALICE), 18, False)))   # Jack, p. 66
        self.assertIn("**Dead.**", text_of(self.pulp_cmd("wound", it(ALICE), 22, False)))
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, {**FULL, "CON": 85, "SIZ": 85})  # 34
        self.set_res(hp=17)
        text = text_of(self.pulp_cmd("wound", it(ALICE), 19, False))       # apply:False is the lookup
        self.assertIn("**Dying.**", text)
        self.assertIn("HP 17 − 19 → 0", text)
        self.assertIn("nothing was changed", text)
        self.assertEqual(self.inv().hp, 17)
        self.assertIn("CON roll", text_of(self.pulp_cmd("wound", it(ALICE), 17, False)))
        self.assertIn("Just hurt", text_of(self.pulp_cmd("wound", it(ALICE), 3, False)))

    def test_heal_personal_and_campaign(self):
        self.set_res(hp=10)
        feed(3)
        i = it(ALICE)
        text = text_of(self.pulp_cmd("heal", i, choice("first_aid")))
        self.assertIn("1D4 rolled 3", text)
        self.assertIn("HP 10 → 13 of 24 (+3)", i.followup.calls[0][0][0])
        self.assertEqual(self.inv().hp, 13)
        text = text_of(self.pulp_cmd("heal", it(ALICE), choice("medicine"), True))
        self.assertIn("Extreme success heals the full 4", text)
        self.assertEqual(self.inv().hp, 17)
        self.give("quick_healer")
        self.set_res(hp=22)
        text = text_of(self.pulp_cmd("heal", it(ALICE), choice("natural"), False, True))   # 3 + 1 Medicine
        self.assertIn("= 4 hit points", text)
        self.assertIn("Healing of 4 stops at the maximum (24)", text)
        self.assertEqual(self.inv().hp, 24)
        cid = self.campaign()
        camp_before = tuple(self.campaign_values(cid))
        feed(2)
        text = text_of(self.pulp_cmd("heal", it(ALICE, TABLE), choice("first_aid")))
        self.assertIn("already at the maximum", text)       # at the maximum (24 of 24) the gain is 0, not the 2 rolled
        self.assertEqual(tuple(self.campaign_values(cid)), camp_before)       # nothing to add
        self.assertEqual(self.inv().hp, 24)

    def test_tables_are_public(self):
        feed(6, 4)                                                     # then the entry's 1D10 rounds
        call = self.pulp_cmd("table", it(ALICE), choice("bout_real_time"))
        self.assertFalse(call[2]["ephemeral"])
        self.assertIn("rolled 6 → **Flee in panic**", text_of(call))
        feed(20)
        text = text_of(self.pulp_cmd("table", it(ALICE), choice("insane_talents")))
        self.assertIn("Insane skill augmentation", text)
        self.assertIn("talent_add kind:insane", text)
        feed(4, 7)
        self.assertIn("12 yards", text_of(self.pulp_cmd("table", it(ALICE), choice("failed_casting"))))
        feed(2, 5)                                                     # Robbed: then its 1D10 hours
        self.assertIn("Summary", text_of(self.pulp_cmd("table", it(ALICE), choice("bout_summary"))))
        feed(1, 1, 1, 1, 3, 2)                                         # Keen Vision; a repeat; then table 3 roll 2
        text = text_of(self.pulp_cmd("table", it(ALICE), choice("random_talents")))
        self.assertIn("1D4 1 (Physical Talents), 1D10 1 → **Keen Vision**", text)
        self.assertEqual(text.count("• "), 2)

    def test_talents_list_add_remove(self):
        self.assertIn("No talents yet", text_of(self.pulp_cmd("talents", it(ALICE))))
        i = it(ALICE)
        self.pulp_cmd("talent_add", i, "keen_vision", choice("pulp"))
        self.assertIn("Keen Vision — → yes", i.followup.calls[0][0][0])
        i = it(ALICE)
        self.pulp_cmd("talent_add", i, "insane_strength", choice("insane"))
        self.assertIn("Insane strength — → yes", i.followup.calls[0][0][0])
        listing = text_of(self.pulp_cmd("talents", it(ALICE)))
        self.assertIn("Keen Vision", listing)
        self.assertIn("Insane strength", listing)
        ask = it(ALICE)
        ask.namespace = SimpleNamespace(kind=choice("insane"))
        names = [c.value for c in self.arun(self.pulp._talent_add_choices(ask, ""))]
        self.assertNotIn("insane_strength", names)                      # already held
        self.assertIn("insane_power", names)
        self.assertTrue(len(names) <= 25)
        i = it(ALICE)
        self.pulp_cmd("talent_remove", i, "keen_vision")
        self.assertIn("Keen Vision yes → —", i.followup.calls[0][0][0])
        self.assertEqual(self.inv().talents, ("insane_strength",))
        self.assertIn("already has", text_of(self.pulp_cmd("talent_add", it(ALICE), "insane_strength",
                                                         choice("insane"))))


    # --- campaign rules ----------------------------------------------------------------------------------
    def test_campaign_spend_uses_campaign_values(self):
        cid = self.campaign()
        with self.conn() as c:
            from cocbot.campaigns.service import CampaignService
            CampaignService(c).adjust(KEEPER, cid, self.ada_id, {"hp": 10}, confirmed=True)
        call = self.pulp_cmd("scratch", it(ALICE, TABLE))
        self.assertIn("in **Masks**", text_of(call))
        feed(5)
        post = self.public(self.confirm(call, channel=TABLE))
        self.assertIn("HP 10 → 15 of 24 (+5)", post)
        self.assertIn("Masks", post)
        self.assertEqual(tuple(self.campaign_values(cid)), (30, 15))


    def test_keeper_luck_recovery(self):
        cid = self.campaign()
        with self.conn() as c:
            from cocbot.campaigns.service import CampaignService
            CampaignService(c).adjust(KEEPER, cid, self.ada_id, {"luck": 4}, confirmed=True)
        call = self.keeper_cmd("luck_recovery", it(ALICE, TABLE))              # a player
        self.assertIn("⚠️", text_of(call))
        self.assertNotIn("view", call[2])
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        self.assertIn("2D10+10", text_of(call))
        feed(36, 3, 7)
        press = self.confirm(call, uid=KEEPER, channel=TABLE)
        post = self.public(press)
        self.assertIn("**Ada** rolled 36 vs Luck 4 → 2D10+10 (3 + 7 + 10) = +20", post)   # the 10 shown
        self.assertEqual(self.campaign_values(cid)[0], 24)
        replay = self.confirm(call, uid=KEEPER, interaction_id=press.id, channel=TABLE)
        self.assertIn("already done", replay.response.calls[0][2]["content"])
        self.assertEqual(self.campaign_values(cid)[0], 24)


    def test_keeper_rules_and_campaign_info(self):
        self.campaign(pulp=False)
        info = it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, info))
        self.assertIn("Ruleset: standard Call of Cthulhu 7e", info.response.calls[0][2]["embed"].description)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), ruleset=choice("pulp"), luck_cap=choice(25),
                                       talents=3, fumble_cost=choice(25)))
        self.assertIn("Pulp Cthulhu · Luck limit per roll 25 · talents per hero 3", text)
        self.assertIn("ignoring a fumble 25 Luck", text)
        self.assertNotIn("Luck spending is off", text)                   # campaign() turned it on
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), luck_spending=False))
        self.assertNotIn("normally allows it", text)            # the old hint is gone
        info = it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, info))
        self.assertIn("Ruleset: Pulp Cthulhu", info.response.calls[0][2]["embed"].description)
        call = self.keeper_cmd("rules", it(ALICE, TABLE), ruleset=choice("coc7e"))   # a player cannot change it
        self.assertIn("⚠️", text_of(call))


    def test_keeper_console_detail_shows_archetype_and_talents(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        cid = self.campaign()
        self.give("keen_vision")
        embed, _ = render_detail(Ctx(self.db, KEEPER, GUILD), cid, self.ada_id)
        field = next(f for f in embed.fields if f.name == "Pulp hero")
        self.assertIn("Archetype: Beefcake (core characteristic STR)", field.value)
        self.assertIn("Talents: Keen Vision", field.value)
        # a standard 7e participant has no such field
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, cid, allow_other_ruleset=True)
            CampaignService(c).invite(KEEPER, cid, BOB)
            CampaignService(c).join(BOB, cid, self.bob_id)
        embed, _ = render_detail(Ctx(self.db, KEEPER, GUILD), cid, self.bob_id)
        self.assertNotIn("Pulp hero", [f.name for f in embed.fields])

    # --- languages and limits ------------------------------------------------------------------------------
    def test_chinese_flow(self):
        from engine.text.preferences import set_language
        with self.conn() as c:
            set_language(c, ALICE, "zh")
        self.assertNotIn("view", self.pulp_cmd("scratch", it(ALICE))[2])     # full HP: refused before a prompt
        self.set_res(hp=20)
        call = self.pulp_cmd("scratch", it(ALICE))
        self.assertIn("只是擦伤", text_of(call))
        self.assertIn("幸运 50 − 20 = 30", text_of(call))
        feed(4)
        self.assertIn("HP 20 → 24，上限 24（+4）", self.public(self.confirm(call)))


    def test_unknown_default_ruleset_stops_start_up(self):
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulpy"}):
            with self.assertRaises(SystemExit) as cm:
                check_default_variant()
        self.assertIn("coc7e", str(cm.exception))
        self.assertIn("pulp", str(cm.exception))
        for ok in ("", "pulp", "coc7e"):
            with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ok}):
                check_default_variant()


if __name__ == "__main__":
    unittest.main()
