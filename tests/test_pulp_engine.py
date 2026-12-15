"""Pulp Cthulhu engine rules (lane B1). Expected values come from the Pulp Cthulhu book
(printed page numbers, as listed in docs/PULP.md); each Pulp rule has a coc7e control beside it."""
import os
import random
import unittest
from unittest import mock

from cocbot.campaigns.checks import plan_check, rules_note
from cocbot.campaigns.rules import STANDALONE_PROFILE, CampaignRules, standalone_profile
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import resolve_check_target
from cocbot.characters.service import InvalidState, InvestigatorService, ValidationError
from cocbot.db import repo_investigators as repo
from cocbot.mechanics import dice, generation
from cocbot.mechanics.checks import CheckRules, SuccessLevel
from cocbot.mechanics.derived import compute_derived
from cocbot.occupations.service import skill_bases
from cocbot.rolls.rules import RollFacts, improvement_check_earned, luck_eligibility, luck_options
from cocbot.rolls.service import RollService
from cocbot import rulesets
from tests.helpers import SeqRandom, fresh_db

KEEPER, ALICE = "100", "1001"
GUILD, TABLE, LOUNGE = 42, 5001, 5999
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 60}
L = SuccessLevel


def d100(*values):
    """Queue d100 results (units die first, then tens), as tests/test_rolls.py does."""
    seq = []
    for v in values:
        v = 0 if v == 100 else v
        seq += [v % 10, v // 10]
    dice.set_rng(SeqRandom(seq))


def facts(natural, target, *, level, cap=0, difficulty="regular", luck_spent=0):
    return RollFacts("skill", "dodge", True, "original", natural, level, target, difficulty, luck_spent,
                     CheckRules(), True, "personal", cap)


def env(ruleset):
    return mock.patch.dict(os.environ, {rulesets.ENV_DEFAULT: ruleset})


# --- rulesets module ---------------------------------------------------------------------------

class RulesetModuleTests(unittest.TestCase):
    def test_normalize(self):
        for raw, expected in ((None, "coc7e"), ("coc7e", "coc7e"), ("COC7E", "coc7e"), ("coc7", "coc7e"),
                              (" Pulp ", "pulp"), ("PULP", "pulp")):
            with self.subTest(raw=raw):
                self.assertEqual(rulesets.normalize(raw), expected)
        for bad in ("", "dnd", "pulp2", 7):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rulesets.normalize(bad)

    def test_default_ruleset_read_at_call_time(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(rulesets.ENV_DEFAULT, None)
            self.assertEqual(rulesets.default_ruleset(), "coc7e")
        with env("pulp"):
            self.assertEqual(rulesets.default_ruleset(), "pulp")
        with env("coc7e"):
            self.assertEqual(rulesets.default_ruleset(), "coc7e")

    def test_p35_computer_use_base_00_under_pulp_only(self):
        """Pulp hero sheet (pp. 35-36, 271): Computer Use 00; other bases unchanged; 7e keeps its own."""
        self.assertEqual(rulesets.base_override("pulp", "computer_use"), 0)
        self.assertIsNone(rulesets.base_override("pulp", "spot_hidden"))
        self.assertIsNone(rulesets.base_override("coc7e", "computer_use"))


# --- derived statistics (p. 23, p. 42) ---------------------------------------------------------

class DerivedTests(unittest.TestCase):
    def test_p23_pulp_hit_points_are_con_plus_siz_over_5(self):
        stats = {"CON": 60, "SIZ": 50}
        self.assertEqual(compute_derived(stats, ruleset="pulp").hp_max, 22)
        self.assertEqual(compute_derived(stats, ruleset="pulp", low_pulp_hp=True).hp_max, 11)   # p. 42 option
        self.assertEqual(compute_derived(stats, ruleset="coc7e").hp_max, 11)                     # control
        self.assertEqual(compute_derived(stats).hp_max, 11)                                      # default 7e
        self.assertEqual(compute_derived(stats, ruleset="coc7e", low_pulp_hp=True).hp_max, 11)  # no effect in 7e

    def test_p23_pulp_mov_not_reduced_for_age(self):
        stats = {"STR": 50, "DEX": 50, "SIZ": 50}          # MOV 8 before age
        self.assertEqual(compute_derived(stats, age=70, ruleset="pulp").mov, 8)
        # control: 7e Keeper Rulebook ch. 3, age 70-79 deducts 4 from MOV
        self.assertEqual(compute_derived(stats, age=70, ruleset="coc7e").mov, 4)
        self.assertEqual(compute_derived(stats, age=70).mov, 4)

    def test_p23_everything_else_unchanged(self):
        stats = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "POW": 45, "EDU": 75}
        p = compute_derived(stats, age=25, ruleset="pulp").as_dict()
        c = compute_derived(stats, age=25, ruleset="coc7e").as_dict()
        self.assertEqual({k: v for k, v in p.items() if k != "hp_max"}, {k: v for k, v in c.items() if k != "hp_max"})

    def test_model_passes_ruleset_and_low_pulp_hp(self):
        conn = fresh_db()
        svc = InvestigatorService(conn)
        pulp = svc.create(ALICE, "Dirk", ruleset="pulp", age=70)
        pulp = svc.set_characteristics(ALICE, pulp.id, {"STR": 50, "DEX": 50, "CON": 60, "SIZ": 50})
        std = svc.create(ALICE, "Ada", ruleset="coc7e", age=70)
        std = svc.set_characteristics(ALICE, std.id, {"STR": 50, "DEX": 50, "CON": 60, "SIZ": 50})
        self.assertTrue(pulp.is_pulp)
        self.assertFalse(std.is_pulp)
        self.assertEqual((pulp.derived().hp_max, pulp.hp, pulp.derived().mov), (22, 22, 8))
        self.assertEqual((std.derived().hp_max, std.hp, std.derived().mov), (11, 11, 4))
        pulp = svc.set_low_pulp_hp(ALICE, pulp.id, True)
        self.assertEqual((pulp.low_pulp_hp, pulp.derived().hp_max), (True, 11))
        conn.close()


# --- generation (pp. 15, 23, 41) ---------------------------------------------------------------

class GenerationTests(unittest.TestCase):
    def test_p15_core_characteristic_1d6_plus_13_times_5(self):
        got = [generation.roll_characteristic("STR", SeqRandom([f]), ruleset="pulp", core=True) for f in range(1, 7)]
        self.assertEqual(got, [70, 75, 80, 85, 90, 95])
        with self.assertRaises(ValueError):                    # control: no core characteristic in 7e
            generation.roll_characteristic("STR", SeqRandom([6]), ruleset="coc7e", core=True)
        with self.assertRaises(KeyError):                      # Luck is never a core characteristic
            generation.roll_characteristic("LUCK", SeqRandom([6]), ruleset="pulp", core=True)

    def test_p23_pulp_luck_2d6_plus_6_times_5(self):
        self.assertEqual(generation.roll_characteristic("LUCK", SeqRandom([1, 1]), ruleset="pulp"), 40)
        self.assertEqual(generation.roll_characteristic("LUCK", SeqRandom([6, 6]), ruleset="pulp"), 90)
        self.assertEqual(generation.roll_characteristic("LUCK", SeqRandom([1, 1, 1]), ruleset="coc7e"), 15)  # 3D6x5
        self.assertEqual(generation.roll_characteristic("LUCK", SeqRandom([6, 6, 6])), 90)
        values = {generation.roll_characteristic("LUCK", random.Random(s), ruleset="pulp") for s in range(400)}
        self.assertEqual((min(values), max(values)), (40, 90))

    def test_p23_other_characteristics_use_standard_dice_under_pulp(self):
        self.assertEqual(generation.roll_characteristic("STR", SeqRandom([1, 2, 3]), ruleset="pulp"), 30)
        self.assertEqual(generation.roll_characteristic("SIZ", SeqRandom([1, 1]), ruleset="pulp"), 40)

    def test_roll_all_pulp_with_core(self):
        # order STR CON SIZ DEX APP INT POW EDU LUCK; POW is core (one die)
        seq = [1, 1, 1] + [2, 2, 2] + [1, 1] + [3, 3, 3] + [4, 4, 4] + [2, 2] + [6] + [3, 3] + [6, 6]
        v = generation.roll_all(SeqRandom(seq), ruleset="pulp", core="pow").values
        self.assertEqual(v, {"STR": 15, "CON": 30, "SIZ": 40, "DEX": 45, "APP": 60, "INT": 50, "POW": 95,
                             "EDU": 60, "LUCK": 90})
        # control: the same call under 7e consumes 3 dice for POW and LUCK
        seq7 = [1, 1, 1] + [2, 2, 2] + [1, 1] + [3, 3, 3] + [4, 4, 4] + [2, 2] + [6, 6, 6] + [3, 3] + [6, 6, 6]
        v7 = generation.roll_all(SeqRandom(seq7)).values
        self.assertEqual((v7["POW"], v7["LUCK"]), (90, 90))
        with self.assertRaises(ValueError):
            generation.roll_all(SeqRandom([]), ruleset="coc7e", core="POW")

    def test_formulas(self):
        self.assertEqual(generation.formulas(), generation.ROLL_FORMULAS)
        self.assertEqual(generation.formulas("coc7e"), generation.ROLL_FORMULAS)
        p = generation.formulas("pulp", core="DEX")
        self.assertEqual((p["DEX"], p["LUCK"], p["STR"], p["SIZ"]), ("(1D6+13)×5", "(2D6+6)×5", "3D6×5", "(2D6+6)×5"))
        self.assertEqual(generation.formulas("pulp")["DEX"], "3D6×5")
        self.assertEqual(generation.ROLL_FORMULAS["LUCK"], "3D6×5")      # 7e value kept

    def test_p41_quick_fire_array(self):
        self.assertEqual(generation.QUICK_FIRE_CORE, 90)
        self.assertEqual(generation.QUICK_FIRE_OTHERS, (80, 70, 60, 60, 50, 50, 40))


# --- investigator service ----------------------------------------------------------------------

class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_create_stores_ruleset_from_argument_or_environment(self):
        with env("coc7e"):
            self.assertEqual(self.svc.create(ALICE, "A").ruleset, "coc7e")
            self.assertEqual(self.svc.create(ALICE, "B", ruleset="PULP").ruleset, "pulp")
        with env("pulp"):
            self.assertEqual(self.svc.create(ALICE, "C").ruleset, "pulp")
            self.assertEqual(self.svc.create(ALICE, "D", ruleset="coc7").ruleset, "coc7e")
        with self.assertRaises(ValidationError):
            self.svc.create(ALICE, "E", ruleset="dnd")

    def test_roll_characteristics_uses_ruleset_and_core(self):
        inv = self.svc.create(ALICE, "Dirk", ruleset="pulp")
        repo.update(self.conn, inv.id, {"core_characteristic": "STR"})
        self.conn.commit()
        seq = [6] + [1, 1, 1] * 2 + [1, 1] + [1, 1, 1] * 2 + [1, 1] + [1, 1, 1] + [1, 1] + [1, 1]
        inv = self.svc.roll_characteristics(ALICE, inv.id, SeqRandom(seq))
        self.assertEqual((inv.characteristics["STR"], inv.characteristics["CON"], inv.luck), (95, 15, 40))
        std = self.svc.create(ALICE, "Ada", ruleset="coc7e")                         # control
        std = self.svc.roll_characteristics(ALICE, std.id, SeqRandom([1] * 24))
        self.assertEqual((std.characteristics["STR"], std.luck), (15, 15))

    def test_set_ruleset_draft_only_and_clamps_hp(self):
        inv = self.svc.create(ALICE, "Dirk", ruleset="pulp")
        inv = self.svc.set_characteristics(ALICE, inv.id, {"CON": 60, "SIZ": 50})
        inv = self.svc.set_resources(ALICE, inv.id, hp=20)
        self.assertEqual(inv.hp, 20)
        inv = self.svc.set_ruleset(ALICE, inv.id, "coc7e")
        # fix round FX2: a switch clears the characteristics and stored current values (other dice)
        self.assertEqual((inv.ruleset, inv.hp_current, inv.hp, inv.characteristics["CON"]), ("coc7e", None, None, None))
        inv = self.svc.set_characteristics(ALICE, inv.id, {"CON": 60, "SIZ": 50})
        inv = self.svc.set_ruleset(ALICE, inv.id, "pulp")
        self.assertEqual((inv.ruleset, inv.hp_current, inv.characteristics["CON"]), ("pulp", None, None))
        with self.assertRaises(ValidationError):
            self.svc.set_ruleset(ALICE, inv.id, "dnd")
        inv = self.svc.set_characteristics(ALICE, inv.id, {k: 50 for k in ("STR", "DEX", "APP", "INT", "POW", "EDU")}
                                           | {"CON": 60, "SIZ": 50, "LUCK": 50})
        inv = self.svc.finalize(ALICE, inv.id)
        with self.assertRaises(InvalidState):
            self.svc.set_ruleset(ALICE, inv.id, "coc7e")

    def test_p42_low_pulp_hp_clamps_stored_hp(self):
        inv = self.svc.create(ALICE, "Dirk", ruleset="pulp")
        inv = self.svc.set_characteristics(ALICE, inv.id, {"CON": 60, "SIZ": 50})
        inv = self.svc.set_resources(ALICE, inv.id, hp=20)
        inv = self.svc.set_low_pulp_hp(ALICE, inv.id, True)
        self.assertEqual((inv.low_pulp_hp, inv.hp_current, inv.derived().hp_max), (True, 11, 11))
        inv = self.svc.set_low_pulp_hp(ALICE, inv.id, False)
        self.assertEqual((inv.low_pulp_hp, inv.hp_current, inv.derived().hp_max), (False, 11, 22))


# --- skill bases (p. 35) -----------------------------------------------------------------------

class BaseOverrideTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)

    def tearDown(self):
        self.conn.close()

    def make(self, name, ruleset):
        inv = self.svc.create(ALICE, name, ruleset=ruleset)
        inv = self.svc.set_characteristics(ALICE, inv.id, FULL)
        return self.svc.finalize(ALICE, inv.id)

    def test_p35_computer_use_base_through_skill_bases_and_check(self):
        pulp, std = self.make("Dirk", "pulp"), self.make("Ada", "coc7e")
        self.assertEqual(skill_bases(self.conn, pulp)["computer_use"], 0)
        self.assertEqual(skill_bases(self.conn, std)["computer_use"], 5)                       # control
        self.assertEqual(skill_bases(self.conn, pulp)["spot_hidden"], skill_bases(self.conn, std)["spot_hidden"])
        for inv, expected in ((pulp, 0), (std, 5)):
            with self.subTest(ruleset=inv.ruleset):
                self.svc.select(ALICE, inv.id, GUILD)
                t = resolve_check_target(self.conn, ALICE, GUILD, "Computer Use")
                self.assertEqual((t.value, t.base_value, t.detail), (expected, expected, "base"))
                t = resolve_check_target(self.conn, ALICE, GUILD, "电脑使用")
                self.assertEqual(t.value, expected)


