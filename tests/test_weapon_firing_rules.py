"""Dual wielding (Pulp Cthulhu p. 71), a Throw's range split by what is thrown (Keeper Rulebook pp. 77, 108), an assault
rifle on automatic fire rolled with Submachine Gun (Keeper Rulebook pp. 65, 406).

Ada (Pulp, STR 60) plays in Masks (Pulp) at TABLE; Bob (standard 7e) in Lamp. Expected values are worked out by hand
from the dice fed in (d100: the units die first, then one tens die per bonus or penalty die and one more).
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_keeper_adjust import ALICE, BOB, LAMP_CH, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class WeaponFiringRulesTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            s, w = InvestigatorService(c), SheetRestService(c)
            for k, v in (("Brawl", 60), ("Handgun", 45), ("Throw", 70), ("Rifle/Shotgun", 80), ("Submachine Gun", 47)):
                s.set_skill(ALICE, self.ada_id, k, v)
            w.add_weapon(ALICE, self.ada_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")
            w.add_weapon(ALICE, self.ada_id, name=".38 revolver", skill="Handgun", damage="1D10", attacks="1 (3)", ammo="6")
            w.add_weapon(ALICE, self.ada_id, name="Knife", skill="Throw", damage="1D4+DB")
            w.add_weapon(ALICE, self.ada_id, name="AK-47", skill="Rifle/Shotgun", damage="2D6+1",
                         attacks="1 or burst 3/auto", ammo="30")
            w.add_weapon(BOB, self.bob_id, name="Kitchen knife", skill="Brawl", damage="1D4+DB")

    def check(self, uid, ch, skill, *dice, **opts):
        play.feed(*dice)
        i = play.it(uid, ch)
        self.arun(self.bot.tree.get_command("check").callback(i, skill, **opts))
        return play.text_of(i.response.calls[0])

    def rolls(self):
        return self.q("SELECT subject_key, natural, natural_level, difficulty, bonus_penalty FROM rolls ORDER BY roll_id")

    def test_point_blank_depends_on_the_weapon(self):
        from cocbot.weapon_list import long_weapon, weapons
        for name in ("Short Magazine Lee-Enfield", ".22 Short rifle", ".30-06 Springfield short barrel"):
            self.assertTrue(long_weapon("rifle_shotgun", name), name)
        self.assertTrue(long_weapon("bow", "Short bow"))
        for name in ("截短霰弹枪", "锯管霰弹枪", "Coach gun (shortened)", "Sawed off", "Short 12-gauge"):
            self.assertFalse(long_weapon("rifle_shotgun", name), name)
        for row in weapons():
            if row["skill"] in ("bow", "rifle_shotgun"):
                for lang in ("en", "zh"):
                    self.assertEqual(long_weapon(row["skill"], row[lang]),
                                     row["id"] not in ("g12_sawed", "g12_sawed_slug"), row[lang])
        band = play.choice("point_blank")
        text = self.check(BOB, LAMP_CH, "Bow", 5, 6, 3, weapon="list:bow", range=band)
        self.assertIn("Keeper Rulebook p. 127", text)
        self.check(ALICE, TABLE, "Rifle/Shotgun", 5, 6, 3, weapon="list:g12_sawed", range=band)
        self.assertEqual([r[1] for r in self.rolls()], [65, 35])  # only the sawed-off gets the second tens die

    def test_vickers_needs_a_bullet_count_before_the_dice(self):
        from cocbot import weapon_list
        from cocbot.characters.sheet_rest import SheetRestService
        fields = weapon_list.sheet_fields(weapon_list.get("vickers"), "pulp", "en")
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, **fields)
        self.assertIn("bullets:", self.check(ALICE, TABLE, "Machine Gun", weapon="Vickers"))
        self.check(ALICE, TABLE, "Machine Gun", 2, 2, weapon="Vickers", bullets=3)
        self.assertEqual(self.rolls(), [("machine_gun", 22, "FAIL", "regular", 0)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE skill_key='machine_gun'"), [("247",)])

    def test_chinese_full_auto_only_requires_a_bullet_count(self):
        from cocbot.characters.sheet_rest import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="Pistol", skill="Handgun",
                                                 attacks="全自动射击", damage="1D8")
        self.assertIn("bullets:", self.check(ALICE, TABLE, "Handgun", weapon="Pistol"))

    def test_throws_spend_a_typed_count_without_capacity(self):
        from cocbot.characters.sheet_rest import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="Darts", skill="Throw",
                                                 damage="1D4", attacks="2", ammo="3")
        self.check(ALICE, TABLE, "Throw", 1, 1, 1, 1, 1, 1, 1, 1, weapon="Darts", shots=2)
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='Darts'"), [("1",)])

    def test_field_gun_spends_its_last_round_without_a_capacity(self):
        from cocbot.characters.sheet_rest import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="75mm Field Gun", skill="Artillery",
                                                 damage="10D10", attacks="1/4", ammo="1")
        self.assertIn("1 → 0", self.check(ALICE, TABLE, "Artillery", 4, 4, weapon="75mm Field Gun"))
        self.assertIn("No uses remain", self.check(ALICE, TABLE, "Artillery", weapon="list:field_gun_75"))
        self.assertEqual([r[1] for r in self.rolls()], [44])

    def test_shuriken_can_fire_at_rate_and_a_fumble_spends_one(self):
        from cocbot import weapon_list
        from cocbot.characters.sheet_rest import SheetRestService
        fields = weapon_list.sheet_fields(weapon_list.get("shuriken"), "pulp", "en")
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, **fields)
        # The plain 2 (P257) allows both throws. A fumble spends one, then 49 hits without another tens die.
        self.check(ALICE, TABLE, "Throw", 0, 0, 9, 4, 2, 1, weapon="Shuriken", shots=2)
        self.assertEqual([(r[1], r[4]) for r in self.rolls()], [(100, 0), (49, 0)])
        self.assertIn("No uses remain", self.check(ALICE, TABLE, "Throw", weapon="list:shuriken"))

    def test_machine_pistol_burst_uses_submachine_gun_and_singles_use_handgun(self):
        from cocbot.characters.sheet_rest import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="Pistol", skill="Handgun",
                                                 attacks="1 or burst 3", damage="1D8")
        # 46 succeeds against Submachine Gun 47 and fails against Handgun 45.
        self.check(ALICE, TABLE, "Handgun", 6, 4, 2, weapon="Pistol", bullets=3)
        self.check(ALICE, TABLE, "Handgun", 6, 4, weapon="Pistol")
        self.assertEqual([r[:3] for r in self.rolls()], [("submachine_gun", 46, "SUCCESS"), ("handgun", 46, "FAIL")])

    def test_a_burst_size_does_not_allow_separate_shots(self):
        from cocbot.characters.sheet_rest import SheetRestService
        for attacks in ("burst (3) only", "burst only (3)", "3-round burst only", "仅限点射（３发）", "點射限定（３發）",
                        "点射(3)仅限"):
            SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name=attacks, skill="Handgun", attacks=attacks)
            self.assertIn("bullets:", self.check(ALICE, TABLE, "Handgun", weapon=attacks))
            self.assertIn("Nothing was rolled", self.check(ALICE, TABLE, "Handgun", shots=3, weapon=attacks))
        self.assertIn("Nothing was rolled", self.check(ALICE, TABLE, "Handgun", bullets=2, weapon="burst only (3)"))
        self.assertFalse(self.rolls())

    def test_mace_uses_a_charge_even_on_a_miss_and_refuses_at_zero(self):
        from cocbot import weapon_list
        from cocbot.characters.sheet_rest import SheetRestService
        fields = weapon_list.sheet_fields(weapon_list.get("mace_spray"), "coc7e", "en")
        modern, = weapon_list.available(weapon_list.search("Mace spray"), True, "coc7e")
        self.assertEqual(weapon_list.price(modern, "coc7e"), "$10")
        SheetRestService(self.reader).add_weapon(BOB, self.bob_id, **dict(fields, ammo="1"))
        self.check(BOB, LAMP_CH, "Brawl", 2, 7, weapon="Mace spray")
        self.assertIn("is empty", self.check(BOB, LAMP_CH, "Brawl", weapon="list:mace_spray"))
        self.assertEqual(self.rolls(), [("brawl", 72, "FAIL", "regular", 0)])

    def test_dual_wielding_penalty_die_and_fumble_band(self):
        # Brawl 60 at Hard needs 30 (below 50): 90-100 fumbles; units 1, tens 9 and 2 -> 91 with the penalty die
        text = self.check(ALICE, TABLE, "Brawl", 1, 9, 2, dual=True, weapon="Kitchen knife",
                          difficulty=play.choice("hard"))
        self.assertIn("fumbles on 90-100 (the roll needed 30)", text)
        # two shots: one penalty die each, not two (units, two tens dice per shot): 12 hits (1D10 [3]), then 59
        # misses; 6 rounds -> 4
        self.check(ALICE, TABLE, "Handgun", 2, 1, 0, 3, 9, 0, 5, dual=True, shots=2, weapon=".38 revolver")
        self.assertEqual(self.rolls(), [("brawl", 91, "FUMBLE", "hard", -1), ("handgun", 12, "HARD", "regular", -1),
                                        ("handgun", 59, "FAIL", "regular", -1)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'"), [("4",)])
        # a talent applied later re-judges the roll: the band is kept from the stored pick
        from cocbot.combat import chainsaw_level
        from cocbot.combat_pick import of_roll
        from cocbot.mechanics.checks import CheckRules, SuccessLevel
        with self.conn() as c:
            self.assertTrue(of_roll(c, 1).dual)
            self.assertEqual(chainsaw_level(of_roll(c, 1), 92, 30, CheckRules(), SuccessLevel.FAIL), SuccessLevel.FUMBLE)
        # standard 7e: refused, nothing rolled
        self.assertIn("not offered in a standard 7e game", self.check(BOB, LAMP_CH, "Brawl", 1, 1, 1, dual=True,
                                                                     weapon="Kitchen knife"))
        self.assertEqual(len(self.rolls()), 3)

    def test_a_throws_range_split_by_what_is_thrown(self):
        # (the owner's decision; K pp. 77, 108): with a weapon, long range is Hard as for a firearm from
        # STR/5 yards; point-blank is refused
        text = self.check(ALICE, TABLE, "Throw", 1, 3, range=play.choice("long"), weapon="Knife")
        self.assertIn("base range 12 yards (STR/5, the weapons table's figure), long up to 24", text)
        self.assertEqual(self.rolls(), [("throw", 31, "HARD", "hard", 0)])
        self.assertIn("Nothing was rolled", self.check(ALICE, TABLE, "Throw", 1, 3, range=play.choice("point_blank"),
                                                       weapon="Knife"))
        self.assertEqual(len(self.rolls()), 1)

    def test_an_assault_rifle_on_automatic_fire_uses_submachine_gun(self):
        self.keeper_cmd("rules", play.it(rs.KEEPER, TABLE), modern=True)
        # 8 bullets: Submachine Gun 47, volleys of 4 (not Rifle/Shotgun 80's 8); a 60 misses at 47
        text = self.check(ALICE, TABLE, "Rifle/Shotgun", 0, 6, 0, 3, *([2] * 10), bullets=8, weapon="AK-47")
        self.assertIn("Submachine Gun 47, volleys of 4", text)
        self.assertEqual([r[:3] for r in self.rolls()], [("submachine_gun", 60, "FAIL"), ("submachine_gun", 30, "SUCCESS")])
        self.check(ALICE, TABLE, "Rifle/Shotgun", 0, 6, weapon="AK-47")           # a single shot stays Rifle/Shotgun
        self.assertEqual(self.rolls()[-1][:3], ("rifle_shotgun", 60, "SUCCESS"))


if __name__ == "__main__":
    unittest.main()
