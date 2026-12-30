"""Questions must still describe the change they are about to make."""
import json
from types import SimpleNamespace
from unittest import mock

import discord

from engine.discord.campaign_confirmations import confirm_end, confirm_leave, confirm_remove
from engine.discord.campaign_requests import render_request
from apps.discord_bot.play.wounds.wound_followups import dying_view
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.recovery.question_recovery import recover
from cocbot.campaigns import lifecycle, sanity_day, sanity_mythos
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.storage.requests import request
from engine.errors import InvalidState, NotFound
from cocbot.pulp import states
from cocbot.pulp.service import PulpService
from tests import test_pulp_discord_play as play
from tests.fakes import fake_thread
from tests.helpers import SeqRandom
from tests.test_keeper_adjust import ALICE, CAROL, DM, DORA, ERIN, GUILD, KEEPER, LAMP_CH, LOUNGE, TABLE, KeeperAdjustBase
from tests.test_roll_followups import Message
from cocbot.campaigns.questions import get as store_get
from cocbot.campaigns.waiting import keeper_waiting
from engine.discord import decisions
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.discord.controls import bare, prepare


def private_message(view=None):
    from discord.components import ActionRow
    if view:
        prepare(view)
    rows = [ActionRow(r) for r in view.to_components()] if view else []
    return SimpleNamespace(id=1, flags=SimpleNamespace(ephemeral=True), components=rows)


