"""Questions must still describe the change they are about to make."""
from types import SimpleNamespace

from apps.discord_bot.campaigns.campaign_confirmations import confirm_leave, confirm_remove
from apps.discord_bot.keeper.roster_views import render_request
from apps.discord_bot.play.wounds.wound_followups import dying_view
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.recovery.question_recovery import recover
from cocbot.campaigns import sanity_day, sanity_mythos
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.storage.requests import request
from engine.errors import InvalidState
from cocbot.pulp import states
from cocbot.pulp.service import PulpService
from tests import test_pulp_discord_play as play
from tests.helpers import SeqRandom
from tests.test_keeper_adjust import ALICE, CAROL, DM, ERIN, GUILD, KEEPER, LAMP_CH, TABLE, KeeperAdjustBase
from tests.test_roll_followups import Message
from engine.discord.controls import bare


class CampaignConfirmations(KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.svc = CampaignService(self.reader)
        self.put(hp=24, san=45, luck=50)

    def test_restore_the_maximum_before_reverting_the_clamp(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "CON", "5")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='hp'")[0][0]
        self.assertEqual(self.values()[0], 14)
        with self.assertRaises(InvalidState):
            self.svc.revert(KEEPER, self.cid, event)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "CON", "55")
        self.svc.revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[0], 24)

    def test_shock_returns_mythos_before_capping_sanity(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "54")
        self.kadjust(san="-9")
        loss, onset = self.q("SELECT ref_id,event_id FROM campaign_events WHERE kind='sanity_insanity'")[0]
        sanity_mythos.mythos(self.reader, KEEPER, self.cid, onset)
        undo = self.svc.revert(KEEPER, self.cid, loss)
        self.assertEqual((self.values()[2], undo.new_value), (45, "45"))

    def test_undo_first_aid_leaves_one_dying_roll(self):
        self.kadjust("Erin", hp="-12")
        self.kadjust("Erin", hp="-12")
        roll = play.PulpDiscordTests.check(self, ALICE, "First Aid", 5, 0, channel=TABLE)["view"]
        heal = play.it(ALICE, TABLE, message=Message())
        self.arun(roll.heal_button.callback(heal))
        select = heal.response.calls[0][2]["view"].select
        select._values = [str(self.erin_id)]
        save = play.it(ALICE, TABLE)
        self.arun(select.callback(save))
        sanity = save.followup.calls[0][1]["view"].san_button
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='hp'")[0][0]
        self.assertGreater(self.values(self.erin_id)[0], 0)
        self.svc.revert(KEEPER, self.cid, event)

        press = play.it(ERIN, TABLE)
        play.feed(3, 8)
        self.arun(sanity.callback(press))
        self.assertIn("History entry has been reverted or removed", play.text_of(press.response.calls[0]))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(5,)])

        async def redraw():
            return dying_view(self.db, self.svc.last_states, "en", f"rv:{event}")
        with request(KEEPER, TABLE, "en"):
            view = self.arun(redraw())
        self.assertEqual(self.q("SELECT question_id FROM questions WHERE kind='con.dying' AND status='open'"),
                         [(view.question_id,)])

    def recovery(self, who):
        return self.keeper_cmd("luck_recovery", play.it(who, TABLE))[2]["view"].confirm_button

    def test_luck_recovery_confirms_the_new_rules_before_rolling(self):
        old = self.recovery(KEEPER)
        self.svc.set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True, luck_spending=True)
        play.feed(90, 4, 90, 3)
        press = play.it(KEEPER, TABLE)
        self.arun(old.callback(press))
        self.assertEqual(self.values()[3], 50)
        prompt = press.response.calls[0]
        self.assertIn("Standard 7e", play.text_of(prompt))
        self.arun(prompt[2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[3], 54)

    def test_two_open_recoveries_require_a_new_warning(self):
        first, second = self.recovery(KEEPER), self.recovery(CAROL)
        play.feed(3, 3, 3, 3, 5, 5, 5, 5)
        self.arun(first.callback(play.it(KEEPER, TABLE)))
        press = play.it(CAROL, TABLE)
        self.arun(second.callback(press))
        self.assertEqual(self.values()[3], 58)
        again = press.response.calls[0][2]["view"].confirm_button
        self.assertEqual(again.label, "Run it again")
        self.arun(again.callback(play.it(CAROL, TABLE)))
        self.assertEqual(self.values()[3], 68)

    def test_luck_recovery_skips_the_dead(self):
        self.kadjust(hp="-30", luck="20")
        play.feed(90, 9, 9, 90, 9, 9)
        press = play.it(KEEPER, TABLE)
        self.arun(self.recovery(KEEPER).callback(press))
        self.assertEqual(self.values()[3], 20)
        self.assertIn("**Ada**: nothing (marked Dead)", press.followup.calls[0][0][0])

    def test_typed_dying_roll_supersedes_the_rejoin_offer(self):
        from cocbot.campaigns.questions import keeper_waiting
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        self.svc.leave(ALICE, self.cid)
        self.svc.invite(KEEPER, self.cid, ALICE)
        join = play.it(ALICE, TABLE)
        join.client = self.bot
        self.arun(self.campaign_cog.join.callback(self.campaign_cog, join, "Ada"))
        self.assertIn("Dying", join.followup.calls[0][0][0])
        offer = join.followup.calls[0][1]["view"].children[0]
        play.feed(4, 2)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "CON"))
        late = play.it(KEEPER, TABLE)
        self.arun(offer.callback(late))
        self.assertIn("newer prompt", play.text_of(late.response.calls[0]))
        self.assertEqual([w.kind for w in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["con.dying"])

    def test_deny_does_not_follow_a_replacement_request(self):
        alex = InvestigatorService(self.reader).copy(ALICE, self.ada_id, "Alex")
        self.svc.leave(ALICE, self.cid)
        self.svc.join(ALICE, self.cid, self.ada_id)
        ask = play.it(KEEPER, TABLE)

        async def deny():
            ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
            _, view = render_request(ctx, self.cid, str(ALICE))
            await view._deny(ask)
        self.arun(deny())
        self.svc.join(ALICE, self.cid, alex.id)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual([inv.name for _, inv in self.svc.pending(KEEPER, self.cid)], ["Alex"])

    def test_leave_does_not_follow_a_second_join(self):
        ask = play.it(ALICE, TABLE)
        ctx = Ctx(self.db, ALICE, GUILD, "en", TABLE)
        self.arun(confirm_leave(ask, ctx, self.svc._campaign(self.cid)))
        self.svc.leave(ALICE, self.cid)
        self.svc.join(ALICE, self.cid, self.ada_id)
        self.svc.approve(KEEPER, self.cid, ALICE)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")

    def test_rest_offers_waking_after_failed_con(self):
        hit = self.kadjust(hp="-13")[2]["view"]
        play.feed(5, 9)
        self.arun(hit.con_button.callback(play.it(ALICE, TABLE, message=Message())))
        rest = self.keeper_cmd("rest", play.it(KEEPER, TABLE))
        self.assertIn("Wakes up", rest[2]["view"].children[0].label)
        self.arun(rest[2]["view"].children[0].callback(play.it(KEEPER, TABLE)))
        self.assertFalse(self.svc.entry(KEEPER, self.cid, self.ada_id).conditions)

    def mark(self, cid, iid, state, source=None):
        self.reader.execute("INSERT INTO campaign_conditions (campaign_id,investigator_id,added_by,label,state_key,state_source) "
                            "VALUES (?,?,?,?,?,?)", (cid, iid, KEEPER, states.LABELS[state], state, source))
        self.reader.commit()

    def test_loss_at_new_ceiling_still_undoes_insanity(self):
        self.kadjust(san="-9")
        event = self.q("SELECT event_id FROM campaign_events WHERE field='san' AND kind='resource'")[-1][0]
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "63")
        self.assertTrue(self.svc.entry(KEEPER, self.cid, self.ada_id).conditions)
        self.svc.revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[2], 36)
        self.assertEqual(sanity_day.day_state(self.reader, self.cid, self.ada_id).lost, 0)
        self.assertFalse(self.svc.entry(KEEPER, self.cid, self.ada_id).conditions)

    def test_hit_at_new_ceiling_still_undoes_its_mark(self):
        self.kadjust(hp="-10")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='hp'")[0][0]
        self.mark(self.cid, self.ada_id, states.UNCONSCIOUS_CON, event)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "CON", "5")
        self.svc.revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[0], 14)
        self.assertFalse(self.svc.entry(KEEPER, self.cid, self.ada_id).conditions)

    def test_san_maximum_reduction_still_requires_repair(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "60")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='san'")[0][0]
        with self.assertRaises(InvalidState):
            self.svc.revert(KEEPER, self.cid, event)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "54")
        self.svc.revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[2], 45)

    def test_capped_loss_from_yesterday_stays_revertible(self):
        self.kadjust(san="-3")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='san'")[0][0]
        sanity_day.begin_day(self.reader, KEEPER, self.cid)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "57")
        with self.assertRaisesRegex(InvalidState, "Restore the SAN maximum"):
            self.svc.revert(KEEPER, self.cid, event)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "54")
        self.svc.revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[2], 45)

    def dying_after_reversal(self, channel, *, switch=False):
        self.kadjust("Erin", hp="-12")
        dying = self.kadjust("Erin", hp="-12")[2]["view"].con_button
        if switch:
            self.svc.set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        self.kadjust("Erin", hp="+2", quiet=True)
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE field='hp'")[0][0]
        self.svc.revert(KEEPER, self.cid, event)

        async def redraw():
            return dying_view(self.db, self.svc.last_states, "en", f"rv:{event}")
        with request(KEEPER, channel, "en"):
            return dying, self.arun(redraw())

    def test_quiet_heal_reversal_shares_the_players_dying_roll(self):
        dying, keeper = self.dying_after_reversal(TABLE)
        self.assertEqual(keeper.question_id, dying.question.question_id)
        play.feed(5, 2)
        self.arun(dying.callback(play.it(ERIN, TABLE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])
        self.arun(keeper.con_button.callback(play.it(KEEPER, TABLE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])

    def test_dying_round_survives_a_ruleset_switch(self):
        dying, keeper = self.dying_after_reversal(TABLE, switch=True)
        self.assertNotEqual(keeper.question_id, dying.question.question_id)
        play.feed(5, 2, 9, 9)
        self.arun(dying.callback(play.it(ERIN, TABLE, message=Message())))
        self.arun(keeper.con_button.callback(play.it(KEEPER, TABLE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])

    def test_dying_round_shared_across_two_channels(self):
        self.svc.link_channel(KEEPER, self.cid, play.LOUNGE, GUILD)
        dying, keeper = self.dying_after_reversal(play.LOUNGE)
        self.assertNotEqual(keeper.question_id, dying.question.question_id)
        play.feed(5, 2, 9, 9)
        self.arun(keeper.con_button.callback(play.it(KEEPER, play.LOUNGE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])
        self.arun(dying.callback(play.it(ERIN, TABLE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])

    def test_console_lists_only_the_latest_wake_but_either_button_works(self):
        from cocbot.campaigns.questions import keeper_waiting
        self.mark(self.cid, self.ada_id, states.UNCONSCIOUS_CON)
        self.svc.link_channel(KEEPER, self.cid, play.LOUNGE, GUILD)
        first = self.keeper_cmd("rest", play.it(KEEPER, TABLE))[2]["view"].children[0]
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        self.keeper_cmd("rest", play.it(KEEPER, play.LOUNGE))
        due = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertEqual([q.channel_id for q in due if q.kind == "wake"], [str(play.LOUNGE)])
        self.arun(first.callback(play.it(KEEPER, TABLE, message=Message())))
        self.assertNotIn(states.UNCONSCIOUS_CON, states.held(self.reader, self.cid, self.ada_id))

    def test_wake_buttons_distinguish_patients_after_restart(self):
        for iid, suffix in ((self.ada_id, "A"), (self.erin_id, "B")):
            self.reader.execute("UPDATE characters SET name=? WHERE character_id=?", ("X" * 63 + suffix, iid))
            self.mark(self.cid, iid, states.UNCONSCIOUS_CON)
        buttons = self.keeper_cmd("rest", play.it(KEEPER, TABLE))[2]["view"].children
        first, second = buttons
        self.assertNotEqual(first.label, second.label)
        for button in buttons:
            self.assertLessEqual(len(button.label), 80)
            copy, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(button.custom_id))
            self.assertEqual(copy.children[0].label, button.label)

    def test_rest_does_not_wake_a_stabilised_patient(self):
        self.put(self.bob_id, hp=1)
        for mark in (states.UNCONSCIOUS_CON, states.STABILISED):
            self.mark(self.lamp, self.bob_id, mark)
        post = self.keeper_cmd("rest", play.it(KEEPER, LAMP_CH))
        self.assertIsNone(post[2].get("view"))

    def test_dm_roll_omits_the_campaign_and_keeper_instruction(self):
        InvestigatorService(self.reader).select(ALICE, self.ada_id)
        play.feed(0, 8)
        dm = self.it(ALICE, DM)
        self.arun(self.bot.tree.get_command("check").callback(dm, "SAN", 0, None, True))
        text = dm.response.calls[0][2]["embed"].description
        self.assertNotIn("Masks", text)
        self.assertNotIn("Keeper, choose", text)

    def test_personal_recovery_respects_carried_death(self):
        self.kadjust(hp="-30", luck="20")
        self.svc.leave(ALICE, self.cid)
        with self.assertRaises(InvalidState):
            PulpService(self.reader).recover_luck(ALICE, SeqRandom([90, 9, 9]), GUILD)
        self.assertEqual(self.values()[3], 20)

    def request_again(self):
        self.svc.leave(ALICE, self.cid)
        self.svc.join(ALICE, self.cid, self.ada_id)
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)

        async def request():
            return render_request(ctx, self.cid, str(ALICE))[1]
        return self.arun(request())

    def test_approve_does_not_follow_a_remade_request(self):
        request = self.request_again()
        self.svc.deny(KEEPER, self.cid, ALICE)
        self.svc.join(ALICE, self.cid, self.ada_id)
        copy, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(request.children[0].custom_id))
        self.arun(copy.children[0].callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.svc._member(self.cid, ALICE).status, "requested")

    def test_stored_remove_still_works_on_first_request(self):
        self.request_again()
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        ask = play.it(KEEPER, TABLE)
        self.arun(confirm_remove(ask, ctx, self.svc._campaign(self.cid), SimpleNamespace(id=ALICE), None))
        # A confirmation saved before revisions were recorded had no active participant.
        self.reader.execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.roster',json('[]')) "
                            "WHERE kind='campaign.remove'")
        self.reader.commit()
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertFalse(self.svc.pending(KEEPER, self.cid))

    def test_remove_does_not_follow_a_replacement_request(self):
        alex = InvestigatorService(self.reader).copy(ALICE, self.ada_id, "Alex")
        self.request_again()
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        ask = play.it(KEEPER, TABLE)
        self.arun(confirm_remove(ask, ctx, self.svc._campaign(self.cid), SimpleNamespace(id=ALICE), None))
        self.svc.join(ALICE, self.cid, alex.id)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual([inv.name for _, inv in self.svc.pending(KEEPER, self.cid)], ["Alex"])

    def test_deny_does_not_follow_a_remade_request(self):
        request = self.request_again()
        ask = play.it(KEEPER, TABLE)
        self.arun(request._deny(ask))
        self.svc.deny(KEEPER, self.cid, ALICE)
        self.svc.join(ALICE, self.cid, self.ada_id)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.svc._member(self.cid, ALICE).status, "requested")

    def test_unlinked_check_names_the_table_without_calling_the_keeper(self):
        post = play.PulpDiscordTests.check(self, ALICE, "SAN", 0, 8)["embed"]
        self.assertIn("Masks", post.description)
        self.assertNotIn("Keeper, choose", post.description)
