"""Closing sweep C: combat defects found by the third sweep that are likely to come back.

Ada (Pulp, 24 HP, Luck 50, Brawl 60 with a kitchen knife) and Erin (Pulp, 24 HP) in Masks; Bob (standard 7e) is not
in Masks. Expected values are worked out by hand from the dice fed in.
"""
import unittest

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests.test_lane_nb import Message
from tests.test_lane_rs import ALICE, BOB, ERIN, GUILD, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ClosingCTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")

    def check(self, skill, *dice, **opts):
        play.feed(*dice)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill, **opts))
        return i

    def press(self, button, uid=ALICE, *dice):
        i = play.it(uid, TABLE, message=Message())
        play.feed(*dice)
        self.arun(button.callback(i))
        return i

    def test_an_outsiders_roll_in_a_campaign_channel_acts_as_a_personal_roll(self):
        # C-1: Bob is not in Masks; his Brawl 11 (base 25: Hard) offers unarmed damage, and the button rolls it
        # (1D3 [2] + DB 1D4 [2] = 4) instead of saying Bob "no longer plays" in Masks
        play.feed(1, 1)
        i = play.it(BOB, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", weapon="unarmed"))
        view = i.response.calls[0][2]["view"]
        out = play.text_of(self.press(view.damage_buttons[0], BOB, 2, 2).response.calls[0])
        self.assertIn("= **4**", out)
        self.assertNotIn("no longer plays", out)
        # fix run FXCLC, C-3: his several shots are a personal roll too: their damage post belongs to no campaign
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            SheetRestService(c).add_weapon(BOB, self.bob_id, name=".38 revolver", skill="Handgun", damage="1D10",
                                           attacks="1 (3)", ammo="6")
        play.feed(1, 2, 0, 5, 5, 0, 3, 7)
        self.arun(self.bot.tree.get_command("check").callback(play.it(BOB, TABLE), "Handgun", shots=2,
                                                              weapon=".38 revolver"))
        self.assertEqual(self.q("SELECT campaign_id FROM combat_damage ORDER BY damage_id DESC LIMIT 1"), [(None,)])

    def test_tough_guy_after_an_applied_hit_is_revert_pay_then_enter_it_whole(self):
        # fix run FXCLC, C-1 (Pulp Cthulhu p. 24): the Keeper takes 12 off (24 -> 12); the confirmation tells the route
        # and gives nothing back; the Keeper reverts (24), Ada pays (Luck 50 -> 40: no line now) and enters the whole
        # hit of 12 with 5 off on the receipt: 7 lost, 17 left
        from cocbot.campaigns.service import CampaignService
        play.PulpDiscordTests.give(self, "tough_guy")
        self.kadjust("Ada", hp="-12")
        line = "If that hit was already applied, the Keeper reverts it in History first"
        self.assertIn(line, play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE, TABLE), "tough_guy")))
        hit = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='hp'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, hit)
        call = self.pulp_cmd("talent_luck", play.it(ALICE, TABLE), "tough_guy")
        self.assertNotIn(line, play.text_of(call))
        done = play.it(ALICE, TABLE)
        self.arun(call[2]["view"].confirm_button.callback(done))
        self.assertEqual(self.values()[0], 24)
        self.assertEqual(self.values()[3], 40)
        self.arun(done.response.calls[0][2]["view"].submit(play.it(ALICE, TABLE, message=Message()), "12", "5"))
        self.assertEqual(self.values()[0], 17)

    def test_heavy_hitter_paid_again_after_its_give_back_counts_once(self):
        # C-6: Ada (04) and Erin (05) fight back with Brawl 60; Ada pays Heavy Hitter, a Keeper says Erin attacked, so
        # the 10 Luck comes back; Ada wins the tie with 3 Luck and pays again (37): that payment counts and a third is
        # refused, so the knife adds Heavy Hitter's 1D4: 1D4 [2] + 1D4 [2] + DB 1D4 [2] = 6
        from cocbot.characters.service import InvalidState, InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Brawl", 60)
        play.PulpDiscordTests.give(self, "heavy_hitter")

        def pay(key):
            with self.conn() as c:
                PulpService(c).talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE, request_id=key)

        def views(i):
            return [k["view"] for k in [c[2] for c in i.response.calls] + [k for _, k in i.followup.calls]
                    if k.get("view") is not None]
        first = self.check("Brawl", 4, 0, opposed=True, weapon="Kitchen knife")
        modal = self.press(first.response.calls[0][2]["view"].against_button, ERIN).response.calls[0][1][0]
        set_input(modal.subject, "Brawl")
        set_input(modal.dice, "0")
        asked = play.it(ERIN, TABLE)
        self.arun(modal.on_submit(asked))                           # batch 15, lane W: Erin fights back unarmed
        pick = asked.response.calls[0][2]["view"]
        pick.select._values = ["unarmed"]
        play.feed(5, 0)
        answer = play.it(ERIN, TABLE)
        self.arun(pick.select.callback(answer))
        pay("one")
        swap = self.press(next(v.swap_button for v in views(answer) if getattr(v, "swap_button", None)), KEEPER)
        tie = self.press(next(v.luck_button for v in views(swap) if getattr(v, "luck_button", None)))
        pay("two")
        self.assertEqual(self.values()[3], 37)
        with self.assertRaises(InvalidState):
            pay("three")
        damage = next(v.damage_buttons[0] for v in views(tie) if getattr(v, "damage_buttons", None))
        self.assertIn("= **6**", play.text_of(self.press(damage, ALICE, 2, 2, 2).response.calls[0]))


class PulpLuckToOneTests(unittest.TestCase):
    def test_pulp_luck_buys_01_at_hard_and_extreme(self):
        # C-10 (Pulp Cthulhu p. 62): Medicine 1, rolled 20: 01 for 19 Luck is an Extreme success at every required level
        from cocbot.mechanics.checks import RAW_RULES, SuccessLevel
        from cocbot.rolls.rules import RollFacts, luck_options
        for difficulty in ("regular", "hard", "extreme"):
            facts = RollFacts("skill", "medicine", True, "original", 20, SuccessLevel.FAIL, 1, difficulty, 0,
                              RAW_RULES, True, "campaign", pulp=True)
            self.assertEqual([(o.cost, o.effective, o.level) for o in luck_options(facts, 50)],
                             [(19, 1, SuccessLevel.EXTREME)], difficulty)
        # fix run FXCLC, C-4 (docs/ROLLS.md "Target values"): a target of 0 (Cthulhu Mythos 0) has nothing to buy
        facts = RollFacts("skill", "cthulhu_mythos", True, "original", 20, SuccessLevel.FAIL, 0, "regular", 0,
                          RAW_RULES, True, "campaign", pulp=True)
        self.assertEqual(luck_options(facts, 50), [])

    def test_a_chainsaw_by_its_whole_name_only(self):
        # fix run FXCLC, C-2 (Keeper Rulebook p. 406): a word in a name does not make a chainsaw
        from cocbot.combat import is_chainsaw
        self.assertEqual([is_chainsaw(n) for n in ("Chainsaw", "电锯", "Chainsaw Charlie's knife", "Chainsaw prop")],
                         [True, True, False, False])
