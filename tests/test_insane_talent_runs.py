"""Insane talents whose die lasts across rolls (cocbot/pulp/runs.py; docs/PULP.md "Insane talents in
a fight"; Pulp Cthulhu pp. 77-78).

Behaviours later work is likely to break: Insane accuracy carried by the bot from roll to roll until a miss, whose
stray shot is rolled as an Extreme impale; Insanely hard to hit declared on an opposed Dodge, whose failure makes the
attacker's damage an Extreme success. Dice as in tests/test_weapon_combat.py (units, then tens).
"""
from tests import test_weapon_combat as cb
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import set_input
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, TABLE
from cocbot.characters.service import InvestigatorService
from cocbot.characters.sheet_edit import SheetRestService
from cocbot.pulp.service import PulpService


def armed_with_talents(c):
    ids = rs._campaigns(c)
    ada, _, _, erin, _ = ids
    InvestigatorService(c).set_skill(ALICE, ada, "Handgun", 60)
    SheetRestService(c).add_weapon(ALICE, ada, name=".38 revolver", skill="Handgun", damage="1D10")
    for key in ("insane_accuracy", "insanely_hard_to_hit"):
        PulpService(c).add_talent(ALICE, ada, key, "insane", "insanity")
    InvestigatorService(c).set_skill(ALICE, ada, "Dodge", 50)
    InvestigatorService(c).set_skill(ERIN, erin, "Brawl", 60)
    return ids


