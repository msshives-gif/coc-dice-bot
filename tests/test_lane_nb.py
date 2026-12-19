"""Lane Nb: the next step offered on a result, pressed once.

Ada (Pulp, in Masks at TABLE): HP 24 at most, Luck 50. By hand: Brawl 25 fumbles on 96-100 (99 here); First Aid 30 is an
Extreme success at 06 or less (05 here), which heals the full 4 (10 -> 14); a hit of 12 on 24 is half the maximum with
the hero still above 0, so a CON roll; ignoring a fumble costs 10 (50 -> 40), staying conscious for round 1 costs 1.
"""
import unittest
from types import SimpleNamespace

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_lane_rs import ALICE, TABLE


class Message:
    def __init__(self, fail=False):
        self.edits, self.fail = [], fail

    async def edit(self, **kw):
        if self.fail:
            import discord
            raise discord.HTTPException(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")
        self.edits.append(kw)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LaneNbTests(rs.RsBase):
    confirm = play.PulpDiscordTests.confirm
    pulp_cmd = play.PulpDiscordTests.pulp_cmd

    def setUp(self):
        super().setUp()
        self.put(hp=24, luck=50)

    def check(self, subject, natural):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, subject, 0, None, True, False, None))
        (call,) = i.response.calls
        return call[2].get("view")

    def press(self, button, message=None):
        i = play.it(ALICE, TABLE, message=message or Message())
        self.arun(button.callback(i))
        return i

    def test_n1_fumble_ignored_once(self):
        view = self.check("Brawl", 99)
        self.assertIn("10 Luck", view.fumble_button.label)
        msg = Message()
        prompt = self.press(view.fumble_button, msg).response.calls[0]
        self.confirm(prompt, channel=TABLE)
        self.assertEqual(self.values()[3], 40)
        self.assertIn("fumble was ignored", msg.edits[-1]["embed"].description)
        self.assertIsNone(msg.edits[-1]["view"])                    # no button left on the roll
        again = self.press(view.fumble_button).response.calls[0]     # the old button: the stored result only
        self.confirm(again, channel=TABLE)
        self.assertEqual(self.values()[3], 40)

    def test_n2_first_aid_heals_once(self):
        self.put(hp=10)
        view = self.check("First Aid", 5)
        msg = Message()
        call = self.press(view.heal_button, msg).response.calls[0]
        self.assertFalse(call[2].get("ephemeral"))
        self.assertEqual(self.values()[0], 14)
        self.assertIsNone(msg.edits[-1]["view"])
        again = self.press(view.heal_button).response.calls[0]
        self.assertIn("already done", play.text_of(again))
        self.assertEqual(self.values()[0], 14)

    def wound(self):
        self.put(hp=24)
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)
        return call[2]["view"]

    def test_n3_roll_con_once(self):
        view = self.wound()
        play.feed(0, 3)
        posted = self.press(view.con_button).response.calls[0]
        self.assertIn("CON", posted[2]["embed"].description + str(posted[2]["embed"].title))
        again = self.press(view.conscious_button).response.calls[0]
        self.assertIn("used already", play.text_of(again))

    def test_n3_stay_conscious_costs_round_one(self):
        view = self.wound()
        prompt = self.press(view.conscious_button).response.calls[0]
        self.confirm(prompt, channel=TABLE)
        self.assertEqual(self.values()[3], 49)

    def test_n4_cheat_death_offers_sanity_roll(self):
        prompt = self.pulp_cmd("cheat_death", play.it(ALICE, TABLE))
        press = self.confirm(prompt, channel=TABLE)
        (args, kw), = press.followup.calls
        self.assertIn("Sanity roll follows", args[0])
        play.feed(0, 8)
        posted = self.press(kw["view"].san_button).response.calls[0]
        self.assertIsNotNone(posted[2]["view"].sanity_button)        # the Keeper's "Sanity loss" button
        self.assertIn("used already", play.text_of(self.press(kw["view"].san_button).response.calls[0]))

    def test_n6_luck_spend_on_an_uneditable_message_is_posted(self):
        view = self.check("Brawl", 30)
        opened = self.press(view.luck_button, Message(fail=True)).response.calls[0]
        press = play.it(ALICE, TABLE)
        self.arun(opened[2]["view"].option_buttons[0].callback(press))
        (args, kw), = press.followup.calls
        self.assertFalse(kw.get("ephemeral", False))
        self.assertIn("Correction", args[0])
        self.assertIn("Regular success", args[0])


if __name__ == "__main__":
    unittest.main()
