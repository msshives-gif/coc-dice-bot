"""`/pulp sanity halve:False`: the Resilient talent used alone, without halving first.

Expected values: the talent's entry in the book (docs/PULP.md 2.5 and 1.8: Luck removes Sanity loss one
for one) and the halving rule (twice the loss, half rounded down). The default (halving first) is pinned
unchanged beside it.
"""
import json
import unittest

from cocbot.characters.service import InvalidState, ValidationError
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_fix3 import ALICE, BOB, CH, GUILD, LOUNGE, Fix3Base, code


class _PlayHelpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "give", "pulp_cmd", "confirm", "spend", "public"):
    setattr(_PlayHelpers, _name, getattr(play.PulpDiscordTests, _name))   # helpers only, no tests collected twice


class ResilientAloneTests(Fix3Base):
    def spend(self, loss, points, halve, user=ALICE, channel=LOUNGE, **kw):
        return self.pulp.halve_sanity(user, loss, points, guild_id=GUILD, channel_id=channel, halve=halve, **kw)

    def preview(self, loss, points, halve, channel=LOUNGE):
        return self.pulp.preview(ALICE, "halve_sanity", GUILD, channel, loss=loss, use_resilient=points, halve=halve)

    def test_resilient_alone_is_one_luck_per_point_on_the_full_loss(self):
        ada = self.hero()                                               # Luck 50, has Resilient
        p = self.preview(5, 3, False)
        self.assertEqual((p.cost, p.halve_cost, p.halved, p.halve_allowed, p.sanity_half, p.sanity_loss_after),
                         (3, 0, False, True, 5, 2))
        res = self.spend(5, 3, False, expect=p.expected())
        self.assertEqual((res.luck_cost, res.halved, res.resilient_points, res.sanity_loss, res.sanity_loss_after),
                         (3, False, 3, 5, 2))
        self.assertEqual(self.inv.get(ALICE, ada.id).luck, 47)

    def test_the_whole_loss_can_be_bought_off(self):
        ada = self.hero()
        res = self.spend(7, 7, False)
        self.assertEqual((res.luck_cost, res.sanity_loss_after), (7, 0))
        self.assertEqual(self.inv.get(ALICE, ada.id).luck, 43)

    def test_default_still_halves_first(self):
        ada = self.hero()
        res = self.pulp.halve_sanity(ALICE, 5, 1, guild_id=GUILD, channel_id=LOUNGE)   # 5 -> 2 for 10, then 1 for 1
        self.assertEqual((res.luck_cost, res.halved, res.sanity_loss_after), (11, True, 1))
        self.assertEqual(self.inv.get(ALICE, ada.id).luck, 39)

    def test_refusals_write_nothing(self):
        self.hero()
        self.ready(BOB, "Bob", "pulp", talents=("tough_guy",))          # no Resilient
        cases = (
            (lambda: self.spend(5, 0, False), ValidationError, "pulp_sanity_nothing"),      # nothing asked for
            (lambda: self.spend(5, 6, False), ValidationError, "pulp_resilient_range"),     # more than the loss
            (lambda: self.spend(5, 2, False, user=BOB), InvalidState, "pulp_no_resilient"),
        )
        for run, exc, expected in cases:
            with self.subTest(code=expected):
                before = self.counts()
                with self.assertRaises(exc) as e:
                    run()
                self.assertEqual(code(e), expected)
                self.assertEqual(self.counts(), before)

    def test_a_prompt_for_resilient_alone_cannot_run_the_halving(self):
        ada = self.hero()
        p = self.preview(8, 3, False)                                   # shows 3 Luck
        with self.assertRaises(InvalidState) as e:
            self.spend(8, 3, True, expect=p.expected())                 # halving first would charge 16 + 3
        self.assertEqual(code(e), "pulp_changed")
        self.assertEqual(self.inv.get(ALICE, ada.id).luck, 50)

    def test_campaign_with_halving_off_ignores_the_choice(self):
        ada, camp = self.seated(pulp_halve_san=False)                   # campaign Luck 60
        for halve in (True, False):
            with self.subTest(halve=halve):
                p = self.preview(4, 2, halve, channel=CH)
                self.assertEqual((p.cost, p.halved, p.halve_allowed), (2, False, False))
        with self.assertRaises(InvalidState) as e:
            self.preview(4, 0, False, channel=CH)
        self.assertEqual(code(e), "pulp_halve_off")

    def test_texts_say_which_case_it_is(self):
        self.hero()
        alone = T.confirm_text(self.preview(5, 3, False), "en")
        self.assertIn("Resilient talent alone", alone)
        self.assertNotIn("off in this campaign", alone)
        self.assertIn("5 − 3 = 2", alone)
        self.assertIn("Luck 50 − 3 = 47", alone)
        halved = T.confirm_text(self.preview(5, 1, True), "en")
        self.assertIn("a loss of 5 costs 10 Luck", halved)
        self.assertNotIn("Resilient talent alone", halved)
        for lang in ("zh", "both"):
            self.assertTrue(T.confirm_text(self.preview(5, 3, False), lang))
        res = self.spend(5, 3, False)
        out = T.outcome_text(res, "en")
        self.assertIn("5 → **2**", out)
        detail = T.pulp_event_detail("pulp_halve_sanity", json.dumps({"sanity_loss": 5, "sanity_loss_after": 2,
                                                                     "halved": False, "resilient_points": 3}), "en")
        self.assertIn("Resilient 3", detail)
        self.assertNotIn("halved", detail)

    def test_campaign_text_when_halving_is_off(self):
        self.seated(pulp_halve_san=False)
        text = T.confirm_text(self.preview(4, 2, True, channel=CH), "en")
        self.assertIn("off in this campaign", text)
        self.assertNotIn("Resilient talent alone", text)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ResilientAloneCommandTests(_PlayHelpers):
    """The /pulp sanity command passes the halve option to the prompt and to the action."""

    def test_command_with_halve_false(self):
        self.give("resilient")
        prompt, press = self.spend("sanity", 6, 4, False)
        self.assertIn("Resilient talent alone", prompt)
        self.assertIn("Luck 50 − 4 = 46", prompt)
        self.assertIn("6 → **2**", self.public(press))
        self.assertEqual(self.inv().luck, 46)

    def test_command_default_halves(self):
        self.give("resilient")
        prompt, press = self.spend("sanity", 6, 1)
        self.assertIn("a loss of 6 costs 12 Luck", prompt)
        self.assertIn("6 → **2**", self.public(press))
        self.assertEqual(self.inv().luck, 37)

    def test_command_without_halving_or_points_is_refused(self):
        call = self.pulp_cmd("sanity", play.it(play.ALICE), 6, 0, False)
        self.assertNotIn("view", call[2])
        self.assertIn("Nothing to do", play.text_of(call))
        self.assertEqual(self.inv().luck, 50)
