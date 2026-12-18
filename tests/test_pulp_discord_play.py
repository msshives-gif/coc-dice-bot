"""Lane C2: Pulp at the table in Discord (mocked interactions against a real temporary database).

Expected values: the book's worked examples (pages cited; rules as listed in docs/PULP.md) and the
formulas in docs/PULP.md, each beside a control (a standard 7e hero, a campaign rule turned off,
a replayed interaction, a player instead of the Keeper). Skipped without discord.py.
"""
import asyncio
import itertools
import os
import random
import re
import string
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import SeqRandom
from tests.test_discord_layer import HAVE_DISCORD, FakeFollowup, FakeResponse

KEEPER, ALICE, BOB = 300000000000000001, 111111111111111111, 222222222222222222
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
# Pulp HP (CON 55 + SIZ 65) / 5 = 24; standard 7e HP (55 + 65) / 10 = 12; Luck 50
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
_ids = itertools.count(10_000)


def it(user_id, channel_id=LOUNGE, interaction_id=None, message=None):
    return SimpleNamespace(id=interaction_id or next(_ids), user=SimpleNamespace(id=user_id, display_name="User"),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=message, namespace=SimpleNamespace())


def choice(value):
    return SimpleNamespace(value=value, name=str(value))


def feed(*values):
    from cocbot.mechanics import dice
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


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpDiscordTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.campaign_cog import CampaignCog, KeeperCog
        from apps.discord_bot.main import CocBot, register_commands
        from apps.discord_bot.pulp_cog import PulpCog
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.connection import get_conn
        from cocbot.pulp.service import PulpService
        from tests.helpers import fresh_db

        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ""})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        fresh_db(self.db).close()                       # a copy of one bootstrap (tests/test_helpers_db.py)
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            ada = svc.create(ALICE, "Ada", ruleset="pulp")
            PulpService(conn).set_archetype(ALICE, ada.id, "beefcake")
            svc.set_characteristics(ALICE, ada.id, FULL)
            self.ada_id = svc.finalize(ALICE, ada.id).id
            svc.select(ALICE, self.ada_id, GUILD)
            bob = svc.create(BOB, "Bob", ruleset="coc7e")
            svc.set_characteristics(BOB, bob.id, FULL)
            self.bob_id = svc.finalize(BOB, bob.id).id
            svc.select(BOB, self.bob_id, GUILD)
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        self.pulp = PulpCog(self.bot, self.db)
        for cog in (self.campaign_cog, self.keeper_cog, self.pulp):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        from cocbot.mechanics import dice
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()
        self.tmp.cleanup()
        self.env.stop()

    # --- helpers ---------------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def conn(self):
        from cocbot.db.connection import get_conn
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
        return interaction.response.calls[0]

    def confirm(self, prompt_call, uid=ALICE, interaction_id=None, channel=LOUNGE):
        """Press Confirm on a prompt by calling the button's callback directly (DX9). This shows what the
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
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            # the hero must match the campaign ruleset unless the campaign allows others (fix round 1)
            svc.set_rules(KEEPER, camp.id, ruleset="pulp" if pulp else "coc7e", allow_other_ruleset=not pulp)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        if pulp or rules:
            self.keeper_cmd("rules", it(KEEPER, TABLE), None, None, None, True,
                            ruleset=choice("pulp" if pulp else "coc7e"), **rules)
        return camp.id

    def campaign_values(self, cid):
        with self.conn() as c:
            return c.execute("SELECT luck, hp FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                             (cid, self.ada_id)).fetchone()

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
        self.assertIn("🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot.", desc)     # lane T1 tags
        self.assertIn("✋ Manual · **Night Vision**: In darkness, Spot Hidden", desc)
        self.assertIn("## 🎲 `23`", desc)
        with self.conn() as c:
            row = c.execute("SELECT bonus_penalty, natural FROM rolls ORDER BY roll_id DESC").fetchone()
        self.assertEqual(tuple(row), (1, 23))                         # the dice actually rolled
        # control: talents off rolls one die; lane T4: the lines still show, the die says why it was not added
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
        from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE as MAX
        kw = self.check(ALICE, "spot_hidden", 3, *([7] * (MAX + 1)), bp=MAX)   # already at the limit: stays
        self.assertIn(f"most bonus dice allowed ({MAX})", kw["embed"].description)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0], MAX)
        kw = self.check(ALICE, "spot_hidden", 3, 7, bp=-1)            # -1 + 1 = 0: one tens die
        self.assertIn("**Keen Vision**: +1 bonus die", kw["embed"].description)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0], 0)

    def test_check_talents_not_applied_under_a_standard_campaign(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
        self.give("keen_vision")
        self.campaign(pulp=False)
        kw = self.check(ALICE, "spot_hidden", 3, 7, channel=TABLE)
        self.assertNotIn("Keen Vision", kw["embed"].description)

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
        press = it(ALICE)
        self.arun(pkw["view"].option_buttons[labels.index("Extreme: −56 Luck")].callback(press))
        self.assertIn("63 → 07", press.response.calls[0][2]["content"])
        self.assertEqual(self.inv().luck, 0)
        self.assertIn("Luck was spent on this roll (Pulp rule)", self.rolls_detail(ALICE, 1))

    def test_improvement_wording_for_an_upgraded_natural_success(self):
        """B1 carry-over: a natural success that Luck only upgraded. Pulp: no check, reason = Luck spent.
        Standard 7e control: the check is kept (existing staff ruling)."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
            InvestigatorService(c).set_skill(BOB, self.bob_id, "Spot Hidden", 60)
        for uid in (ALICE, BOB):
            kw = self.check(uid, "spot_hidden", 0, 4, talents=False)  # natural 40: Regular success
            click = it(uid)
            self.arun(kw["view"].luck_button.callback(click))
            pkw = click.response.calls[0][2]
            self.assertEqual("forfeits" in pkw["embed"].description, uid == ALICE)
            self.arun(pkw["view"].option_buttons[0].callback(it(uid)))   # Hard: 10 Luck
        self.assertIn("Luck was spent on this roll (Pulp rule)", self.rolls_detail(ALICE, 1))
        self.assertNotIn("reached with Luck", self.rolls_detail(ALICE, 1))
        self.assertIn("Improvement check: earned", self.rolls_detail(BOB, 2))

    def test_campaign_luck_cap_shows_in_prompt(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Dodge", 35)
        self.campaign(luck_cap=choice(10))
        kw = self.check(ALICE, "dodge", 0, 4, channel=TABLE)          # 40 against 35: 5 Luck for Regular
        click = it(ALICE, TABLE)
        self.arun(kw["view"].luck_button.callback(click))
        desc = click.response.calls[0][2]["embed"].description
        self.assertIn("at most 10 Luck on one roll", desc)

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
        self.assertIn("Luck 50 − 20 = 30", post)
        self.assertIn("HP 10 + 4 = 14", post)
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

    def test_scratch_never_above_maximum(self):
        self.set_res(hp=22)
        feed(6)
        _, press = self.spend("scratch")
        self.assertIn("HP 22 + 2 = 24", self.public(press))
        self.assertEqual(self.inv().hp, 24)

    def test_cheat_death_spends_every_point(self):
        self.set_res(hp=0, luck=45)
        call = self.pulp_cmd("cheat_death", it(ALICE))
        prompt = text_of(call)
        self.assertIn("**every** Luck point", prompt)
        self.assertIn("Luck 45 − 45 = 0", prompt)
        feed(3)
        post = self.public(self.confirm(call))
        self.assertIn("3 + 1", post)
        self.assertIn("HP 0 + 4 = 4", post)
        self.assertEqual((self.inv().luck, self.inv().hp), (0, 4))
        self.set_res(luck=29)                                          # p. 61: needs at least 30
        call = self.pulp_cmd("cheat_death", it(ALICE))
        self.assertNotIn("view", call[2])
        self.assertIn("at least 30 Luck", text_of(call))

    def test_shrug_fumble(self):
        prompt, press = self.spend("shrug_fumble")
        self.assertIn("Luck 50 − 10 = 40", prompt)
        self.assertIn("still fails", prompt)
        self.assertIn("Luck 50 − 10 = 40", self.public(press))
        self.assertEqual(self.inv().luck, 40)

    def test_p61_sanity_examples(self):
        prompt, press = self.spend("sanity", 8, 0)                     # loss 8 costs 16, becomes 4
        self.assertIn("a loss of 8 costs 16 Luck", prompt)
        self.assertIn("becomes 4", prompt)
        self.assertIn("8 → **4**", self.public(press))
        self.assertEqual(self.inv().luck, 34)
        self.assertEqual(self.inv().san, 45)                           # SAN itself is not changed
        self.give("resilient")
        self.set_res(luck=50)
        prompt, press = self.spend("sanity", 20, 5)                    # 20 -> 10 for 40, Resilient 5 for 5
        self.assertIn("a loss of 20 costs 40 Luck", prompt)
        self.assertIn("10 − 5 = 5", prompt)
        self.assertIn("Luck 50 − 45 = 5", prompt)
        self.assertIn("20 → **5**", self.public(press))
        self.assertEqual(self.inv().luck, 5)

    def test_p61_staying_conscious_three_rounds(self):
        costs = []
        for n in (1, 2, 3):
            before = self.inv().luck
            prompt, press = self.spend("conscious", n)
            self.assertIn("1, 2, 4", prompt)
            costs.append(before - self.inv().luck)
        self.assertEqual(costs, [1, 2, 4])                              # 1 + 2 + 4
        self.assertEqual(self.inv().luck, 43)

    def test_talent_luck(self):
        self.give("tough_guy")
        self.give("keen_vision")
        auto = self.arun(self.pulp._talent_luck_choices(it(ALICE), ""))
        self.assertEqual([c.value for c in auto], ["tough_guy"])        # only talents with a Luck cost
        prompt, press = self.spend("talent_luck", "tough_guy")
        self.assertIn("the bot takes the Luck: 50 − 10 = 40", prompt)     # lane T1 (T2b)
        self.assertIn("Tough Guy", self.public(press))
        self.assertEqual(self.inv().luck, 40)
        call = self.pulp_cmd("talent_luck", it(ALICE), "keen_vision")
        self.assertNotIn("view", call[2])
        self.assertIn("no fixed Luck cost", text_of(call))

    def test_p62_recover_outside_and_inside_a_campaign(self):
        self.set_res(luck=4)
        feed(36, 3, 7)                                                 # p. 62: Luck 4, roll 36: 2D10+10
        text = text_of(self.pulp_cmd("recover", it(ALICE)))
        self.assertIn("1D100 rolled 36 against Luck 4 — higher", text)
        self.assertIn("2D10+10: 3 + 7 + 10", text)
        self.assertIn("Luck 4 + 20 = 24", text)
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
        self.assertIn("**Dying.**", text_of(self.pulp_cmd("wound", it(ALICE), 18)))   # Jack, p. 66
        self.assertIn("**Dead.**", text_of(self.pulp_cmd("wound", it(ALICE), 22)))
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, {**FULL, "CON": 85, "SIZ": 85})  # 34
        self.set_res(hp=17)
        text = text_of(self.pulp_cmd("wound", it(ALICE), 19))
        self.assertIn("**Dying.**", text)
        self.assertIn("HP 17 − 19 → 0", text)
        self.assertIn("nothing on the sheet was changed", text)
        self.assertEqual(self.inv().hp, 17)
        self.assertIn("CON roll", text_of(self.pulp_cmd("wound", it(ALICE), 17)))
        self.assertIn("Just hurt", text_of(self.pulp_cmd("wound", it(ALICE), 3)))

    def test_heal_personal_and_campaign(self):
        self.set_res(hp=10)
        feed(3)
        text = text_of(self.pulp_cmd("heal", it(ALICE), choice("first_aid")))
        self.assertIn("1D4 rolled 3", text)
        self.assertIn("HP 10 + 3 = 13", text)
        self.assertEqual(self.inv().hp, 13)
        text = text_of(self.pulp_cmd("heal", it(ALICE), choice("medicine"), True))
        self.assertIn("Extreme success heals the full 4", text)
        self.assertEqual(self.inv().hp, 17)
        self.give("quick_healer")
        self.set_res(hp=22)
        text = text_of(self.pulp_cmd("heal", it(ALICE), choice("natural"), False, True))   # 3 + 1 Medicine
        self.assertIn("= 4 hit points", text)
        self.assertIn("HP 22 + 4 would be 26", text)
        self.assertEqual(self.inv().hp, 24)
        cid = self.campaign()
        camp_before = tuple(self.campaign_values(cid))
        feed(2)
        text = text_of(self.pulp_cmd("heal", it(ALICE, TABLE), choice("first_aid")))
        self.assertIn("ask them to add 0 HP", text)        # CX2: at the maximum (24 of 24) the gain is 0, not the 2 rolled
        self.assertEqual(tuple(self.campaign_values(cid)), camp_before)       # the Keeper applies it
        self.assertEqual(self.inv().hp, 24)

    def test_tables_are_public(self):
        feed(6)
        call = self.pulp_cmd("table", it(ALICE), choice("bout_real_time"))
        self.assertFalse(call[2]["ephemeral"])
        self.assertIn("rolled 6 → **Flee in panic**", text_of(call))
        feed(20)
        text = text_of(self.pulp_cmd("table", it(ALICE), choice("insane_talents")))
        self.assertIn("Insane skill augmentation", text)
        self.assertIn("talent_add kind:insane", text)
        feed(4)
        self.assertIn("Failed Casting", text_of(self.pulp_cmd("table", it(ALICE), choice("failed_casting"))))
        feed(2)
        self.assertIn("Summary", text_of(self.pulp_cmd("table", it(ALICE), choice("bout_summary"))))
        feed(1, 1, 1, 1, 3, 2)                                         # Keen Vision; a repeat; then table 3 roll 2
        text = text_of(self.pulp_cmd("table", it(ALICE), choice("random_talents")))
        self.assertIn("1D4 1 (Physical Talents), 1D10 1 → **Keen Vision**", text)
        self.assertEqual(text.count("• "), 2)

    def test_talents_list_add_remove(self):
        self.assertIn("No talents yet", text_of(self.pulp_cmd("talents", it(ALICE))))
        text = text_of(self.pulp_cmd("talent_add", it(ALICE), "keen_vision", choice("pulp")))
        self.assertIn("Added **Keen Vision** (pulp talent)", text)
        text = text_of(self.pulp_cmd("talent_add", it(ALICE), "insane_strength", choice("insane")))
        self.assertIn("insane talent", text)
        listing = text_of(self.pulp_cmd("talents", it(ALICE)))
        self.assertIn("Keen Vision", listing)
        self.assertIn("Insane strength", listing)
        ask = it(ALICE)
        ask.namespace = SimpleNamespace(kind=choice("insane"))
        names = [c.value for c in self.arun(self.pulp._talent_add_choices(ask, ""))]
        self.assertNotIn("insane_strength", names)                      # already held
        self.assertIn("insane_power", names)
        self.assertTrue(len(names) <= 25)
        text = text_of(self.pulp_cmd("talent_remove", it(ALICE), "keen_vision"))
        self.assertIn("Removed **Keen Vision**", text)
        self.assertEqual(self.inv().talents, ("insane_strength",))
        self.assertIn("already has", text_of(self.pulp_cmd("talent_add", it(ALICE), "insane_strength",
                                                         choice("insane"))))

    def test_reference_topics_in_every_language(self):
        from cocbot.preferences import set_language
        from cocbot.ui.pulp_text import REFERENCE_TOPICS
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            for topic in REFERENCE_TOPICS:
                with self.subTest(lang=lang, topic=topic):
                    text = text_of(self.pulp_cmd("reference", it(ALICE), choice(topic)))
                    self.assertTrue(text)
                    self.assertLessEqual(len(text), 2000)

    def test_standard_7e_hero_is_refused_politely(self):
        before = self.inv(self.bob_id)
        for name, args in (("scratch", ()), ("cheat_death", ()), ("shrug_fumble", ()), ("sanity", (8, 0)),
                           ("conscious", (1,)), ("talent_luck", ("tough_guy",)), ("recover", ()), ("wound", (5,)),
                           ("heal", (choice("first_aid"),)), ("talents", ()),
                           ("talent_add", ("keen_vision", choice("pulp")))):
            with self.subTest(command=name):
                call = self.pulp_cmd(name, it(BOB), *args)
                self.assertNotIn("view", call[2])
                self.assertTrue(call[2]["ephemeral"])
                self.assertIn("standard Call of Cthulhu 7e investigator", text_of(call))
        after = self.inv(self.bob_id)
        self.assertEqual((after.luck, after.hp_current, after.talents), (before.luck, before.hp_current, ()))
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM pulp_events").fetchone()[0], 0)

    def test_no_hero_and_keeper_in_campaign_channel(self):
        call = self.pulp_cmd("scratch", it(KEEPER))
        self.assertIn("No investigator here", text_of(call))
        self.campaign()
        call = self.pulp_cmd("scratch", it(KEEPER, TABLE))
        self.assertIn("not playing in this channel's campaign", text_of(call))

    # --- campaign rules ----------------------------------------------------------------------------------
    def test_campaign_spend_uses_campaign_values(self):
        cid = self.campaign()
        with self.conn() as c:
            from cocbot.campaigns.service import CampaignService
            CampaignService(c).adjust(KEEPER, cid, self.ada_id, {"hp": 10}, confirmed=True)
        call = self.pulp_cmd("scratch", it(ALICE, TABLE))
        self.assertIn("campaign values in **Masks**", text_of(call))
        feed(5)
        post = self.public(self.confirm(call, channel=TABLE))
        self.assertIn("HP 10 + 5 = 15", post)
        self.assertIn("Masks", post)
        self.assertEqual(tuple(self.campaign_values(cid)), (30, 15))
        self.assertEqual((self.inv().luck, self.inv().hp), (50, 24))    # personal sheet untouched

    def test_campaign_rule_switches_turn_each_spend_off(self):
        self.campaign(certain_death=False, halve_sanity=False, fumble_cost=choice(0))
        for name, args, needle in (("cheat_death", (), "Avoiding Certain Death is off"),
                                   ("sanity", (8, 0), "Halving Sanity loss with Luck is off"),
                                   ("shrug_fumble", (), "cannot cancel a fumble")):
            with self.subTest(command=name):
                call = self.pulp_cmd(name, it(ALICE, TABLE), *args)
                self.assertNotIn("view", call[2])
                self.assertIn(needle, text_of(call))
        # a prompt opened before the Keeper switches the rule off is refused on Confirm
        self.keeper_cmd("rules", it(KEEPER, TABLE), certain_death=True)
        call = self.pulp_cmd("cheat_death", it(ALICE, TABLE))
        self.keeper_cmd("rules", it(KEEPER, TABLE), certain_death=False)
        press = self.confirm(call, channel=TABLE)
        self.assertIn("off in this campaign", press.response.calls[0][1][0])
        self.assertEqual(press.followup.calls, [])

    def test_fumble_cost_25_in_campaign(self):
        cid = self.campaign(fumble_cost=choice(25))
        prompt, press = self.spend("shrug_fumble", channel=TABLE)
        self.assertIn("Luck 50 − 25 = 25", prompt)
        self.assertEqual(self.campaign_values(cid)[0], 25)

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
        self.assertIn("**Ada**: 1D100 36 vs Luck 4 → 2D10+10 (3 + 7 + 10) = +20: Luck 4 → 24", post)   # CX5: the 10 shown
        self.assertEqual(self.campaign_values(cid)[0], 24)
        replay = self.confirm(call, uid=KEEPER, interaction_id=press.id, channel=TABLE)
        self.assertIn("already done", replay.response.calls[0][2]["content"])
        self.assertEqual(self.campaign_values(cid)[0], 24)

    def test_keeper_luck_recovery_needs_pulp_rules(self):
        self.campaign(pulp=False)
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        self.assertIn("standard Call of Cthulhu 7e rules", text_of(call))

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
        self.assertNotIn("normally allows it", text)            # fix round FX6: the old hint is gone
        info = it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, info))
        self.assertIn("Ruleset: Pulp Cthulhu", info.response.calls[0][2]["embed"].description)
        call = self.keeper_cmd("rules", it(ALICE, TABLE), ruleset=choice("coc7e"))   # a player cannot change it
        self.assertIn("⚠️", text_of(call))

    def test_standard_rules_summary_unchanged(self):
        from cocbot.campaigns.rules import CampaignRules
        from cocbot.i18n import render
        from cocbot.ui.keeper_text import rules_summary
        # lane Ha: the cap on starting skills (on at 80 by default) ends the summary, for either ruleset
        cap = {"en": " · starting skills capped at 80", "zh": " · 起始技能上限 80"}
        for lang in ("en", "zh"):
            self.assertEqual(rules_summary(CampaignRules(), lang),
                             render("rules_summary", lang, critical="01", fumble=render("rules_fumble_raw", lang),
                                    visibility=render("rules_vis_public", lang), luck=render("rules_off", lang))
                             + cap[lang])

    def test_keeper_console_detail_shows_archetype_and_talents(self):
        from apps.discord_bot.keeper_views import render_detail
        from apps.discord_bot.views import Ctx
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
        from cocbot.preferences import set_language
        with self.conn() as c:
            set_language(c, ALICE, "zh")
        self.assertNotIn("view", self.pulp_cmd("scratch", it(ALICE))[2])     # full HP: refused before a prompt
        self.set_res(hp=20)
        call = self.pulp_cmd("scratch", it(ALICE))
        self.assertIn("只是擦伤", text_of(call))
        self.assertIn("幸运 50 − 20 = 30", text_of(call))
        feed(4)
        self.assertIn("HP 20 + 4 = 24", self.public(self.confirm(call)))

    def test_every_new_string_has_both_languages(self):
        from cocbot.i18n import CATALOG, render
        keys = [k for k in CATALOG if k.startswith("pp_")]
        self.assertGreater(len(keys), 100)
        cjk = re.compile(r"[一-鿿]")
        for k in keys:
            en, zh = CATALOG[k]
            with self.subTest(key=k):
                fields = {f for _, f, _, _ in string.Formatter().parse(en) if f}
                self.assertEqual(fields, {f for _, f, _, _ in string.Formatter().parse(zh) if f})
                self.assertNotEqual(en, zh)
                if k not in ("pp_talent_skill_change", "pp_recover_line") or cjk.search(zh):
                    self.assertTrue(cjk.search(zh) or not re.search("[A-Za-z]{4,}", re.sub(r"\{\w+\}|\x60[^\x60]*\x60",
                                                                                            "", zh)), zh)
                for lang in ("en", "zh", "both"):
                    self.assertTrue(render(k, lang, **{f: "X" for f in fields}))

    def test_discord_limits(self):
        cmds = self.bot.tree.get_commands()
        self.assertLessEqual(len(cmds), 100)

        def leaves(c):
            return list(c.commands) if hasattr(c, "commands") else [c]
        for c in cmds:
            self.assertLessEqual(len(c.description), 100)
            if hasattr(c, "commands"):
                self.assertLessEqual(len(c.commands), 25, c.name)
            for leaf in leaves(c):
                with self.subTest(command=f"{c.name} {leaf.name}"):
                    self.assertLessEqual(len(leaf.description), 100)
                    self.assertLessEqual(len(leaf.parameters), 25)
                    for p in leaf.parameters:
                        self.assertLessEqual(len(p.description or ""), 100)
                        self.assertLessEqual(len(p.choices), 25)
                        for ch in p.choices:
                            self.assertLessEqual(len(ch.name), 100)
        names = [c.name for c in cmds]
        self.assertIn("pulp", names)
        self.assertIn("adjust", names)                              # lane Rs1: walked above with the others

    def test_unknown_default_ruleset_stops_start_up(self):
        from apps.discord_bot.main import check_default_ruleset
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulpy"}):
            with self.assertRaises(SystemExit) as cm:
                check_default_ruleset()
        self.assertIn("coc7e", str(cm.exception))
        self.assertIn("pulp", str(cm.exception))
        for ok in ("", "pulp", "coc7e"):
            with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ok}):
                check_default_ruleset()


if __name__ == "__main__":
    unittest.main()
