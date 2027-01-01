"""/pulp sanity, /pulp wound and /pulp heal do their own bookkeeping in a campaign.

Ada (a Pulp hero in Masks at TABLE): HP maximum 24, SAN 45, Luck 50 (tests.test_keeper_adjust's fixtures). Expected values by
hand: a Sanity loss of 12 halved costs 24 Luck and leaves 6 (SAN 45 -> 39, the 5-or-more reminder); a 5-point hit from
24 is "just hurt" (HP 19); First Aid 3 from 20 is 23, then 4 stops at 24, then any roll at 24 changes nothing.
"""
import unittest

from tests.rules_screen import options
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests import test_keeper_adjust as rs
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE, GUILD


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpCampaignActionsTests(rs.KeeperAdjustBase):
    def test_hardened_resilient_spend_waits_for_the_bout_that_started_after_preview(self):
        from cocbot.campaigns.sanity_bouts import record_bout
        from cocbot.ui.pulp_text import pulp_event_detail
        options(self, play.it(KEEPER, TABLE), mythos_hardened=True)
        self.put(san=42, luck=50)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "45")
        play.PulpDiscordTests.give(self, "resilient")
        call = self.pulp_cmd("sanity", play.it(ALICE, TABLE), 6, 2)
        self.assertIn("Mythos Hardened", play.text_of(call))
        record_bout(self.reader, KEEPER, self.cid, self.ada_id, "bout_real_time", "Flee")
        confirm = play.PulpDiscordTests.confirm(self, call, channel=TABLE)
        self.assertEqual(self.values()[2:], (42, 50))
        keeper = play.it(KEEPER, TABLE)
        self.arun(confirm.response.calls[0][2]["view"].over_button.callback(keeper))
        self.assertEqual(self.values()[2:], (41, 48))
        self.assertIn("6 → **1**", keeper.followup.calls[0][0][0])
        kind, detail = self.q("SELECT kind, detail_json FROM pulp_events WHERE kind='halve_sanity'")[0]
        self.assertIn("Mythos Hardened halved the loss to 3", pulp_event_detail(kind, detail, "en"))

    def events(self, last):
        return self.q("SELECT actor_user_id, kind, field, old_value, new_value FROM campaign_events "
                      "WHERE event_id>? ORDER BY event_id", last)

    def test_sanity_applies_the_loss_once_and_the_keeper_can_revert_it(self):
        self.put(luck=50, san=45)
        last = self.last_event()
        call = self.pulp_cmd("sanity", play.it(ALICE, TABLE), 12, 0)
        self.assertIn("45 → 39", play.text_of(call))
        press = play.PulpDiscordTests.confirm(self, call, ALICE, channel=TABLE)
        (args, kw) = press.followup.calls[0]
        self.assertFalse(kw.get("ephemeral", False))
        self.assertIn("SAN 45 → 39 of 99 (-6)", args[0])
        self.assertIn("6 Sanity lost at once", args[0])
        self.assertEqual(self.values()[2:], (39, 26))
        self.assertEqual(self.events(last), [(str(ALICE), "pulp_halve_sanity", "luck", "50", "26"),
                                             (str(ALICE), "resource", "san", "45", "39")])
        # a second press of the same confirmation applies nothing twice
        play.PulpDiscordTests.confirm(self, call, ALICE, channel=TABLE)
        self.assertEqual(self.values()[2:], (39, 26))
        self.assertEqual(len(self.events(last)), 2)
        # the Keeper reverts the Sanity part from the panel; the Luck stays spent
        from tests.fakes import on_private_button
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        embed, view = self.arun(rs.NothingLostTests._make(
            lambda: render_history(Ctx(self.db, KEEPER, GUILD, channel_id=TABLE), self.cid, self.ada_id)))
        option = next(o.value for o in view.revert_select.options if "SAN 45 → 39" in o.label)
        view.revert_select._values = [option]
        click = self.it(KEEPER, TABLE)
        self.arun(view.revert_select.callback(click))
        button = click.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(self.it(KEEPER, TABLE), button)))
        self.assertEqual(self.values()[2:], (45, 26))

    def test_wound_applied_in_a_campaign_and_the_lookup(self):
        self.put(hp=24)
        last = self.last_event()
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), 5)
        self.assertFalse(call[2].get("ephemeral"))
        text = play.text_of(call)
        self.assertIn("HP 24 → 19 of 24 (-5)", text)
        self.assertIn("Just hurt", text)
        self.assertEqual(self.values()[0], 19)
        self.assertEqual(self.events(last), [(str(ALICE), "resource", "hp", "24", "19")])
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), 5, False)          # apply:False: today's lookup
        self.assertTrue(call[2].get("ephemeral"))
        self.assertIn("nothing was changed", play.text_of(call))
        self.assertEqual(self.values()[0], 19)
        self.assertEqual(len(self.events(last)), 1)

    def test_heal_in_a_campaign_raises_hp_and_stops_at_the_maximum(self):
        self.put(hp=20)
        last = self.last_event()
        for die, hp in ((3, 23), (4, 24), (2, 24)):
            play.feed(die)
            text = play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid")))
            self.assertEqual(self.values()[0], hp)
        self.assertIn("already at the maximum", text)
        self.assertEqual(self.events(last), [(str(ALICE), "pulp_hp", "hp", "20", "23"),
                                             (str(ALICE), "pulp_hp", "hp", "23", "24")])


if __name__ == "__main__":
    unittest.main()
