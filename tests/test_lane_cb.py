"""Lane CB: weapon damage, armour, range and automatic fire (cocbot.combat, apps/discord_bot/combat_views.py).

Expected values are worked out by hand from the dice fed in and the Keeper Rulebook (pp. 103-116, docs/ROLLS.md
"Combat"): Ada (Pulp, STR 60 + SIZ 65 = 125: damage bonus +1D4) and Erin (Pulp, 24 hit points) in Masks.
"""
import unittest

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import set_input
from tests.test_lane_nb import Message
from tests.test_lane_rs import ALICE, ERIN, KEEPER, TABLE


class VolleyTests(unittest.TestCase):
    def test_volleys_penalty_dice_then_difficulty_steps(self):
        from cocbot.combat import volley_hits, volleys
        # 47: volleys of 4; each a penalty die more, past two the difficulty steps up, past Extreme no roll
        got = [(v.bullets, v.bonus_penalty, v.difficulty) for v in volleys(22, 47)]
        self.assertEqual(got, [(4, 0, "regular"), (4, -1, "regular"), (4, -2, "regular"), (4, -2, "hard"),
                               (4, -2, "extreme"), (2, -2, None)])
        self.assertEqual([(v.bullets, v.difficulty) for v in volleys(3, 47)], [(3, "regular")])     # a burst
        self.assertEqual([v.bullets for v in volleys(10, 25)], [3, 3, 3, 1])                         # at least 3
        # a bonus die (point-blank) first; long range starts at Hard
        self.assertEqual([(v.bonus_penalty, v.difficulty) for v in volleys(12, 47, 1, "hard")],
                         [(1, "hard"), (0, "hard"), (-1, "hard")])
        # hits: half (at least 1); Extreme all and half impale; at Extreme difficulty the plain hit unless 01
        self.assertEqual(volley_hits(4, True, False, "regular", 23), (2, 0))
        self.assertEqual(volley_hits(3, True, False, "regular", 23), (1, 0))
        self.assertEqual(volley_hits(4, True, True, "hard", 4), (4, 2))
        self.assertEqual(volley_hits(4, True, True, "extreme", 4), (2, 0))
        self.assertEqual(volley_hits(4, True, True, "extreme", 1), (4, 2))
        self.assertEqual(volley_hits(4, False, False, "regular", 80), (0, 0))


class CombatTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            for skill, value in (("Brawl", 60), ("Handgun", 60), ("Submachine Gun", 47)):
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, value)
            s = SheetRestService(c)
            s.add_weapon(ALICE, self.ada_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")
            s.add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
            s.add_weapon(ALICE, self.ada_id, name=".38 revolver", skill="Handgun", damage="1D10")
            s.add_weapon(ALICE, self.ada_id, name="Tommy gun", skill="Submachine Gun", damage="1D10+2",
                         attacks="1 or burst", ammo="30", malfunction=96)

    def check(self, skill, *dice, **opts):
        play.feed(*dice)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill, **opts))
        return i

    def damage(self, roll_i, weapon, *dice, uid=ALICE):
        view = roll_i.response.calls[0][2]["view"]
        button = next(b for b in view.damage_buttons if weapon in b.label)
        play.feed(*dice)
        p = play.it(uid, TABLE, message=Message())
        self.arun(button.callback(p))
        return p

    def test_damage_and_its_extreme_rules(self):
        # 41 against Brawl 60: Regular. Knife 1D4 [3] + DB 1D4 [2] = 5
        roll = self.check("Brawl", 1, 4)
        self.assertIn("1D4 [3] + DB 1D4 [2] = **5**", play.text_of(self.damage(roll, "Kitchen", 3, 2).response.calls[0]))
        # 05: Extreme. Knife impales: 4 + DB 4 + another 1D4 [2] = 10; the club: 6 + DB 4 = 10, no extra roll
        roll = self.check("Brawl", 5, 0)
        knife = play.text_of(self.damage(roll, "Kitchen", 2).response.calls[0])
        self.assertIn("1D4 max 4 + DB 1D4 max 4 + 1D4 [2] = **10**", knife)
        self.assertIn("fighting back", knife)
        self.assertIn("1D6 max 6 + DB 1D4 max 4 = **10**", play.text_of(self.damage(roll, "Club").response.calls[0]))
        again = self.damage(roll, "Club", uid=ALICE)                       # once per roll and weapon
        self.assertIn("already rolled", play.text_of(again.response.calls[0]))
        refused = self.damage(roll, "Club", uid=ERIN)
        self.assertIn("Only the person who rolled", play.text_of(refused.response.calls[0]))
        # very long range: 05 meets Extreme but is not 01, so an ordinary 1D10 [6]
        roll = self.check("Handgun", 5, 0, range=play.choice("very_long"))
        shot = play.text_of(self.damage(roll, ".38", 6).response.calls[0])
        self.assertIn("1D10 [6] = **6**", shot)
        self.assertIn("impales only on a roll of 01", shot)

    def test_automatic_fire_armour_then_apply_hit_by_hit(self):
        from cocbot.campaigns.service import CampaignService
        # volleys of 4 at Submachine Gun 47: 23 (Hard: 2 hit, 1D10+2: 5+2, 6+2); 80 with a penalty die (miss);
        # 04 with two (Extreme: 4 hit, 2 impale: 10+2+[3], 10+2+[4], then 2+2, 9+2)
        i = self.check("Submachine Gun", 3, 2, 5, 6, 0, 7, 8, 4, 0, 0, 0, 3, 4, 2, 9, bullets=12)
        text = "\n".join(a[0] for _, a, _ in i.response.calls)
        for line in ("→ 2 hit", "→ none hit", "→ 4 hit, 2 impale", "1D10 max 10 + 2 + 1D10 [3] = **15**",
                     "Total: **61**", "Ammo 30 → 18"):
            self.assertIn(line, text)
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(view.armour_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.points, "1")
        modal.message = Message()
        self.arun(modal.on_submit(play.it(KEEPER, TABLE)))
        self.assertIn("**55** gets through", modal.message.edits[-1]["content"])      # 61 less 1 from each of 6
        press = play.it(KEEPER, TABLE)
        self.arun(view.apply_button.callback(press))
        chooser = press.response.calls[0][2]["view"]
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        with self.conn() as c:
            hits = [tuple(r) for r in c.execute(
                "SELECT old_value, new_value FROM campaign_events WHERE investigator_id=? AND kind='resource' "
                "AND field='hp' ORDER BY event_id", (self.erin_id,))]
            states = CampaignService(c).conditions(self.cid, self.erin_id)
        # 6, 7, 14 written one hit at a time (24 → 18 → 11 → 0); the 14 is half the maximum or more: Dying
        self.assertEqual(hits, [("24", "18"), ("18", "11"), ("11", "0")])
        self.assertIn("dying", {getattr(s, "state_key", None) for s in states})

    def test_a_long_automatic_post_keeps_every_line_after_armour(self):
        # 30 bullets at Submachine Gun 99, every die 1 (01: all hit): one message of under 2,000 characters, which
        # typed armour makes longer than one message holds; the rest goes out as a further message with the buttons
        from apps.discord_bot.combat_views import damage_text
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Submachine Gun", 99)
            c.execute("UPDATE investigator_weapons SET ammo='100' WHERE name='Tommy gun'")
            c.commit()
        i = self.check("Submachine Gun", *([1] * 900), bullets=30)
        self.assertEqual(len(i.response.calls) + len(i.followup.calls), 1)
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(view.armour_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.points, "1")
        modal.message = Message()
        typed = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(typed))
        shown = [modal.message.edits[-1]["content"]] + [a[0] for a, _ in typed.followup.calls]
        self.assertEqual(len(shown), 2)
        self.assertIs(typed.followup.calls[-1][1]["view"], view)
        self.assertIsNone(modal.message.edits[-1]["view"])
        self.assertEqual("\n".join(shown), damage_text(view._damage(), "en"))

    def test_a_replaced_roll_keeps_its_range(self):
        # very long range, a penalty die: 02 and 72, the 72 stands (a failure); Beady Eye removes the penalty die, so
        # the 02 stands (Extreme met, not 01): the damage-by-range weapon does its very long 1D3, an ordinary hit
        from cocbot.characters.sheet_rest import SheetRestService
        play.PulpDiscordTests.give(self, "beady_eye")
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Scatter", skill="Handgun", damage="2D6/1D6/1D3")
        roll = self.check("Handgun", 2, 0, 7, bonus_penalty=-1, range=play.choice("very_long"))
        press = play.it(ALICE, TABLE)
        self.arun(roll.response.calls[0][2]["view"].apply_buttons[0].callback(press))
        shot = play.text_of(self.damage(press, "Scatter", 2).response.calls[0])
        self.assertIn("1D3 [2] = **2**", shot)
        self.assertIn("impales only on a roll of 01", shot)

    def test_damage_rolled_ends_talents_and_luck_unless_unreadable(self):
        """Fix Z: Beady Eye replaced a roll whose damage was already rolled, so one attack dealt damage twice; and a
        formula the bot cannot read locked Luck though nothing was rolled."""
        from cocbot.characters.sheet_rest import SheetRestService
        from cocbot.rolls.service import RollService
        play.PulpDiscordTests.give(self, "beady_eye")
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Odd pistol", skill="Handgun", damage="special")
        roll = self.check("Handgun", 1, 4, 2, bonus_penalty=-1)        # 41 and 21: the 41 stands
        view = roll.response.calls[0][2]["view"]
        self.damage(roll, "Odd")
        with self.conn() as c:
            self.assertIsNone(RollService(c).luck_status(ALICE, view.roll_id).reason)
        self.damage(roll, ".38", 5)
        press = play.it(ALICE, TABLE)
        self.arun(view.apply_buttons[0].callback(press))
        self.assertIn("damage was already rolled for this attack", play.text_of(press.response.calls[0]))
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM rolls").fetchone()[0], 1)

    def test_a_semi_automatic_weapon_refuses_bullets(self):
        from cocbot.characters.sheet_rest import SheetRestService, load_weapons
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Glock", skill="Handgun", damage="1D10",
                                           attacks="1 (3) semi-automatic", ammo="15")
        i = self.check("Handgun", 1, 3, 3, bullets=3)
        self.assertIn("does not fire bursts", play.text_of(i.response.calls[0]))
        with self.conn() as c:
            self.assertEqual(next(w.ammo for w in load_weapons(c, self.ada_id) if w.name == "Glock"), "15")


if __name__ == "__main__":
    unittest.main()
