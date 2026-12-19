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
    give = play.PulpDiscordTests.give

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

    def test_n2_first_aid_heals_another_participant_once(self):
        """In a campaign "Heal" asks whom: Ada's Extreme First Aid heals Erin by 4 (10 -> 14), posted and in the
        campaign's history with Alice as actor; Ada at her maximum is not listed; the roll heals once."""
        self.put(hp=24)
        self.put(iid=self.erin_id, hp=10)
        view = self.check("First Aid", 5)
        msg = Message()
        pick = self.press(view.heal_button, msg).response.calls[0]
        self.assertTrue(pick[2]["ephemeral"])
        chooser = pick[2]["view"]
        self.assertEqual([o.value for o in chooser.select.options], [str(self.erin_id)])
        last = self.last_event()
        chooser.select._values = [str(self.erin_id)]
        i = play.it(ALICE, TABLE)
        self.arun(chooser.select.callback(i))
        (args, kw), = i.followup.calls
        self.assertFalse(kw.get("ephemeral", False))
        self.assertIn("heals **Erin**", args[0])
        self.assertEqual(self.values(self.erin_id)[0], 14)
        self.assertEqual(self.values()[0], 24)
        events = self.events_since(last)
        self.assertIn((self.erin_id, str(ALICE), "resource", "hp", "10", "14", "First Aid (base)"), events)
        self.assertIn("pulp_heal", [e[2] for e in events])
        self.assertIsNone(getattr(msg.edits[-1]["view"], "heal_button", None))     # no Heal left (the Tick may stay)
        again = self.press(view.heal_button).response.calls[0]
        self.assertIn("given already", play.text_of(again))
        self.assertEqual(self.values(self.erin_id)[0], 14)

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

    def test_the_next_round_is_refused_once_the_hero_is_down(self):
        """Fix run X (review F8): round 2's prompt opened, then a hit to 0, then Confirm spent Luck for an unconscious,
        dying hero. Confirm and a later press of the button now refuse and spend nothing."""
        view = self.wound()
        paid = self.confirm(self.press(view.conscious_button).response.calls[0], channel=TABLE)
        self.assertEqual(self.values()[3], 49)
        nxt = next(v for v in (c[2].get("view") for c in paid.response.calls) if hasattr(v, "next_button"))
        prompt = self.press(nxt.next_button).response.calls[0]
        self.kadjust(hp="-12")                                  # 12 -> 0: Dying
        for press in (self.confirm(prompt, channel=TABLE), self.press(nxt.next_button)):
            self.assertIn("no longer applies", play.text_of(press.response.calls[0]))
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

    def test_j1_a_fumble_is_ignored_once_per_chain(self):
        """Ignore a fumbled Handgun shot (50 -> 40), then apply Rapid Fire after the roll: the replacement still
        fumbles, says the fumble was ignored and offers no second "Ignore"; its button, pressed anyway, charges nothing."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Handgun", 30)
        self.give("rapid_fire")
        play.feed(9, 9, 9)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Handgun", -1, None, True, False, None))
        view = i.response.calls[0][2]["view"]
        self.confirm(self.press(view.fumble_button).response.calls[0], channel=TABLE)
        self.assertEqual(self.values()[3], 40)
        press = play.it(ALICE, TABLE)
        self.arun(next(b for b in view.apply_buttons if b.label.startswith("Rapid Fire")).callback(press))
        kw = press.response.calls[0][2]
        self.assertIn("fumble was ignored", kw["embed"].description)
        self.assertIsNone(getattr(kw["view"], "fumble_button", None))
        self.confirm(self.press(view.fumble_button).response.calls[0], channel=TABLE)
        self.assertEqual(self.values()[3], 40)

    def test_j2_a_follow_up_acts_on_the_investigator_it_was_about(self):
        """A wound to Alice's personal hero Pia at LOUNGE; Alice then makes Ada (in Masks) active: Roll CON and Stay
        conscious refuse and use nothing up (nothing rolled, no Luck taken); back on Pia, Roll CON rolls for Pia."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            svc = InvestigatorService(c)
            pia = svc.create(ALICE, "Pia", ruleset="pulp")
            PulpService(c).set_archetype(ALICE, pia.id, "beefcake")
            svc.set_characteristics(ALICE, pia.id, play.FULL)
            pia_id = svc.finalize(ALICE, pia.id).id
            svc.select(ALICE, pia_id, play.GUILD)
        view = self.pulp_cmd("wound", play.it(ALICE, play.LOUNGE), 12)[2]["view"]
        with self.conn() as c:
            InvestigatorService(c).select(ALICE, self.ada_id, play.GUILD)
        rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
        for button in (view.con_button, view.conscious_button):
            i = play.it(ALICE, play.LOUNGE)
            self.arun(button.callback(i))
            self.assertIn("This result is about Pia", play.text_of(i.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls)
        self.assertFalse(view.used)
        with self.conn() as c:
            InvestigatorService(c).select(ALICE, pia_id, play.GUILD)
        play.feed(0, 3)
        i = play.it(ALICE, play.LOUNGE)
        self.arun(view.con_button.callback(i))
        self.assertEqual(self.q("SELECT investigator_id, subject_label FROM rolls ORDER BY roll_id DESC")[0],
                         (pia_id, "CON (characteristic)"))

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
