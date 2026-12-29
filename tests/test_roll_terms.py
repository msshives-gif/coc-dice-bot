"""/roll takes sums of terms (`1d3+1d4`, `2d6-1+1d4`) and `db`, the active investigator's damage bonus.

Expected lines are written here by hand (e.g. 1d8 [5] + DB 1d4 [3] = 8). Mocked interactions, a real
temporary database (tests.test_pulp_discord_play's fixtures: Ada, STR 60 + SIZ 65, damage bonus +1D4).
"""
import unittest

from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD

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

    def test_padded_roll_and_refused_public_delivery(self):
        import discord
        from types import SimpleNamespace
        from unittest.mock import patch

        _, (text,), options = self.roll(ALICE, "　" * 199 + "d6", 4)
        self.assertFalse(options.get("ephemeral"))
        self.assertIn("`d6`", text)
        self.assertIn("[4]", text)
        self.assertIn("`  d6  `", self.roll(ALICE, "  d6  ", 3)[1][0])

        interaction = play.it(ALICE, LOUNGE)
        play.feed(5)
        refused = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "No public post")
        with patch.object(interaction.response, "send_message", side_effect=[refused, object()]) as send:
            self.arun(self.bot.tree.get_command("roll").callback(interaction, "d6", False))
        public, private = send.await_args_list
        self.assertIn("[5]", public.args[0])
        self.assertTrue(private.kwargs["ephemeral"])
        self.assertNotIn("[5]", private.args[0])
        self.assertIn("Free rolls aren’t saved", private.args[0])

    def test_2d6_minus_1_shows_its_dice(self):
        self.assertEqual(self.roll(ALICE, "2d6-1", 3, 5),
                         ("send_message", ("🎲 `2d6-1` → 2d6 [3, 5] - 1 = **7**",), {}))