# --- Luck and improvement (pp. 60, 62, 70) -----------------------------------------------------

class LuckRuleTests(unittest.TestCase):
    def test_p60_dodge_35_natural_63_extreme_costs_56_for_07(self):
        f = facts(63, 35, level=L.FAIL)
        opts = {o.difficulty: o for o in luck_options(f, 60)}
        self.assertEqual((opts["extreme"].cost, opts["extreme"].effective, opts["extreme"].level),
                         (56, 7, L.EXTREME))
        self.assertEqual((opts["regular"].cost, opts["hard"].cost), (28, 46))

    def test_p62_luck_spent_earns_no_improvement_check_under_pulp(self):
        # natural Regular success upgraded to Hard with Luck
        self.assertFalse(improvement_check_earned("skill", "original", L.SUCCESS, "regular", 15, "pulp"))
        self.assertTrue(improvement_check_earned("skill", "original", L.SUCCESS, "regular", 15, "coc7e"))  # control
        self.assertTrue(improvement_check_earned("skill", "original", L.SUCCESS, "regular", 0, "pulp"))
        self.assertTrue(improvement_check_earned("skill", "original", L.SUCCESS, "regular"))
        self.assertFalse(improvement_check_earned("skill", "original", L.FAIL, "regular", 2, "coc7e"))

    def test_p70_luck_cap_hides_options_above_it(self):
        # target 60, natural 47 (Regular success): Hard costs 17, Extreme costs 35
        no_cap = luck_options(facts(47, 60, level=L.SUCCESS), 99)
        self.assertEqual([(o.difficulty, o.cost) for o in no_cap], [("hard", 17), ("extreme", 35)])     # control
        cap25 = luck_options(facts(47, 60, level=L.SUCCESS, cap=25), 99)
        self.assertEqual([(o.difficulty, o.cost) for o in cap25], [("hard", 17)])
        cap10 = luck_options(facts(47, 60, level=L.SUCCESS, cap=10), 99)
        self.assertEqual(cap10, [])
        reason, opts = luck_eligibility(facts(47, 60, level=L.SUCCESS, cap=10), current_luck=99,
                                        spending_allowed_now=True, is_latest=True, age_seconds=0)
        self.assertEqual((reason, opts), ("luck_over_cap", []))
        reason, _ = luck_eligibility(facts(47, 60, level=L.SUCCESS), current_luck=99,
                                     spending_allowed_now=True, is_latest=True, age_seconds=0)
        self.assertIsNone(reason)
        # a cap that leaves a cheaper option keeps it: natural 62 vs 60 -> Regular costs 2
        reason, opts = luck_eligibility(facts(62, 60, level=L.FAIL, cap=10), current_luck=99,
                                        spending_allowed_now=True, is_latest=True, age_seconds=0)
        self.assertEqual((reason, [(o.difficulty, o.cost) for o in opts]), (None, [("regular", 2)]))
        # not enough Luck under the cap is still "not enough"
        reason, _ = luck_eligibility(facts(62, 60, level=L.FAIL, cap=10), current_luck=1,
                                     spending_allowed_now=True, is_latest=True, age_seconds=0)
        self.assertEqual(reason, "luck_not_enough")

    def test_every_luck_reason_renders_without_parameters(self):
        """Callers render a reason code bare (ui/roll_text.py, apps/discord_bot/roll_views.py,
        RollService._spend's Msg(status.reason)), so no reason entry may need a placeholder."""
        import inspect
        import re
        from cocbot.i18n import CATALOG, Msg, render
        from cocbot.rolls import rules as roll_rules
        codes = set(re.findall(r'return "(luck_\w+)"', inspect.getsource(luck_eligibility)))
        codes |= set(roll_rules._NO_LUCK_SUBJECTS.values())
        self.assertIn("luck_over_cap", codes)
        for code in sorted(codes):
            with self.subTest(code=code):
                self.assertIn(code, CATALOG)
                for lang in ("en", "zh", "both"):
                    self.assertTrue(render(code, lang))
                Msg(code)


class RollServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.inv = InvestigatorService(self.conn)
        self.camps = CampaignService(self.conn)
        self.rolls = RollService(self.conn)

    def tearDown(self):
        dice.set_rng(random.Random())
        self.conn.close()

    def ready(self, name, ruleset):
        inv = self.inv.create(ALICE, name, ruleset=ruleset)
        self.inv.set_characteristics(ALICE, inv.id, FULL)
        inv = self.inv.finalize(ALICE, inv.id)
        self.inv.select(ALICE, inv.id, GUILD)
        return inv

    def check(self, text, natural, channel=LOUNGE):
        d100(natural)
        plan = plan_check(self.conn, ALICE, GUILD, channel, text)
        return self.rolls.roll_check(plan, ALICE, guild_id=GUILD, channel_id=channel)

    def test_p60_worked_example_end_to_end(self):
        dirk = self.ready("Dirk", "pulp")
        self.inv.set_skill(ALICE, dirk.id, "Dodge", 35)
        roll = self.check("Dodge", 63)
        self.assertEqual(roll.rules.ruleset, "pulp")
        res = self.rolls.spend_luck(ALICE, roll.id, "extreme")
        self.assertEqual((res.roll.effective, res.roll.effective_level, res.luck_before, res.luck_after),
                         (7, L.EXTREME, 60, 4))

    def test_p62_pulp_roll_upgraded_with_luck_is_not_improvement_eligible(self):
        for name, ruleset, expected in (("Dirk", "pulp", False), ("Ada", "coc7e", True)):
            with self.subTest(ruleset=ruleset):
                inv = self.ready(name, ruleset)
                self.inv.set_skill(ALICE, inv.id, "Spot Hidden", 60)
                roll = self.check("Spot Hidden", 45)                  # natural Regular success
                self.assertTrue(roll.improvement_eligible)
                r = self.rolls.spend_luck(ALICE, roll.id, "hard").roll
                self.assertEqual((r.effective_level, r.luck_spent), (L.HARD, 15))
                self.assertEqual(r.improvement_eligible, expected)

    def test_standalone_profile_follows_the_rolling_investigator(self):
        self.ready("Dirk", "pulp")
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "STR")
        self.assertEqual(plan.rules, standalone_profile("pulp"))
        self.assertTrue(plan.rules.luck_spending)
        self.assertEqual(plan_check(self.conn, ALICE, GUILD, LOUNGE, "45").rules, STANDALONE_PROFILE)
        self.ready("Ada", "coc7e")                                    # control
        self.assertEqual(plan_check(self.conn, ALICE, GUILD, LOUNGE, "STR").rules, STANDALONE_PROFILE)
        self.assertEqual(STANDALONE_PROFILE, CampaignRules(luck_spending=True))

    def test_p70_campaign_luck_cap_reaches_the_roll(self):
        ada = self.ready("Ada", "coc7e")
        self.inv.set_skill(ALICE, ada.id, "Spot Hidden", 60)
        camp = self.camps.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
        self.camps.invite(KEEPER, camp.id, ALICE)
        self.camps.join(ALICE, camp.id, ada.id)
        self.camps.set_rules(KEEPER, camp.id, luck_spending=True, luck_cap=10)
        roll = self.check("Spot Hidden", 47, channel=TABLE)
        self.assertEqual(roll.rules.luck_cap, 10)
        self.assertEqual(self.rolls.luck_status(ALICE, roll.id).reason, "luck_over_cap")
        with self.assertRaises(InvalidState):                               # refused with the message, not a crash
            self.rolls.spend_luck(ALICE, roll.id, "hard")
        self.camps.set_rules(KEEPER, camp.id, luck_cap=0)                # control: no cap
        roll = self.check("Spot Hidden", 47, channel=TABLE)
        st = self.rolls.luck_status(ALICE, roll.id)
        self.assertEqual((st.reason, [o.cost for o in st.options]), (None, [17, 35]))


# --- campaigns ---------------------------------------------------------------------------------

class CampaignProfileTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.camps = CampaignService(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_new_campaign_takes_default_ruleset(self):
        with env("coc7e"):
            c = self.camps.create(KEEPER, "Standard")
        self.assertEqual(self.camps.rules(KEEPER, c.id), (1, CampaignRules()))       # control: unchanged
        with env("pulp"):
            p = self.camps.create(KEEPER, "Pulp")
        self.assertEqual(self.camps.rules(KEEPER, p.id), (1, CampaignRules(ruleset="pulp", luck_spending=True)))

    def test_rules_note_names_pulp_and_cap(self):
        self.assertEqual(rules_note("Masks", 1, CampaignRules()), "Masks · rules v1")                 # control
        self.assertEqual(rules_note("Masks", 2, CampaignRules(ruleset="pulp", luck_spending=True, luck_cap=10)),
                         "Masks · rules v2 · Pulp Cthulhu, Luck spending on, Luck cap 10")
        self.assertEqual(rules_note("Masks", 3, CampaignRules(luck_spending=True, luck_cap=25)),
                         "Masks · rules v3 · Luck spending on, Luck cap 25")


if __name__ == "__main__":
    unittest.main()
