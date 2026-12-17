"""Fix round 3 (DX1-DX10 of the fix-round-3 review thread), Discord side: mocked interactions against
a real temporary database, with the helpers of tests/test_pulp_discord_play.py and
tests/test_pulp_discord_creation.py.

Expected values: Luck costs from docs/PULP.md (2.3 all Luck, 2.4 fumble 10 or the campaign's 25, 2.6
1, 2, 4...), the review thread's repair statements (DX1: the stored prompt is executed or nothing; DX3,
DX5-DX7), and for DX6 the English-mode output of the same roll (bilingual mode shows English-only data
once, so it carries each talent name as often as English mode does). Skipped without discord.py.
"""
import unittest
from unittest import mock

from tests import test_pulp_discord_creation as creation
from tests import test_pulp_discord_play as play
from tests.helpers import SeqRandom
from tests.test_discord_layer import HAVE_DISCORD, fake_interaction
from tests.test_pulp_discord_play import ALICE, FULL, GUILD, KEEPER, TABLE, choice, feed, it, text_of
from cocbot.i18n import render

CHANGED = "This changed since the prompt"


def _borrow(cls, source, names):
    for name in names:
        setattr(cls, name, getattr(source, name))     # helpers only: the source's tests are not collected here
    return cls


class _Play(unittest.TestCase):
    pass


class _Creation(unittest.TestCase):
    pass


_borrow(_Play, play.PulpDiscordTests, ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd",
                                        "keeper_cmd", "confirm", "spend", "public", "campaign", "campaign_values"))