class CampaignConfirmations(KeeperAdjustBase):
    def setUp(self):
        # Shared-cache SQLite locks readers out of the very uncommitted state this probe must see.
        self.real_file = self._testMethodName == "test_end_posts_once_after_commit_even_if_private_edit_times_out"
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
        from cocbot.campaigns.waiting import keeper_waiting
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
        # Even under the answer lock, the Console's refusal is for a private control.
        other = play.it(CAROL, TABLE)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(other))
        self.assertIn("Only the person who opened this", play.text_of(other.response.calls[0]))
        self.assertTrue(other.response.calls[0][2]["ephemeral"])
        self.svc.join(ALICE, self.cid, alex.id)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual([inv.name for _, inv in self.svc.pending(KEEPER, self.cid)], ["Alex"])

    def test_leave_does_not_follow_a_second_join(self):
        ask = self.pressed(ALICE, "button")
        ctx = Ctx(self.db, ALICE, GUILD, "en", TABLE)
        self.arun(confirm_leave(ask, ctx, self.svc.campaign(self.cid)))
        self.svc.leave(ALICE, self.cid)
        self.svc.join(ALICE, self.cid, self.ada_id)
        self.svc.approve(KEEPER, self.cid, ALICE)
        press = self.live_confirm(ALICE, ask.response.calls[0][2]["view"])
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        # asked again in place with the current terms; the old question is closed as replaced
        changed = play.text_of(press.response.calls[0]).split("\n")[0]
        self.assertEqual(changed, "Something changed. Check the new details.")
        said = press.response.calls[0][2]
        rows = "SELECT status, answer FROM questions WHERE kind='campaign.leave' ORDER BY question_id"
        self.assertEqual(self.q(rows),
                         [("stale", "replaced"), ("open", None)])
        self.live_confirm(ALICE, said["view"])
        self.assertIsNone(self.svc.role_of(self.cid, ALICE))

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
        from cocbot.campaigns.waiting import keeper_waiting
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
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "requested")

    def test_an_old_remove_with_no_terms_must_name_the_request_first(self):
        self.request_again()
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        ask = self.pressed(KEEPER, "button")
        self.arun(confirm_remove(ask, ctx, self.svc.campaign(self.cid), SimpleNamespace(id=ALICE), None))
        # A confirmation saved before revisions were recorded had no active participant.
        self.reader.execute("UPDATE question_records SET snapshot=json_remove(snapshot,'$.terms','$.roster') "
                            "WHERE kind='campaign.remove'")
        self.reader.commit()
        press = self.live_confirm(KEEPER, ask.response.calls[0][2]["view"])
        self.assertTrue(self.svc.pending(KEEPER, self.cid))
        self.assertIn("with **Ada**?", play.text_of(press.response.calls[0]))
        self.live_confirm(KEEPER, press.response.calls[0][2]["view"])
        self.assertFalse(self.svc.pending(KEEPER, self.cid))

    def test_remove_does_not_follow_a_replacement_request(self):
        alex = InvestigatorService(self.reader).copy(ALICE, self.ada_id, "Alex")
        self.request_again()
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        ask = self.pressed(KEEPER, "button")
        self.arun(confirm_remove(ask, ctx, self.svc.campaign(self.cid), SimpleNamespace(id=ALICE), None))
        self.svc.join(ALICE, self.cid, alex.id)
        self.live_confirm(KEEPER, ask.response.calls[0][2]["view"])
        self.assertEqual([inv.name for _, inv in self.svc.pending(KEEPER, self.cid)], ["Alex"])

    def test_deny_does_not_follow_a_remade_request(self):
        request = self.request_again()
        ask = play.it(KEEPER, TABLE)
        self.arun(request._deny(ask))
        self.svc.deny(KEEPER, self.cid, ALICE)
        self.svc.join(ALICE, self.cid, self.ada_id)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "requested")

    def test_old_denial_after_approval_has_nothing_to_resume(self):
        request = self.request_again()
        ask = play.it(KEEPER, TABLE)
        self.arun(request._deny(ask))
        denial = ask.response.calls[0][2]["view"]
        custom = bare(denial.confirm_button.custom_id)
        resume, _ = recover(self.db, KEEPER, TABLE, "en", custom=custom)
        self.svc.approve(KEEPER, self.cid, ALICE)
        view, text = recover(self.db, KEEPER, TABLE, "en", custom=custom)
        self.assertIsNone(view)
        self.assertEqual(text, "This request was already approved.")
        late = play.it(KEEPER, TABLE)
        self.arun(resume.children[0].callback(late))
        self.assertIn("already approved", play.text_of(late.response.calls[0]))

    def test_unlinked_check_names_the_table_without_calling_the_keeper(self):
        post = play.PulpDiscordTests.check(self, ALICE, "SAN", 0, 8)["embed"]
        self.assertIn("Masks", post.description)
        self.assertNotIn("Keeper, choose", post.description)

    def pressed(self, who, custom, message=None):
        """A press no live view takes (after a restart): its id, the message it is on, and the bot's database."""
        return SimpleNamespace(**vars(play.it(who, TABLE, message=message or private_message())), client=SimpleNamespace(db_path=self.db),
                               type=discord.InteractionType.component, data=dict(custom_id=custom, component_type=2))

    def live_confirm(self, who, view):
        press = self.pressed(who, bare(view.confirm_button.custom_id), private_message(view))
        self.arun(view.confirm_button.callback(press))
        return press

    def test_end_confirm_cannot_come_from_a_different_question(self):
        end = self.decision("end")[2]["view"]
        other = self.decision("remove")[2]["view"]
        custom = bare(end.confirm_button.custom_id)
        for restart in (False, True):
            it = self.pressed(KEEPER, custom, private_message(other))
            self.arun(decisions.restore(it, custom) if restart else end.confirm_button.callback(it))
            self.assertEqual(self.svc.campaign(self.cid).status, "active")
            self.assertEqual(it.response.calls[0][0], "send_message")
            self.assertTrue(it.response.calls[0][2]["ephemeral"])
            self.assertFalse(it.followup.calls)

    def test_a_campaign_confirmation_answers_alike_live_and_after_a_restart(self):
        ctx = Ctx(self.db, ALICE, GUILD, "en", TABLE)
        camp = self.svc.campaign(self.cid)
        ask = self.pressed(ALICE, "button")
        self.arun(confirm_leave(ask, ctx, camp))
        view = ask.response.calls[0][2]["view"]
        confirm, cancel = (bare(b.custom_id) for b in (view.confirm_button, view.cancel_button))
        stranger = self.pressed(KEEPER, "button")
        self.arun(view.confirm_button.callback(stranger))           # someone else's private question
        self.assertTrue(stranger.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        live = self.pressed(ALICE, "button")
        self.arun(view.cancel_button.callback(live))
        self.assertEqual(play.text_of(live.response.calls[0]), "Cancelled.")
        for custom in (confirm, cancel):                            # a restart, then either button: for good
            press = self.pressed(ALICE, custom)
            self.arun(decisions.restore(press, custom))
            self.assertEqual(play.text_of(press.response.calls[0]), "This was already cancelled.")
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        again = self.pressed(ALICE, "button")
        self.arun(confirm_leave(again, ctx, camp))
        confirm = bare(again.response.calls[0][2]["view"].confirm_button.custom_id)
        press = self.pressed(ALICE, confirm, private_message(again.response.calls[0][2]["view"]))
        self.arun(decisions.restore(press, confirm))                # first pressed after a restart: it acts
        self.assertIn("You left **", play.text_of(press.response.calls[0]))
        self.assertIsNone(self.svc.role_of(self.cid, ALICE))
        second = self.pressed(ALICE, confirm)
        self.arun(decisions.restore(second, confirm))
        self.assertEqual([play.text_of(c) for c in second.response.calls], ["This was already saved."])

    def test_old_restart_reply_with_two_pairs_only_cancels_the_pressed_question(self):
        from apps.discord_bot.posts.panels import ConfirmView
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        end, remove = ConfirmView(ctx, None, None), ConfirmView(ctx, None, None)
        with request(KEEPER, TABLE, "en"):
            end.ask(self.db, "campaign.end", "opener_keeper", campaign=self.cid, user=KEEPER, channel=TABLE,
                    prompt="End **Masks**?", data=dict(guild=GUILD))
            remove.ask(self.db, "campaign.remove", "opener_keeper", campaign=self.cid, user=KEEPER, channel=TABLE,
                       prompt="Remove Ada?", data=dict(guild=GUILD, target=ALICE, reason=None))
        host = private_message(end)
        buttons = host.components[0].children
        buttons.extend(private_message(remove).components[0].children)
        cancel = bare(remove.cancel_button.custom_id)
        it = self.pressed(KEEPER, cancel, host)
        self.arun(decisions.restore_old(it, cancel))
        self.assertEqual(self.q("SELECT kind,status FROM questions ORDER BY question_id"),
                         [("campaign.end", "open"), ("campaign.remove", "withdrawn")])
        self.assertEqual([b.disabled for b in it.response.calls[0][2]["view"].children], [False, False, True, True])
        buttons.append(buttons[0])
        confirm = bare(end.confirm_button.custom_id)
        it = self.pressed(KEEPER, confirm, host)
        self.arun(decisions.restore_old(it, confirm))
        self.assertEqual(play.text_of(it.response.calls[0]), "This is no longer available.")
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='campaign.end'"), [("open",)])

    def test_a_confirmation_drawn_before_it_moved_answers_its_old_buttons(self):
        from apps.discord_bot.posts.panels import ConfirmView
        ctx = Ctx(self.db, ALICE, GUILD, "en", TABLE)

        def old_post():
            """As the first game drew it before update 23: random-suffix ids, the red button Confirm."""
            async def nothing(it):
                raise AssertionError("an old post's callbacks are gone after a restart")
            view = ConfirmView(ctx, nothing, nothing)
            with request(ALICE, TABLE, "en"):
                view.ask(self.db, "campaign.leave", "opener", campaign=self.cid, user=ALICE, channel=TABLE,
                         prompt="Leave **Masks**? Your investigator keeps its HP, MP, SAN and Luck.", data=dict(guild=GUILD, target=ALICE, reason=None))
            message = private_message(view)
            return message, bare(view.confirm_button.custom_id), bare(view.cancel_button.custom_id)

        message, confirm, cancel = old_post()
        self.assertRegex(confirm, r"^question:\d+:[0-9a-f]{32}$")
        for bad in ("select", "disabled", "split", "two red", "suffix", "missing", "duplicate"):
            import copy
            host = copy.deepcopy(message)
            row, = host.components
            yes, no = row.children
            press = self.pressed(ALICE, confirm, host)
            if bad == "select":
                press.data["component_type"] = 3
            elif bad == "disabled":
                no.disabled = True
            elif bad == "split":
                host.components.append(copy.deepcopy(row))
                host.components[1].children = [row.children.pop()]
            elif bad == "two red":
                no.style = discord.ButtonStyle.danger
            elif bad == "suffix":
                no.custom_id += "!"
            elif bad == "missing":
                row.children.pop()
            else:
                no.custom_id = yes.custom_id
            self.arun(decisions.restore_old(press, confirm))
            self.assertEqual(play.text_of(press.response.calls[0]), "This is no longer available.", bad)
            self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        press = self.pressed(ALICE, cancel, message)
        self.arun(decisions.restore_old(press, cancel))
        self.assertEqual(play.text_of(press.response.calls[0]), "Cancelled.")
        press = self.pressed(ALICE, confirm, message)
        self.arun(decisions.restore_old(press, confirm))
        self.assertEqual(play.text_of(press.response.calls[0]), "This was already cancelled.")
        message, confirm, _ = old_post()
        unknown = self.pressed(ALICE, confirm, SimpleNamespace(id=2, components=[]))   # the post shows no such button
        self.arun(decisions.restore_old(unknown, confirm))
        self.assertEqual(play.text_of(unknown.response.calls[0]), "This is no longer available.")
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        # the Resume the old restart reply drew for it: a lone grey button, which asked the question again
        from apps.discord_bot.posts.questions import restoring_question
        from apps.discord_bot.recovery.question_recovery import resume
        token = restoring_question.set(store_get(self.reader, int(confirm.split(":")[1])))
        try:
            again = resume(self.db, restoring_question.get(), "en", None)
        finally:
            restoring_question.reset(token)
        old = bare(again.children[0].custom_id)
        self.assertEqual(old.split(":")[:2], confirm.split(":")[:2])
        resumed = private_message(again)
        shown = self.pressed(ALICE, old, resumed)
        self.arun(decisions.restore_old(shown, old))
        self.assertIn("Leave **Masks**?", play.text_of(shown.response.calls[0]))
        self.assertEqual([bare(b.custom_id).split(":")[2] for b in shown.response.calls[0][2]["view"].children],
                         ["confirm", "cancel"])
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        press = self.pressed(ALICE, confirm, message)
        self.arun(decisions.restore_old(press, confirm))
        self.assertIn("replaced", play.text_of(press.response.calls[0]))
        press = self.live_confirm(ALICE, shown.response.calls[0][2]["view"])
        self.assertIn("You left **", play.text_of(press.response.calls[0]))
        self.assertIsNone(self.svc.role_of(self.cid, ALICE))

    def test_a_removal_after_the_player_left_says_why_in_its_place(self):
        self.request_again()
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        ask = self.pressed(KEEPER, "button")
        self.arun(confirm_remove(ask, ctx, self.svc.campaign(self.cid), SimpleNamespace(id=ALICE), None))
        self.svc.deny(KEEPER, self.cid, ALICE)
        press = self.live_confirm(KEEPER, ask.response.calls[0][2]["view"])
        kind, _, said = press.response.calls[0]
        self.assertEqual((kind, said["content"], said["view"]),
                         ("edit_message", "That user is not a member of this campaign.", None))
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='campaign.remove'"), [("stale",)])
        late = self.restored(ask.response.calls[0][2]["view"])
        self.assertEqual(play.text_of(late.response.calls[0]), said["content"])

    def test_a_shared_confirmations_terms_are_neither_the_keepers_wait_nor_a_campaign_receipts_question(self):
        """A `confirm` row (engine/table/prompts.py) in a campaign is not on the Keeper's waiting list, and a receipt
        of the game's own campaign action, whose metadata names its campaign question as `question`, is never read as
        a confirmation's (that key is `confirm_question`)."""
        from engine.table import prompts
        from engine.table.confirmation import Button
        button = Button("k", None, "", None, str(ALICE), str(TABLE), 2**31, b"0" * 12, 1)
        snapshot = json.dumps(dict(button=button.encode(), until=button.until, asker="sheet", terms={},
                                   in_place=False))
        with get_conn(self.db) as conn, one_tx(conn) as tx:
            row = questions.ask(tx, "confirm", snapshot, "keeper", user=str(ALICE), campaign=self.cid,
                                channel=str(TABLE))
        self.assertNotIn("confirm", [w.kind for w in keeper_waiting(self.reader, self.cid, keeper=KEEPER)])
        with get_conn(self.db) as conn, one_tx(conn) as tx:
            questions.finish(tx, row, "answered", str(ALICE), "done")
            tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES ('r1', ?, 1, ?)",
                       (json.dumps(dict(status="done", question=row)), button.encode()))
        self.assertIsNone(prompts.recall(self.db, button))      # the campaign's `question` is not the confirmation's
        with get_conn(self.db) as conn, one_tx(conn) as tx:
            tx.execute("UPDATE receipts SET outcome=? WHERE request='r1'",
                       (json.dumps(dict(status="done", question=row + 1, confirm_question=row)),))
        self.assertEqual(prompts.recall(self.db, button).status, "answered")

    def decision(self, kind, actor=KEEPER):
        it = play.it(actor, TABLE)
        ctx = Ctx(self.db, actor, GUILD, "en", TABLE)
        camp = self.svc.campaign(self.cid)
        if kind == "end":
            self.arun(confirm_end(it, ctx, camp, ["Outdated"]))
        elif kind == "leave":
            self.arun(confirm_leave(it, ctx, camp))
        else:
            self.arun(confirm_remove(it, ctx, camp, SimpleNamespace(id=ALICE), None))
        return it.response.calls[0]

    def restored(self, view, actor=KEEPER, **kwargs):
        custom = bare(view.confirm_button.custom_id)
        it = self.pressed(actor, custom, private_message(view))
        for key, value in kwargs.items():
            setattr(it, key, value)
        self.arun(decisions.restore(it, custom))
        return it

    def test_a_request_cannot_authorize_revoking_a_new_invitation(self):
        self.svc.leave(ALICE, self.cid)
        self.assertIn("not a member", play.text_of(self.decision("remove")))
        self.assertFalse(self.q("SELECT 1 FROM questions WHERE kind='campaign.remove'"))
        self.svc.join(ALICE, self.cid, self.ada_id)
        request = self.decision("remove")
        self.assertIn("with **Ada**?", play.text_of(request))
        self.svc.deny(CAROL, self.cid, ALICE)
        self.svc.invite(CAROL, self.cid, ALICE)
        changed = self.restored(request[2]["view"]).response.calls[0]
        self.assertIn("new invitation", play.text_of(changed))
        self.assertIn("Withdraw the invitation", play.text_of(changed))
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "invited")
        self.svc.remove_player(CAROL, self.cid, ALICE)
        self.svc.invite(CAROL, self.cid, ALICE)
        fresh = self.restored(changed[2]["view"]).response.calls[0]
        self.assertIn("new invitation", play.text_of(fresh))
        self.restored(fresh[2]["view"])
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "removed")

    def test_end_asks_again_after_an_invitation(self):
        self.check_new_pending("invited", "invitation for")

    def test_end_asks_again_after_a_join_request(self):
        self.check_new_pending("requested", "request from")

    def check_new_pending(self, state, detail):
        for player in (ALICE, ERIN, DORA):
            self.svc.leave(player, self.cid)
        ask = self.decision("end")
        self.assertIn("0 investigator(s)", play.text_of(ask))
        self.assertNotIn("pending", play.text_of(ask))
        if state == "invited":
            self.svc.invite(KEEPER, self.cid, ALICE)
        else:
            self.svc.join(ALICE, self.cid, self.ada_id)
        old = self.restored(ask[2]["view"])
        fresh = old.response.calls[0]
        self.assertIn("Something changed. Check the new details.", play.text_of(fresh))
        self.assertIn(f"There is now a new {detail} <@{ALICE}>.", play.text_of(fresh))
        self.assertFalse(old.followup.calls)
        self.assertEqual(self.svc.campaign(self.cid).status, "active")
        self.assertEqual(self.svc.member(self.cid, ALICE).status, state)
        ended = self.restored(fresh[2]["view"])
        self.assertEqual(self.svc.campaign(self.cid).status, "archived")
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "removed")
        ((post,), kw), = ended.followup.calls
        self.assertFalse(kw.get("ephemeral"))
        self.assertIn("1 pending request(s) or invitation(s) were closed.", post)

    def test_end_shows_an_existing_invitation_and_accepts_one_confirm_after_restart(self):
        self.svc.leave(ALICE, self.cid)
        self.svc.invite(KEEPER, self.cid, ALICE)
        ask = self.decision("end")
        self.assertIn(f"1 pending invitation(s) for <@{ALICE}>", play.text_of(ask))
        self.restored(ask[2]["view"])
        self.assertEqual(self.svc.campaign(self.cid).status, "archived")

    def test_end_rechecks_a_remade_then_denied_request(self):
        self.svc.leave(ALICE, self.cid)
        self.svc.join(ALICE, self.cid, self.ada_id)
        ask = self.decision("end")
        self.assertIn(f"1 pending request(s) from <@{ALICE}>", play.text_of(ask))
        self.svc.deny(KEEPER, self.cid, ALICE)
        self.svc.join(ALICE, self.cid, self.ada_id)
        fresh = self.restored(ask[2]["view"]).response.calls[0]
        self.assertIn(f"new request from <@{ALICE}>", play.text_of(fresh))
        self.svc.deny(KEEPER, self.cid, ALICE)
        gone = self.restored(fresh[2]["view"]).response.calls[0]
        self.assertIn(f"The request from <@{ALICE}> is no longer pending.", play.text_of(gone))
        self.assertNotIn("1 pending request", play.text_of(gone))
        self.assertEqual(self.svc.campaign(self.cid).status, "active")

    def test_end_requires_the_name_roster_and_ticks_shown_together(self):
        from cocbot.campaigns.lifecycle import rename
        ask = self.decision("end")
        self.assertIn("**Ada**", play.text_of(ask))
        view = ask[2]["view"]
        rename(self.reader, KEEPER, self.cid, "Invasion", GUILD)
        with mock.patch.object(questions, "ask", side_effect=RuntimeError("cannot insert")):
            with self.assertRaisesRegex(RuntimeError, "cannot insert"):
                self.restored(view)
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='campaign.end'"), [("open",)])
        fresh = self.restored(view).response.calls[0]
        self.assertIn("name changed to **Invasion**", play.text_of(fresh))
        with self.reader:
            self.reader.execute("INSERT INTO investigator_ticks(investigator_id,skill_key) VALUES (?, 'listen')",
                                (self.ada_id,))
        fresh = self.restored(fresh[2]["view"]).response.calls[0]
        self.assertIn("ticks changed for **Ada**", play.text_of(fresh))
        self.svc.leave(ALICE, self.cid)
        self.svc.invite(KEEPER, self.cid, ALICE)
        self.svc.join(ALICE, self.cid, self.ada_id)
        fresh = self.restored(fresh[2]["view"]).response.calls[0]
        self.assertIn("Membership changed for **Ada**", play.text_of(fresh))
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")

    def test_end_names_a_rename_without_claiming_membership_or_ticks_changed(self):
        with self.reader:
            self.reader.execute("INSERT INTO investigator_ticks(investigator_id,skill_key) VALUES (?, 'listen')",
                                (self.ada_id,))
        view = self.decision("end")[2]["view"]
        with self.reader:
            self.reader.execute("UPDATE characters SET name='Alex' WHERE character_id=?", (self.ada_id,))
        text = play.text_of(self.restored(view).response.calls[0])
        self.assertIn("**Ada** was renamed to **Alex**.", text)
        self.assertNotIn("Membership changed", text)
        self.assertNotIn("ticks changed", text)

    def test_rename_on_a_pending_request_keeps_the_same_request(self):
        self.request_again()
        view = self.decision("remove")[2]["view"]
        with self.reader:
            self.reader.execute("UPDATE characters SET name='Alex' WHERE character_id=?", (self.ada_id,))
        text = play.text_of(self.restored(view).response.calls[0])
        self.assertIn("**Ada** was renamed to **Alex**.", text)
        self.assertIn("with **Alex**?", text)
        self.assertNotIn("new request", text)

    def test_request_without_a_pending_investigator_omits_the_name(self):
        self.request_again()
        with self.reader:
            self.reader.execute("UPDATE campaign_people SET pending_character_id=NULL WHERE campaign_id=? AND user_id=?",
                                (self.cid, ALICE))
        self.assertIn("to join **Masks**?", play.text_of(self.decision("remove")))

    def test_unreadable_terms_never_authorize_an_end(self):
        view = self.decision("end")[2]["view"]
        for broken in ("bad", "[]", '{"terms": {}}'):
            with self.reader:
                self.reader.execute("UPDATE question_records SET snapshot=? WHERE kind='campaign.end' "
                                    "AND status='open'", (broken,))
            prompt = self.restored(view).response.calls[0]
            self.assertIn("Review them before confirming.", play.text_of(prompt))
            self.assertIn("**Ada**", play.text_of(prompt))
            view = prompt[2]["view"]

    def test_an_end_for_the_keeper_only_even_after_restart(self):
        view = self.decision("end")[2]["view"]
        for actor in (ALICE, CAROL):
            refused = self.restored(view, actor)
            self.assertIn("Only the person", play.text_of(refused.response.calls[0]))
            self.assertTrue(refused.response.calls[0][2]["ephemeral"])
            self.assertFalse(refused.followup.calls)
            self.assertEqual(self.q("SELECT status FROM questions WHERE kind='campaign.end'"), [("open",)])
            self.assertFalse(self.q("SELECT 1 FROM receipts"))
        # Admission must precede even revealing whether a particular option is available.
        unknown = bare(view.confirm_button.custom_id).replace(":confirm", ":other")
        stranger = self.pressed(CAROL, unknown)
        self.arun(decisions.restore(stranger, unknown))
        self.assertIn("Only the person", play.text_of(stranger.response.calls[0]))
        elsewhere = self.restored(view, channel_id=LOUNGE)
        self.assertTrue(elsewhere.response.calls[0][2]["ephemeral"])
        for mode in (discord.InteractionType.modal_submit, discord.InteractionType.component):
            it = self.restored(view, type=mode, data={"component_type": 3, "components": []})
            self.assertIn("no longer available", play.text_of(it.response.calls[0]))
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        self.assertIn("ended", play.text_of(self.restored(view).response.calls[0]).lower())

    def test_lost_role_while_waiting_for_writer_and_departed_opener_retire_their_questions(self):
        leave = self.decision("leave", ALICE)[2]["view"]
        remove = self.decision("remove", CAROL)[2]["view"]
        original = decisions._run

        def demote(*args, **kwargs):
            self.svc.set_assistant(KEEPER, self.cid, CAROL, False)
            return original(*args, **kwargs)

        with mock.patch.object(decisions, "_run", demote):
            self.restored(remove, CAROL)
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        self.svc.leave(ALICE, self.cid)
        first = self.restored(leave, ALICE)
        second = self.restored(leave, ALICE)
        self.assertEqual(play.text_of(first.response.calls[0]), play.text_of(second.response.calls[0]))
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind IN ('campaign.remove','campaign.leave')"),
                         [("stale",), ("stale",)])

    def test_missing_pending_sheet_requires_new_remove_terms(self):
        self.request_again()
        ask = self.decision("remove")
        self.assertIn("with **Ada**?", play.text_of(ask))
        with self.reader:
            self.reader.execute("DELETE FROM coc_sheets WHERE investigator_id=?", (self.ada_id,))
        press = self.restored(ask[2]["view"])
        self.assertEqual(self.svc.member(self.cid, ALICE).status, "requested")
        self.assertFalse(press.followup.calls)
        self.assertNotIn("Ada", play.text_of(press.response.calls[0]))
        rows = self.q("SELECT status, answer, snapshot FROM questions WHERE kind='campaign.remove' ORDER BY question_id")
        self.assertEqual([(status, answer) for status, answer, _ in rows], [("stale", "replaced"), ("open", None)])
        pending = json.loads(rows[-1][2])["terms"]["members"][0]["pending"]
        self.assertEqual(pending, {"investigator": self.ada_id, "name": None})

    def test_missing_active_sheet_blocks_release_and_restored_confirmations(self):
        prompts = [(actor, self.decision(kind, actor)[2]["view"])
                   for kind, actor in (("leave", ALICE), ("remove", KEEPER), ("end", KEEPER))]
        with self.reader:
            # End reaches Erin first, so a failed release of Ada must undo Erin's too.
            self.reader.execute("UPDATE campaign_people SET updated_at='2000-01-01' WHERE campaign_id=? AND user_id=?",
                                (self.cid, ERIN))
            self.reader.execute("DELETE FROM coc_sheets WHERE investigator_id=?", (self.ada_id,))
        with self.subTest("preview"):
            preview = play.text_of(self.decision("end"))
            self.assertIn("**Erin**", preview)
            self.assertNotIn("Ada", preview)
        with self.subTest("roster"):
            with self.assertRaises(NotFound) as missing:
                self.svc.active_participants(self.cid)
            self.assertEqual(missing.exception.args[0].code, "b3_dev_not_found")
        with self.subTest("end"):
            with self.assertRaisesRegex(NotFound, "Investigator not found"):
                lifecycle.end(self.reader, KEEPER, self.cid)
            self.assertEqual(self.svc.role_of(self.cid, ERIN), "player")
            self.assertIsNotNone(self.svc.seat(self.cid, ERIN))
        for actor, view in prompts:
            with self.subTest(view.confirm_button.custom_id):
                reply = self.restored(view, actor).response.calls[0]
                self.assertTrue(reply[2]["ephemeral"])
                self.assertIn("Investigator not found.", play.text_of(reply))
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        self.assertFalse(self.q("SELECT 1 FROM questions WHERE status!='open'"))
        self.assertFalse(self.q("SELECT 1 FROM receipts"))

    def test_close_failure_rolls_back_each_action(self):
        from engine.storage.campaigns import channels
        finish = questions.finish

        def fail(tx, key, status, *args, **kwargs):
            if status == "answered":
                raise RuntimeError("could not finish")
            return finish(tx, key, status, *args, **kwargs)

        for kind, actor in (("leave", ALICE), ("remove", KEEPER), ("end", KEEPER)):
            view = self.decision(kind, actor)[2]["view"]
            with mock.patch.object(questions, "finish", fail), self.assertRaisesRegex(RuntimeError, "could not finish"):
                self.restored(view, actor)
            self.assertEqual(self.svc.role_of(self.cid, ALICE), "player", kind)
            self.assertIn(str(TABLE), channels(self.reader, self.cid))
            self.assertFalse(self.q("SELECT 1 FROM questions WHERE status!='open'"))
            self.assertFalse(self.q("SELECT 1 FROM receipts"))

    def test_end_posts_once_after_commit_even_if_private_edit_times_out(self):
        from engine.discord.campaign_screen import screen
        from engine.storage.campaigns import channels
        seen = []

        async def observe(*a, **kw):
            if not kw.get("ephemeral"):
                seen.append((self.q("SELECT status FROM campaigns WHERE campaign_id=?", self.cid),
                             self.q("SELECT status FROM questions WHERE kind='campaign.end'"),
                             list(channels(self.reader, self.cid)), self.q("SELECT count(*) FROM receipts")))

        view = self.decision("end")[2]["view"]
        it = self.pressed(KEEPER, bare(view.confirm_button.custom_id), private_message(view))
        it.response.edit_message = mock.AsyncMock(side_effect=TimeoutError)
        it.followup.send = observe
        failure = RuntimeError("cleanup failed")
        cleanup = mock.Mock(side_effect=failure)
        with mock.patch.object(type(screen()), "end_cleanup", return_value=cleanup), \
                self.assertLogs(decisions.log, level="ERROR") as logged:
            self.arun(view.confirm_button.callback(it))
        cleanup.assert_called_once_with(it)
        self.assertTrue(any(record.exc_info and record.exc_info[1] is failure for record in logged.records))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("ended", play.text_of(it.response.calls[0]).lower())
        self.assertNotIn("try again", play.text_of(it.response.calls[0]).lower())
        self.assertEqual(seen, [([("archived",)], [("answered",)], [], [(1,)])])

    def test_cancel_timeout_tells_the_opener_to_ignore_the_old_buttons(self):
        view = self.decision("end")[2]["view"]
        it = self.pressed(KEEPER, bare(view.cancel_button.custom_id), private_message(view))
        it.response.edit_message = mock.AsyncMock(side_effect=TimeoutError)
        self.arun(view.cancel_button.callback(it))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("Ignore the old Confirm button.\nCancelled.", play.text_of(it.response.calls[0]))
        self.assertFalse(it.followup.calls)
        self.assertEqual(play.text_of(self.restored(view).response.calls[0]), "This was already cancelled.")

    def test_end_posts_to_its_thread_under_another_campaign(self):
        self.end_in_thread(self.cid, TABLE, LAMP_CH)

    def test_end_side_campaign_in_a_thread_under_the_main_table(self):
        self.end_in_thread(self.lamp, LAMP_CH, TABLE)

    def end_in_thread(self, cid, own, parent):
        thread = 700000000000000999
        self.svc.link_channel(KEEPER, cid, thread, GUILD)
        self.svc.unlink_channel(KEEPER, cid, own)
        ask = play.it(KEEPER, TABLE)
        ctx = Ctx(self.db, KEEPER, GUILD, "en", TABLE)
        self.arun(confirm_end(ask, ctx, self.svc.campaign(cid)))
        view = ask.response.calls[0][2]["view"]
        it = self.pressed(KEEPER, bare(view.confirm_button.custom_id), private_message(view))
        target = SimpleNamespace(send=mock.AsyncMock(), parent_id=parent, type=None, id=thread)
        it.client.get_channel = lambda ch: target if ch == thread else None
        it.client.fetch_channel = mock.AsyncMock(side_effect=LookupError)
        self.arun(view.confirm_button.callback(it))
        target.send.assert_awaited_once()
        self.assertFalse(it.followup.calls)
        info = play.it(ALICE, thread)
        info.channel = fake_thread(thread, parent)
        self.arun(self.campaign_cog.info.callback(self.campaign_cog, info))
        reply = info.response.calls[0]
        self.assertIn(f"/keeper panel campaign:{cid}", play.text_of(reply))
        self.assertIn("has ended", play.text_of(reply))
        self.assertTrue(reply[2]["ephemeral"])

    def test_end_skips_a_channel_reassigned_during_the_private_answer(self):
        # The first target is claimed directly, the second through its parent. Only the third is safe.
        thread = 700000000000000999
        self.svc.link_channel(KEEPER, self.cid, thread, GUILD)
        self.svc.link_channel(KEEPER, self.cid, LOUNGE, GUILD)
        view = self.decision("end")[2]["view"]
        it = self.pressed(KEEPER, bare(view.confirm_button.custom_id), private_message(view))
        edit = it.response.edit_message

        async def relink(**kw):
            self.svc.link_channel(KEEPER, self.lamp, TABLE, GUILD)
            return await edit(**kw)

        it.response.edit_message = relink
        child = SimpleNamespace(send=mock.AsyncMock(), parent_id=TABLE)
        lounge = SimpleNamespace(send=mock.AsyncMock())
        it.client.get_channel = {thread: child, LOUNGE: lounge}.get
        self.arun(view.confirm_button.callback(it))
        child.send.assert_not_awaited()
        lounge.send.assert_awaited_once()
        self.assertFalse(it.followup.calls)

    def test_shared_replacement_leaves_the_other_decision_usable(self):
        self.decision("end")
        self.decision("remove")
        asks = [decisions.read(self.db, row) for row, in self.q("SELECT question_id FROM questions ORDER BY 1")]
        host = decisions.View(self.db, asks, "en")
        self.svc.leave(ERIN, self.cid)
        press = self.pressed(KEEPER, bare(host.children[0].custom_id), private_message(host))
        self.arun(host.children[0].callback(press))
        self.assertEqual(press.response.calls[0][2], {"view": host})
        self.assertEqual([b.disabled for b in host.children], [True, True, False, False])
        self.assertTrue(press.followup.calls[0][1]["ephemeral"])
        self.assertIn("Erin", press.followup.calls[0][0][0])
        cancel = self.pressed(KEEPER, bare(host.children[-1].custom_id), private_message(host))
        self.arun(decisions.restore(cancel, cancel.data["custom_id"]))
        self.assertEqual(decisions.read(self.db, asks[1].key).status, "withdrawn")

    def test_cancel_between_admission_and_the_writer_wins(self):
        view = self.decision("end")[2]["view"]
        original = decisions._run

        def cancel(*args, **kwargs):
            with self.reader:
                key, = self.reader.execute("SELECT question_id FROM questions WHERE kind='campaign.end'").fetchone()
                questions.finish(self.reader, key, "withdrawn", str(KEEPER), "cancel")
            return original(*args, **kwargs)

        with mock.patch.object(decisions, "_run", cancel):
            late = self.restored(view)
        self.assertEqual(play.text_of(late.response.calls[0]), "This was already cancelled.")
        self.assertEqual(self.svc.role_of(self.cid, ALICE), "player")
        self.assertFalse(self.q("SELECT 1 FROM receipts"))

    def test_end_publication_only_retries_a_definite_failure_before_the_first_part(self):
        from engine.discord import post_views

        def refusal(status):
            return discord.HTTPException(SimpleNamespace(status=status, reason="refused"), "refused")

        for sends, retry in (([refusal(403)], True), ([refusal(404)], True), ([TimeoutError()], False),
                             ([None, refusal(403)], False)):
            it = self.pressed(KEEPER, "button")
            first, second = mock.AsyncMock(side_effect=sends), mock.AsyncMock()
            it.client.get_channel = lambda n: SimpleNamespace(send=first if n == LOUNGE else second)
            posted = self.arun(post_views.publish(it, self.db, self.cid, [str(LOUNGE), "9876"],
                                                  "First part. " * 180, "en"))
            self.assertEqual(first.await_count, len(sends))
            self.assertEqual(second.await_count, 2 if retry else 0)
            self.assertEqual(posted, retry)
            if not retry:
                self.assertTrue(it.response.calls[0][2]["ephemeral"])
