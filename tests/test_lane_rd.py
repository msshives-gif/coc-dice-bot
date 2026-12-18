"""Lane Rd: /roll takes sums of terms (`1d3+1d4`, `2d6-1+1d4`) and `db`, the active investigator's damage bonus.

Expected lines are written here by hand from the brief (D3: `1d8 [5] + DB 1d4 [3] = 8`). Mocked interactions, a real
temporary database (tests.test_pulp_discord_play's fixtures: Ada, STR 60 + SIZ 65, damage bonus +1D4).
"""
import unittest

from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD

ALICE, BOB, LOUNGE, GUILD = play.ALICE, play.BOB, play.LOUNGE, play.GUILD
NOBODY = 555555555555555555         # no investigator at all


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RollTermsTests(unittest.TestCase):
    setUp = play.PulpDiscordTests.setUp
    tearDown = play.PulpDiscordTests.tearDown
    arun = play.PulpDiscordTests.arun
    conn = play.PulpDiscordTests.conn

    def roll(self, who, expr, *dice):
        play.feed(*dice)
        i = play.it(who, LOUNGE)
        self.arun(self.bot.tree.get_command("roll").callback(i, expr, False))
        (call,) = i.response.calls
        return call

    def test_sums_of_dice_show_each_term_and_the_total(self):
        self.assertEqual(self.roll(ALICE, "1d3+1d4", 2, 4),
                         ("send_message", ("🎲 `1d3+1d4` → 1d3 [2] + 1d4 [4] = **6**",), {}))
        self.assertEqual(self.roll(ALICE, "2D6 - 1 + d4", 3, 5, 1),
                         ("send_message", ("🎲 `2D6 - 1 + d4` → 2d6 [3, 5] - 1 + d4 [1] = **8**",), {}))

    def test_db_rolls_the_investigators_damage_bonus_dice_or_number(self):
        self.assertEqual(self.roll(ALICE, "1d8+db", 5, 3),
                         ("send_message", ("🎲 `1d8+db` → 1d8 [5] + DB 1d4 [3] = **8**",), {}))
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:                                        # STR 25 + SIZ 35: damage bonus -2
            InvestigatorService(c).set_characteristics(BOB, self.bob_id, {"STR": 25, "SIZ": 35})
        self.assertEqual(self.roll(BOB, "1d3+DB", 1),
                         ("send_message", ("🎲 `1d3+DB` → 1d3 [1] + DB -2 = **-1**",), {}))
        kind, (text,), kw = self.roll(NOBODY, "1d8+db")
        self.assertEqual(kw, {"ephemeral": True})
        self.assertTrue(text.startswith("❌ `db` is your investigator's damage bonus"), text)

    def test_2d6_minus_1_shows_its_dice(self):
        self.assertEqual(self.roll(ALICE, "2d6-1", 3, 5),
                         ("send_message", ("🎲 `2d6-1` → 2d6 [3, 5] - 1 = **7**",), {}))
