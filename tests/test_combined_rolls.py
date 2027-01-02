"""Combined rolls (cocbot/rolls/combined.py; docs/ROLLS.md section 15).

Ada (Pulp, Masks at TABLE): Spot Hidden 60, Psychology 30, Luck 50. By hand: a 45 is a Regular success against 60 and
a failure against 30; both needed, the roll fails, and Luck is priced against 30 (45 - 30 = 15). Bob (standard 7e,
Lamp, Luck spending on), the same skills: a 20 is Hard against 60 and Regular against 30, so both earn a tick, and Luck
to Hard (30 // 2 = 15) costs 5 and, in standard 7e as in Pulp, takes both ticks back (a roll Luck changed earns none).
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, set_input
from tests.test_keeper_adjust import ALICE, BOB, KEEPER, LAMP_CH, TABLE
from tests.test_roll_discord import FakeMessage, d100
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService


def combined_skills(c):
    ids = rs._campaigns(c)
    ada, bob, _, _, lamp = ids
    s = InvestigatorService(c)
    for uid, iid in ((ALICE, ada), (BOB, bob)):
        s.set_skill(uid, iid, "Spot Hidden", 60)
        s.set_skill(uid, iid, "Psychology", 30)
    CampaignService(c).set_rules(KEEPER, lamp, luck_spending=True)
    return ids


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CombinedRollTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp(seed=combined_skills)

    def roll(self, uid, channel, natural, first="Spot Hidden", **kw):
        d100(natural)
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, first, 0, None, True, **kw))
        return i.response.calls[0][2]

    def test_tick_restores_an_untrained_specialization_after_cleanup(self):
        from cocbot.specializations import drop_unused
        view = self.roll(ALICE, TABLE, 1, "Survival (Reefs)", also="Spot Hidden")["view"]
        with self.conn() as db:
            drop_unused(db)
            db.commit()
        self.assertFalse(self.q("SELECT 1 FROM skill_defs WHERE key='survival__reefs'"))
        self.arun(view.tick_button.callback(play.it(ALICE, TABLE, message=FakeMessage())))
        self.assertEqual(self.q("SELECT skill_key,roll_id FROM investigator_ticks ORDER BY skill_key"),
                         [("spot_hidden", view.roll_id), ("survival__reefs", view.roll_id)])

    def test_combined_tick_after_clearing_one_mark_and_after_luck(self):
        from cocbot.rolls import improvement
        from cocbot.rolls.service import RollService
        view = self.roll(BOB, LAMP_CH, 20, also="Psychology")["view"]
        self.arun(view.tick_button.callback(play.it(BOB, LAMP_CH, message=FakeMessage())))
        with self.conn() as tx:
            improvement.set_tick(tx, BOB, self.bob_id, "Psychology", False)
        detail = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("rolls").callback(detail, view.roll_id))
        button = detail.response.calls[0][2]["view"].tick_button
        self.arun(button.callback(play.it(BOB, LAMP_CH, message=FakeMessage())))
        self.assertEqual(self.q("SELECT skill_key FROM investigator_ticks WHERE roll_id=? ORDER BY skill_key",
                                view.roll_id), [("psychology",), ("spot_hidden",)])
        with self.conn() as tx:
            RollService(tx).spend_luck(BOB, view.roll_id, "hard")
        stale = play.it(BOB, LAMP_CH, message=FakeMessage())
        self.arun(button.callback(stale))
        self.assertIn("Luck was spent", play.text_of(stale.response.calls[0]))

    def test_combined_tick_tells_exclusion_even_when_edit_fails(self):
        with self.conn() as tx:
            CampaignService(tx).set_rules(KEEPER, self.cid, modern_game=True)
        view = self.roll(ALICE, TABLE, 1, also="Electronics")["view"]
        with self.conn() as tx:
            CampaignService(tx).set_rules(KEEPER, self.cid, modern_game=False)
        narrow = self.roll(ALICE, TABLE, 1, also="Electronics")["view"]
        with self.conn() as tx:
            CampaignService(tx).set_rules(KEEPER, self.cid, modern_game=True)
        self.arun(narrow.tick_button.callback(play.it(ALICE, TABLE, message=FakeMessage())))
        self.assertFalse(self.q("SELECT 1 FROM investigator_ticks"))
        with self.conn() as tx:
            CampaignService(tx).set_rules(KEEPER, self.cid, modern_game=False)
        press = play.it(ALICE, TABLE, message=FakeMessage())

        async def refused(**kw):
            raise OSError("Cannot edit")

        press.response.edit_message = refused
        self.arun(view.tick_button.callback(press))
        self.assertEqual(self.q("SELECT skill_key FROM investigator_ticks"), [("spot_hidden",)])
        self.assertTrue(any(opts.get("ephemeral") and "Electronics" in args[0]
                            for args, opts in press.followup.calls))

    def test_narrow_used(self):
        from cocbot.rolls import improvement
        campaigns = CampaignService(self.reader)
        campaigns.set_rules(KEEPER, self.cid, modern_game=True)
        improvement.set_tick(self.reader, ALICE, self.ada_id, "Spot Hidden", True)
        card = self.roll(ALICE, TABLE, 1, also="Electronics")["view"]
        campaigns.set_rules(KEEPER, self.cid, modern_game=False)
        press = play.it(ALICE, TABLE, message=FakeMessage())
        self.arun(card.tick_button.callback(press))
        answer = play.text_of(press.response.calls[0])
        self.assertIn("Spot Hidden is already ticked", answer)
        self.assertIn("Electronics", answer)
        self.assertIn("was not ticked", answer)
        self.assertEqual(self.q("SELECT skill_key FROM investigator_ticks"), [("spot_hidden",)])

    def test_tick_phase(self):
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        from cocbot.rolls import improvement
        improvement.set_tick(self.reader, ALICE, self.ada_id, "Spot Hidden", True)
        card = self.roll(ALICE, TABLE, 1, also="Psychology")["view"]
        press = play.it(ALICE, TABLE, message=FakeMessage())
        with patch.object(improvement, "_utcnow", return_value=datetime.now(timezone.utc) + timedelta(minutes=50)):
            self.arun(card.tick_button.callback(press))
        self.assertIn("30 minutes", play.text_of(press.response.calls[0]))
        self.assertEqual(self.q("SELECT skill_key FROM investigator_ticks"), [("spot_hidden",)])

    def test_tick_and_push_compete_for_the_same_post(self):
        import asyncio
        from engine.discord import delivery

        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, self.cid, improvement_on="failure")
        view = self.roll(ALICE, TABLE, 85)["view"]
        post = FakeMessage()
        post.id = 809
        press = play.it(ALICE, TABLE, message=post)
        self.arun(view.push_button.callback(press))
        form = press.response.calls[0][1][0]
        set_input(form.line, "Look again")
        play.feed(2, 1)
        tick, other, push = (play.it(ALICE, TABLE, message=post) for _ in range(3))
        tick.edit_original_response = post.edit

        async def race():
            async with delivery.edit_lock(self.db, TABLE, post.id):
                first = asyncio.create_task(view.tick_button.callback(tick))
                await asyncio.sleep(0)
                self.assertFalse(first.done())
                await view.tick_button.callback(other)
                self.assertTrue(other.response.calls[0][2]["ephemeral"])
                attempt = asyncio.create_task(form.on_submit(push))
                await asyncio.sleep(0)
                self.assertFalse(attempt.done())
            await asyncio.gather(first, attempt)

        self.arun(race())
        self.assertEqual(self.q("SELECT roll_id FROM investigator_ticks"), [(view.roll_id,)])
        self.assertEqual(self.q("SELECT parent_roll_id FROM rolls WHERE attempt='pushed'"), [(view.roll_id,)])
        self.assertIn("the second attempt", post.edits[-1]["embed"].description)
        self.assertIsNone(getattr(post.edits[-1]["view"], "tick_button", None))

    def test_tick_acknowledges_before_waiting_for_a_slow_edit(self):
        import asyncio
        from engine.discord import delivery
        view = self.roll(BOB, LAMP_CH, 20, also="Psychology")["view"]
        post = FakeMessage()
        post.id = 806
        tick = play.it(BOB, LAMP_CH, message=post)
        tick.edit_original_response = post.edit

        async def race():
            async with delivery.edit_lock(self.db, LAMP_CH, post.id):
                press = asyncio.create_task(view.tick_button.callback(tick))
                await asyncio.sleep(0)
                self.assertFalse(press.done())
                self.assertEqual([kind for kind, _, _ in tick.response.calls], ["defer"])
                self.assertFalse(post.edits)
            await press

        self.arun(race())
        self.assertIsNone(getattr(post.edits[-1]["view"], "tick_button", None))
        self.assertEqual(len(self.q("SELECT skill_key FROM investigator_ticks")), 2)

    def test_slow_tick_cannot_overwrite_luck(self):
        import asyncio
        from engine.discord.post_views import hold
        view = self.roll(BOB, LAMP_CH, 20, also="Psychology")["view"]
        post = FakeMessage()
        post.id = 805
        hold(view, post)

        async def race():
            started, release = asyncio.Event(), asyncio.Event()
            tick = play.it(BOB, LAMP_CH, message=post)
            actual = tick.response.edit_message

            async def slow(**kw):
                started.set()
                await release.wait()
                await post.edit(**kw)
                return await actual(**kw)

            tick.response.edit_message = slow
            first = asyncio.create_task(view.tick_button.callback(tick))
            await started.wait()
            opened = play.it(BOB, LAMP_CH, message=post)
            await view.luck_button.callback(opened)
            menu = opened.response.calls[0][2]["view"]
            second = asyncio.create_task(menu.option_buttons[0].callback(play.it(BOB, LAMP_CH)))
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(first, second)
            await view.on_timeout()

        self.arun(asyncio.wait_for(race(), 5))
        self.assertIn("15", post.edits[-1]["embed"].description)
        self.assertIn("Luck spent", post.edits[-1]["embed"].description)
        self.assertEqual(self.q("SELECT skill_key FROM investigator_ticks"), [])

    def test_recent_and_numbered_rolls_keep_the_roller_after_deletion(self):
        import re
        import time
        from cocbot.campaigns.checks import plan_check
        from cocbot.campaigns.concealed import concealed_check
        from cocbot.pulp.roll_talent_service import RollTalentService
        from cocbot.rolls import opposed, push
        from cocbot.rolls.service import RollService
        from engine.errors import InvalidState
        from engine.table import housekeeping
        from engine.text.preferences import set_language
        from tests.test_keeper_adjust import ERIN, GUILD

        c, svc = self.reader, RollService(self.reader)
        plan = plan_check(c, ALICE, GUILD, TABLE, "STR")
        for _ in range(5):
            d100(72)
            svc.roll_check(plan, ALICE, channel_id=TABLE)
        d100(20)
        push.push(svc, ALICE, 5, "Again")
        play.PulpDiscordTests.give(self, "power_lifter")
        d100(72)
        svc.roll_check(plan, ALICE, channel_id=TABLE)
        play.feed(3)
        RollTalentService(c).apply(ALICE, 7, "power_lifter", "lift", "bonus_die")
        self.roll(ALICE, TABLE, 45, also="Psychology")
        svc.spend_luck(ALICE, 9, "regular")
        d100(72, 74)
        opposed.start(svc, plan, ALICE, channel_id=TABLE)
        opposed.answer(svc, 10, ERIN, lambda _: plan_check(c, ERIN, GUILD, TABLE, "STR"), channel_id=TABLE)
        for owner, number in ((ALICE, 10), (ERIN, 11)):
            svc.spend_luck(owner, number, "regular")
        d100(31)
        concealed_check(c, KEEPER, self.cid, self.ada_id, "STR", channel_id=TABLE)
        private = plan_check(c, ALICE, GUILD, 99999, "STR", True)
        d100(72)
        svc.roll_check(private, ALICE, channel_id=99999)
        with self.assertRaises(InvalidState):
            opposed.start(svc, private, ALICE, channel_id=99999)
        d100(70)
        opposed.start(svc, plan, ALICE, channel_id=TABLE)
        self.assertEqual([r.id for r in svc._recent(TABLE, 4, by_channel=True)], [14, 12, 11, 10])
        CampaignService(c).leave(ALICE, self.cid)
        heroes = InvestigatorService(c)
        work = housekeeping.retirement(c, self.ada_id, str(ALICE), int(time.time()))
        self.assertIn("Contest invitation on roll #12", work.warning())
        self.assertTrue(heroes.archive(ALICE, self.ada_id).is_archived)
        heroes.delete(ALICE, self.ada_id)

        codes = dict(c.execute("SELECT test_id, shown_id FROM tests WHERE shown_id IS NOT NULL"))

        def open_roll(user, number=None):
            it = play.it(user, TABLE)
            options = {"code": codes[number]} if number in codes else {"roll": 12 if number == 14 else number}
            self.arun(self.bot.tree.get_command("rolls").callback(it, **options))
            reply = it.response.calls[0][2]
            self.assertTrue(reply["ephemeral"])
            return reply.get("embed")

        for lang, field in (("en", "Dice"), ("zh", "骰子")):
            for uid in (ALICE, ERIN, KEEPER):
                set_language(c, uid, lang)
                for rid in (6, 8, 9, 10, 12, 13, 14):
                    detail = open_roll(uid, rid)
                    self.assertEqual(bool(detail), uid == (KEEPER if rid == 12 else ALICE))
                    if detail:
                        self.assertEqual(detail.fields[0].name, field)
            listing = open_roll(ALICE).description
            self.assertIn("Ada", listing)
            self.assertEqual(re.findall(r"`#([\da-f]+)`", listing), ["12", codes[13], "10", "9", "8", "7", "6", "5", "4", "3"])

    def test_keen_vision_only_changes_spot_hidden_in_either_order(self):
        play.PulpDiscordTests.give(self, "keen_vision")
        for a, b in (("Psychology", "Spot Hidden"), ("Spot Hidden", "Psychology")):
            play.feed(5, 7, 1)  # Psychology needs 45 Luck, more than Spot Hidden's entire reading.
            i = play.it(ALICE, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, a, also=b))
            post = i.response.calls[0][2]
            self.assertIn("**15** against Spot Hidden 60: Hard success", post["embed"].description)
            self.assertIn("**75** against Psychology 30: Failure", post["embed"].description)
        msg = FakeMessage()
        click = play.it(ALICE, TABLE, message=msg)
        self.arun(post["view"].luck_button.callback(click))
        buy = click.response.calls[0][2]["view"].option_buttons[0]
        self.assertTrue(buy.label.endswith("45 Luck"))
        self.arun(buy.callback(play.it(ALICE, TABLE)))
        self.assertIn("01 / 30", msg.edits[-1]["embed"].description)

    def test_verdict_luck_and_push_follow_both_values(self):
        kw = self.roll(ALICE, TABLE, 45, also="Psychology")
        self.assertIn("FAILURE", kw["embed"].title)
        self.assertIn("Psychology did not succeed", kw["embed"].description)
        view = kw["view"]
        self.assertIsNotNone(view.push_button)
        msg = FakeMessage()
        click = play.it(ALICE, TABLE, message=msg)
        self.arun(view.luck_button.callback(click))
        confirm = click.response.calls[0][2]["view"]
        self.assertTrue(confirm.option_buttons[0].label.startswith("Regular:"))
        self.assertTrue(confirm.option_buttons[0].label.endswith("15 Luck"))
        self.arun(confirm.option_buttons[0].callback(play.it(ALICE, TABLE)))
        self.assertIn("SUCCESS", msg.edits[-1]["embed"].title)
        self.assertEqual(self.q("SELECT luck FROM investigators WHERE investigator_id=?", self.ada_id), [(35,)])
        # a second failed combined roll, pushed: the pushed roll is one roll against both again (Psychology first)
        kw = self.roll(ALICE, TABLE, 45, first="Psychology", also="Spot Hidden")
        press = play.it(ALICE, TABLE, message=FakeMessage())
        self.arun(kw["view"].push_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.line, "She looks again")
        d100(25)
        sub = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(sub))
        desc = sub.response.calls[0][2]["embed"].description
        self.assertIn("against Psychology 30: Regular success", desc)
        self.assertIn("against Spot Hidden 60: Hard success", desc)
        self.assertIn("both succeed", desc)
        self.assertEqual(self.q("SELECT roll_id, subject_key, mode FROM roll_combined ORDER BY roll_id"),
                         [(1, "psychology", "both"), (2, "spot_hidden", "both")])

    def test_each_skill_earns_its_own_tick_and_luck_takes_both_back(self):
        from cocbot.rolls.service import RollService
        kw = self.roll(BOB, LAMP_CH, 20, also="Psychology")
        self.assertEqual(kw["view"].tick_button.label, "Tick Spot Hidden + Psychology (yours)")
        self.arun(kw["view"].tick_button.callback(play.it(BOB, LAMP_CH, message=FakeMessage())))
        ticks = "SELECT skill_key FROM investigator_ticks WHERE roll_id=1 ORDER BY skill_key"
        self.assertEqual(self.q(ticks), [("psychology",), ("spot_hidden",)])
        with self.conn() as c:
            out = RollService(c).spend_luck(BOB, 1, "hard")
        # a roll that Luck changed earns no tick: both ticks this roll set are withdrawn
        self.assertEqual((out.luck_before - out.luck_after, out.tick_withdrawn), (5, "psychology+spot_hidden"))
        self.assertEqual(self.q(ticks), [])

    def test_luck_confirmation_open_during_development_cannot_change_either_tick(self):
        from cocbot.rolls.improvement import develop
        from tests.helpers import SeqRandom
        view = self.roll(ALICE, TABLE, 20, also="Psychology")["view"]
        self.arun(view.tick_button.callback(play.it(ALICE, TABLE, message=FakeMessage())))
        open_luck = play.it(ALICE, TABLE, message=FakeMessage())
        self.arun(view.luck_button.callback(open_luck))
        buy = open_luck.response.calls[0][2]["view"].option_buttons[0]
        develop(self.reader, KEEPER, self.ada_id, SeqRandom([98, 8, 98, 8]), campaign_id=self.cid, channel_id=TABLE)
        late = play.it(ALICE, TABLE)
        self.arun(buy.callback(late))
        self.assertIn("Development", play.text_of(late.response.calls[0]))
        self.assertEqual(self.values()[3], 50)

    def test_a_healing_skill_is_never_part_of_a_combined_roll(self):
        """First Aid, Medicine and Psychoanalysis, in either position, are refused before any dice (a
        Luck-bought success once left a fumble's Patient dies beside a successful verdict)."""
        with self.conn() as c:
            for skill in ("First Aid", "Medicine", "Psychoanalysis"):
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, 30)
        for first, second in (("First Aid", "Psychology"), ("Psychology", "Medicine"), ("Psychoanalysis", "Spot Hidden")):
            d100(97)
            i = play.it(ALICE, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, first, 0, None, True, also=second,
                                                                   need=play.choice("either")))
            self.assertIn("never part of a combined roll", str(i.response.calls))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])


if __name__ == "__main__":
    unittest.main()