class InsaneTalentRunsTests(rs.KeeperAdjustBase):
    check, damage = cb.CombatTests.check, cb.CombatTests.damage         # weapon combat helpers only

    def setUp(self):
        super().setUp(seed=armed_with_talents)

    def dice(self):
        return [r[0] for r in self.reader.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id")]

    def test_opposed_strength_rolls_the_declared_die_and_injury(self):
        play.PulpDiscordTests.give(self, "insane_strength", "insane", "insanity")
        self.check("STR", 5, 9, 8, 2, 1, opposed=True, declare="insane_strength")
        self.assertEqual(self.dice(), [1])
        self.assertEqual(self.q("SELECT natural, json_extract(result_json, '$.total') FROM rolls "
                                "JOIN insane_failures USING(roll_id)"), [(85, 3)])

    def partial_shot(self):
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Cthulhu Mythos", "40")
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Handgun", "15")
        self.check("Handgun", 1, 1, 1, weapon=".38 revolver", declare="insane_accuracy")
        shot = self.check("Handgun", 3, 3, 3, weapon=".38 revolver", declare="insane_skill_augmentation:roll:")
        view = shot.response.calls[0][2]["view"]
        self.assertFalse(view.damage_buttons)
        return {b.label: b for b in view.children}

    def test_handover_after_quiet_run_still_needs_the_ruling(self):
        import time
        from unittest.mock import patch
        from engine.table import contracts, housekeeping, recovery, transfer
        from engine.storage.one_tx import one_tx

        self.partial_shot()
        db, n, owner = self.reader, self.ada_id, str(ALICE)
        now = int(time.time())
        policy = contracts._read("housekeeping", db, n, owner, "804", self.cid, now)
        run = next(i for i in policy.blockers if i.kind == "run")
        assert "End of fight" in run.refusal
        assert run in housekeeping.inspect(db, n, owner, run.until, policy).items
        assert run not in housekeeping.inspect(db, n, owner, run.until + 1, policy).items
        with one_tx(db, dry=True) as tx, patch("time.time", return_value=now + 86401):
            errors, _ = transfer.host_move(self.db, tx, n, "804", close=True)
            assert errors and all(i.until is recovery.NEVER and "/rolls" in i.refusal for i in errors), errors
            errors, counts = transfer.host_move(self.db, tx, n, "804", close=True, abandon=True)
            assert not errors and counts["abandoned_talent_ruling"] >= 1
            from cocbot.pulp import runs
            from cocbot.rolls.service import RollService
            assert not runs.ruling_open(tx, RollService(tx)._get(2))
            assert not tx.execute("SELECT 1 FROM question_records WHERE kind='run.verdict' AND status='open'").fetchone()

    def test_partial_augmented_shot_needs_one_keeper_ruling_before_damage(self):
        buttons = self.partial_shot()
        self.arun(buttons["Miss"].callback(play.it(ALICE, TABLE)))
        judge = play.it(rs.KEEPER, TABLE)
        self.arun(buttons["Hit"].callback(judge))
        damage = judge.response.calls[0][2]["view"].damage_buttons[0]
        self.assertIn("Roll damage", damage.label)
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Handgun", "80")
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Cthulhu Mythos", "5")
        self.arun(buttons["Miss"].callback(play.it(rs.KEEPER, TABLE)))
        history = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(history, 2))
        result = history.response.calls[0][2]
        self.assertIn("Regular success ✅", result["embed"].description)
        self.assertIn("partial (⅕ 3, Mythos 40)", result["embed"].description)
        self.assertIn("Keeper ruled Hit", result["embed"].description)
        self.assertIn("Roll damage", result["view"].damage_buttons[0].label)
        self.check("Handgun", 1, 1, 1, weapon=".38 revolver")
        self.assertEqual(self.dice(), [1, 1, 1])

    def test_archive_ends_a_personal_run(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp import runs

        CampaignService(self.reader).leave(ALICE, self.cid)
        svc = InvestigatorService(self.reader)
        svc.select(ALICE, self.ada_id, everywhere=True)
        play.feed(1, 1, 1)
        it = play.it(ALICE, rs.LOUNGE)
        self.arun(self.bot.tree.get_command("check").callback(it, "Dodge", declare="insanely_hard_to_hit"))
        run = runs.current(self.reader, self.ada_id, "insanely_hard_to_hit")
        assert run.active, it.response.calls
        notices = []
        svc.archive(ALICE, self.ada_id, notices=notices)
        assert f"Talent run #{run.run_id}" in notices[0]
        svc.restore(ALICE, self.ada_id)
        assert not runs.current(self.reader, self.ada_id, "insanely_hard_to_hit").active

    def test_keeper_recovers_pending_shot_by_number(self):
        from cocbot.campaigns.waiting import keeper_waiting
        self.partial_shot()
        def waiting():
            return [q.kind for q in keeper_waiting(self.reader, self.cid, keeper=rs.KEEPER)]
        def counts():
            return self.q("SELECT count(*) FROM questions WHERE status='open'"), len(waiting())
        before = counts()
        for _ in range(3):
            history = play.it(rs.KEEPER, TABLE)
            self.arun(self.bot.tree.get_command("rolls").callback(history, 2))
            self.assertEqual(counts(), before)
        buttons = history.response.calls[0][2]["view"].children
        judge = play.it(rs.KEEPER, TABLE)
        self.arun(next(b for b in buttons if b.label == "Hit").callback(judge))
        self.assertTrue(judge.response.calls[0][2]["view"].damage_buttons)
        self.assertEqual(waiting(), ["run.end"])
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).leave(ALICE, self.cid)
        assert InvestigatorService(self.reader).archive(ALICE, self.ada_id).is_archived

    def test_pending_shot_does_not_hide_the_next_miss(self):
        buttons = self.partial_shot()
        self.check("Handgun", 9, 8, weapon=".38 revolver")
        judge = play.it(rs.KEEPER, TABLE)
        self.arun(buttons["Hit"].callback(judge))
        self.assertIn("miss on roll #3", judge.response.calls[0][2]["content"])
        self.check("Handgun", 1, 1, 1, weapon=".38 revolver")
        self.assertEqual(self.dice(), [1, 1, 0, 0])

    def test_luck_expires_while_end_of_fight_still_works(self):
        from engine.discord.post_views import hold
        from tests.test_roll_discord import FakeMessage
        post = self.check("Dodge", 3, 3, 3, declare="insanely_hard_to_hit")
        view = post.response.calls[0][2]["view"]
        self.assertIn(view.luck_button, view.children)
        message = FakeMessage()
        message.id = 670001
        hold(view, message)
        self.assertEqual((view.offers.timeout, view.timeout), (1800, 10800))
        self.arun(view.expire(view.offers))
        remaining = message.edits[-1]["view"].children
        self.assertNotIn(view.luck_button, remaining)
        self.assertIn(view.run_buttons[-1], remaining)
        press = play.it(ALICE, TABLE)
        self.arun(view.run_buttons[-1].callback(press))
        self.assertIn("Fight over", play.text_of(press.response.calls[0]))
        self.arun(view.on_timeout())
        self.assertIsNone(message.edits[-1]["view"])

    def test_dispatch_during_expiry_and_refused_page_turn(self):
        import asyncio
        import discord
        from types import SimpleNamespace
        from unittest.mock import patch
        from engine.discord import post_views, recovery
        from tests.fakes import check_controls

        view = self.check("Dodge", 3, 3, 3, declare="insanely_hard_to_hit").response.calls[0][2]["view"]
        store = self.bot._connection._view_store
        message = Message()
        message.id = 671
        message.flags = SimpleNamespace(ephemeral=False)
        message.channel = SimpleNamespace(id=TABLE)

        async def dispatch(button, edit=None):
            it = play.it(ALICE, TABLE, message=message)
            it.client, it.type = self.bot, discord.InteractionType.component
            it.data = dict(component_type=2, custom_id=button.custom_id)
            if edit:
                it.response.edit_message = edit
            recovery.dispatch_control(self.bot, it, gateway=True)
            for _ in range(5):
                await asyncio.sleep(0)
            self.assertTrue(it.response.calls or it.followup.calls, button.custom_id)
            return it

        async def refused(**kwargs):
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "edit refused")

        async def exercise():
            for n in range(26):
                view.add_item(discord.ui.Button(label=str(n)))
            loop = asyncio.get_running_loop()
            with patch.object(loop, "call_later", wraps=loop.call_later) as timer:
                post_views.hold(view, message)
            self.assertTrue(any(1790 < args[0] <= 1800 for args, _ in timer.call_args_list))
            check_controls(view)
            self.assertTrue(view.paged)
            view.to_components()
            store.add_view(view, message.id)
            try:
                original = view.children
                arrow = original[-1]
                await dispatch(arrow, refused)
                self.assertEqual(view.children, original)
                await dispatch(arrow)
                self.assertEqual(view.children[0].label, "18")
                view.to_components()
                store.add_view(view, message.id)
                back = view.children[-2]
                await dispatch(back, refused)
                self.assertIs(view.children[-2], back)
                await dispatch(back)
                view.to_components()
                store.add_view(view, message.id)
                original = view.children
                during = []

                async def removing(**kwargs):
                    self.assertIs(view.luck_button.view, view)
                    during.append(await dispatch(view.luck_button))
                    await refused()
                message.edit = removing
                await view.expire(view.offers)
                self.assertIs(view.luck_button.view, view)
                self.assertTrue(during)
                self.assertEqual(view.children, original)
                await dispatch(view.luck_button)

                async def expiring(**kwargs):
                    turn = await dispatch(original[-1])
                    during.append((turn, [c[0] for c in turn.response.calls]))
                    return await Message().edit(**kwargs)

                message.edit = expiring
                await view.expire(view.offers)
                turn, initial = during[-1]
                self.assertEqual(initial, ["defer"])
                await asyncio.sleep(0)
                self.assertTrue(turn.followup.calls[0][1]["ephemeral"])
                self.assertNotIn(view.luck_button, view.all_controls)
                view.to_components()
                store.add_view(view, message.id)
                ended = await dispatch(view.run_buttons[-1])
                self.assertIn("Fight over", play.text_of(ended.response.calls[0]))
                await view.on_timeout()
            finally:
                view.stop()

        self.arun(exercise())

    def test_an_outsiders_run_is_personal_even_after_joining(self):
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        other = svc.create(rs.KEEPER, "Other", channel_id=rs.LOUNGE, guild_id=rs.GUILD).id
        svc.set_rules(rs.KEEPER, other, ruleset="pulp")
        check = self.bot.tree.get_command("check").callback
        first = play.it(ALICE, rs.LOUNGE)
        play.feed(1, 1, 1)
        self.arun(check(first, "Dodge", declare="insanely_hard_to_hit"))
        svc.leave(ALICE, self.cid)
        svc.invite(rs.KEEPER, other, ALICE)
        svc.join(ALICE, other, self.ada_id)
        play.feed(1, 1, 1)
        self.arun(check(play.it(ALICE, rs.LOUNGE), "Dodge"))
        self.assertEqual(self.dice(), [1, 0])
        press = play.it(ALICE, rs.LOUNGE)
        self.arun(first.response.calls[0][2]["view"].run_buttons[-1].callback(press))
        self.assertIn("Fight over", play.text_of(press.response.calls[0]))

    def test_concealed_dodge_ends_only_the_campaign_run(self):
        check = self.bot.tree.get_command("check").callback
        play.feed(1, 1, 1)
        self.arun(check(play.it(ALICE, rs.LOUNGE), "Dodge", declare="insanely_hard_to_hit"))
        self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit")
        play.feed(8, 8, 8)
        self.keeper_cmd("check", play.it(rs.KEEPER, TABLE), "Ada", "Dodge")
        self.check("Dodge", 1, 1, 1)
        play.feed(1, 1, 1)
        self.arun(check(play.it(ALICE, rs.LOUNGE), "Dodge"))
        self.assertEqual(self.dice(), [1, 1, 1, 0, 1])

    def post_keeper_dodge(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        play.feed(1, 1, 1)
        check = play.it(rs.KEEPER, TABLE)
        self.keeper_cmd("check", check, "Ada", "Dodge")
        view = check.response.calls[0][2]["view"]
        post = play.it(rs.KEEPER, TABLE)
        post.followup.send = AsyncMock(return_value=SimpleNamespace(
            id=5678, channel=SimpleNamespace(id=TABLE), flags=SimpleNamespace(ephemeral=False), edit=AsyncMock()))
        post.edit_original_response = AsyncMock()
        self.arun(view.post_button.callback(post))
        return view.roll_id

    def test_posted_dodge_supplies_the_public_link_for_the_same_fight(self):
        from cocbot.campaigns.waiting import keeper_waiting
        self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit")
        rid = self.post_keeper_dodge()
        for viewer in (rs.KEEPER, rs.CAROL):
            end, = keeper_waiting(self.reader, self.cid, keeper=viewer)
            self.assertEqual((end.kind, end.roll_id, end.message_id), ("run.end", rid, "5678"))

    def test_end_of_fight_follows_a_later_public_dodge_when_the_table_is_unlinked(self):
        from types import SimpleNamespace
        from cocbot.campaigns.service import CampaignService
        from cocbot.campaigns.waiting import keeper_waiting
        from engine.discord.post_views import hold

        def posted(check, channel, message):
            msg = Message()
            msg.id, msg.channel, msg.flags = message, SimpleNamespace(id=channel), SimpleNamespace(ephemeral=False)
            hold(check.response.calls[0][2]["view"], msg)

        with self.conn() as db:
            CampaignService(db).link_channel(rs.KEEPER, self.cid, rs.LOUNGE, rs.GUILD)
        posted(self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit"), TABLE, 921)
        self.post_keeper_dodge()
        later = play.it(ALICE, rs.LOUNGE)
        play.feed(1, 1, 1)
        self.arun(self.bot.tree.get_command("check").callback(later, "Dodge"))
        posted(later, rs.LOUNGE, 923)
        first, = keeper_waiting(self.reader, self.cid, keeper=rs.KEEPER)
        self.assertEqual(first.message_id, "921")
        with self.conn() as db:
            CampaignService(db).unlink_channel(rs.KEEPER, self.cid, TABLE)
        for viewer in (rs.KEEPER, rs.CAROL):
            end, = keeper_waiting(self.reader, self.cid, keeper=viewer)
            self.assertEqual((end.kind, end.roll_id, end.channel_id, end.message_id),
                             ("run.end", 3, str(rs.LOUNGE), "923"))

    def test_dodge_run_stays_in_its_campaign_and_fight(self):
        old = self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit")
        play.feed(8, 8, 8)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, rs.LOUNGE), "Dodge"))
        self.check("Dodge", 1, 1, 1)
        end = next(b for b in old.response.calls[0][2]["view"].children if b.label == "End of fight")
        self.arun(end.callback(play.it(ALICE, TABLE)))
        self.check("Dodge", 1, 1)
        self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit")
        self.arun(end.callback(play.it(rs.KEEPER, TABLE)))  # cannot end the new fight
        self.check("Dodge", 1, 1, 1)
        self.keeper_cmd("day", play.it(rs.KEEPER, TABLE))
        self.check("Dodge", 1, 1)
        self.assertEqual(self.dice(), [1, 0, 1, 0, 1, 1, 0])

    def test_optional_dodge_consequences_follow_the_dodger(self):
        from tests.test_opposed_rolls import OpposedRollsTests
        start = self.check("Dodge", 0, 0, opposed=True)
        comparison, _ = OpposedRollsTests.against(self, start.response.calls[0][2]["view"], ERIN, "Dodge", 1, TABLE)
        self.assertIn("Ada is out of position", comparison["content"])
        self.assertIn("Erin dodged into prime position", comparison["content"])
        self.check("Dodge", 2, 2)
        self.assertEqual(self.dice(), [0, 0, 0])

    def test_bilingual_dodge_ruling_keeps_the_extreme_damage_line(self):
        from engine.text.preferences import set_language
        from tests.test_opposed_rolls import OpposedRollsTests
        set_language(self.reader, ALICE, "both")
        self.reader.commit()
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Cthulhu Mythos", "40")
        self.keeper_cmd("change", play.it(rs.KEEPER, TABLE), "Ada", "Dodge", "20")
        self.check("Dodge", 1, 1, 1, declare="insanely_hard_to_hit")
        start = self.check("Dodge", 3, 3, 3, opposed=True, declare="insane_skill_augmentation:roll:")
        post, _ = OpposedRollsTests.against(self, start.response.calls[0][2]["view"], ERIN, "Brawl", 10, TABLE)
        judge = play.it(rs.KEEPER, TABLE)
        fail = next(b for b in post["view"].children if "Dodge fails" in b.label)
        self.assertIn("Ada", fail.label)
        self.arun(fail.callback(judge))
        parts = [judge.response.calls[0][2]["content"], *(kw["content"] for _, kw in judge.followup.calls)]
        self.assertTrue(all(len(part) <= 2000 for part in parts))
        self.assertIn("ordinary Dodge leads to Extreme damage", "\n".join(parts))
        self.assertIn("脱离战斗失败不会造成伤害", "\n".join(parts))
        panel = self.keeper_cmd("panel", play.it(rs.KEEPER, TABLE))[2]["embed"]
        self.assertNotIn("hit or miss?", panel.description)

    def test_dodge_first_keeps_the_escape_warning_on_the_damage_post(self):
        from tests.test_opposed_rolls import OpposedRollsTests
        start = self.check("Dodge", 1, 9, opposed=True)
        OpposedRollsTests.against(self, start.response.calls[0][2]["view"], ERIN, "Brawl", 13, TABLE)
        damage = next(kw for _, kw in self.submitted.followup.calls if getattr(kw.get("view"), "damage_buttons", None))
        self.assertIn("only for an ordinary Dodge", damage["content"])
        self.assertIn("no damage", damage["content"])
        recovered = play.it(ERIN, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(recovered, 2))
        self.assertIn("only for an ordinary Dodge", recovered.response.calls[0][2]["content"])

    def test_accuracy_ends_on_empty_even_after_add_or_with_a_single_round(self):
        from cocbot.pulp import runs
        # Two offers for the same six-round gun. The second Add proves that shot six emptied it.
        first = self.check("Handgun", *([2] * 12), weapon="list:revolver_45", shots=3, declare="insane_accuracy")
        last = self.check("Handgun", *([2] * 12), weapon="list:revolver_45", shots=3)
        for post in (first, last):
            self.arun(post.followup.calls[-1][1]["view"].yes_button.callback(play.it(ALICE, TABLE)))
        run = runs.current(self.reader, self.ada_id, "insane_accuracy", campaign_id=self.cid)
        self.assertEqual((run.end, run.end_roll), ("empty", 6))
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="Single", skill="Handgun", ammo_capacity=1)
        self.check("Handgun", 1, 4, 2, weapon="Single", declare="insane_accuracy")
        self.check("Handgun", 1, 4, weapon="Single")
        self.assertEqual(self.dice()[6:], [1, 0])

    def test_insane_accuracy_runs_until_a_miss_whose_stray_shot_is_an_extreme_impale(self):
        self.check("Handgun", 1, 4, 2, weapon=".38 revolver", declare="insane_accuracy")     # 21: a hit
        self.check("Handgun", 3, 5, 7, weapon=".38 revolver")          # not declared: the run's die, 53 a hit
        miss = self.check("Handgun", 9, 9, 8, weapon=".38 revolver")   # 89: the miss that ends it
        self.assertIn("Insane accuracy ends: this shot missed", play.text_of(miss.response.calls[0]))
        stray = play.text_of(self.damage(miss, "Stray", 3).response.calls[0])
        self.assertIn("1D10 max 10 + 1D10 [3] = **13**", stray)
        self.check("Handgun", 1, 4, weapon=".38 revolver")             # the run is over: no die
        self.assertEqual(self.dice(), [1, 1, 1, 0])

    def test_luck_on_a_set_ends_the_run_at_the_shot_that_still_misses(self):
        # (Pulp Cthulhu p. 77): 61 then 96 against Handgun 60; 1 Luck buys shot 1 to a hit, so shot 2,
        # rolled after the run had ended, is the miss that ends it now: the next shot gets no die
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Gun", skill="Handgun", damage="1D10", attacks="1 (3)")
        self.check("Handgun", 1, 2, 2, weapon="Gun", declare="insane_accuracy")
        shots = self.check("Handgun", 1, 6, 6, 3, 9, weapon="Gun", shots=2)
        luck = next(b for b in shots.response.calls[0][2]["view"].children if "Luck" in str(b.label))
        pick = play.it(ALICE, TABLE, message=Message())
        self.arun(luck.callback(pick))
        select = pick.response.calls[0][2]["view"].children[0]
        select._values = [select.options[0].value]
        confirm = play.it(ALICE, TABLE, message=Message())
        self.arun(select.callback(confirm))
        play.feed(5)
        self.arun(confirm.response.calls[0][2]["view"].children[0].callback(play.it(ALICE, TABLE, message=Message())))
        from cocbot.pulp import runs
        self.assertEqual((runs.current(self.reader, self.ada_id, "insane_accuracy", campaign_id=self.cid).end_roll), 3)
        self.check("Handgun", 1, 4, weapon="Gun")
        self.assertEqual(self.dice(), [1, 0, -1, 0])

    def test_a_failed_insanely_hard_to_hit_dodge_makes_the_hit_an_extreme_success(self):
        def attack(dodge_dice, declare=None):
            play.feed(1, 4)                                            # Erin's Brawl 41: a Regular success
            i = play.it(ERIN, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", opposed=True, weapon="unarmed"))
            press = play.it(ALICE, TABLE, message=Message())
            self.arun(i.response.calls[0][2]["view"].against_button.callback(press))
            modal = press.response.calls[0][1][0]
            set_input(modal.subject, "Dodge")
            set_input(modal.dice, "0")
            if declare:
                set_input(modal.declare, declare)
            play.feed(*dodge_dice)
            sub = play.it(ALICE, TABLE)
            self.arun(modal.on_submit(sub))
            return sub.response.calls + [("followup",) + tuple(c) for c in sub.followup.calls]
        attack((5, 9, 0), "Insanely hard to hit")                      # 05: dodged, the run starts
        calls = attack((9, 9, 8))                                      # the run's die, 89: failed, Erin hits
        self.assertIn("failed Dodge ended Insanely hard to hit", play.text_of(calls[0]))
        view = next(c[-1]["view"] for c in calls if getattr(c[-1].get("view"), "damage_buttons", None))
        play.feed(2, 3)
        p = play.it(ERIN, TABLE, message=Message())
        self.arun(view.damage_buttons[0].callback(p))
        self.assertIn("1D3 max 3 + DB 1D4 max 4 = **7**", play.text_of(p.response.calls[0]))
        self.assertEqual(self.dice()[1::2], [1, 1])                    # Ada's two Dodges, each with the talent's die
