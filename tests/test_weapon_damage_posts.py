"""Damage posts and weapon rules (apps/discord_bot/play/combat/combat_views.py,
apps/discord_bot/play/combat/apply_views.py, apps/discord_bot/play/combat/combat_result.py,
apps/discord_bot/play/combat/damage_text.py, apps/discord_bot/play/combat/damage_views.py, cocbot/combat.py).

Three behaviours later work is likely to break: a Keeper finishing a participant's roll, a reverted hit freed on
its post, a chainsaw judged at its malfunction number below its doubled fumble range (in an
opposed roll too). Dice as in
tests/test_weapon_combat.py (units, then tens).
"""
from tests.fakes import press_offer, submit_offer
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests import test_weapon_combat as cb
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE


class WeaponDamagePostsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")

    check, damage = cb.CombatTests.check, cb.CombatTests.damage         # weapon combat helpers only

    def test_a_keeper_rolls_a_participants_damage_and_others_are_refused(self):
        roll = self.check("Brawl", 1, 4, weapon="Club")
        self.assertIn("Only the person who rolled", play.text_of(self.damage(roll, "Club", uid=ERIN).response.calls[0]))
        post = self.damage(roll, "Club", 3, 2, uid=KEEPER)
        self.assertIn("1D6 [3] + DB 1D4 [2] = **5**", play.text_of(post.response.calls[0]))
        with self.conn() as c:      # the damage stays the player's
            self.assertEqual(c.execute("SELECT user_id FROM combat_damage").fetchone()[0], str(ALICE))
        # The Apply chooser's armour line keeps both languages, the name shortened in each.
        from apps.discord_bot.play.combat.apply_views import _armour_option
        both = _armour_option("Alexandra Josephine Montgomery", 2, "both")
        self.assertEqual(both, "Alexandra Josephine…: own armour 2 also comes off\n"     # a whole word (fit)
                               "Alexandra Josephine…：自身护甲 2 也会减去")
        from apps.discord_bot.play.combat.apply_views import _armour_options          # two in one menu stay apart
        pair = _armour_options([("Professor Archibald Montgomery", 2), ("Professor Archibald Montague", 2)], "both")
        self.assertEqual(len(set(pair)), 2, pair)

    def ready_hit(self):
        roll = self.check("Brawl", 1, 4, weapon="Club")
        post = self.damage(roll, "Club", 3, 2).response.calls[0][2]["view"]
        it = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.apply_button, it))
        menu = it.response.calls[0][2]["view"].select
        menu._values = [str(self.erin_id)]
        return post, menu

    def test_undo_reopens_the_public_buttons_and_armour(self):
        from apps.discord_bot.play.combat.combat_views import show_revert
        from cocbot.campaigns.service import CampaignService
        post, menu = self.ready_hit()
        post.message = Message()
        self.arun(menu.callback(play.it(KEEPER, TABLE)))
        self.assertTrue(post.apply_button.disabled)
        with self.conn() as tx:
            event = tx.execute("SELECT max(event_id) FROM campaign_events WHERE field='hp'").fetchone()[0]
            CampaignService(tx).revert(KEEPER, self.cid, event)
        self.arun(show_revert(self.db, event, play.it(KEEPER, TABLE)))
        self.assertFalse(post.apply_button.disabled or post.armour_button.disabled)
        self.assertIn("Apply to", post.apply_button.label)
        it = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.armour_button, it))
        self.arun(submit_offer(it.response.calls[0][1][0], play.it(KEEPER, TABLE), points="2"))
        self.assertEqual(post._damage().armour, 2)
        with self.conn() as tx:
            tx.execute("UPDATE question_records SET asked_at='2001-01-01T12:00:00.000Z' WHERE kind='damage.post'")
            tx.commit()
        it = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.apply_button, it))
        self.assertIn("expired", play.text_of(it.response.calls[0]))

    def test_lost_armour_update_cannot_confirm_the_form(self):
        post, _ = self.ready_hit()
        opener = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.armour_button, opener))
        form = opener.response.calls[0][1][0]
        with self.conn() as tx:
            tx.execute("CREATE TRIGGER lost_armour BEFORE UPDATE OF armour ON combat_damage "
                       "BEGIN SELECT RAISE(IGNORE); END")
        submit = play.it(KEEPER, TABLE)
        self.arun(submit_offer(form, submit, points="2"))
        self.assertTrue(submit.response.calls[0][2]["ephemeral"])
        self.assertIn("Nothing was saved", play.text_of(submit.response.calls[0]))
        self.assertIsNone(post._damage().armour)
        with self.conn() as tx:
            self.assertEqual(tx.execute("SELECT status FROM questions WHERE question_id=?",
                                        (form.key,)).fetchone()[0], "open")

    def test_missing_damage_during_refresh_answers_privately(self):
        from apps.discord_bot.play.combat.combat_views import DamageView
        post = DamageView(self.db, 999999, "en", keeper=False)
        it = play.it(KEEPER, TABLE)
        self.arun(post.refresh_distribution(it))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])

    def test_lost_picker_edit_returns_the_hit_to_the_keeper(self):
        post, menu = self.ready_hit()
        it = play.it(KEEPER, TABLE)

        async def fail(**kwargs):
            raise OSError("lost picker")

        it.response.edit_message = fail
        self.arun(menu.callback(it))
        self.assertEqual(self.values(self.erin_id)[0], 19)
        call, = it.response.calls
        self.assertTrue(call[2]["ephemeral"])
        self.assertIn("Erin", play.text_of(call))
        self.assertIn("19", play.text_of(call))
        self.assertFalse(it.followup.calls)

    def test_absorbed_damage_is_a_channel_post(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from engine.storage.requests import request
        post, menu = self.ready_hit()
        it = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.armour_button, it))
        self.arun(submit_offer(it.response.calls[0][1][0], play.it(KEEPER, TABLE), points="9"))
        it = play.it(KEEPER, TABLE, message=SimpleNamespace(id=101, flags=SimpleNamespace(ephemeral=True)))
        it.channel = SimpleNamespace(id=TABLE, send=AsyncMock())
        with request(KEEPER, TABLE, None, it.id, self.db):
            self.arun(menu.callback(it))
        it.channel.send.assert_awaited_once()
        self.assertFalse(it.followup.calls)

    def test_reverted_damage_after_timeout_and_restart(self):
        from types import SimpleNamespace
        from apps.discord_bot.play.combat.combat_views import damage_posts, show_revert
        from cocbot.campaigns.service import CampaignService
        from engine.discord import post_views
        post, menu = self.ready_hit()
        message = Message()
        message.id, message.channel = 999999, SimpleNamespace(id=TABLE)
        message.flags, message.components = SimpleNamespace(ephemeral=False), []
        post_views.hold(post, message)
        self.arun(menu.callback(play.it(KEEPER, TABLE)))
        post.stop()
        self.arun(post.on_timeout())
        self.assertIsNone(message.edits[-1]["view"])
        with self.conn() as tx:
            event = tx.execute("SELECT max(event_id) FROM campaign_events WHERE field='hp'").fetchone()[0]
            damage_posts.pop((self.db, event), None)
            CampaignService(tx).revert(KEEPER, self.cid, event)
        it = play.it(KEEPER, TABLE)
        it.channel = SimpleNamespace(id=TABLE, get_partial_message=lambda _: message)
        self.arun(show_revert(self.db, event, it))
        self.assertEqual(self.values(self.erin_id)[0], 24)
        self.assertIn("Erin (reverted)", message.edits[-1]["content"])
        self.assertIsNone(message.edits[-1].get("view"))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("/keeper adjust", play.text_of(it.response.calls[0]))

    def test_ended_campaign_after_undo_answers_both_people(self):
        from cocbot.campaigns import lifecycle
        from cocbot.campaigns.service import CampaignService
        post, menu = self.ready_hit()
        post.message = Message()
        self.arun(menu.callback(play.it(KEEPER, TABLE)))
        with self.conn() as tx:
            event = tx.execute("SELECT max(event_id) FROM campaign_events WHERE field='hp'").fetchone()[0]
            CampaignService(tx).revert(KEEPER, self.cid, event)
            lifecycle.end(tx, KEEPER, self.cid)
        for who in (KEEPER, ALICE):
            for button in (post.apply_button, post.armour_button):
                it = play.it(who, TABLE)
                self.arun(press_offer(button, it))
                self.assertTrue(it.response.calls[0][2]["ephemeral"])
                self.assertIn("ended", play.text_of(it.response.calls[0]))

    def test_damage_after_unlink_and_end(self):
        from cocbot.campaigns import lifecycle
        from engine.storage import campaigns
        post, menu = self.ready_hit()
        with self.conn() as tx:
            campaigns.unlink(tx, self.cid, TABLE)
            tx.commit()
        it = play.it(KEEPER, TABLE)
        self.arun(press_offer(post.apply_button, it))
        self.assertIn("not linked", play.text_of(it.response.calls[0]))
        with self.conn() as tx:
            lifecycle.end(tx, KEEPER, self.cid)
        for callback in (post.apply_button, post.armour_button, menu):
            it = play.it(KEEPER, TABLE)
            self.arun(menu.callback(it) if callback is menu else press_offer(callback, it))
            self.assertTrue(it.response.calls[0][2]["ephemeral"])
            self.assertIn("ended", play.text_of(it.response.calls[0]))

    def test_lost_damage_claim_rolls_back_the_hit(self):
        post, menu = self.ready_hit()
        with self.conn() as tx:
            tx.execute("CREATE TRIGGER lost_damage BEFORE UPDATE OF status ON question_records "
                       "WHEN OLD.kind='damage.post' BEGIN SELECT RAISE(IGNORE); END")
        press = play.it(KEEPER, TABLE)
        self.arun(menu.callback(press))
        self.assertEqual(self.values(self.erin_id)[0], 24)
        self.assertTrue(press.response.calls[0][2]["ephemeral"])
        self.assertIsNone(post._damage().applied_to)
        with self.conn() as tx:
            self.assertFalse(tx.execute("SELECT 1 FROM questions WHERE damage_id=? AND status!='open'",
                                        (post.damage_id,)).fetchone())
            tx.execute("DROP TRIGGER lost_damage")
        self.arun(menu.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values(self.erin_id)[0], 19)

    def test_damage_delivery(self):
        import asyncio
        from types import SimpleNamespace
        from engine.discord import delivery
        from engine.storage import campaigns, requests
        post, menu = self.ready_hit()
        post.message = Message()
        it = play.it(KEEPER, TABLE, message=SimpleNamespace(id=567890))

        async def edit(**kw):
            self.assertEqual(self.values(self.erin_id)[0], 19)
            with self.conn() as tx:
                campaigns.unlink(tx, self.cid, TABLE)
                tx.commit()

        async def wait_for_edit():
            it.edit_original_response = edit
            with requests.request(KEEPER, TABLE, None, it.id, self.db):
                async with delivery.edit_lock(self.db, TABLE, it.message.id):
                    task = asyncio.create_task(menu.callback(it))
                    await asyncio.sleep(0)
                    self.assertEqual(it.response.calls[0][0], "defer")
                await task

        self.arun(wait_for_edit())
        self.assertFalse(post.message.edits)
        (args, options), = it.followup.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("Erin", args[0])
        self.assertIn("19", args[0])
        self.assertNotIn("/rolls", args[0])
        self.assertEqual(self.values(self.erin_id)[0], 19)

    def test_a_hit_whose_line_is_reverted_can_be_applied_again_from_its_post(self):
        from cocbot.campaigns.service import CampaignService
        roll = self.check("Brawl", 1, 4, weapon="Club")
        view = self.damage(roll, "Club", 3, 2).response.calls[0][2]["view"]

        def apply():
            press = play.it(KEEPER, TABLE, message=Message())
            self.arun(press_offer(view.apply_button, press))
            return press
        chooser = apply().response.calls[0][2]["view"]
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        self.assertIn("Erin", play.text_of(apply().response.calls[0]))
        with self.conn() as c:
            line = c.execute("SELECT event_id FROM campaign_events WHERE investigator_id=? AND field='hp'",
                             (self.erin_id,)).fetchone()[0]
            CampaignService(c).revert(KEEPER, self.cid, line)
        from unittest.mock import AsyncMock
        from apps.discord_bot.play.combat.combat_views import damage_posts, show_revert
        view.message = Message()
        view.message.edit = AsyncMock(side_effect=OSError())
        damage_posts[self.db, line] = view
        keeper = play.it(KEEPER, TABLE)
        self.arun(show_revert(self.db, line, keeper))
        _, args, flags = keeper.response.calls[0]
        self.assertTrue(flags["ephemeral"])
        self.assertIn("/rolls roll:", args[0])
        chooser = apply().response.calls[0][2]["view"]       # the same post's Apply opens the chooser again
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        with self.conn() as c:
            lines = [tuple(r) for r in c.execute(
                "SELECT old_value, new_value, reverted_by_event_id IS NULL FROM campaign_events "
                "WHERE investigator_id=? AND field='hp' AND kind='resource' ORDER BY event_id", (self.erin_id,))]
        self.assertEqual(lines, [("24", "19", 0), ("24", "19", 1)])

    def test_a_chainsaw_malfunctions_at_its_number_and_fumbles_above(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Chainsaw", 96)
        roll = self.check("Chainsaw", 5, 9, weapon="list:chainsaw")         # 95: its malfunction number
        text = play.text_of(roll.response.calls[0])
        self.assertIn("Chainsaw malfunction", text)
        self.assertEqual(roll.response.calls[0][2]["view"].damage_buttons, [])
        roll = self.check("Chainsaw", 9, 9, weapon="list:chainsaw")         # 99: the doubled fumble range
        self.assertIn("Fumble with the Chainsaw", play.text_of(roll.response.calls[0]))
        from tests.test_opposed_rolls import OpposedRollsTests      # the comparison read the raw level
        play.feed(5, 9)                                 # 95 starting an opposed roll; a failed Dodge answers
        start = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(start, "Chainsaw", weapon="list:chainsaw", opposed=True))
        kw, _ = OpposedRollsTests.against(self, start.response.calls[0][2]["view"], ERIN, "Dodge", 88, TABLE)
        self.assertIn("no one is hit", kw["content"])
