"""Combat talents, damage and Luck spending.

Ada (Pulp, 24 HP, Luck 50, Brawl 60 with a kitchen knife) and Erin (Pulp, 24 HP) in Masks; Bob (standard 7e) is not
in Masks. Expected values are worked out by hand from the dice fed in.
"""
from tests.fakes import press_offer
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, set_input
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, BOB, ERIN, GUILD, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CombatTalentsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")

    def check(self, skill, *dice, **opts):
        play.feed(*dice)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill, **opts))
        return i

    def press(self, button, uid=ALICE, *dice):
        i = play.it(uid, TABLE, message=Message())
        play.feed(*dice)
        self.arun(button.callback(i))
        return i

    def test_tie_luck_retires_the_comparison_even_without_a_tick(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Brawl", 60)
            for iid in (self.ada_id, self.erin_id):
                c.execute("INSERT INTO investigator_ticks(investigator_id, skill_key) VALUES (?, 'brawl')", (iid,))
            c.commit()
        start = self.check("Brawl", 4, 0, opposed=True, weapon="Kitchen knife")
        form = self.press(start.response.calls[0][2]["view"].against_button, ERIN).response.calls[0][1][0]
        set_input(form.subject, "Brawl")
        asked = play.it(ERIN, TABLE)
        self.arun(form.on_submit(asked))
        pick = asked.response.calls[0][2]["view"]
        pick.select._values = ["unarmed"]
        play.feed(5, 0)
        answer = play.it(ERIN, TABLE)
        self.arun(pick.select.callback(answer))
        old, tie = [kw["view"] for _, kw in answer.followup.calls if kw.get("view")]
        swap = old.swap_button
        self.press(tie.luck_button, ERIN)
        self.assertTrue(old.is_finished())
        late = self.press(swap, KEEPER)
        self.assertTrue(late.response.calls[0][2]["ephemeral"])
        self.assertFalse(late.followup.calls)

    def test_an_outsiders_roll_in_a_campaign_channel_acts_as_a_personal_roll(self):
        # Bob is not in Masks; his Brawl 11 (base 25: Hard) offers unarmed damage, and the button rolls it
        # (1D3 [2] + DB 1D4 [2] = 4) instead of saying Bob "no longer plays" in Masks
        play.feed(1, 1)
        i = play.it(BOB, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", weapon="unarmed"))
        view = i.response.calls[0][2]["view"]
        out = play.text_of(self.press(view.damage_buttons[0], BOB, 2, 2).response.calls[0])
        self.assertIn("= **4**", out)
        self.assertNotIn("no longer plays", out)
        # his several shots are a personal roll too: their damage post belongs to no campaign
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            SheetRestService(c).add_weapon(BOB, self.bob_id, name=".38 revolver", skill="Handgun", damage="1D10",
                                           attacks="1 (3)", ammo="6")
        play.feed(1, 2, 0, 5, 5, 0, 3, 7)
        self.arun(self.bot.tree.get_command("check").callback(play.it(BOB, TABLE), "Handgun", shots=2,
                                                              weapon=".38 revolver"))
        self.assertEqual(self.q("SELECT campaign_id FROM combat_damage ORDER BY damage_id DESC LIMIT 1"), [(None,)])

    def test_luck_refuses_even_cancelling_keeper_dice(self):
        call = self.keeper_cmd("check", play.it(KEEPER, TABLE), "Ada", "Luck", bonus=1, penalty=1)
        self.assertIn("p. 220", play.text_of(call))
        self.assertFalse(self.q("SELECT 1 FROM rolls"))

    def test_a_third_typed_die_is_refused_before_firing(self):
        i = self.check("Handgun", bonus_penalty=-3, shots=2)
        self.assertIn("p. 91", play.text_of(i.response.calls[0]))
        self.assertFalse(self.q("SELECT 1 FROM rolls"))

    def use_understanding(self, actor):
        i = play.it(ALICE, TABLE)
        self.pulp_cmd("talents", i)
        use = i.followup.calls[-1][1]["view"].used
        self.press(use, actor)
        return use

    def test_understanding_use_is_once_and_revertible(self):
        from cocbot.campaigns.service import CampaignService
        play.PulpDiscordTests.give(self, "insane_understanding", "insane", "insanity")
        held = "SELECT kind, source FROM investigator_talents WHERE talent_key='insane_understanding'"
        use = self.use_understanding(KEEPER)
        self.assertFalse(self.q(held))
        back = CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        self.assertEqual((back.old_value, back.new_value), (None, "insane_understanding"))
        self.press(use, ALICE)
        self.assertEqual(self.q(held), [("insane", "insanity")])

    def test_recorded_use_blocks_reverting_an_earlier_talent_change(self):
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "talent Insane understanding", "add")
        award = self.last_event()
        # Even when the holding looks identical again, a later use prevents undo.
        with self.reader:
            CampaignService(self.reader).log_event(self.cid, KEEPER, "understanding_used", self.ada_id,
                                              field="talent", old="insane_understanding")
        with self.assertRaisesRegex(InvalidState, "The talent or a value it changed has changed again"):
            CampaignService(self.reader).revert(KEEPER, self.cid, award)
        self.assertIn("insane_understanding", self.inv().talents)

    def test_reverting_understanding_respects_a_later_removal(self):
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        play.PulpDiscordTests.give(self, "insane_understanding", "insane", "insanity")
        self.use_understanding(ALICE)
        used = self.last_event()
        for action in ("add", "remove"):
            self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "talent Insane understanding", action)
        with self.conn() as c, self.assertRaisesRegex(InvalidState, "changed again"):
            CampaignService(c).revert(KEEPER, self.cid, used)
        self.assertNotIn("insane_understanding", self.inv().talents)

    def test_reverting_entered_damage_returns_the_points_before_a_lethal_hit(self):
        from cocbot.campaigns.service import CampaignService
        press, _ = self._tough_helpers()
        call = self.pulp_cmd("talent_luck", play.it(ALICE, TABLE), "tough_guy")
        paid = self.press(call[2]["view"].confirm_button)
        receipt = paid.response.calls[0][2]["view"]
        self.arun(receipt.submit(play.it(ALICE, TABLE), "3", "3"))
        CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        hit = self.pulp_cmd("wound", play.it(ALICE, TABLE), 26)
        press(hit[2]["view"], "Apply Tough Guy (5 left)")
        self.assertEqual(self.values()[0], 3)
        self.assertFalse(self.q("SELECT 1 FROM campaign_conditions WHERE state_key='dead' AND removed_at IS NULL"))

    def test_fully_absorbed_second_hit_keeps_the_first_con_roll_due(self):
        _, pay = self._tough_helpers()
        self.adjust(hp="-12")
        pay(self.adjust(hp="-2")[2]["view"])
        self.check("CON", 5, 8)
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("unconscious_con",)])

    def test_tough_guy_on_a_typed_hits_own_post(self):
        # (Pulp Cthulhu p. 24): the Keeper takes 3 off Ada (24 -> 21); Ada presses Tough Guy on that
        # post and confirms (Luck 50 -> 40): the hit is taken again with 3 off (24), 2 left. A hit of 6: the Keeper
        # presses Apply Tough Guy (2 left) for her: 4 lost (20), nothing left. A hit of 4 then a hit of 1: Tough Guy on
        # the 4's post is refused while the later 1 stands, and no Luck is taken. Paid by the command, the round
        # ended on the post: the receipt has nothing left to take off.
        play.PulpDiscordTests.give(self, "tough_guy")

        def hit(n):
            return self.kadjust("Ada", hp=f"-{n}")[2]["view"]

        def press(view, words, uid=ALICE):
            i = play.it(uid, TABLE, message=Message())
            self.arun(next(b for b in view.children if words in (b.label or "")).callback(i))
            return i
        first = hit(3)
        asked = press(first, "Tough Guy (10 Luck)")
        self.arun(asked.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        self.assertEqual((self.values()[0], self.values()[3]), (24, 40))
        self.assertIn("reduced this hit by 3 (2 left", asked.followup.calls[-1][0][0])
        self.assertFalse(any("Apply Tough Guy" in (b.label or "") for b in first.children))
        self.assertTrue(any(b.label == "End of Tough Guy round" for b in first.children))
        second = hit(6)
        press(second, "Apply Tough Guy (2 left)", KEEPER)
        self.assertEqual(self.values()[0], 20)
        third = hit(4)
        hit(1)
        refused = press(third, "Tough Guy (10 Luck)")
        self.assertIn("A later change to **Ada**'s hit points stands", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.values()[3], 40)
        call = self.pulp_cmd("talent_luck", play.it(ALICE, TABLE), "tough_guy")
        self.assertIn("press **Tough Guy** on the hit's own post", play.text_of(call))     # the last hit is a loss
        done = play.it(ALICE, TABLE)
        self.arun(call[2]["view"].confirm_button.callback(done))
        press(hit(2), "End of Tough Guy round")
        entered = play.it(ALICE, TABLE, message=Message())
        self.arun(done.response.calls[0][2]["view"]._open(entered))
        self.assertIn("Nothing is left of this Tough Guy payment", play.text_of(entered.response.calls[0]))
        self.assertEqual(self.values()[0], 13)

    def _tough_helpers(self):
        play.PulpDiscordTests.give(self, "tough_guy")

        def press(view, words, uid=ALICE):
            i = play.it(uid, TABLE, message=Message())
            self.arun(next(b for b in view.children if words in (b.label or "")).callback(i))
            return i

        def pay(view):
            asked = press(view, "Tough Guy (10 Luck)")
            self.arun(asked.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        return press, pay

    def test_tough_guy_acts_on_the_hit_and_payment_it_was_drawn_for(self):
        # (Pulp Cthulhu p. 24). A later hit typed while the confirmation is open: refused at Confirm,
        # no Luck. A 13 is cut to 8 by one payment, then its post offers nothing more. An old End pressed
        # after a new payment is refused, the new one kept. The Keeper reverts the line Tough Guy wrote: its 3
        # points are back in the payment.
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp import tough_guy as TG
        press, pay = self._tough_helpers()

        def hit(n):
            return self.kadjust("Ada", hp=f"-{n}")[2]["view"]

        def left():
            with self.conn() as c:
                return TG.payment(c, self.cid, self.ada_id).left
        asked = press(hit(7), "Tough Guy (10 Luck)")                        # 24 -> 17
        hit(1)                                                              # 16
        self.arun(asked.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        self.assertEqual((self.values()[0], self.values()[3]), (16, 50))
        big = hit(13)                                                       # 3
        big.message = Message()
        con = next(b for b in big.children if b.label == "Roll CON")
        self.assertFalse(con.disabled)
        pay(big)                                                            # 8
        self.assertTrue(con.disabled)
        self.assertIs(big.message.edits[-1]["view"], big)
        self.assertEqual((self.values()[0], self.values()[3]), (8, 40))
        self.assertFalse([b for b in big.children if "Tough Guy" in (b.label or "")])
        first = hit(2)
        pay(first)                                                          # 8 again, 3 left, drawn on its post
        press(hit(1), "End of Tough Guy round")                             # 7
        pay(hit(2))                                                         # 7 again, a new payment: 3 left
        refused = press(first, "End of Tough Guy round")
        self.assertIn("Already settled", play.text_of(refused.response.calls[0]))
        self.assertEqual((left(), self.values()[3]), (3, 20))
        press(hit(4), "Apply Tough Guy (3 left)")                           # 6
        self.assertEqual((self.values()[0], left()), (6, 0))
        line = self.q("SELECT MAX(event_id) FROM campaign_events WHERE investigator_id=? AND field='hp' "
                      "AND kind != 'revert'", self.ada_id)[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, line)
            self.assertEqual(TG.revert_note(c, line), (self.ada_id, 3, 3))
        self.assertEqual((self.values()[0], left()), (7, 3))

    def test_tough_guy_held_for_its_post_and_a_volley_to_zero(self):
        # (Pulp Cthulhu p. 24). Paid on the 7's post, the 2's Apply takes nothing and the 7's takes 5.
        # at 6 HP a volley of 4, 3 and 2 ends at 0 (the last a hit at 0's line); Tough Guy takes it again: 2.
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        press, pay = self._tough_helpers()
        with self.conn() as c:
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Brawl", 60)
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Handgun", 60)
            SheetRestService(c).add_weapon(ERIN, self.erin_id, name=".38 revolver", skill="Handgun", damage="1D10",
                                           attacks="1 (3)", ammo="6")

        def post(skill, *dice, **opts):
            i = play.it(ERIN, TABLE)
            play.feed(*dice)
            self.arun(self.bot.tree.get_command("check").callback(i, skill, **opts))
            calls = list(i.response.calls) + [(None, a, k) for a, k in i.followup.calls]
            view = next((k["view"] for _, _, k in calls if type(k.get("view")).__name__ == "DamageView"), None)
            if view is None:                                    # one hit: its damage is rolled by its button
                p = play.it(ERIN, TABLE, message=Message())
                play.feed(*opts.get("_damage", ()))
                self.arun(i.response.calls[0][2]["view"].damage_buttons[0].callback(p))
                view = p.response.calls[0][2]["view"]
            view.message = Message()
            return view

        def apply(view):
            i = play.it(KEEPER, TABLE)
            self.arun(press_offer(view.apply_button, i))
            chooser = i.response.calls[0][2]["view"]
            chooser.select._values = [str(self.ada_id)]
            i = play.it(KEEPER, TABLE)
            self.arun(chooser.select.callback(i))
            if getattr(i.response.calls[0][2].get("view"), "investigator_id", None) is not None:   # which hits: all
                hits = i.response.calls[0][2]["view"]
                hits.select._values = [o.value for o in hits.select.options]
                self.arun(hits.select.callback(play.it(KEEPER, TABLE)))

        def brawl(d3, d4):
            play.feed(1, 2)
            i = play.it(ERIN, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", weapon="unarmed"))
            p = play.it(ERIN, TABLE, message=Message())
            play.feed(d3, d4)
            self.arun(i.response.calls[0][2]["view"].damage_buttons[0].callback(p))
            view = p.response.calls[0][2]["view"]
            view.message = Message()
            return view
        two, seven = brawl(1, 1), brawl(3, 4)                               # 1D3 + DB 1D4: 2 and 7
        pay(seven)
        apply(two)
        self.assertEqual(self.values()[0], 22)
        apply(seven)
        self.assertEqual(self.values()[0], 20)
        # Ada opens a payment on a pending hit that is then applied whole to someone else (Erin,
        # straight to the service): Confirm refuses and takes no Luck
        from cocbot.combat_apply import apply_damage
        other = brawl(1, 1)
        asked = press(other, "Tough Guy (10 Luck)")
        with self.conn() as c:
            apply_damage(c, KEEPER, other.damage_id, self.erin_id)
        confirm = play.it(ALICE, TABLE)
        self.arun(asked.response.calls[0][2]["view"].confirm_button.callback(confirm))
        said = " ".join(play.text_of(c) for c in confirm.response.calls) + " ".join(a[0] for a, _ in confirm.followup.calls if a)
        self.assertIn("it was applied to someone else", said)
        self.assertEqual((self.values()[0], self.values()[3]), (20, 40))
        self.put(hp=6)
        volley = post("Handgun", 3, 3, 3, 4, 3, 3, 3, 3, 3, 3, 3, 2, shots=3, weapon=".38 revolver")   # 33s: 4, 3, 2
        apply(volley)
        self.assertEqual(self.values()[0], 0)
        pay(volley)
        self.assertEqual((self.values()[0], self.values()[3]), (2, 30))

    def test_heavy_hitter_paid_again_after_its_give_back_counts_once(self):
        # Ada (04) and Erin (05) fight back with Brawl 60; Ada pays Heavy Hitter, a Keeper says Erin attacked, so
        # the 10 Luck comes back; Ada wins the tie with 3 Luck and pays again (37): that payment counts and a third is
        # refused, so the knife adds Heavy Hitter's 1D4: 1D4 [2] + 1D4 [2] + DB 1D4 [2] = 6
        from cocbot.characters.service import InvestigatorService
        from engine.errors import InvalidState
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Brawl", 60)
        play.PulpDiscordTests.give(self, "heavy_hitter")

        def pay(key):
            with self.conn() as c:
                PulpService(c).talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE, request_id=key)

        def views(i):
            return [k["view"] for k in [c[2] for c in i.response.calls] + [k for _, k in i.followup.calls]
                    if k.get("view") is not None]
        first = self.check("Brawl", 4, 0, opposed=True, weapon="Kitchen knife")
        modal = self.press(first.response.calls[0][2]["view"].against_button, ERIN).response.calls[0][1][0]
        set_input(modal.subject, "Brawl")
        set_input(modal.dice, "0")
        asked = play.it(ERIN, TABLE)
        self.arun(modal.on_submit(asked))                           # Erin fights back unarmed
        pick = asked.response.calls[0][2]["view"]
        pick.select._values = ["unarmed"]
        play.feed(5, 0)
        answer = play.it(ERIN, TABLE)
        self.arun(pick.select.callback(answer))
        pay("one")
        swap = self.press(next(v.swap_button for v in views(answer) if getattr(v, "swap_button", None)), KEEPER)
        tie = self.press(next(v.luck_button for v in views(swap) if getattr(v, "luck_button", None)))
        pay("two")
        self.assertEqual(self.values()[3], 37)
        with self.assertRaises(InvalidState):
            pay("three")
        damage = next(v.damage_buttons[0] for v in views(tie) if getattr(v, "damage_buttons", None))
        self.assertIn("= **6**", play.text_of(self.press(damage, ALICE, 2, 2, 2).response.calls[0]))


class PulpLuckToOneTests(unittest.TestCase):
    def test_pulp_luck_buys_01_at_hard_and_extreme(self):
        # (Pulp Cthulhu p. 62): Medicine 1, rolled 20: 01 for 19 Luck is an Extreme success at every required level
        from cocbot.mechanics.checks import RAW_RULES, SuccessLevel
        from cocbot.rolls.rules import RollFacts, luck_options
        for difficulty in ("regular", "hard", "extreme"):
            facts = RollFacts("skill", "medicine", True, "original", 20, SuccessLevel.FAIL, 1, difficulty, 0,
                              RAW_RULES, True, "campaign", pulp=True)
            self.assertEqual([(o.cost, o.effective, o.level) for o in luck_options(facts, 50)],
                             [(19, 1, SuccessLevel.EXTREME)], difficulty)
        # (docs/ROLLS.md "Target values"): a target of 0 (Cthulhu Mythos 0) has nothing to buy
        facts = RollFacts("skill", "cthulhu_mythos", True, "original", 20, SuccessLevel.FAIL, 0, "regular", 0,
                          RAW_RULES, True, "campaign", pulp=True)
        self.assertEqual(luck_options(facts, 50), [])

    def test_a_chainsaw_by_its_whole_name_only(self):
        # (Keeper Rulebook p. 406): a word in a name does not make a chainsaw
        from cocbot.combat import is_chainsaw
        self.assertEqual([is_chainsaw(n) for n in ("Chainsaw", "电锯", "Chainsaw Charlie's knife", "Chainsaw prop")],
                         [True, True, False, False])
