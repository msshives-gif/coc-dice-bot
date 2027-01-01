"""Wounds, dying and healing (docs/PULP.md "Rolls the bot judges", 2.6, 2.15; Keeper Rulebook p. 120;
Pulp Cthulhu pp. 61, 66-67).

By hand: Ada (Pulp, Masks at TABLE) has 24 HP, CON 55, Luck 50; Bob (standard 7e, Lamp) has 12 HP, CON 55. A hit of
12 on Ada at 5 HP leaves her dying (half her maximum or more, to 0); a CON of 60 fails against 55, a Luck spend of 5
makes it 55, a success; a push that rolls 20 succeeds. A hit of 12 on Ada at 20 HP calls for a CON roll; 90 fails.
A hit of 6 on Bob is a Major Wound (half of 12); a later hit of 1 does not cancel its CON roll.
Mocked interactions, a real temporary database (tests.test_keeper_adjust's fixtures).
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, BOB, ERIN, KEEPER, LAMP_CH, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class WoundRecoveryTests(rs.KeeperAdjustBase):
    def marks(self, iid=None):
        return sorted(r[0] for r in self.q("SELECT state_key FROM campaign_conditions WHERE investigator_id=? AND "
                                           "removed_at IS NULL AND state_key IS NOT NULL", iid or self.ada_id))

    def press(self, button, uid=ALICE, channel=TABLE):
        i = play.it(uid, channel, message=Message())
        self.arun(button.callback(i))
        return i

    def failed_dying_roll(self):
        self.reader.execute("UPDATE campaign_conditions SET removed_at='cleared by the test'")
        self.reader.commit()
        self.put(hp=5, luck=50)
        view = self.kadjust("Ada", hp="-12")[2]["view"]
        play.feed(0, 6)                                         # 60 against CON 55: fails
        roll_view = self.press(view.con_button).response.calls[0][2]["view"]
        self.assertEqual(self.marks(), ["dead", "unconscious_zero"])
        return roll_view

    def test_a_push_or_luck_that_saves_the_dying_roll_undoes_the_death_only_while_nothing_later_stands(self):
        """A refused hit on a dead hero cannot close Luck or Push. A later HP change can."""
        from tests.fakes import set_input
        roll_view = self.failed_dying_roll()
        modal = self.press(roll_view.push_button).response.calls[0][1][0]
        set_input(modal.line, "She grits her teeth and holds on")
        play.feed(2, 0)
        pushed = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(pushed))
        self.assertEqual((self.marks(), self.values()[3]), (["dying", "unconscious_zero"], 50))
        self.assertIn("The push succeeded: the dying roll is now a success", pushed.followup.calls[0][0][0])
        roll_view = self.failed_dying_roll()
        opened = self.press(roll_view.luck_button)
        spend = play.it(ALICE, TABLE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spend))      # Regular: 5 Luck
        self.assertEqual(self.marks(), ["dying", "unconscious_zero"])
        self.assertIn("the dying roll is now a success", spend.followup.calls[0][0][0])
        self.assertEqual(self.values()[3], 45)
        roll_view = self.failed_dying_roll()
        before = self.last_event()
        self.assertIn("already Dead", play.text_of(self.kadjust("Ada", hp="-30")))
        self.assertEqual(self.last_event(), before)
        self.assertTrue(self.press(roll_view.luck_button).response.calls[0][2]["view"].option_buttons)
        self.kadjust("Ada", hp="+1")
        opened = self.press(roll_view.luck_button)
        self.assertIn("can no longer change this roll", play.text_of(opened.response.calls[0]))
        self.assertIn("can no longer change this roll", play.text_of(self.press(roll_view.push_button).response.calls[0]))
        self.assertEqual((self.marks(), self.values()[3]), (["dead"], 50))

    def test_failed_push_keeps_the_death_and_partial_undo_warns_the_keeper(self):
        from tests.fakes import set_input
        for tens in (8, 2):
            view = self.failed_dying_roll()
            before = self.last_event()
            modal = self.press(view.push_button).response.calls[0][1][0]
            set_input(modal.line, "Hold on")
            if tens == 2:
                self.put(hp=2)
            play.feed(0, tens)
            pushed = play.it(ALICE, TABLE)
            self.arun(modal.on_submit(pushed))
            self.assertEqual(self.q("SELECT natural FROM rolls WHERE parent_roll_id=?", view.roll_id), [(10*tens,)])
            changes = self.q("SELECT kind,reason FROM campaign_events WHERE event_id>? ORDER BY event_id", before)
            if tens == 8:
                self.assertFalse(changes)
                self.assertIn("dead", self.marks())
            else:
                self.assertEqual(changes, [("revert", None), ("judged_undone", "partial")])
                self.assertIn("Keeper, check", pushed.followup.calls[0][0][0])

    def test_only_a_standing_change_to_hp_or_a_wound_mark_blocks_the_luck(self):
        """A typed condition, or a Sanity change made and reverted, leaves the Luck open; a gain
        reverted still closes it (the revert changed the hit points)."""
        from cocbot.campaigns.service import CampaignService

        def luck(roll_view):
            opened = self.press(roll_view.luck_button)
            view = opened.response.calls[0][2].get("view")
            if view is None or not hasattr(view, "option_buttons"):
                return play.text_of(opened.response.calls[0])
            spend = play.it(ALICE, TABLE)
            self.arun(view.option_buttons[0].callback(spend))
            return spend.followup.calls[0][0][0]

        for later in ("typed", "sanity"):
            roll_view = self.failed_dying_roll()
            with self.conn() as c:
                svc = CampaignService(c)
                if later == "typed":
                    svc.add_condition(KEEPER, self.cid, self.ada_id, "Shaken")
                else:
                    svc.adjust(KEEPER, self.cid, self.ada_id, {"san": self.values()[2] - 1}, confirmed=True)
                    svc.revert(KEEPER, self.cid, self.last_event())
            self.assertIn("the dying roll is now a success", luck(roll_view), later)
            self.put(luck=50)
        roll_view = self.failed_dying_roll()
        before = self.last_event()
        self.kadjust("Ada", hp="+1")
        with self.conn() as c:
            event, = self.q("SELECT event_id FROM campaign_events WHERE event_id>? AND field='hp'", before)
            CampaignService(c).revert(KEEPER, self.cid, event[0])
        self.assertIn("can no longer change this roll", luck(roll_view))
        self.assertEqual((self.marks(), self.values()[3]), (["dead"], 50))

    def test_staying_conscious_answers_the_failed_roll_and_lifts_the_mark(self):
        self.put(hp=20, luck=50)
        view = self.kadjust("Ada", hp="-12")[2]["view"]
        play.feed(0, 9)                                         # 90: fails
        failed = self.press(view.con_button)
        self.assertEqual(self.marks(), ["unconscious_con"])
        conscious = failed.followup.calls[0][1]["view"]
        paid = play.PulpDiscordTests.confirm(self, self.press(conscious.conscious_button).response.calls[0],
                                             channel=TABLE)
        self.assertEqual((self.marks(), self.values()[3]), ([], 49))       # round 1: 1 Luck, the mark lifted
        posted = [k.get("view") for _, k in paid.followup.calls] + [c[2].get("view") for c in paid.response.calls]
        nxt = next(v for v in posted if hasattr(v, "fall_button"))
        self.press(nxt.fall_button, KEEPER)                     # a Keeper may say they stop paying
        self.assertEqual(self.marks(), ["unconscious_con"])

    def test_the_next_round_survives_cancel_and_a_round_not_paid_puts_the_mark_back(self):
        """The next round is on the public post; Cancel on its confirmation leaves the post's
        buttons working; a round the hero cannot pay is said, and the mark goes back."""
        self.put(hp=5, luck=50)
        view = self.kadjust("Ada", hp="-5")[2]["view"]                  # 0 HP from a small hit: Unconscious
        paid = play.PulpDiscordTests.confirm(self, self.press(view.conscious_button).response.calls[0], channel=TABLE)
        nxt = next(k["view"] for _, k in paid.followup.calls if not k.get("ephemeral") and k.get("view"))
        self.assertEqual(self.marks(), [])
        opened = self.press(nxt.next_button)
        self.press(opened.response.calls[0][2]["view"].cancel_button)
        self.assertIn("Confirm", [b.label for b in self.press(nxt.next_button).response.calls[0][2]["view"].children])
        self.put(luck=1)
        said = play.text_of(self.press(nxt.next_button).response.calls[0])
        self.assertIn("cannot pay round 2", said)
        self.assertEqual((self.marks(), self.values()[3]), (["unconscious_zero"], 1))

    def test_the_next_round_needs_the_wound_to_stand(self):
        """Round 1 paid, then the Keeper reverts the hit (its later lines first, newest first):
        Confirm on round 2 spends nothing (Luck stays 49)."""
        from cocbot.campaigns.service import CampaignService
        self.put(hp=20, luck=50)
        view = self.kadjust("Ada", hp="-12")[2]["view"]
        hit = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        play.feed(0, 9)
        conscious = self.press(view.con_button).followup.calls[0][1]["view"]
        paid = play.PulpDiscordTests.confirm(self, self.press(conscious.conscious_button).response.calls[0],
                                             channel=TABLE)
        posted = [k.get("view") for _, k in paid.followup.calls] + [c[2].get("view") for c in paid.response.calls]
        prompt = self.press(next(v for v in posted if hasattr(v, "next_button")).next_button).response.calls[0]
        with self.conn() as c:
            svc = CampaignService(c)
            for (line,) in self.q("SELECT event_id FROM campaign_events WHERE event_id > ? AND kind IN "
                                  "('condition_add', 'condition_remove') ORDER BY event_id DESC", hit):
                svc.revert(KEEPER, self.cid, line)
            svc.revert(KEEPER, self.cid, hit)
        refused = play.PulpDiscordTests.confirm(self, prompt, channel=TABLE)
        self.assertIn("buys nothing", play.text_of(refused.response.calls[0]))
        self.assertEqual((self.values()[0], self.values()[3], self.marks()), (20, 49, []))

    def test_a_dying_hero_needs_first_aid_before_medicine_or_natural_healing(self):
        self.put(hp=5)
        self.kadjust("Ada", hp="-12")
        play.feed(1, 0)                                         # Erin's Medicine: 01
        i = play.it(ERIN, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Medicine", 0, None, True, False, None))
        pick = self.press(i.response.calls[0][2]["view"].heal_button, ERIN).response.calls[0][2]["view"]
        pick.select._values = [str(self.ada_id)]
        refused = play.it(ERIN, TABLE)
        self.arun(pick._picked(refused))
        self.assertIn("only a First Aid success stabilises", play.text_of(refused.response.calls[0]))
        natural = self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("natural"))
        self.assertIn("natural healing starts only once", play.text_of(natural))
        self.assertEqual((self.values()[0], self.marks()), (0, ["dying", "unconscious_zero"]))

    def test_a_later_hit_leaves_the_major_wound_roll_owed(self):
        self.put(iid=self.bob_id, hp=12)
        self.kadjust("Bob", channel=LAMP_CH, hp="-6")
        later = self.kadjust("Bob", channel=LAMP_CH, hp="-1")[2]["view"]
        self.assertEqual([b.label for b in later.children], ["Roll CON"])
        play.feed(0, 9)                                         # 90: fails
        self.press(later.con_button, BOB, LAMP_CH)
        self.assertEqual(self.marks(self.bob_id), ["major_wound", "unconscious_con"])

    def test_a_keepers_press_is_the_players_roll_and_7e_stays_conscious_with_luck(self):
        """K presses Bob's Major Wound Roll CON (60 against CON 55: fails); the roll is Bob's player's, K cannot
        spend its Luck, the player can (5 Luck to 55) and Unconscious goes. (Keeper Rulebook p. 125): with Luck
        spending off, /pulp conscious is refused in words; on, the failure's post carries Stay conscious (Luck)."""
        from tests.helpers import store_rules

        def failed_major(presser):
            self.reader.execute("UPDATE campaign_conditions SET removed_at='cleared by the test'")
            self.reader.commit()
            self.put(iid=self.bob_id, hp=12, luck=50)
            view = self.kadjust("Bob", channel=LAMP_CH, hp="-6")[2]["view"]
            play.feed(0, 6)
            return self.press(view.con_button, presser, LAMP_CH)

        failed_major(BOB)
        said = play.text_of(self.pulp_cmd("conscious", play.it(BOB, LAMP_CH), 1))
        self.assertIn("**Rules** on the Keeper Console", said)
        self.assertEqual(self.values(self.bob_id)[3], 50)
        with self.conn() as c:
            store_rules(c, self.lamp, KEEPER, luck_spending=True)
        import sys
        from unittest.mock import patch
        from engine.table import audience
        callers, real = [], audience.role

        def role(*args):
            callers.append(sys._getframe(2).f_code.co_name)
            return real(*args)
        with patch.object(audience, "role", role):
            roll_view = failed_major(KEEPER).response.calls[0][2]["view"]
        # the Keeper's role is read once at the press, then by the locked check; by_keeper reuses the first read
        self.assertNotIn("by_keeper", callers)
        self.assertIn("Only Bob’s player can use this.", play.text_of(self.press(roll_view.luck_button, KEEPER,
                                                                             LAMP_CH).response.calls[0]))
        opened = self.press(roll_view.luck_button, BOB, LAMP_CH)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(play.it(BOB, LAMP_CH)))
        self.assertEqual((self.marks(self.bob_id), self.values(self.bob_id)[3]), (["major_wound"], 45))
        failed = failed_major(BOB)
        conscious = failed.followup.calls[0][1]["view"]
        paid = play.PulpDiscordTests.confirm(self, self.press(conscious.conscious_button, BOB, LAMP_CH).response.calls[0],
                                             uid=BOB, channel=LAMP_CH)
        self.assertEqual((self.marks(self.bob_id), self.values(self.bob_id)[3]), (["major_wound"], 49))
        self.assertTrue(paid.followup.calls)

    def test_recovery_notifies_the_part_with_the_owner_row(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from apps.discord_bot.play.wounds import rest_recovery_views as weekly
        from cocbot.campaigns import wounds

        base = 850000000000000000
        rows = [wounds.Wounded(i, f"<@{base+70}>" if i == 1 else f"Birch {i}", str(base+i), 4, 10)
                for i in range(1, 106)]
        sent = []

        async def send(body, **opts):
            sent.append((body, opts["allowed_mentions"].to_dict().get("users", [])))

        post = wounds.RecoveryPost(1, rows, False)
        with patch.object(weekly, "WD", wraps=wounds, post_recovery=Mock(return_value=post)):
            for initial in (True, False):
                sent.clear()
                self.arun(weekly._post_recovery(self.db, send, send, KEEPER, "en",
                                                SimpleNamespace(id=self.lamp, name="Harbour"), initial=initial))
                self.assertIn(f"<@{base+70}>", sent[0][0])
                self.assertNotIn(base+70, sent[0][1])
                allowed = [uid for _, users in sent for uid in users]
                self.assertEqual(allowed, list(range(base+1, base+101)) if initial else [])
                for body, users in sent:
                    for uid in users:
                        if uid != base+1:
                            self.assertIn(f"**Birch {uid-base}**", body)

    def test_two_confirmations_of_the_same_week_publish_once(self):
        def recovery():
            return self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))[2]["view"]

        self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))
        first, other = recovery(), recovery()
        self.press(first.confirm_button, KEEPER, LAMP_CH)
        stale = self.press(other.confirm_button, KEEPER, LAMP_CH)
        self.assertIn("newer weekly recovery post", play.text_of(stale.response.calls[0]))
        self.assertFalse(stale.followup.calls)
        self.assertEqual(self.q("SELECT count(*) FROM campaign_events WHERE kind='wound_recovery_post'"), [(2,)])

    def _week(self, *, fail=False):
        from tests.helpers import store_rules
        with self.conn() as c:
            store_rules(c, self.lamp, KEEPER, luck_spending=True)

        from unittest.mock import AsyncMock
        from tests.test_roll_discord import FakeMessage
        self.reader.execute("UPDATE campaign_conditions SET removed_at='cleared by the test'")
        self.reader.commit()
        self.put(iid=self.bob_id, hp=12, luck=50)
        view = self.kadjust("Bob", channel=LAMP_CH, hp="-6")[2]["view"]
        play.feed(0, 1)
        self.press(view.con_button, BOB, LAMP_CH)                       # 10: stays conscious
        post = self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))
        button = post[2]["view"].buttons[self.bob_id]
        asked = self.press(button, KEEPER, LAMP_CH)
        dice = asked.response.calls[0][2]["view"]
        dice.select._values = ["none"]
        picked = play.it(KEEPER, LAMP_CH, message=Message())
        post = FakeMessage()
        post.id = 899
        picked.edit_original_response = AsyncMock()
        send = picked.followup.send
        async def publish(*args, **kw):
            if kw.get("embed"):
                picked.edit_original_response.assert_not_awaited()
                if fail:
                    raise TimeoutError()
            await send(*args, **kw)
            return post
        picked.followup.send = publish
        play.feed(0, 6, 2, 3)
        self.arun(dice._picked(picked))
        self.assertTrue(button.disabled)
        if fail:
            picked.edit_original_response.assert_not_awaited()
            args, flags = picked.followup.calls[-1]
            self.assertTrue(flags["ephemeral"])
            self.assertIn("player can open /rolls roll:", args[0])
            self.assertNotIn("Done", str(picked.response.calls))
            return
        picked.edit_original_response.assert_awaited_once()
        self.assertEqual(self.q("SELECT message_id FROM posts WHERE about_id=(SELECT max(roll_id) FROM rolls)"),
                         [("899",)])
        return next(k["view"] for _, k in picked.followup.calls if k.get("view"))
    def test_interrupted_weekly_push_replays_only_the_healing_notice(self):
        from unittest.mock import patch
        from tests.fakes import set_input
        from apps.discord_bot.play.rolls import push_delivery
        card = self._week()
        source = Message()
        source.id = 899
        opened = play.it(BOB, LAMP_CH, message=source)
        self.arun(card.push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Rest again")
        play.feed(1, 1, 2, 3)
        submit = play.it(BOB, LAMP_CH, message=source)
        with patch.object(push_delivery, "notice", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.arun(form.on_submit(submit))
        self.assertEqual(self.values(self.bob_id)[0], 11)
        resume = play.it(BOB, LAMP_CH)
        from tests.test_roll_discord import readable
        from types import SimpleNamespace
        resume.channel = readable(SimpleNamespace(id=LAMP_CH))
        self.arun(push_delivery.resume(self.db, resume, card.roll_id))
        self.assertIn("Healing dice 2 + 3 (+5)", resume.followup.calls[0][0][0])
        self.assertFalse(push_delivery.pending(self.db))
        self.assertEqual(self.values(self.bob_id)[0], 11)

    def test_failed_weekly_post_reports_the_players_route(self):
        self._week(fail=True)

    def test_luck_on_the_weeks_recovery_roll_heals_by_its_final_result(self):
        """(Keeper Rulebook p. 121): K presses Roll recovery for Bob (Major Wound, 6 of 12): 60 fails, nothing
        healed; Bob's player buys an Extreme success (11, 49 Luck): 2D3 [2, 3] come now, HP 11, the Major Wound gone."""
        roll_view = self._week()
        self.assertEqual(self.values(self.bob_id)[0], 6)
        opened = self.press(roll_view.luck_button, BOB, LAMP_CH)
        spend = play.it(BOB, LAMP_CH)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[-1].callback(spend))
        public = [args[0] for args, kw in spend.followup.calls if not kw.get("ephemeral")]
        self.assertTrue(any("2 + 3 more (+5)" in line for line in public), public)
        self.assertEqual(sum("(-49)" in line for line in public), 1)
        self.assertEqual((self.values(self.bob_id)[0], self.values(self.bob_id)[3], self.marks(self.bob_id)), (11, 1, []))

    def test_fxclp_con_0_is_death_and_nothing_brings_the_hero_back(self):
        """(Keeper Rulebook p. 37): CON 0 replaces Dying with Dead as a killing hit does; while CON
        stays 0, reverting the killing hit and a Keeper's gain are refused in words; set CON back, and the revert works."""
        from cocbot.campaigns.service import CampaignService

        def change(value):
            return self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", what="CON", value=value)

        self.put(hp=5)
        self.kadjust("Ada", hp="-12")                               # dying
        change("0")
        self.assertEqual(self.marks(), ["dead", "unconscious_zero"])
        change("55")
        self.reader.execute("UPDATE campaign_conditions SET removed_at='cleared by the test'")
        self.reader.commit()
        self.put(hp=24)
        self.kadjust("Ada", hp="-30")                               # a killing hit, then CON 0
        hit = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        change("0")
        before = self.snapshot()
        from engine.errors import InvalidState
        with self.conn() as c:
            with self.assertRaises(InvalidState) as refused:
                CampaignService(c).revert(KEEPER, self.cid, hit)
        self.assertIn("set CON back", str(refused.exception))
        self.assertIn("set CON back", play.text_of(self.kadjust("Ada", hp="+5")))
        self.assertEqual((self.snapshot(), self.marks()), (before, ["dead"]))
        change("55")
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, hit)
        self.assertEqual((self.values()[0], self.marks()), (24, []))

    def test_an_augmented_use_is_compared_twice_and_costs_a_sane_hero_one_sanity_once(self):
        """(Pulp Cthulhu pp. 78-79): Medicine 60, Cthulhu Mythos 10. 08 meets a fifth (12) and the Mythos:
        the goal; 1 SAN off a hero with no insanity mark (45 -> 44), once. With a temporary insanity mark, none."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Medicine", 60)
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Cthulhu Mythos", 10)
        self.reader.execute("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source) "
                            "VALUES (?, 'insane_skill_augmentation', 'insane', 'insanity')", (self.ada_id,))
        self.reader.commit()
        self.put(san=45)

        def augmented(ones, tens):
            play.feed(ones, tens)
            i = play.it(ALICE, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, "medicine", 0, None, True, False,
                                                                  "insane_skill_augmentation:roll:"))
            return i.response.calls[0][2]["embed"].description

        desc = augmented(8, 0)
        self.assertIn("08 against a fifth of the skill (12): met; against Cthulhu Mythos (10): met.", desc)
        self.assertIn("Both: the goal agreed with the Keeper is reached.", desc)
        self.assertIn("SAN 45 → 44", desc)
        self.assertEqual(self.values()[2], 44)
        self.reader.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                            "VALUES (?, ?, 'Temporarily insane', ?, 'temporary')", (self.cid, self.ada_id, str(KEEPER)))
        self.reader.commit()
        self.assertIn("is insane, so the augmented use costs no Sanity", augmented(0, 7))
        self.assertEqual(self.values()[2], 44)

    def test_an_augmented_use_fails_on_neither_number_and_its_sanity_is_written_before_the_post(self):
        """(Pulp Cthulhu pp. 78-79). Medicine 60, Mythos 10: 37 meets neither 12 nor 10, so it is a failed
        use: Push is offered, Luck is priced to 12 (25) and to 10 (27, both), and a push to 38 carries the reminder.
        At SAN 1 an 09 whose post cannot be sent still leaves SAN 0 with permanent insanity set."""
        from cocbot.characters.service import InvestigatorService
        from tests.fakes import set_input
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Medicine", 60)
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Cthulhu Mythos", 10)
        self.reader.execute("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source) "
                            "VALUES (?, 'insane_skill_augmentation', 'insane', 'insanity')", (self.ada_id,))
        self.reader.commit()
        self.put(san=45, luck=50)

        def augmented(ones, tens, fail=False):
            play.feed(ones, tens)
            i = play.it(ALICE, TABLE)
            if fail:
                async def lost(*a, **k):
                    raise RuntimeError("the send failed")
                i.response.send_message = lost
            try:
                self.arun(self.bot.tree.get_command("check").callback(i, "medicine", 0, None, True, False,
                                                                      "insane_skill_augmentation:roll:"))
            except RuntimeError:
                pass
            return i

        view = augmented(7, 3).response.calls[0][2]["view"]
        luck = self.press(view.luck_button).response.calls[0][2]["view"]
        self.assertEqual([b.label for b in luck.option_buttons],
                         ["to a fifth of the skill: −25 Luck", "to both numbers: −27 Luck"])
        modal = self.press(view.push_button).response.calls[0][1][0]
        set_input(modal.line, "He tries again")
        play.feed(8, 3, 5)
        pushed = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(pushed))
        self.assertIn("at least 1D6 = **5**", pushed.response.calls[0][2]["embed"].description)
        self.put(san=1)
        augmented(9, 0, fail=True)
        self.assertEqual(self.values()[2], 0)
        self.assertIn(("permanent",), self.q("SELECT bot_key FROM campaign_conditions WHERE investigator_id=? AND "
                                             "removed_at IS NULL", self.ada_id))       # SAN 0, set before the post
