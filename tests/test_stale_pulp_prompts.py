"""Stale prompts during Pulp play and creation. Mocked interactions against
a real temporary database, with the helpers of tests/test_pulp_discord_play.py and
tests/test_pulp_discord_creation.py.

Expected values: Luck costs from docs/PULP.md (2.3 all Luck, 2.4 fumble 10 or the campaign's 25, 2.6
1, 2, 4...), the stored prompt (execute it or do nothing)
and the English-mode output of the same roll (bilingual mode shows English-only data
once, so it carries each talent name as often as English mode does). Skipped without discord.py.
"""
import unittest
from unittest import mock

from tests import test_pulp_discord_creation as creation
from tests import test_pulp_discord_play as play
from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD
from tests.test_pulp_discord_play import ALICE, FULL, GUILD, KEEPER, TABLE, it, text_of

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
class StalePulpPromptsPlayTests(_Play):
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

    def test_cheat_death_prompt_for_ada_never_charges_bea(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self.set_res(luck=40)                                           # Ada 40, Bea 75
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
        self.rules(cid, pulp_fumble_cost=25)
        self.refused(self.confirm(call, channel=TABLE))
        self.assertEqual(self.campaign_values(cid)[0], 50)


    def test_wound_with_a_maximum_of_zero_answers_politely(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, {"CON": 1, "SIZ": 1})
        interaction = it(ALICE)
        call = self.pulp_cmd("wound", interaction, 1)                   # raised ValueError before
        self.assertIn("hit point maximum of 0", text_of(call))
        self.assertTrue(call[2].get("ephemeral"))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class StalePulpPromptsCreationTests(_Creation):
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

    def random_content(self, lang):
        from apps.discord_bot.creation import pulp_creation_views as P
        from cocbot.characters.service import InvestigatorService
        inv_id = self.pulp_hero(name=f"Ada {lang}")
        with self.svc() as conn:
            InvestigatorService(conn).set_talents_allowed(ALICE, inv_id, 4)       # planted: four talents
        _, view = self.step(inv_id, "talents", lang=lang)
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 2, 2, 2, 3, 3, 4, 4])):
            _, _, kw = self.click(view.random_button.callback)
        from apps.discord_bot.creation.pulp_talent_choice import CreationChoice
        for _ in range(4):
            prompt = kw["view"]
            if not isinstance(prompt, CreationChoice):
                break
            self.assertFalse(self.inv(inv_id).talents)
            menu = next((b for b in prompt.children if hasattr(b, "options")), None)
            _, _, kw = self.click(prompt.choose, menu.options[0].value if menu else "Radio")
        self.assertEqual(len(self.inv(inv_id).talents), 4)
        return kw["content"]

    def test_random_roll_shows_each_talent_as_often_as_english(self):
        from cocbot.pulp import data
        english = self.random_content("en")
        both = self.random_content("both")
        rolled = [t.name for t in data.talents().values() if (t.table, t.roll) in
                  {("physical", 2), ("mental", 2), ("combat", 3), ("miscellaneous", 4)}]
        self.assertEqual(len(rolled), 4)
        for name in rolled:                                             # Quick Healer (D4 1, D10 2)
            self.assertEqual(both.count(name), english.count(name), name)
            self.assertEqual(english.count(name), 2, name)              # the roll line and the saved list
        self.assertLessEqual(len(both), 2000)


if __name__ == "__main__":
    unittest.main()