_borrow(_Creation, creation.PulpDiscordTests, ("setUp", "tearDown", "arun", "build", "sub", "ctx", "svc", "inv",
                                                "click", "step", "pulp_hero"))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Fix3PlayTests(_Play):
    def set_campaign(self, cid, **values):
        with self.conn() as c:
            for k, v in values.items():
                c.execute(f"UPDATE campaign_investigators SET {k}=? WHERE campaign_id=?", (v, cid))
            c.commit()

    def rules(self, cid, **changes):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, cid, **changes)

    def counts(self):
        with self.conn() as c:
            return tuple(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("pulp_events", "campaign_events"))

    def refused(self, press):
        self.assertIn(CHANGED, text_of(press.response.calls[0]))
        self.assertTrue(press.response.calls[0][2].get("ephemeral"))
        self.assertTrue(all(k.get("ephemeral") for _, k in press.followup.calls))

    # --- DX1 ----------------------------------------------------------------------------------------
    def test_cheat_death_prompt_for_ada_never_charges_bea(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self.set_res(luck=40)                                           # T2 input: Ada 40, Bea 75
        call = self.pulp_cmd("cheat_death", it(ALICE))
        self.assertIn("Ada", text_of(call))
        with self.conn() as c:
            svc = InvestigatorService(c)
            bea = svc.create(ALICE, "Bea", ruleset="pulp")
            PulpService(c).set_archetype(ALICE, bea.id, "beefcake")
            svc.set_characteristics(ALICE, bea.id, {**FULL, "LUCK": 75})
            bea_id = svc.finalize(ALICE, bea.id).id
            svc.select(ALICE, bea_id, GUILD)
        before = self.counts()
        self.refused(self.confirm(call))
        self.assertEqual((self.inv().luck, self.inv(bea_id).luck, self.counts()), (40, 75, before))

    def test_campaign_fumble_cost_raised_between_prompt_and_press(self):
        cid = self.campaign()
        call = self.pulp_cmd("shrug_fumble", it(ALICE, TABLE))
        self.assertIn("Luck 50 − 10 = 40", text_of(call))
        self.rules(cid, pulp_fumble_cost=25)                            # T2 input
        self.refused(self.confirm(call, channel=TABLE))
        self.assertEqual(self.campaign_values(cid)[0], 50)

    def test_planted_next_round_prompt_after_luck_changed(self):
        self.set_res(luck=60)
        first = self.confirm(self.pulp_cmd("conscious", it(ALICE), 1))
        self.assertEqual(self.inv().luck, 59)
        opener = it(ALICE)
        self.arun(first.response.calls[0][2]["view"].next_button.callback(opener))
        prompt = opener.response.calls[0]
        self.assertIn("Luck 59 − 2 = 57", text_of(prompt))
        self.set_res(luck=70)                                           # the Keeper awarded Luck meanwhile
        self.refused(self.confirm(prompt))
        self.assertEqual(self.inv().luck, 70)

    def stored_private(self, cid):
        """Lane Kv: a private rule as stored before (/keeper rules no longer offers it)."""
        from tests.helpers import store_rules
        with self.conn() as c:
            store_rules(c, cid, KEEPER, roll_visibility="private")

    def test_campaign_made_private_between_prompt_and_press(self):
        """Lane Kv: a private rule stored between the prompt and the press: the outcome is posted all the same."""
        cid = self.campaign()                                           # T2 input: public at the prompt
        self.set_campaign(cid, hp=10)
        call = self.pulp_cmd("scratch", it(ALICE, TABLE))
        self.stored_private(cid)
        feed(4)
        press = self.confirm(call, channel=TABLE)
        self.assertEqual(press.response.calls[0][2]["content"], render("pp_posted", "en"))
        self.assertIn("Ada", self.public(press))
        self.assertEqual(self.campaign_values(cid)[0], 30)

    def test_campaign_made_public_between_prompt_and_press(self):
        cid = self.campaign()
        self.stored_private(cid)
        call = self.pulp_cmd("shrug_fumble", it(ALICE, TABLE))
        self.rules(cid, roll_visibility="public")                       # lane Kv: accepted by the service
        press = self.confirm(call, channel=TABLE)
        self.assertIn("Ada", self.public(press))

    def test_keeper_recovery_made_private_between_prompt_and_press(self):
        """Lane Kv: the recovery's table is posted under a stored private rule too."""
        cid = self.campaign()
        self.set_campaign(cid, luck=40)
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        self.stored_private(cid)
        feed(90, 5, 5)
        press = self.confirm(call, uid=KEEPER, channel=TABLE)
        self.assertEqual(press.response.calls[0][2]["content"], render("pp_posted", "en"))
        self.assertIn("Luck recovery for **Masks**", self.public(press))
        self.assertEqual(self.campaign_values(cid)[0], 60)

    # --- DX5 ----------------------------------------------------------------------------------------
    def test_stored_private_rule_prompt_promises_the_channel(self):
        """Lane Kv: under a stored private rule the prompts say the result is posted in the channel."""
        cid = self.campaign()
        self.stored_private(cid)
        call = self.pulp_cmd("sanity", it(ALICE, TABLE), 4, 0)          # planted: halving a Sanity loss
        text = text_of(call)
        self.assertIn("The result is posted in this channel.", text)
        self.assertNotIn("shown only to you", text)
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        self.assertIn("The results are posted as one table in this channel", text_of(call))

    # --- DX7 ----------------------------------------------------------------------------------------
    def test_wound_with_a_maximum_of_zero_answers_politely(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, {"CON": 1, "SIZ": 1})
        interaction = it(ALICE)
        call = self.pulp_cmd("wound", interaction, 1)                   # T2 input: raised ValueError before
        self.assertIn("hit point maximum of 0", text_of(call))
        self.assertTrue(call[2].get("ephemeral"))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Fix3CreationTests(_Creation):
    # --- DX3 ----------------------------------------------------------------------------------------
    def test_keep_from_an_old_panel_settles_nothing(self):
        inv_id = self.pulp_hero()                                       # DEX 50, APP 50 filled first
        _, first = self.step(inv_id)
        _, _, kw = self.click(first.take, "adventurer", "DEX")
        panel1 = kw["view"]
        self.assertEqual(panel1.keep_button.label, "Keep DEX 50")
        _, second = self.step(inv_id)                                   # another panel
        self.click(second.take, "adventurer", "APP")
        kind, args, kw = self.click(panel1.keep_button.callback)
        self.assertIn("out of date", args[0] if args else kw.get("content", ""))
        inv = self.inv(inv_id)
        self.assertEqual((inv.core_characteristic, bool(inv.core_pending)), ("APP", True))

    # --- DX6 ----------------------------------------------------------------------------------------
    def random_content(self, lang):
        from apps.discord_bot import pulp_creation_views as P
        from cocbot.characters.service import InvestigatorService
        inv_id = self.pulp_hero(name=f"Ada {lang}")
        with self.svc() as conn:
            InvestigatorService(conn).set_talents_allowed(ALICE, inv_id, 4)       # planted: four talents
        _, view = self.step(inv_id, "talents", lang=lang)
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 2, 2, 2, 3, 3, 4, 4])):
            _, _, kw = self.click(view._random)
        return kw["content"]

    def test_random_roll_shows_each_talent_as_often_as_english(self):
        from cocbot.pulp import data
        english = self.random_content("en")
        both = self.random_content("both")
        rolled = [t.name for t in data.talents().values() if (t.table, t.roll) in
                  {("physical", 2), ("mental", 2), ("combat", 3), ("miscellaneous", 4)}]
        self.assertEqual(len(rolled), 4)
        for name in rolled:                                             # T2 input: Quick Healer (D4 1, D10 2)
            self.assertEqual(both.count(name), english.count(name), name)
            self.assertEqual(english.count(name), 2, name)              # the roll line and the saved list
        self.assertLessEqual(len(both), 2000)


if __name__ == "__main__":
    unittest.main()
