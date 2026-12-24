"""Pushing a failed check (docs/ROLLS.md, "Pushed rolls"). Mocked interactions, a real temporary database.

Ada (standard 7e, no campaign, Luck 50): STR 60, SAN 45 (POW), Luck 50. By hand: a d100 of 62 or 80 fails STR,
30 succeeds; 100 is a fumble on STR (number to reach 50 or more); 10 is a success.
"""
import unittest

from tests.fakes import HAVE_DISCORD, set_input
from tests import test_roll_discord as base
from tests.test_roll_discord import ALICE, BOB, FakeMessage, d100, it


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PushedRollsTests(unittest.TestCase):
    setUp = base.RollDiscordTests.setUp
    tearDown = base.RollDiscordTests.tearDown
    arun = base.RollDiscordTests.arun
    conn = base.RollDiscordTests.conn
    check = base.RollDiscordTests.check

    def rows(self):
        with self.conn() as c:
            return [tuple(r) for r in c.execute("SELECT roll_id, attempt, parent_roll_id FROM rolls ORDER BY roll_id")]

    def push(self, view, line, natural, uid=ALICE):
        """Press Push on the roll's view, fill the form, submit it with the second roll's dice."""
        msg = FakeMessage()
        press = it(uid, message=msg)
        self.arun(view.push_button.callback(press))
        kind, (modal,), _ = press.response.calls[0]
        self.assertEqual(kind, "send_modal")
        set_input(modal.line, line)
        d100(natural)
        submit = it(uid)
        self.arun(modal.on_submit(submit))
        return submit.response.calls[0][2], msg, modal

    def test_failed_check_pushed_once_into_a_success(self):
        view = self.check(ALICE, "STR", 62)["view"]
        other = it(BOB)
        self.arun(view.push_button.callback(other))
        self.assertIn("Only the player who rolled it", other.response.calls[0][1][0])
        kw, first_msg, modal = self.push(view, "She braces a crowbar under the door and heaves", 30)
        self.assertIn("pushes roll #1: She braces a crowbar under the door and heaves", kw["content"])
        desc = kw["embed"].description
        self.assertIn("Pushed roll: the second and last attempt after roll #1", desc)
        self.assertNotIn("Keeper: a pushed roll has failed", desc)
        self.assertNotIn("ephemeral", kw)
        self.assertTrue(kw.get("view") is None or (kw["view"].luck_button is None and kw["view"].push_button is None))
        self.assertEqual(self.rows(), [(1, "original", None), (2, "pushed", 1)])
        first_view = first_msg.edits[-1]["view"]                      # the first roll: no Push, no Luck any more
        self.assertTrue(first_view is None or (first_view.luck_button is None and first_view.push_button is None))
        self.assertIn("the second attempt is roll #2", first_msg.edits[-1]["embed"].description)
        again = it(ALICE)                                             # a second press, and the old form again
        self.arun(view.push_button.callback(again))
        self.assertIn("already been pushed: the result is roll #2", again.response.calls[0][1][0])
        resend = it(ALICE)
        self.arun(modal.on_submit(resend))
        self.assertIn("already been pushed", resend.response.calls[0][1][0])
        self.assertEqual(len(self.rows()), 2)
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        listing = cards.draw(roll_history.recent(self.db, ALICE, "en"), "en").description
        self.assertIn("pushed from #1", listing)
        self.assertIn("pushed as #2", listing)

    def test_no_push_on_a_fumble_sanity_luck_success_or_a_roll_that_took_luck(self):
        from apps.discord_bot.play.rolls.roll_views import roll_view
        from cocbot.rolls.service import RollService
        for text, natural in (("STR", 100), ("SAN", 80), ("LUCK", 80), ("STR", 10)):
            with self.subTest(text=text, natural=natural):
                view = self.check(ALICE, text, natural).get("view")
                self.assertTrue(view is None or view.push_button is None)
        self.check(ALICE, "STR", 62)
        with self.conn() as c:
            svc = RollService(c)
            rid = svc.recent(ALICE, 1)[0].id
            svc.spend_luck(ALICE, rid, "regular")
            roll = svc.get(ALICE, rid)
        view = roll_view(self.db, roll, "User", "en")
        self.assertTrue(view is None or view.push_button is None)

    def test_push_is_refused_on_an_older_roll(self):
        older = self.check(ALICE, "STR", 62)["view"]
        self.check(ALICE, "STR", 80)                                   # a newer roll with the same investigator
        press = it(ALICE)
        self.arun(older.push_button.callback(press))
        self.assertIn("Only the latest roll", press.response.calls[0][1][0])
        self.assertEqual(len(self.rows()), 2)

    def test_a_failed_pushed_roll_tells_the_keeper(self):
        view = self.check(ALICE, "STR", 70)["view"]
        kw, _, _ = self.push(view, "Tries again, shoulder to the door", 80)
        self.assertIn("Keeper: a pushed roll has failed. The consequence is yours to make worse.",
                      kw["embed"].description)


if __name__ == "__main__":
    unittest.main()
