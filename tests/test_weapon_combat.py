"""Weapon damage, armour, range and automatic fire (cocbot.combat, cocbot.combat_damage, cocbot.combat_apply,
cocbot.combat_sets and the checks, damage posts and Apply menus in apps/discord_bot/play/combat/).

Expected values are worked out by hand from the dice fed in and the Keeper Rulebook (pp. 103-116, docs/ROLLS.md
"Combat"): Ada (Pulp, STR 60 + SIZ 65 = 125: damage bonus +1D4) and Erin (Pulp, 24 hit points) in Masks.
"""
from tests.fakes import press_offer, submit_offer
import unittest

from tests import test_keeper_adjust as rs
from types import SimpleNamespace

from tests import test_pulp_discord_play as play
from tests.fakes import set_input, on_private_button
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE


class VolleyTests(unittest.TestCase):
    def test_volleys_penalty_dice_then_difficulty_steps(self):
        from cocbot.combat_fire import volley_hits, volleys
        # 47: volleys of 4; each a penalty die more, past two the difficulty steps up: Hard, Extreme, Critical (
        # Keeper Rulebook p. 116), then no roll
        got = [(v.bullets, v.bonus_penalty, v.difficulty) for v in volleys(26, 47)]
        self.assertEqual(got, [(4, 0, "regular"), (4, -1, "regular"), (4, -2, "regular"), (4, -2, "hard"),
                               (4, -2, "extreme"), (3, -2, "critical"), (3, -2, None)])     # 3 at least
        self.assertEqual([(v.bullets, v.difficulty) for v in volleys(2, 47, burst=True)], [(2, "regular")])  # a burst
        self.assertEqual([v.bullets for v in volleys(10, 47)], [4, 3, 3])     # no volley under 3
        with self.assertRaises(ValueError):
            volleys(10, 25)                                                    # 3, 3, 3 and 1: no such split
        # a bonus die (point-blank) first; long range starts at Hard
        self.assertEqual([(v.bonus_penalty, v.difficulty) for v in volleys(12, 47, 1, "hard")],
                         [(1, "hard"), (0, "hard"), (-1, "hard")])
        # the fourth volley's three penalty dice less a run's bonus die: two, at Regular
        from cocbot.combat_fire import volley_dice
        self.assertEqual(volley_dice(3, 1), (-2, "regular"))
        # hits: half (at least 1); Extreme all and half impale; at Extreme difficulty the plain hit, 01 too (p. 116)
        self.assertEqual(volley_hits(4, True, False, "regular", 23), (2, 0))
        self.assertEqual(volley_hits(3, True, False, "regular", 23), (1, 0))
        self.assertEqual(volley_hits(4, True, True, "hard", 4), (4, 2))
        self.assertEqual(volley_hits(4, True, True, "extreme", 4), (2, 0))
        self.assertEqual(volley_hits(4, True, True, "extreme", 1), (2, 0))
        self.assertEqual(volley_hits(4, False, False, "regular", 80), (0, 0))


class CombatTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            for skill, value in (("Brawl", 60), ("Handgun", 60), ("Submachine Gun", 47)):
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, value)
            s = SheetRestService(c)
            s.add_weapon(ALICE, self.ada_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")
            s.add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
            s.add_weapon(ALICE, self.ada_id, name=".38 revolver", skill="Handgun", damage="1D10")
            s.add_weapon(ALICE, self.ada_id, name="Tommy gun", skill="Submachine Gun", damage="1D10+2",
                         attacks="1 or full auto", ammo="30", malfunction=96)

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

    def test_trigger_reminder_needs_insanity_and_fighting_exempts_only_phobias(self):
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        for condition in ("Phobia: heights", "Mania: cards", "恐懼症：黑暗", "躁狂症：写字"):
            svc.add_condition(KEEPER, self.cid, self.ada_id, condition)
        self.assertNotIn("heights", play.text_of(self.check("Climb", 0, 2).response.calls[0]))
        self.kadjust(san="-9")
        self.assertIn("heights", play.text_of(self.check("Climb", 0, 2).response.calls[0]))
        self.assertNotIn("heights", play.text_of(self.check("Dodge", 0, 2).response.calls[0]))
        i = self.check("Submachine Gun", 9, 8, 9, 8, 8, bullets=8, weapon="Tommy gun")
        text = play.text_of(i.response.calls[0])
        self.assertNotIn("heights", text)
        self.assertEqual(text.count("cards"), 1)
        self.assertNotIn("黑暗", text)
        self.assertIn("写字", text)
        self.assertNotIn("cards", play.text_of(self.check("Luck", 9, 8).response.calls[0]))

    def test_damage_and_its_extreme_rules(self):
        # 41 against Brawl 60: Regular. Knife 1D4 [3] + DB 1D4 [2] = 5
        roll = self.check("Brawl", 1, 4, weapon="Kitchen knife")
        self.assertIn("1D4 [3] + DB 1D4 [2] = **5**", play.text_of(self.damage(roll, "Kitchen", 3, 2).response.calls[0]))
        # 05: Extreme. Knife impales: 4 + DB 4 + another 1D4 [2] = 10
        roll = self.check("Brawl", 5, 0, weapon="Kitchen knife")
        knife = play.text_of(self.damage(roll, "Kitchen", 2).response.calls[0])
        self.assertIn("1D4 max 4 + DB 1D4 max 4 + 1D4 [2] = **10**", knife)
        self.assertIn("fighting back", knife)
        again = self.damage(roll, "Kitchen", uid=ALICE)                    # once per roll
        self.assertIn("already rolled", play.text_of(again.response.calls[0]))
        roll = self.check("Brawl", 5, 0, weapon="Club")              # the club: 6 + DB 4 = 10, no extra roll
        self.assertIn("1D6 max 6 + DB 1D4 max 4 = **10**", play.text_of(self.damage(roll, "Club").response.calls[0]))
        refused = self.damage(roll, "Club", uid=ERIN)
        self.assertIn("Only the person who rolled", play.text_of(refused.response.calls[0]))
        # very long range: 05 meets Extreme but is not 01, so an ordinary 1D10 [6]
        roll = self.check("Handgun", 5, 0, weapon=".38 revolver", range=play.choice("very_long"))
        shot = play.text_of(self.damage(roll, ".38", 6).response.calls[0])
        self.assertIn("1D10 [6] = **6**", shot)
        self.assertIn("impales only on a roll of 01", shot)

    def test_automatic_fire_armour_then_apply_hit_by_hit(self):
        from cocbot.campaigns.service import CampaignService
        # volleys of 4 at Submachine Gun 47: 23 (Hard: 2 hit, 1D10+2: 5+2, 6+2); 80 with a penalty die (miss);
        # 04 with two (Extreme: 4 hit, 2 impale: 10+2+[3]+2, 10+2+[4]+2 (the extra roll is the weapon's whole
        # damage, its +2 too: Keeper Rulebook p. 118), then 2+2, 9+2)
        i = self.check("Submachine Gun", 3, 2, 5, 6, 0, 7, 8, 4, 0, 0, 0, 3, 4, 2, 9, bullets=12, weapon="Tommy gun")
        text = "\n".join(a[0] for _, a, _ in i.response.calls)
        for line in ("→ 2 hit", "→ none hit", "→ 4 hit, 2 impale", "1D10 max 10 + 2 + 1D10 [3] + 2 = **17**",
                     "Total: **65**", "Ammo 30 → 18"):
            self.assertIn(line, text)
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.armour_button, press))
        modal = press.response.calls[0][1][0]
        view.message = Message()
        self.arun(submit_offer(modal, play.it(KEEPER, TABLE), points="1"))
        self.assertIn("**59** gets through", view.message.edits[-1]["content"])      # 65 less 1 from each of 6
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.apply_button, press))
        chooser = press.response.calls[0][2]["view"]
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        with self.conn() as c:
            hits = [tuple(r) for r in c.execute(
                "SELECT old_value, new_value FROM campaign_events WHERE investigator_id=? AND kind='resource' "
                "AND field='hp' ORDER BY event_id", (self.erin_id,))]
            states = CampaignService(c).conditions(self.cid, self.erin_id)
        # 6, 7, 16 written one hit at a time (24 → 18 → 11 → 0); the 16 is half the maximum or more: Dying
        self.assertEqual(hits, [("24", "18"), ("18", "11"), ("11", "0")])
        self.assertIn("dying", {getattr(s, "state_key", None) for s in states})

    def test_a_long_automatic_post_keeps_every_line_after_armour(self):
        # 30 bullets at Submachine Gun 99, every die 1 (01: all hit): one message of under 2,000 characters, which
        # typed armour makes longer than one message holds; the rest goes out as a further message with the buttons
        from apps.discord_bot.play.combat.damage_text import damage_text
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Submachine Gun", 99)
            c.execute("UPDATE investigator_weapons SET ammo='100' WHERE name='Tommy gun'")
            c.commit()
        i = self.check("Submachine Gun", *([1] * 900), bullets=30, weapon="Tommy gun")
        self.assertEqual(len(i.response.calls) + len(i.followup.calls), 1)
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.armour_button, press))
        modal = press.response.calls[0][1][0]
        original = view.message = Message()
        typed = play.it(KEEPER, TABLE)
        self.arun(submit_offer(modal, typed, points="1"))
        shown = [original.edits[-1]["content"]] + [a[0] for a, _ in typed.followup.calls]
        self.assertEqual(len(shown), 2)
        self.assertIs(typed.followup.calls[-1][1]["view"], view)
        self.assertIsNone(original.edits[-1]["view"])
        from apps.discord_bot.play.combat.combat_views import luck_on       # the Luck line only with its button
        self.assertEqual("\n".join(shown), "**Ada** · Tommy gun Ammo 100 → 70\n" +
                         damage_text(view._damage(), "en", luck=luck_on(view)))

    def test_beady_eye_cancels_the_third_penalty_before_the_limit(self):
        play.PulpDiscordTests.give(self, "beady_eye")
        roll = self.check("Handgun", 1, 2, 3, 9, bonus_penalty=-2, dual=True, weapon=".38 revolver")
        for _ in range(2):
            button = roll.response.calls[0][2]["view"].apply_buttons[0]
            roll = play.it(ALICE, TABLE)
            self.arun(button.callback(roll))
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"), [(91,), (91,), (31,)])

    def test_a_replaced_roll_keeps_its_range(self):
        # very long range, a penalty die: 02 and 72, the 72 stands (a failure); Beady Eye removes the penalty die, so
        # the 02 stands (Extreme met, not 01): the damage-by-range weapon does its very long 1D3, an ordinary hit
        from cocbot.characters.sheet_edit import SheetRestService
        play.PulpDiscordTests.give(self, "beady_eye")
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Scatter", skill="Handgun", damage="2D6/1D6/1D3")
        roll = self.check("Handgun", 2, 0, 7, bonus_penalty=-1, weapon="Scatter", range=play.choice("very_long"))
        press = play.it(ALICE, TABLE)
        self.arun(roll.response.calls[0][2]["view"].apply_buttons[0].callback(press))
        shot = play.text_of(self.damage(press, "Scatter", 2).response.calls[0])
        self.assertIn("1D3 [2] = **2**", shot)
        self.assertIn("impales only on a roll of 01", shot)

    def test_damage_rolled_ends_talents_and_luck_unless_unreadable(self):
        """Beady Eye replaced a roll whose damage was already rolled, so one attack dealt damage twice; and a
        formula the bot cannot read locked Luck though nothing was rolled."""
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.rolls.service import RollService
        play.PulpDiscordTests.give(self, "beady_eye")
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Odd pistol", skill="Handgun", damage="special")
        roll = self.check("Handgun", 1, 4, 2, bonus_penalty=-1, weapon="Odd pistol")        # 41 and 21: the 41 stands
        view = roll.response.calls[0][2]["view"]
        self.damage(roll, "Odd")
        with self.conn() as c:
            self.assertIsNone(RollService(c).luck_status(ALICE, view.roll_id).reason)
        roll = self.check("Handgun", 1, 4, 2, bonus_penalty=-1, weapon=".38 revolver")        # one weapon per attack, so a new one
        view = roll.response.calls[0][2]["view"]
        self.damage(roll, ".38", 5)
        press = play.it(ALICE, TABLE)
        self.arun(view.apply_buttons[0].callback(press))
        self.assertIn("damage was already rolled for this attack", play.text_of(press.response.calls[0]))
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM rolls").fetchone()[0], 2)

    def test_a_thrown_dud_redraws_with_its_ammunition_under_its_malfunction(self):
        """A thrown weapon's malfunction still spends the item. Drawn again later (a redraw in the same channel), the
        card keeps the malfunction lines first and the carried ammunition line under them, as the first post had it."""
        from apps.discord_bot.play.rolls.check_post import roll_embed
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.rolls.service import RollService
        from engine.storage.requests import request
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Throw", 50)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Fusethrow", skill="Throw", damage="1D6",
                                           weapon_range="10", attacks="1", ammo="3", malfunction=90)
        self.check("Throw", 1, 9, weapon="Fusethrow")                           # 91: the dud is thrown and spent
        with self.conn() as c:
            roll = RollService(c)._get(1)
        for lang in ("en", "zh", "both"):
            with request(ALICE, TABLE, None):
                lines = roll_embed(self.db, roll, "Ada", lang).description.split("\n")
            ammo = next(n for n, line in enumerate(lines) if "3 → 2" in line)
            self.assertIn("🗡️", lines[ammo - 1], lang)                        # under the malfunction's lines
            self.assertTrue(lines[ammo + 1].startswith("## 🎲"), lang)        # and over the roll

    def test_a_malfunction_and_a_round_on_a_single_shot(self):
        """A revolver that jams at 96 hit on 96 and Luck could buy it; a single shot used no ammunition.
        A shot took its round only when its damage was rolled, and an empty gun still fired; now the
        round comes off at the roll, hit or miss (a jam fires none), and at 0 the shot is refused with Reload."""
        from cocbot.rolls.service import RollService
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET malfunction=96, ammo='1' WHERE name='.38 revolver'")
            c.commit()
        roll = self.check("Handgun", 6, 9, weapon=".38 revolver")                  # 96 on 60, the skill's one weapon: no Luck, tick, damage
        self.assertIn(".38 revolver malfunction (96 ≥ 96)", play.text_of(roll.response.calls[0]))
        jam = roll.response.calls[0][2]["view"]       # only the Pulp 10 Luck (Pulp Cthulhu p. 61)
        self.assertEqual(jam.children, [jam.fumble_button])
        with self.conn() as c:
            self.assertEqual(RollService(c).luck_status(ALICE, 1).reason, "sw_c_luck_malf")
        roll = self.check("Handgun", 1, 4, weapon=".38 revolver")      # 41: the jam fired nothing; this takes the round
        self.assertIn(".38 revolver Ammo 1 → 0", play.text_of(roll.response.calls[0]))
        self.assertNotIn("Ammo", play.text_of(self.damage(roll, ".38", 5).response.calls[0]))   # nothing more
        refused = self.check("Handgun", 1, 4, weapon=".38 revolver")
        self.assertIn("is empty (0 rounds on the sheet): nothing was rolled", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(2,)])
        press = play.it(ALICE, TABLE, message=Message())                # no magazine size yet: asked once
        self.arun(refused.response.calls[0][2]["view"].reload_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.size, "6")
        done = play.it(ALICE, TABLE, message=Message())
        self.arun(modal.on_submit(done))
        full = next(b for b in done.response.calls[0][2]["view"].children if b.label.startswith("Full"))
        self.arun(full.callback(play.it(ALICE, TABLE, message=Message())))
        roll = self.check("Handgun", 8, 8, weapon=".38 revolver")      # 88: a miss takes its round too
        self.assertIn(".38 revolver Ammo 6 → 5", play.text_of(roll.response.calls[0]))

    def test_impale_and_damage_bonus_follow_the_weapon(self):
        """Shotgun shot impaled, a crossbow added half the damage bonus, a whip's written half DB was ignored
        (Keeper Rulebook pp. 401-406). Ada's damage bonus is 1D4."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Rifle/Shotgun", 60)
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Bow", 60)
            s = SheetRestService(c)
            s.add_weapon(ALICE, self.ada_id, name="12-gauge shotgun", skill="Rifle/Shotgun", damage="4D6/2D6/1D6")
            s.add_weapon(ALICE, self.ada_id, name="Crossbow", skill="Bow", damage="1D8+2")
            s.add_weapon(ALICE, self.ada_id, name="Bullwhip", skill="Brawl", damage="1D3+½DB")
        shot = play.text_of(self.damage(self.check("Rifle/Shotgun", 3, 0, weapon="12-gauge shotgun"), "12-gauge").response.calls[0])
        self.assertIn("4D6 max 24 = **24**", shot)
        self.assertIn("impales: no (shotgun, from its name)", shot)
        bolt = play.text_of(self.damage(self.check("Bow", 5, 0, weapon="Crossbow"), "Crossbow", 3).response.calls[0])
        self.assertIn("1D8 max 8 + 2 + 1D8 [3] + 2 = **15**", bolt)
        self.assertIn("damage bonus: none (crossbow, from its name)", bolt)
        whip = play.text_of(self.damage(self.check("Brawl", 5, 0, weapon="Bullwhip"), "Bullwhip").response.calls[0])
        self.assertIn("1D3 max 3 + DB 1D2 max 2 = **5**", whip)

    def test_absorbed_shot_can_be_reassigned_after_a_later_wound(self):
        from cocbot.combat_apply import apply_damage
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.sheet_edit import SheetRestService
        shot = self.check("Handgun", 1, 3, weapon=".38 revolver")
        post = self.damage(shot, "revolver", 3).response.calls[0][2]["view"]
        SheetRestService(self.reader).set_armour(ALICE, self.ada_id, 5)
        apply_damage(self.reader, KEEPER, post.damage_id, self.ada_id)
        svc = CampaignService(self.reader)
        receipt = svc.history(KEEPER, self.cid, self.ada_id)[0]
        self.assertIn("Roll #1", receipt.reason)
        self.adjust(hp="-2")
        svc.revert(KEEPER, self.cid, receipt.id)
        apply_damage(self.reader, KEEPER, post.damage_id, self.erin_id)
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (22, 21))

    def test_armour_entered_while_the_con_question_is_open(self):
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        shot = self.check("Handgun", 1, 3, weapon=".38 revolver")
        view = self.damage(shot, "revolver", 9).response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.apply_button, press))
        menu = press.response.calls[0][2]["view"].select
        menu._values = [str(self.ada_id)]
        pick = play.it(KEEPER, TABLE)
        self.arun(menu.callback(pick))
        armour = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.armour_button, armour))
        modal = armour.response.calls[0][1][0]
        self.arun(submit_offer(modal, play.it(KEEPER, TABLE), points="1"))
        self.arun(pick.followup.calls[-1][1]["view"].take.callback(play.it(ALICE, TABLE)))
        self.assertEqual(self.values()[0], 16)

    def test_a_paid_tough_guy_comes_off_the_attack_once(self):
        """The Keeper's Apply did not see a paid Tough Guy, so the hit went in whole (Pulp Cthulhu p. 24).
        Paid on the damage post after the Apply, the hit is taken again with 5 off."""
        from cocbot.pulp.service import PulpService
        from tests.test_keeper_adjust import GUILD
        play.PulpDiscordTests.give(self, "tough_guy")

        def erin_hits(pay=False):
            play.feed(1, 2)                                 # 21 on Erin's Brawl (base 25): a Regular success
            i = play.it(ERIN, TABLE)
            self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", weapon="unarmed"))
            post = self.damage(i, "Unarmed", 3, 2, uid=ERIN)            # 1D3 [3] + DB 1D4 [2] = 5
            if pay:                                         # Ada pays once the blow is coming
                with self.conn() as c:
                    PulpService(c).talent_spend(ALICE, "tough_guy", guild_id=GUILD, channel_id=TABLE, request_id="tg")
            press = play.it(KEEPER, TABLE)
            self.arun(press_offer(post.response.calls[0][2]["view"].apply_button, press))
            chooser = press.response.calls[0][2]["view"]
            last = chooser.select.options[-1]
            self.assertEqual((last.value, last.description), (str(self.erin_id), "Attacker"))
            chooser.select._values = [str(self.ada_id)]
            self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
            return post.response.calls[0][2]["view"]
        view = erin_hits()                                  # 24 -> 19; then Tough Guy on its post: back to 24
        asked = play.it(ALICE, TABLE, message=Message())
        self.arun(next(b for b in view.children if b.label == "Tough Guy (10 Luck) · Target with talent").callback(asked))
        self.arun(asked.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        self.assertEqual(self.q("SELECT hp_current FROM investigators WHERE investigator_id=?", self.ada_id), [(24,)])
        erin_hits(pay=True)                                 # 5 less the paid 5: nothing written
        erin_hits()                                         # the spend is used: the next hit goes in whole
        with self.conn() as c:
            hits = [tuple(r) for r in c.execute(
                "SELECT old_value, new_value FROM campaign_events WHERE investigator_id=? AND kind='resource' "
                "AND field='hp' ORDER BY event_id", (self.ada_id,))]
        self.assertEqual(hits, [("24", "19"), ("24", "19")])

    def test_automatic_fire_shares_rounds_and_keeps_each_targets_hits_together(self):
        from cocbot.characters.service import InvestigatorService
        InvestigatorService(self.reader).set_skill(ALICE, self.ada_id, "Submachine Gun", 60)
        # K116-117. Three 44s hit twice each. Only the middle pair (3 and 4 damage) goes to Erin.
        shot = self.check("Submachine Gun", 4, 4, 5, 5, 4, 4, 4, 1, 2, 4, 4, 4, 4, 6, 6,
                          weapon="Tommy gun", bullets=12, targets=3, yards=6)
        self.assertIn("Ammo 30 → 12", play.text_of(shot.response.calls[0]))
        self.assertEqual(self.q("SELECT bonus_penalty FROM rolls ORDER BY roll_id"), [(0,), (-1,), (-2,)])
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(shot.response.calls[0][2]["view"].apply_button, press))
        for value in (self.erin_id, 2):
            select = press.response.calls[0][2]["view"].select
            select._values = [str(value)]
            press = play.it(KEEPER, TABLE)
            self.arun(select.callback(press))
        self.assertEqual(self.q("SELECT investigator_id, new_value FROM campaign_events WHERE field='hp' ORDER BY event_id"),
                         [(self.erin_id, "21"), (self.erin_id, "17")])

    def test_a_semi_automatic_weapon_refuses_bullets(self):
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.characters.sheet_values import load_weapons
        with self.conn() as c:
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Glock", skill="Handgun", damage="1D10",
                                           attacks="1 (3) semi-automatic", ammo="15")
        i = self.check("Handgun", 1, 3, 3, bullets=3, weapon="Glock")
        self.assertIn("does not fire bursts", play.text_of(i.response.calls[0]))
        with self.conn() as c:
            self.assertEqual(next(w.ammo for w in load_weapons(c, self.ada_id) if w.name == "Glock"), "15")



    def test_modern_assault_rifle_uses_the_switch_at_roll_and_add(self):
        from cocbot.characters.sheet_values import load_weapons
        self.keeper_cmd("rules", play.it(KEEPER, TABLE), modern=True)
        attack = self.check("Rifle/Shotgun", *([1] * 12), weapon="AK-47", bullets=3)
        self.assertEqual(self.q("SELECT subject_key FROM rolls"), [("submachine_gun",)])
        add = attack.followup.calls[-1][1]["view"].yes_button
        self.keeper_cmd("rules", play.it(KEEPER, TABLE), modern=False)
        self.arun(add.callback(play.it(ALICE, TABLE)))
        self.assertFalse(any("AK-47" in w.name for w in load_weapons(self.reader, self.ada_id)))
        refused = self.check("Rifle/Shotgun", 1, 1, weapon="M16")
        self.assertIn("not a modern game", play.text_of(refused.response.calls[0]))

    def test_a_disposable_law_does_not_assume_a_reload(self):
        from cocbot import weapon_list as WL
        from cocbot.characters.sheet_edit import SheetRestService
        self.keeper_cmd("rules", play.it(KEEPER, TABLE), modern=True)
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, **WL.sheet_fields(WL.get("law"), "pulp", "zh"))
        self.check("Heavy Weapons", 1, 1, weapon="list:law")
        again = self.check("Heavy Weapons", 1, 1, weapon="list:law")
        self.assertIn("empty", play.text_of(again.response.calls[0]))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(11,)])

    def test_period_heavy_weapons_can_roll_damage_from_the_list(self):
        for skill, name, dice in (("Artillery", "75 mm Field Gun", 10), ("Demolitions", "Anti-Personnel Mine", 4)):
            roll = self.check(skill, 1, 0, weapon=name)
            hit = self.damage(roll, name.split()[-1], *([2] * dice))
            self.assertIn(f"{dice}D10", play.text_of(hit.response.calls[0]))

    def test_minigun_build_reminder_on_card_and_automatic_fire(self):
        from cocbot.ui.weapon_card import card_text
        from cocbot import weapon_list as WL
        self.keeper_cmd("rules", play.it(KEEPER, TABLE), modern=True)
        self.assertIn("Build 2", card_text(self.reader, WL.get("minigun"), "pulp", "en"))
        roll = self.check("Machine Gun", 1, 1, weapon="Minigun", bullets=3)
        self.assertIn("Build 2", play.text_of(roll.response.calls[0]))

    def test_impale_marks_follow_the_investigators_book(self):
        from cocbot import weapon_list as WL
        from cocbot.characters.sheet_edit import SheetRestService
        add = SheetRestService(self.reader).add_weapon
        sword = WL.get("sword_heavy")
        hero = add(ALICE, self.ada_id, **WL.sheet_fields(sword, "pulp", "en"))
        standard = add(rs.BOB, self.bob_id, **WL.sheet_fields(sword, "coc7e", "en"))
        self.assertEqual((hero.impales, standard.impales), (1, 0))
        # K 405 and I 254 mark the category. P 261 marks only the pipe bomb.
        from cocbot.combat_pick import from_list
        grenade = WL.get("grenade")
        self.assertEqual(from_list(grenade, "coc7e", "en").impales, 1)
        self.assertEqual(from_list(grenade, "pulp", "en").impales, 0)
        self.assertEqual(from_list(WL.get("law"), "coc7e", "en").impales, 1)

    def picked(self, callback):
        """Press a picker control as Alice: the screen it answers with, as (text, view)."""
        from types import SimpleNamespace
        press = play.it(ALICE, TABLE)
        press.client = SimpleNamespace(db_path=self.db)
        self.arun(callback(press))
        kind, args, kw = press.response.calls[-1]
        return (args[0] if args else kw.get("content")) or play.text_of((kind, args, kw)), kw["view"]

    @staticmethod
    def choosing(view, value):
        select = next(item for item in view.children if value in [o.value for o in getattr(item, "options", ())])
        select._values = [value]
        return select.callback

    def test_a_weapon_from_the_list_fills_every_field(self):
        """Weapons were typed by hand; the list writes the book's values (Pulp Cthulhu p. 258: .38 automatic
        1D10, 15 yards, 1 (3), 6, 99, impales; p. 256: a crossbow adds no damage bonus, kept when renamed)."""
        from engine.discord import sheets
        from types import SimpleNamespace
        from cocbot import weapon_list as WL
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService, WEAPON_NAME_MAX
        from cocbot.characters.sheet_values import load_weapons
        for entry in WL.weapons():
            for lang in ("en", "zh"):
                self.assertLessEqual(len(entry[lang]), WEAPON_NAME_MAX, entry["id"])
        self.assertTrue(WL.named(WL.get("g12_sawed_slug"), "12-gauge sawed-off with slugs (2 barrels)"))
        self.assertEqual((WL.get("flare_gun")["range"], WL.get("m79")["range"]), ("10 yards", "20 yards"))
        it = play.it(ALICE, TABLE)
        it.client = SimpleNamespace(db_path=self.db)
        _, view = sheets._draw(it, self.ada_id, "rows", place=sheets.Place("story", "weapons"))
        # the weapons page opens the shared picker: a kind, a weapon, its card, Add to sheet
        text, lv = self.picked(next(b for b in view.children if getattr(b, "label", "") == "Pick from list").callback)
        text, lv = self.picked(self.choosing(lv, "c:handgun"))
        text, card = self.picked(self.choosing(lv, "e:auto_38"))
        # the card gives the viewer's book's price (a .45 revolver: $35 in Pulp Cthulhu p. 258, $30 in
        # the Keeper Rulebook p. 402; a chainsaw has no 1920s price, K p. 401)
        from cocbot.ui.weapon_card import card_text
        # K p. 404 and P p. 260 give the same alternative but different starting magazines.
        self.assertIn("47/97", card_text(self.reader, WL.get("lewis_1"), "coc7e", "en"))
        self.assertIn("27/97", card_text(self.reader, WL.get("lewis_1"), "pulp", "en"))
        self.assertIn("**$30** (1930s price, Pulp Cthulhu p. 258", text)
        with self.conn() as c:
            self.assertIn("**$35** (1930s price", card_text(c, WL.get("revolver_45"), "pulp", "en"))
            self.assertIn("**$30** (1920s price, Keeper Rulebook p. 402", card_text(c, WL.get("revolver_45"), "coc7e", "en"))
            self.assertIn("Price: — (Keeper Rulebook p. 401 gives no 1920s price", card_text(c, WL.get("chainsaw"), "coc7e", "en"))
        text, page = self.picked(next(b for b in card.children if b.label == "Add to sheet").callback)
        self.assertIn("is on the sheet with every field from the list", text)
        with self.conn() as c:
            w = load_weapons(c, self.ada_id)[-1]
            self.assertEqual((w.name, w.skill_key, w.damage, w.range, w.attacks, w.ammo, w.malfunction, w.impales),
                             (".38 automatic", "handgun", "1D10", "15 yards", "1 (3)", "6", 99, 1))
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Bow", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, **dict(WL.sheet_fields(WL.get("crossbow"), "pulp", "en"),
                                                                       name="Old arbalest"))
        bolt = play.text_of(self.damage(self.check("Bow", 1, 4, weapon="Old arbalest"), "arbalest", 3).response.calls[0])
        self.assertIn("1D8 [3] + 2 = **5**", bolt)
        self.assertIn("damage bonus: none (the weapon's own setting, from the weapons list)", bolt)

    def test_several_handgun_shots_in_one_post(self):
        """(Keeper Rulebook p. 113): three shots of a 1 (3) revolver, each with one penalty die, each hit its
        own damage, the rounds off the sheet; four are refused."""
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 (3)', ammo='6' WHERE name='.38 revolver'")
            c.commit()
        # shot 1: 1 then tens 2, 0: 21 (the penalty die keeps the higher), Hard; its 1D10 [5]; shot 2: 05 or 35: 35,
        # Regular; its 1D10 [7]; shot 3: 90 or 90, a miss
        i = self.check("Handgun", 1, 2, 0, 5, 5, 0, 3, 7, 0, 9, 9, shots=3, weapon=".38 revolver")
        text = "\n".join(a[0] for _, a, _ in i.response.calls)
        for line in ("3 shots in one round (Handgun 60; each with one penalty die", "• Shot 1: #1 [21, 01] **21** Hard",
                     "• Shot 2: #2 [05, 35] **35** Regular success → hit", "• Shot 3: #3 [90, 90] **90** Failure → miss",
                     "Shot 1: 1D10 [5] = **5**", "Shot 2: 1D10 [7] = **7**", "Total: **12**", "Ammo 6 → 3"):
            self.assertIn(line, text)
        # Luck on shot 3 (90 bought to 60 for 30): its damage rolled then (1D10 [4]), the others kept
        post = Message()
        press = play.it(ALICE, TABLE, message=post)
        self.arun(i.response.calls[0][2]["view"].set_luck_button.callback(press))
        chooser = press.response.calls[0][2]["view"]                 # all three can take Luck: which one
        chooser.select._values = ["1"]                               # opened on a hit, cancelled:
        opened = play.it(ALICE, TABLE)                               # no Roll damage of its own (it dealt two)
        self.arun(chooser.select.callback(opened))
        button = opened.response.calls[0][2]["view"].cancel_button
        cancel = on_private_button(play.it(ALICE, TABLE), button)
        self.arun(button.callback(cancel))
        self.assertIsNone(cancel.response.calls[0][2]["view"])
        chooser.select._values = ["3"]
        picked = play.it(ALICE, TABLE)
        self.arun(chooser.select.callback(picked))
        play.feed(4)
        self.arun(picked.response.calls[0][2]["view"].option_buttons[0].callback(play.it(ALICE, TABLE)))
        text = post.edits[-1]["content"]
        for line in ("• Shot 3: #3 [90, 90] **90 → 60 🍀30** Regular success → hit", "Shot 1: 1D10 [5] = **5**", "Shot 3: 1D10 [4] = **4**",
                     "Total: **16**"):
            self.assertIn(line, text)
        refused = self.check("Handgun", shots=4, weapon=".38 revolver")
        self.assertIn("fires at most 3 in a round", play.text_of(refused.response.calls[0]))

    def test_a_shotguns_two_shots_at_one_target_or_two(self):
        """(Keeper Rulebook p. 405, Pulp Cthulhu p. 261): both shots of a semi-automatic
        shotgun took a penalty die; now the roller says one target (none) or two (the second shot only). The list
        weapon brings its magazine's size; the rounds come off once."""
        from cocbot import weapon_list as WL
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.characters.sheet_values import load_weapons
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Rifle/Shotgun", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, **WL.sheet_fields(WL.get("g12_semi"), "pulp", "en"))
            w = load_weapons(c, self.ada_id)[-1]
        self.assertEqual((w.attacks, w.ammo, w.ammo_capacity), ("2", "5", 5))

        def two_shots(button, *dice):
            asked = self.check("Rifle/Shotgun", shots=2, weapon=w.name)
            self.assertIn("at one target, or at two?", play.text_of(asked.response.calls[0]))
            play.feed(*dice)
            press = play.it(ALICE, TABLE, message=Message())
            self.arun(getattr(asked.response.calls[0][2]["view"], button).callback(press))
            return "\n".join(a[0] for a, _ in press.followup.calls)
        # two targets: shot 1 23 with no penalty die, 4D6 [1,1,1,1]; shot 2 15 or 25 with one: 25, 4D6 [2,2,2,2]
        text = two_shots("two_button", 3, 2, 1, 1, 1, 1, 5, 1, 2, 2, 2, 2, 2)
        for line in ("the second shot with one penalty die", "• Shot 1: #1 **23**", "• Shot 2: #2 [15, 25] **25**",
                     "Total: **12**", "Ammo 5 → 3"):
            self.assertIn(line, text)
        text = two_shots("same_button", 3, 2, 1, 1, 1, 1, 5, 1, 2, 2, 2, 2)      # one target: neither takes one
        for line in ("both at one target: no penalty die", "• Shot 2: #4 **15**", "Ammo 3 → 1"):
            self.assertIn(line, text)

    def test_apply_checks_each_hit_at_the_press(self):
        """A Keeper and an assistant each opened Apply on one two-hit post; the Keeper gave both hits
        to Erin, then the assistant's earlier chooser dealt hit 1 again, to Ada: three hits from two shots."""
        from tests.test_keeper_adjust import CAROL
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 (3)', ammo='6' WHERE name='.38 revolver'")
            c.commit()
        view = self.check("Handgun", 1, 2, 0, 5, 5, 0, 3, 7, shots=2, weapon=".38 revolver").response.calls[0][2]["view"]   # hits of 5 and 7

        def hits_for(uid, iid):
            press = play.it(uid, TABLE)
            self.arun(press_offer(view.apply_button, press))
            chooser = press.response.calls[0][2]["view"]
            chooser.select._values = [str(iid)]
            picked = play.it(uid, TABLE)
            self.arun(chooser.select.callback(picked))
            return picked.response.calls[0][2]["view"]
        late, keeper = hits_for(CAROL, self.ada_id), hits_for(KEEPER, self.erin_id)
        keeper.select._values = ["1", "2"]
        self.arun(keeper.select.callback(play.it(KEEPER, TABLE)))
        late.select._values = ["1"]
        refused = play.it(CAROL, TABLE)
        self.arun(late.select.callback(refused))
        self.assertIn("Press **Apply to…** again", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT investigator_id, old_value, new_value FROM campaign_events WHERE kind='resource' "
                                "AND field='hp' ORDER BY event_id"), [(self.erin_id, "24", "19"), (self.erin_id, "19", "12")])

    def test_luck_on_a_set_reaches_an_open_menu_and_survives_a_failed_edit(self):
        """The Keeper's hit menu was open when Luck turned shot 1's miss into a hit; its
        "shot 2 for 3" then applied shot 1 for 8. And a failed edit of the post left the bought hit with no Apply."""
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 (3)', ammo='6' WHERE name='.38 revolver'")
            c.commit()
        # shot 1: 90, a miss; shot 2: 35, its 1D10 [3]; shot 3: 21, its 1D10 [4]
        view = self.check("Handgun", 0, 9, 9, 5, 0, 3, 3, 1, 2, 0, 4, shots=3, weapon=".38 revolver").response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.apply_button, press))
        people = press.response.calls[0][2]["view"]
        people.select._values = [str(self.erin_id)]
        picked = play.it(KEEPER, TABLE)
        self.arun(people.select.callback(picked))
        menu = picked.response.calls[0][2]["view"]                   # Shot 2: 3 and Shot 3: 4
        post = Message(fail=True)                                    # Discord refuses the edit of the post
        luck = play.it(ALICE, TABLE, message=post)
        self.arun(view.set_luck_button.callback(luck))
        which = luck.response.calls[0][2]["view"]
        which.select._values = ["1"]
        opened = play.it(ALICE, TABLE)
        self.arun(which.select.callback(opened))
        play.feed(8)
        spent = play.it(ALICE, TABLE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spent))   # 90 → 60 for 30
        (text,), kw = spent.followup.calls[-1]                       # posted again below, with Apply
        self.assertIn("Shot 1: 1D10 [8] = **8**", text)
        self.assertIn(kw["view"].apply_button, kw["view"].children)
        menu.select._values = ["1"]                                  # the old menu's "Shot 2: 3 damage"
        refused = play.it(KEEPER, TABLE)
        self.arun(menu.select.callback(refused))
        self.assertIn("Nothing was applied: Luck changed the hits", play.text_of(refused.response.calls[0]))
        again = refused.response.calls[0][2]["view"]
        again.select._values = [next(o.value for o in again.select.options if o.label.startswith("Shot 2"))]
        self.arun(again.select.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.q("SELECT old_value, new_value FROM campaign_events WHERE kind='resource' AND field='hp' "
                                "AND investigator_id=?", self.erin_id), [("24", "21")])

    def test_heavy_hitter_and_insane_brutality_in_the_damage(self):
        """(Pulp Cthulhu pp. 25, 78): both were left to /roll by hand. Ada's damage bonus is 1D4."""
        from cocbot.pulp.service import PulpService
        from tests.test_keeper_adjust import GUILD
        play.PulpDiscordTests.give(self, "heavy_hitter")
        play.PulpDiscordTests.give(self, "insane_brutality", "insane", "insanity")
        roll = self.check("Brawl", 1, 4, weapon="Kitchen knife")
        with self.conn() as c:
            PulpService(c).talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE, request_id="hh")
        # twice: knife [3] + Heavy Hitter [2] + DB [1] = 6, then [1] + [4] + [2] = 7: 7 kept
        hit = play.text_of(self.damage(roll, "Kitchen", 3, 2, 1, 1, 4, 2).response.calls[0])
        self.assertIn("1D4 [1] + Heavy Hitter 1D4 [4] + DB 1D4 [2] = **7**", hit)
        self.assertIn("rolled twice, **7** and 6", hit)
        again = play.text_of(self.damage(self.check("Brawl", 1, 4, weapon="Kitchen knife"), "Kitchen", 3, 2, 1, 1).response.calls[0])
        self.assertIn("Heavy Hitter: not paid for this hit", again)  # the payment went into the first hit
        self.assertIn("1D4 [3] + DB 1D4 [2] = **5**", again)

    def test_heavy_hitter_belongs_to_one_attack(self):
        """Paid before the roll the 10 Luck was taken for nothing, a second payment for one hit
        bought nothing, and with two attacks waiting the die went to the older. Now the payment is refused in words
        before any Luck is taken unless a melee hit is there to take it, and goes to the newest hit, named."""
        from engine.errors import CharacterError
        from cocbot.pulp.service import PulpService
        from tests.test_keeper_adjust import GUILD
        play.PulpDiscordTests.give(self, "heavy_hitter")

        def pay(rid):
            with self.conn() as c:
                return PulpService(c).talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE,
                                                   request_id=rid)
        luck = self.values()[3]
        for before in ("first", "gun"):
            if before == "gun":
                self.check("Handgun", 1, 4, weapon=".38 revolver")                          # a firearm hit
            with self.assertRaises(CharacterError):
                pay(before)
        self.assertEqual(self.values()[3], luck)                     # nothing taken
        older, newer = self.check("Brawl", 1, 4, weapon="Kitchen knife"), self.check("Brawl", 2, 4, weapon="Kitchen knife")
        self.assertEqual(pay("hh").talent_roll, 3)                   # the newest hit, #3
        with self.assertRaises(CharacterError):
            pay("twice")
        self.assertEqual(self.values()[3], luck - 10)
        self.assertIn("not paid for this hit", play.text_of(self.damage(older, "Kitchen", 3, 2).response.calls[0]))
        self.assertIn("Heavy Hitter 1D4 [1]", play.text_of(self.damage(newer, "Kitchen", 3, 1, 2).response.calls[0]))

    def test_several_shots_dice_and_the_talents_question(self):
        """A plain "2" fired twice clean while "1 (2)" took a penalty die each; Rapid Fire and
        Insane brutality stayed on after the campaign switched to standard 7e. One rule for the dice; a talent left
        out is said, with why."""
        from tests.helpers import store_rules
        play.PulpDiscordTests.give(self, "rapid_fire")
        play.PulpDiscordTests.give(self, "insane_brutality", "insane", "insanity")
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='2', ammo='6' WHERE name='.38 revolver'")
            c.commit()
            store_rules(c, self.cid, KEEPER, ruleset="coc7e")
        text = "\n".join(a[0] for _, a, _ in self.check("Handgun", *([3] * 8), shots=2, weapon=".38 revolver").response.calls)
        self.assertIn("each with one penalty die", text)
        self.assertIn("Rapid Fire left out: the roll's campaign plays standard 7e rules", text)
        hit = play.text_of(self.damage(self.check("Brawl", 1, 4, weapon="Kitchen knife"), "Kitchen", 3, 2).response.calls[0])
        self.assertIn("Insane brutality left out", hit)
        self.assertIn("1D4 [3] + DB 1D4 [2] = **5**", hit)          # rolled once
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 or 2' WHERE name='.38 revolver'")
            c.commit()
        # "1 or 2" is two barrels only on a Rifle/Shotgun weapon; a handgun's reads as "1 (2)"
        text = "\n".join(a[0] for _, a, _ in self.check("Handgun", *([3] * 8), shots=2, weapon=".38 revolver").response.calls)
        self.assertIn("each with one penalty die", text)

    def test_luck_breaks_a_tie_of_two_extreme_successes(self):
        """(Pulp Cthulhu p. 62): fighting back, both Extreme (04 and 05 on Brawl 60): Ada attacks and wins the
        tie; Erin may spend 4 Luck down to 01 and then hits; Ada's damage button no longer rolls."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "Brawl", 60)
        play.feed(4, 0)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Brawl", opposed=True, weapon="Kitchen knife"))
        press = play.it(ERIN, TABLE, message=Message())
        self.arun(i.response.calls[0][2]["view"].against_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.subject, "Brawl")
        set_input(modal.dice, "0")
        asked = play.it(ERIN, TABLE)
        self.arun(modal.on_submit(asked))                           # Erin's weapon first
        pick = asked.response.calls[0][2]["view"]
        pick.select._values = ["unarmed"]
        play.feed(5, 0)
        answer = play.it(ERIN, TABLE)
        self.arun(pick.select.callback(answer))
        offer = answer.followup.calls[-1][1]
        self.assertIn("**Erin** may spend **4 Luck**", offer["content"])
        refused = play.it(ALICE, TABLE)
        self.arun(offer["view"].luck_button.callback(refused))
        self.assertIn("Only Erin’s player can use this.", play.text_of(refused.response.calls[0]))
        tick = next(iter(answer.followup.calls[0][1]["view"].buttons.values()))     # Ada ticks Brawl as the winner
        self.arun(tick.callback(play.it(ALICE, TABLE, message=Message())))
        from cocbot.pulp.service import PulpService                 # Ada pays Heavy Hitter for the hit
        from tests.test_keeper_adjust import GUILD
        play.PulpDiscordTests.give(self, "heavy_hitter")
        luck = self.values()[3]
        with self.conn() as c:
            PulpService(c).talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE, request_id="hh")
        spent = play.it(ERIN, TABLE, message=Message())
        self.arun(offer["view"].luck_button.callback(spent))
        self.assertEqual(self.values()[3], luck)                    # the hit is gone, so the 10 Luck comes back
        self.assertIn("**Ada** · Brawl tick yes → no, Luck 40 → 50 of 99 (+10)",
                      play.text_of(spent.response.calls[0]))
        self.assertIn("**Erin · User** fights back and hits **Ada · User**", play.text_of(spent.response.calls[0]))
        self.assertIn("The tick on **Brawl** this roll had set is taken back", play.text_of(spent.response.calls[0]))
        from cocbot.rolls.improvement import ticks                  # the defeated attacker's tick goes
        with self.conn() as c:
            self.assertEqual(ticks(c, self.ada_id), {})
        old = answer.followup.calls[1][1]["view"]                   # Ada's damage button, below the first comparison
        late = play.it(ALICE, TABLE, message=Message())
        self.arun(old.damage_buttons[0].callback(late))
        self.assertIn("no longer wins", play.text_of(late.response.calls[0]))
        self.assertIn("the tie was broken with Luck", play.text_of(late.response.calls[0]))

    # --- the weapon picked before the roll ------------------------------------------------------------

    def test_the_weapon_is_asked_before_the_dice(self):
        """The weapon was guessed after the roll (a button per sheet weapon, "maybe jammed" lines). It
        is asked first, privately, nothing rolled until then; a list weapon for another skill is refused naming the
        skill; the post names the weapon with one damage button; a list weapon not on the sheet is offered to it; No
        weapon rolls past a warning with no damage button; Dodge asks nothing."""
        from cocbot.characters.sheet_values import load_weapons
        i = self.check("Handgun", 1, 4)
        kw = i.response.calls[0][2]
        pick = kw["view"]
        self.assertTrue(kw["ephemeral"])
        self.assertEqual([o.label for o in pick.select.options], [".38 revolver", "From the full list…", "No weapon"])
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])
        pick.select._values = ["list"]
        self.arun(pick.select.callback(play.it(ALICE, TABLE)))

        def search(text):
            press = play.it(ALICE, TABLE)
            press.client = SimpleNamespace(db_path=self.db)
            self.arun(next(b for b in pick.children if getattr(b, "label", None) == "Search").callback(press))
            modal = press.response.calls[0][1][0]
            set_input(modal.words, text)
            self.arun(modal.on_submit(play.it(ALICE, TABLE)))
        search("tommy")                                             # the whole list: the skill each one needs
        self.assertIn("Thompson · needs Submachine Gun", pick.text())
        pick.list_select._values = ["e:thompson"]
        refused = play.it(ALICE, TABLE)
        self.arun(pick.list_select.callback(refused))
        self.assertIn("is used with Submachine Gun: make a Submachine Gun roll", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])
        search(".45")
        pick.list_select._values = ["e:revolver_45"]
        rolled = play.it(ALICE, TABLE)
        self.arun(pick.list_select.callback(rolled))
        (_, post), (offer, offer_kw) = rolled.followup.calls
        self.assertIn("Weapon: **.45 revolver** (from the weapons list)", post["embed"].description)
        self.assertEqual([b.label for b in post["view"].damage_buttons], ["Roll damage: .45 revolver"])
        self.assertIn("not on **Ada**'s sheet", offer[0])
        self.arun(offer_kw["view"].yes_button.callback(play.it(ALICE, TABLE)))
        with self.conn() as c:
            self.assertIn((".45 revolver", "1D10+2"), [(w.name, w.damage) for w in load_weapons(c, self.ada_id)])
        i = self.check("Brawl", 1, 4)
        pick = i.response.calls[0][2]["view"]
        pick.select._values = ["none"]
        warned = play.it(ALICE, TABLE)
        self.arun(pick.select.callback(warned))
        self.assertIn("Rolling without a weapon", play.text_of(warned.response.calls[0]))
        rolled = play.it(ALICE, TABLE)
        self.arun(pick.none_button.callback(rolled))
        post = rolled.followup.calls[0][1]
        self.assertIn("No weapon: no damage button", post["embed"].description)
        self.assertFalse(getattr(post.get("view"), "damage_buttons", None))
        self.assertIn("embed", self.check("Dodge", 1, 4).response.calls[0][2])

    def test_a_gun_edited_while_asked_and_a_jam_replaced_by_a_hit(self):
        """A gun edited while the weapon question was open fired with its old values and took
        a round from the edited row; a weapon form opened before a shot put the count back; a talent replacing a
        malfunction (no round) with a hit fired a free shot."""
        from engine.discord import sheets
        from types import SimpleNamespace
        from cocbot.characters.sheet_values import load_weapons
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET malfunction=96, ammo='6' WHERE name='.38 revolver'")
            c.commit()
        pick = self.check("Handgun").response.calls[0][2]["view"]
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET damage='1D8' WHERE name='.38 revolver'")
            c.commit()
        pick.select._values = [pick.select.options[0].value]
        asked = play.it(ALICE, TABLE)
        self.arun(pick.select.callback(asked))
        self.assertIn("was edited or removed from the sheet", play.text_of(asked.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])
        with self.conn() as c:
            gun = next(w for w in load_weapons(c, self.ada_id) if w.name == ".38 revolver")
        play.PulpDiscordTests.give(self, "beady_eye")
        opened = play.it(ALICE, TABLE)
        opened.client = SimpleNamespace(db_path=self.db)
        self.arun(sheets.edit(opened, self.ada_id, "weapons", row=gun.id,
                              place=sheets.Place("story", "weapons", row=gun.id)))
        form = opened.response.calls[0][1][0]
        jam = self.check("Handgun", 7, 2, 9, weapon=".38 revolver", bonus_penalty=-1)   # 27 / 97: the jam, no round
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'"), [("6",)])
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(jam.response.calls[0][2]["view"].apply_buttons[0].callback(press))   # one penalty die fewer: 27
        self.assertIn(".38 revolver Ammo 6 → 5", play.text_of(press.response.calls[0]))
        set_input(form.children[3].component, "15 yd")
        submit = play.it(ALICE, TABLE)
        submit.client = opened.client
        self.arun(form.on_submit(submit))
        self.assertEqual(self.q("SELECT ammo, weapon_range FROM investigator_weapons WHERE name='.38 revolver'"),
                         [("5", "15 yd")])
        # the jammed .38 is edited into a rifle before the talent: the replacement is refused
        jam = self.check("Handgun", 7, 2, 9, weapon=".38 revolver", bonus_penalty=-1)
        with self.conn() as c:
            c.execute("UPDATE investigator_weapons SET name='Rifle' WHERE name='.38 revolver'")
            c.commit()
        rolls = self.q("SELECT COUNT(*) FROM rolls")
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(jam.response.calls[0][2]["view"].apply_buttons[0].callback(press))
        self.assertIn("cannot replace the roll", play.text_of(press.response.calls[0]))
        self.assertEqual((self.q("SELECT COUNT(*) FROM rolls"), self.q("SELECT ammo FROM investigator_weapons "
                                                                         "WHERE name='Rifle'")), (rolls, [("5",)]))

    def test_npc_fighting_back_can_roll_damage_after_recovery_but_never_impales(self):
        from tests.test_opposed_rolls import OpposedRollsTests
        start = self.check("Brawl", 4, 3, opposed=True, weapon="Club")
        reply, _ = OpposedRollsTests.against(self, start.response.calls[0][2]["view"], KEEPER, "45", 4, TABLE)
        judge = play.it(KEEPER, TABLE)
        self.arun(next(b for b in reply["view"].children if b.label == "Fought back (Keeper)").callback(judge))
        winner = judge.response.calls[0][2]["view"]
        again = play.it(rs.CAROL, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(again, winner.roll_id))
        form = self.damage(again, "NPC", uid=rs.CAROL).response.calls[0][1][0]
        set_input(form.formula, "d6+1")
        set_input(form.impales, True)
        play.feed(3)
        post = play.it(rs.CAROL, TABLE)
        self.arun(form.on_submit(post))
        self.assertIn("1D6 [3] + 1 = **4**", play.text_of(post.response.calls[0]))
        self.assertIsNotNone(post.response.calls[0][2]["view"].apply_button)

    def test_typed_dynamite_uses_the_standard_blast_and_impale(self):
        from cocbot.characters.sheet_edit import SheetRestService
        from tests.test_keeper_adjust import BOB, LAMP_CH
        SheetRestService(self.reader).add_weapon(BOB, self.bob_id, name="炸药", skill="Throw", damage="4D10")
        roll = play.it(BOB, LAMP_CH)
        play.feed(1, 0, 2, 2, 2, 2)
        self.arun(self.bot.tree.get_command("check").callback(roll, "Throw", weapon="炸药"))
        post = play.it(BOB, LAMP_CH, message=Message())
        self.arun(roll.response.calls[0][2]["view"].damage_buttons[0].callback(post))
        self.assertIn("3 yd **48**", play.text_of(post.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='炸药'"), [("0",)])
        retry = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(retry, "Throw", weapon="list:dynamite"))
        self.assertIn("炸药", play.text_of(retry.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(1,)])

    def test_waiting_volley_cannot_expand_after_two_reversals(self):
        from apps.discord_bot.play.combat.combat_views import show_revert
        from cocbot.campaigns.service import CampaignService
        from tests.test_keeper_adjust import CAROL

        post = self.check("Submachine Gun", 3, 2, 5, 6, bullets=4, weapon="Tommy gun").response.calls[0][2]["view"]
        post.message = Message()

        def menu(who):
            it = play.it(who, TABLE)
            self.arun(press_offer(post.apply_button, it))
            return it.response.calls[0][2]["view"].select

        def undo(event):
            CampaignService(self.reader).revert(KEEPER, self.cid, event)
            self.arun(show_revert(self.db, event, play.it(KEEPER, TABLE)))

        unchanged = menu(KEEPER)
        unchanged._values = [str(self.ada_id)]
        self.arun(unchanged.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[0], 9)  # both hits in the unchanged volley
        first, second = self.q("SELECT event_id FROM campaign_events WHERE field='hp' ORDER BY event_id")
        undo(second[0])
        self.assertEqual(self.values()[0], 17)
        waiting = menu(CAROL)
        undo(first[0])
        claims = self.q("SELECT applied_to, applied_by, applied_at, detail_json FROM combat_damage")
        waiting._values = [str(self.erin_id)]
        pick = play.it(CAROL, TABLE)
        self.arun(waiting.callback(pick))
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (24, 24))
        self.assertEqual(self.q("SELECT applied_to, applied_by, applied_at, detail_json FROM combat_damage"), claims)
        self.assertTrue(pick.response.calls[0][2]["ephemeral"])
        self.assertIn("Press **Apply to…** again", play.text_of(pick.response.calls[0]))

    def test_reverting_the_first_shot_leaves_the_second_to_assign(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService
        from cocbot.combat_apply import apply_damage
        with self.reader as conn:
            conn.execute("UPDATE investigator_weapons SET attacks='1 (3)' WHERE name='.38 revolver'")
        shot = self.check("Handgun", 1, 2, 0, 5, 5, 0, 3, 7, shots=2, weapon=".38 revolver")
        from tests.test_keeper_adjust import CAROL
        post = shot.response.calls[0][2]["view"]
        damage = post.damage_id
        apply_damage(self.reader, KEEPER, damage, self.ada_id, hit_numbers=[1])
        opener = play.it(CAROL, TABLE)
        self.arun(press_offer(post.apply_button, opener))
        waiting = opener.response.calls[0][2]["view"].select
        CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        waiting._values = [str(self.erin_id)]
        pick = play.it(CAROL, TABLE)
        self.arun(waiting.callback(pick))
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (24, 24))
        self.assertTrue(pick.response.calls[0][2]["ephemeral"])
        self.assertIn("Nothing applied", play.text_of(pick.response.calls[0]))
        self.assertIn("hits_left", [q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)])
        apply_damage(self.reader, KEEPER, damage, self.erin_id, hit_numbers=[2])
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (24, 17))

    def grenade_distance(self, view, iid, *, last=False):
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.apply_button, press))
        menu = press.response.calls[0][2]["view"]
        if last:
            self.assertEqual([o.value for o in menu.select.options], [str(iid)])
        menu.select._values = [str(iid)]
        pick = play.it(KEEPER, TABLE)
        self.arun(menu.select.callback(pick))
        return pick.response.calls[0][2]["view"]

    def test_waiting_blast_distance_after_a_share_is_freed(self):
        from cocbot.campaigns.service import CampaignService
        post = self.damage(self.check("Throw", 5, 1, weapon="list:grenade"),
                           "grenade", 5, 6, 6, 6).response.calls[0][2]["view"]
        ada = self.grenade_distance(post, self.ada_id)
        self.arun(ada.children[2].callback(play.it(KEEPER, TABLE)))
        erin = self.grenade_distance(post, self.erin_id)
        CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        it = play.it(KEEPER, TABLE)
        self.arun(erin.children[2].callback(it))
        self.assertEqual(self.values(self.erin_id)[0], 24)
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("Nothing applied", play.text_of(it.response.calls[0]))

    def test_a_lost_blast_share_cannot_cost_hp(self):
        post = self.damage(self.check("Throw", 5, 1, weapon="list:grenade"),
                           "grenade", 5, 6, 6, 6).response.calls[0][2]["view"]
        ring = self.grenade_distance(post, self.ada_id)
        self.reader.execute("CREATE TRIGGER lost_share BEFORE UPDATE OF detail_json ON combat_damage "
                            "WHEN json_extract(NEW.detail_json,'$.applied_hits') IS NOT NULL "
                            "BEGIN SELECT RAISE(IGNORE); END")
        it = play.it(KEEPER, TABLE)
        self.arun(ring.children[2].callback(it))
        self.assertEqual(self.values()[0], 24)
        self.assertTrue(it.response.calls[0][2]["ephemeral"])

    def test_distance_for_a_departed_target_leaves_the_console(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService
        roll = self.check("Throw", 5, 1, weapon="list:grenade")
        view = self.damage(roll, "grenade", 5, 6, 6, 6).response.calls[0][2]["view"]
        erin = self.grenade_distance(view, self.erin_id)
        self.grenade_distance(view, self.ada_id)
        CampaignService(self.reader).leave(ERIN, self.cid)
        due = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertEqual([q.name for q in due if q.kind == "damage.ring"], ["Ada"])
        press = play.it(KEEPER, TABLE)
        self.arun(erin.children[2].callback(press))
        self.assertIn("not participating", play.text_of(press.response.calls[0]))

    def test_reverting_a_grenade_share_keeps_another_players_distance(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService
        roll = self.check("Throw", 5, 1, weapon="list:grenade")
        view = self.damage(roll, "grenade", 5, 6, 6, 6).response.calls[0][2]["view"]
        erin = self.grenade_distance(view, self.erin_id)
        ada = self.grenade_distance(view, self.ada_id)
        self.arun(ada.children[2].callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[0], 19)
        CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        due = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertIn(("damage.ring", "Erin"), [(q.kind, q.name) for q in due])
        self.arun(erin.children[2].callback(play.it(KEEPER, TABLE)))
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (24, 19))

    def test_one_grenade_can_hit_the_thrower_and_another_hero_once_each(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.pulp.service import PulpService
        SheetRestService(self.reader).set_armour(ERIN, self.erin_id, 2)
        roll = self.check("Throw", 5, 1, weapon="list:grenade")
        view = self.damage(roll, "grenade", 5, 6, 6, 6).response.calls[0][2]["view"]
        ada = self.grenade_distance(view, self.ada_id)
        self.arun(ada.children[2].callback(play.it(KEEPER, TABLE)))  # 23 quartered to 5
        recovered = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(recovered, roll=view._damage().roll_id))
        view = recovered.response.calls[0][2]["view"]
        erin = self.grenade_distance(view, self.erin_id, last=True)
        self.arun(erin.children[1].callback(play.it(KEEPER, TABLE)))  # 11 less armour 2
        done = play.it(KEEPER, TABLE)
        self.arun(press_offer(view.apply_button, done))
        self.assertNotIn("view", done.response.calls[0][2])
        self.assertEqual((self.values()[0], self.values(self.erin_id)[0]), (19, 15))

        # A later arrival was never in this blast. An original share can still be reverted.
        event = self.last_event()
        inv = InvestigatorService(self.reader)
        dora = inv.create(rs.DORA, "Dora", ruleset="pulp")
        PulpService(self.reader).set_archetype(rs.DORA, dora.id, "beefcake")
        inv.set_characteristics(rs.DORA, dora.id, play.FULL)
        inv.finalize(rs.DORA, dora.id)
        svc = CampaignService(self.reader)
        svc.join(rs.DORA, self.cid, dora.id)
        self.assertFalse(keeper_waiting(self.reader, self.cid, keeper=KEEPER))
        svc.revert(KEEPER, self.cid, event)
        self.assertIn("blast_shares", [q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)])

    def test_console_skips_unapplied_attacks_on_foes_but_keeps_npc_damage(self):
        # A Keeper can press damage for Ada. It is still her attack on a foe.
        attack = self.check("Brawl", 1, 4, weapon="Club")
        post = self.damage(attack, "Club", 3, 2, uid=KEEPER)
        self.assertIsNotNone(post.response.calls[0][2]["view"].apply_button)
        self.assertNotIn("Waiting on you", self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description)

        play.feed(1, 4)
        npc = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(npc, "50", weapon="list:blackjack"))
        form = self.damage(npc, "Blackjack", uid=KEEPER).response.calls[0][1][0]
        play.feed(5)
        self.arun(form.on_submit(play.it(KEEPER, TABLE)))
        panel = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn("apply NPC damage", panel)
        from cocbot.combat_apply import apply_damage
        from cocbot.campaigns.service import CampaignService
        damage, rid = self.q("SELECT damage_id, roll_id FROM combat_damage ORDER BY damage_id DESC LIMIT 1")[0]
        apply_damage(self.reader, KEEPER, damage, self.ada_id)
        event = self.q("SELECT event_id FROM campaign_events WHERE field='hp' ORDER BY event_id DESC LIMIT 1")[0][0]
        CampaignService(self.reader).revert(KEEPER, self.cid, event)
        panel = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertNotIn("apply NPC damage", panel)
        history = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(history, rid))
        self.assertTrue(any("Apply to" in (getattr(b, "label", "") or "")
                            for b in history.response.calls[0][2]["view"].children))

    def test_a_keepers_number_roll_with_a_list_weapon(self):
        """A Keeper's non-player character had no damage button. /check 50 weapon: carries one;
        it asks the attacker's damage bonus, and in the campaign's channel the post applies to a participant. Without
        weapon: nothing is asked and nothing offered."""
        play.feed(1, 4)                                     # 41 on 50: a hit with a blackjack
        i = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "50", weapon="list:blackjack"))
        press = play.it(KEEPER, TABLE)
        self.arun(i.response.calls[0][2]["view"].damage_buttons[0].callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.bonus, "+1D4")
        play.feed(5, 3)
        done = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(done))
        text = play.text_of(done.response.calls[0])
        self.assertIn("**NPC**", text)
        self.assertIn("1D8 [5] + DB 1D4 [3] = **8**", text)
        press = play.it(KEEPER, TABLE)
        self.arun(press_offer(done.response.calls[0][2]["view"].apply_button, press))
        chooser = press.response.calls[0][2]["view"]
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.q("SELECT old_value, new_value FROM campaign_events WHERE investigator_id=? AND "
                                "field='hp'", self.erin_id), [("24", "16")])
        play.feed(1, 4)
        i = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "50"))
        self.assertFalse(getattr(i.response.calls[0][2].get("view"), "damage_buttons", None))

    def test_a_chainsaw_picked_fumbles_at_the_roll(self):
        """(Keeper Rulebook p. 406): the chainsaw's doubled fumble was judged at the roll only when every
        weapon for the skill was one, else guessed at its damage button. The pick decides it at the roll: 99 on 60."""
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Chainsaw", 60)
        post = self.check("Chainsaw", 9, 9, weapon="list:chainsaw").response.calls[0][2]
        self.assertIn("Fumble with the Chainsaw", post["embed"].description)
        self.assertFalse(getattr(post.get("view"), "damage_buttons", None))
        self.assertEqual(self.q("SELECT natural_level FROM rolls"), [("FUMBLE",)])


if __name__ == "__main__":
    unittest.main()
