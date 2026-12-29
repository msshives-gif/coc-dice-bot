"""The next step offered on a result, pressed once.

Ada (Pulp, in Masks at TABLE): HP 24 at most, Luck 50. By hand: Brawl 25 fumbles on 96-100 (99 here); First Aid 30 is an
Extreme success at 06 or less (05 here), which heals the full 4 (10 -> 14); a hit of 12 on 24 is half the maximum with
the hero still above 0, so a CON roll; ignoring a fumble costs 10 (50 -> 40), staying conscious for round 1 costs 1.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, check_controls
from tests.test_keeper_adjust import ALICE, TABLE


class Message:
    def __init__(self, fail=False):
        self.edits, self.fail = [], fail

    async def edit(self, **kw):
        check_controls(kw.get("view"), sent=kw)
        if self.fail:
            import discord
            raise discord.HTTPException(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")
        self.edits.append(kw)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RollFollowupsTests(rs.KeeperAdjustBase):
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
        from tests.helpers import posted        # a weapon skill asks its weapon first
        return posted(self.arun, i, lambda: play.it(ALICE, TABLE))[2].get("view")

    def press(self, button, message=None):
        i = play.it(ALICE, TABLE, message=message or Message())
        self.arun(button.callback(i))
        return i

    def test_late_roll_buttons_and_expiry_redraw(self):
        import time
        from datetime import datetime, timezone
        from unittest.mock import patch
        from cocbot.campaigns.service import CampaignService
        from engine.discord import action_groups
        from engine.discord.post_views import hold
        from engine.table import actions, housekeeping

        CampaignService(self.reader).set_rules(rs.KEEPER, self.cid, improvement_on="failure")
        view = self.check("Stealth", 65)
        message = Message()
        message.id = 670002
        hold(view, message)
        buttons = (view.luck_button, view.push_button, view.tick_button)
        deadline = view.offers.deadline
        answers = {}

        def inspect(path, request, shown, place, **kwargs):
            answer = actions.inspect_button(path, request, shown, place, **kwargs)
            answers[shown.key] = (answer.status, answer.why)
            return answer

        with (patch("time.time", return_value=deadline + 1), patch("cocbot.rolls.service.datetime") as clock,
              patch.object(action_groups, "actions", wraps=actions) as runner):
            runner.inspect_button.side_effect = inspect
            clock.now.return_value = datetime.fromtimestamp(time.time(), timezone.utc)
            for button in buttons:
                reply = self.press(button, message).response.calls[0]
                assert reply[2]["ephemeral"]
            assert answers == {k: ("refused", "out_of_date") for k in ("luck", "push", "tick")}
            assert not housekeeping.inspect(self.reader, self.ada_id, str(ALICE), int(time.time())).blocks
            # The joined post expires its group separately from the private refusals.
            self.arun(view.expire(view.offers))
            assert message.edits[-1]["view"] is None

    def test_fumble_ignored_once(self):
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

    def test_first_aid_heals_another_participant_once(self):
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

    def test_roll_con_once(self):
        view = self.wound()
        play.feed(0, 3)
        posted = self.press(view.con_button).response.calls[0]
        self.assertIn("CON", posted[2]["embed"].description + str(posted[2]["embed"].title))
        again = self.press(view.con_button).response.calls[0]
        self.assertIn("used already", play.text_of(again))

    def test_cheat_death_offers_sanity_roll(self):
        prompt = self.pulp_cmd("cheat_death", play.it(ALICE, TABLE))
        press = self.confirm(prompt, channel=TABLE)
        (args, kw), = press.followup.calls
        self.assertIn("roll Sanity for the brush with death (0/1)", args[0])
        play.feed(0, 8)
        posted = self.press(kw["view"].san_button).response.calls[0]
        self.assertEqual(posted[2]["view"].sanity_button.label, "Enter Sanity loss 0/1 (Keeper)")
        self.assertIn("used already", play.text_of(self.press(kw["view"].san_button).response.calls[0]))

        from apps.discord_bot.play.wounds.wound_followups import SanityRollView
        from cocbot.campaigns.sanity_loss import can_enter
        from cocbot.campaigns.waiting import keeper_waiting
        again = SanityRollView(kw["view"].ctx, kw["view"].about)
        play.feed(1, 0)
        self.press(again.san_button)
        latest = self.reader.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
        self.assertGreater(latest, posted[2]["view"].roll_id)
        self.assertFalse(can_enter(self.reader, rs.KEEPER, latest))
        self.assertFalse(any(q.roll_id == latest for q in keeper_waiting(self.reader, self.cid, keeper=rs.KEEPER)))

    def test_a_fumble_is_ignored_once_per_chain(self):
        """Ignore a fumbled Handgun shot (50 -> 40), then apply Rapid Fire after the roll: the replacement still
        fumbles, says the fumble was ignored and offers no second "Ignore"; its button, pressed anyway, charges nothing."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Handgun", 30)
        self.give("rapid_fire")
        play.feed(9, 9, 9)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Handgun", -1, None, True, False, None))
        from tests.helpers import posted        # No weapon, past its warning
        view = posted(self.arun, i, lambda: play.it(ALICE, TABLE))[2]["view"]
        self.confirm(self.press(view.fumble_button).response.calls[0], channel=TABLE)
        self.assertEqual(self.values()[3], 40)
        press = play.it(ALICE, TABLE)
        self.arun(next(b for b in view.apply_buttons if b.label.startswith("Rapid Fire")).callback(press))
        kw = press.response.calls[0][2]
        self.assertIn("fumble was ignored", kw["embed"].description)
        self.assertIsNone(getattr(kw["view"], "fumble_button", None))
        self.confirm(self.press(view.fumble_button).response.calls[0], channel=TABLE)
        self.assertEqual(self.values()[3], 40)

    def test_a_follow_up_acts_on_the_investigator_it_was_about(self):
        """A wound to Alice's personal hero Pia at LOUNGE; Alice then makes Ada (in Masks) active: Roll CON and Stay
        conscious refuse and use nothing up (nothing rolled, no Luck taken); back on Pia, Roll CON rolls for Pia.
        Stay conscious (Luck) is offered on the failed roll's post, not here."""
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
        for button in (view.con_button,):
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

    def test_private_luck_acknowledges_while_tick_edit_is_blocked(self):
        import asyncio
        import discord
        from engine.discord import recovery
        from tests.fakes import checked_edit

        card = self.check("Spot Hidden", 20)
        detail = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(detail, card.roll_id))
        view = detail.response.calls[0][2]["view"]
        message = SimpleNamespace(id=702, flags=SimpleNamespace(ephemeral=True), embeds=[],
                                  created_at=discord.utils.utcnow(),
                                  components=[discord.ActionRow(row) for row in view.to_components()])

        def component(button):
            it = play.it(ALICE, TABLE, message=message)
            it.client, it.type = self.bot, discord.InteractionType.component
            it.data = dict(component_type=2, custom_id=button.custom_id)
            return it

        async def exercise():
            store = self.bot._connection._view_store
            store.add_view(view, message.id)
            tick, luck = component(view.tick_button), component(view.luck_button)
            edit = tick.response.edit_message
            edits = []
            acknowledged, release, redrawn = asyncio.Event(), asyncio.Event(), asyncio.Event()
            defer = luck.response.defer

            async def acknowledge(**kwargs):
                await defer(**kwargs)
                acknowledged.set()

            async def redraw(**kwargs):
                await checked_edit(edits)(**kwargs)
                redrawn.set()

            async def blocked(**kwargs):
                store.remove_message_tracking(message.id)
                updated = kwargs["view"]
                updated.to_components()
                sent = await edit(**kwargs)
                recovery.dispatch_control(self.bot, luck, gateway=True)
                await release.wait()
                store.add_view(updated, message.id)
                return sent

            tick.response.edit_message = blocked
            luck.response.defer, luck.edit_original_response = acknowledge, redraw
            recovery.dispatch_control(self.bot, tick, gateway=True)
            try:
                await asyncio.wait_for(acknowledged.wait(), 2)
                self.assertEqual([c[0] for c in luck.response.calls], ["defer"])
                self.assertFalse(edits)
            finally:
                release.set()
            await asyncio.wait_for(redrawn.wait(), 2)
            self.assertEqual(len(edits), 1)
            self.assertTrue(edits[0]["view"].option_buttons)
            for active in (view, tick.response.calls[0][2]["view"], edits[0]["view"]):
                active.stop()

        self.arun(exercise())

    def test_unconfirmed_public_luck_edit(self):
        from engine.discord import roll_address
        original = Message()
        original.id, original.flags = 701, SimpleNamespace(ephemeral=False)
        edit = original.edit

        async def lost(**kwargs):
            await edit(**kwargs)
            raise OSError("acknowledgement lost")

        original.edit = lost
        card = self.check("Brawl", 30)
        roll_address.remember(self.db, TABLE, card.roll_id, original)
        menu = self.press(card.luck_button, original).response.calls[0][2]["view"]
        buy = play.it(ALICE, TABLE, message=SimpleNamespace(id=702, flags=SimpleNamespace(ephemeral=True)))
        buy.client = self.bot
        self.arun(menu.option_buttons[0].callback(buy))
        self.assertIn("(-5)", original.edits[0]["embed"].description)
        self.assertEqual(self.values()[3], 45)
        notices = [str(a) for a, kw in buy.followup.calls if kw.get("ephemeral")]
        self.assertEqual(len(notices), 1)
        self.assertIn("could not be confirmed", notices[0])
        self.assertIn("/rolls roll:1", notices[0])

    def test_luck_detail_after_cancel_and_lost_correction(self):
        from engine.discord import roll_address
        from cocbot.campaigns.service import CampaignService
        original = Message(fail=True)
        original.id, original.flags = 700, SimpleNamespace(ephemeral=False)
        private = SimpleNamespace(id=701, flags=SimpleNamespace(ephemeral=True))
        for lost in (True, False):
            with self.subTest(accepted=lost):
                card = self.check("Brawl", 30)
                roll_address.remember(self.db, TABLE, card.roll_id, original)
                copy = play.it(ALICE, TABLE)
                self.arun(self.bot.tree.get_command("rolls").callback(copy, card.roll_id))
                menu = self.press(copy.response.calls[0][2]["view"].luck_button, private).response.calls[0][2]["view"]
                detail = self.press(menu.cancel_button, private).response.calls[0][2]["view"]
                reopened = self.press(detail.luck_button, private).response.calls[0]
                self.assertEqual(reopened[0], "edit_message")
                menu = reopened[2]["view"]
                buy = play.it(ALICE, TABLE, message=private)
                buy.client = self.bot
                buy.channel = SimpleNamespace(id=TABLE, send=AsyncMock(),
                                              get_partial_message={original.id: original}.__getitem__)
                send = buy.followup.send
                attempts = []

                async def drop(*a, **kw):
                    if "Correction" in str(a):
                        attempts.append(a)
                        if lost:
                            await send(*a, **kw)
                        raise OSError("no acknowledgement")
                    return await send(*a, **kw)

                buy.followup.send = drop
                self.arun(menu.option_buttons[0].callback(buy))
                self.assertEqual(buy.response.calls[0][0], "edit_message")
                self.assertIn("30 → **25**", buy.response.calls[0][2]["embed"].description)
                self.assertEqual(len(attempts), 1)
                self.assertEqual(sum("/rolls roll:" in str(a) for a, kw in buy.followup.calls if kw.get("ephemeral")), 1)
                buy.channel.send.assert_awaited_once()
                self.assertIn("(-5)", buy.channel.send.await_args.args[0])
                self.assertFalse(any("(-5)" in str(a) for a, kw in buy.followup.calls if not kw.get("ephemeral")))
                self.assertFalse(self.q("SELECT id FROM sheet_outbox WHERE delivery='pending'"))
                self.assertEqual(self.q("SELECT status,answer FROM questions WHERE question_id=?", menu.question_id),
                                 [("answered", "regular")])
                again = self.press(menu.option_buttons[0], private)
                self.assertIn(f"/rolls roll:{card.roll_id}", play.text_of(again.response.calls[0]))
                original.id += 1
        self.assertEqual(self.values()[3], 40)
        self.assertEqual(self.q("SELECT luck_before,luck_after FROM roll_events WHERE kind='luck_spent' ORDER BY roll_id"),
                         [(50, 45), (45, 40)])
        history = CampaignService(self.reader).history(rs.KEEPER, self.cid)
        self.assertEqual(sorted((e.ref_id, e.old_value, e.new_value) for e in history if e.kind == "luck_spend"),
                         [(1, "50", "45"), (2, "45", "40")])

    def test_recovered_luck_prices_and_original_address(self):
        import discord
        from datetime import datetime, timezone
        from apps.discord_bot.recovery.dead_buttons import answer
        from apps.discord_bot.play.rolls.roll_actions import current_card
        from engine.discord.controls import bare
        from engine.text.preferences import set_language
        with self.conn() as tx:
            set_language(tx, ALICE, "both")
        card = self.check("Brawl", 30)
        public = Message()
        public.id, public.flags = 700, SimpleNamespace(ephemeral=False)
        public.embeds = [current_card(self.db, 1, "Ada", "en")[0]]
        menu = self.press(card.luck_button, public).response.calls[0][2]["view"]
        menu.to_components()
        regular, hard = menu.option_buttons[:2]
        self.assertIn("常规", regular.label)
        private = SimpleNamespace(id=701, flags=SimpleNamespace(ephemeral=True), embeds=[],
                                  created_at=datetime.now(timezone.utc), components=[SimpleNamespace(children=menu.children)])
        with self.conn() as tx:
            set_language(tx, ALICE, "en")

        def restart(button):
            i = play.it(ALICE, TABLE, message=private)
            i.client, i.type = self.bot, discord.InteractionType.component
            i.data = dict(custom_id=bare(button.custom_id), component_type=2)
            i.channel = SimpleNamespace(id=TABLE, get_partial_message={700: public}.__getitem__)
            self.arun(answer(self.bot, i))
            return i.response.calls[0]

        self.put(luck=10)
        for call in (self.press(hard, private).response.calls[0], restart(hard)):
            self.assertIn("Not enough Luck", play.text_of(call))
            self.assertTrue(call[2]["ephemeral"])
        original = regular.custom_id
        regular.custom_id = original.rsplit(":", 1)[0] + ":" + "A" * 16
        self.assertIn("/rolls roll:1", play.text_of(restart(regular)))
        regular.custom_id = original.rsplit(":", 1)[0] + ":" + "a" * 32
        private.components[0].children = [hard, regular, *menu.children[2:]]
        self.assertIn("/rolls roll:1", play.text_of(restart(regular)))
        self.assertEqual(self.values()[3], 10)
        regular.custom_id = original
        private.components[0].children = menu.children
        self.assertIn("Spent 5 Luck", play.text_of(restart(regular)))
        self.assertEqual(self.values()[3], 5)
        self.assertIn("30 → **25**", public.edits[0]["embed"].description)

    def test_luck_spend_on_an_uneditable_message_is_posted(self):
        view = self.check("Brawl", 30)
        before = self.values()[3]
        opened = self.press(view.luck_button, Message(fail=True)).response.calls[0]
        press = play.it(ALICE, TABLE, message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))
        self.arun(opened[2]["view"].option_buttons[0].callback(press))
        (notice, private), (args, kw), (line, _) = press.followup.calls
        self.assertIn("(-5)", line[0])
        self.assertTrue(private["ephemeral"])
        self.assertIn("/rolls roll:", notice[0])
        self.assertFalse(kw.get("ephemeral", False))
        self.assertIn("Correction", args[0])
        self.assertEqual(self.values()[3], before - 5)
        self.assertEqual(self.q("SELECT luck_before, luck_after FROM roll_events"), [(before, before - 5)])
        self.assertIn("Regular success", args[0])


if __name__ == "__main__":
    unittest.main()
