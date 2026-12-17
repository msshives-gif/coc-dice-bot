"""Fix round 1 (items FX1-FX14; rules in docs/PULP.md), service side: one class pin per item.

Each test names the class it pins and plants at least one member that is not one of the reviewers'
listed inputs. Expected values: book pages via docs/PULP.md (items cited), the review thread's repair
statements, and for FX14 the upstream serializer at 28dc1fe (typed below from that code).
"""
import json
import sqlite3
import unittest

from cocbot.campaigns.checks import rules_note
from cocbot.campaigns.rules import CampaignRules, from_json, validate, RulesError
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvalidState, InvestigatorService, ValidationError
from cocbot.db import repo_investigators as repo
from cocbot.occupations import catalogue
from cocbot.occupations.service import (
    ArchetypeRejected,
    BatchRejected,
    CreationService,
    archetype_skill_keys,
    load_archetype_points,
    load_points,
)
from cocbot.occupations import service as occ_service
from cocbot.pulp import data as pulp_data
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService
from tests.helpers import SeqRandom, fresh_db

KEEPER, ALICE, BOB, CAROL = "100", "1001", "1002", "1003"
GUILD, CH = 42, 5001
# APP 50 and DEX 70 are below / inside the core range 70-95 (docs/PULP.md 1.3)
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
CHAR_COLS = ("char_str", "char_con", "char_siz", "char_dex", "char_app", "char_int", "char_pow", "char_edu")


def codes(msgs):
    return [getattr(m, "code", None) for m in msgs]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        catalogue.sync_builtin(self.conn, catalogue.PULP_CATALOGUE_PATH, scope=catalogue.SCOPE_PULP)
        self.inv = InvestigatorService(self.conn)
        self.svc = CreationService(self.conn)
        self.pulp = PulpService(self.conn)
        self.camps = CampaignService(self.conn)

    def tearDown(self):
        self.conn.close()

    def draft(self, user=ALICE, name="Ada", ruleset="pulp", chars=FULL, **bio):
        inv = self.inv.create(user, name, ruleset=ruleset, **bio)
        if chars:
            self.inv.set_characteristics(user, inv.id, chars)
        return self.inv.get(user, inv.id)

    def author(self, inv, user=ALICE, other_pick="climb"):
        """Pulp Author (p. 26): slot 3 Natural World/Occult, slot 7 any one skill."""
        self.svc.set_occupation(user, inv.id, "pulp_author")
        self.svc.set_pick(user, inv.id, 3, 0, "occult")
        return self.svc.set_pick(user, inv.id, 7, 0, other_pick)

    def get(self, inv, user=ALICE):
        return self.inv.get(user, inv.id)

    def ready(self, user, name, ruleset, talents=()):
        inv = self.draft(user, name, ruleset)
        if talents:
            self.pulp.set_creation_talents(user, inv.id, list(talents))
        inv = self.inv.finalize(user, inv.id)
        self.inv.select(user, inv.id, everywhere=True)
        return inv

    def campaign(self, ruleset="pulp", **rules):
        camp = self.camps.create(KEEPER, "Night", channel_id=CH, guild_id=GUILD)
        self.camps.set_rules(KEEPER, camp.id, ruleset=ruleset, **rules)
        return camp

    def seat(self, camp, user, inv):
        self.camps.invite(KEEPER, camp.id, user)
        return self.camps.join(user, camp.id, inv.id)


# --- FX1 core characteristic provenance -------------------------------------------------------------

class CoreProvenanceTests(Base):
    """Class: the core value is not a core roll when the archetype/core is set over filled characteristics."""

    def test_core_set_over_hand_entered_values_is_pending_and_blocks_finishing(self):
        """CX12 replaced FX1's below-70 error: the stored pending flag blocks finishing, not the value."""
        hero = self.draft()                                         # planted: APP 50 typed by hand
        self.author(hero)
        r = self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")
        self.assertTrue(r.core_unrolled)
        self.assertEqual((r.core_reroll, r.previous_core), (("APP",), None))
        self.assertTrue(self.get(hero).core_pending)
        self.assertIn("core_pending", codes(self.svc.check(ALICE, hero.id).errors))
        with self.assertRaises(InvalidState):
            self.inv.finalize(ALICE, hero.id, confirm_unspent=True)
        # core-only re-roll: (1D6+13)x5 = (4+13)x5 = 85; nothing else moves
        after = self.inv.reroll_core(ALICE, hero.id, SeqRandom([4]))
        self.assertEqual(after.characteristics["APP"], 85)
        self.assertEqual({k: v for k, v in after.characteristics.items() if k != "APP"},
                         {k: v for k, v in FULL.items() if k not in ("APP", "LUCK")})
        self.assertFalse(after.core_pending)
        self.assertNotIn("core_pending", codes(self.svc.check(ALICE, hero.id).errors))

    def test_core_moves_rerolls_the_old_core_on_standard_dice(self):
        hero = self.draft()
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")
        self.inv.reroll_core(ALICE, hero.id, SeqRandom([6]))        # APP 95
        r = self.pulp.set_archetype(ALICE, hero.id, "explorer", "DEX")   # core moves APP -> DEX
        self.assertTrue(r.core_unrolled)
        self.assertEqual((r.core_reroll, r.previous_core), (("DEX", "APP"), "APP"))
        # dice order: the new core's 1D6, then the old core's standard 3D6
        after = self.inv.reroll_core(ALICE, hero.id, SeqRandom([2, 3, 3, 3]), previous_core="APP")
        self.assertEqual((after.characteristics["DEX"], after.characteristics["APP"]), (75, 45))
        with self.assertRaises(ValidationError):
            self.inv.reroll_core(ALICE, hero.id, SeqRandom([1]), previous_core="LUCK")

    def test_same_core_changes_nothing_and_core_rolled_first_is_clean(self):
        hero = self.draft(chars=None)
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        rolled = self.inv.roll_characteristics(ALICE, hero.id, SeqRandom([3, 3, 3, 3, 3, 3, 3, 3, 1, 3, 3, 3, 3, 3,
                                                                          3, 3, 3, 3, 3, 3, 3, 3, 3]))
        self.assertEqual(rolled.characteristics["DEX"], 70)        # (1+13)x5: the core dice
        r = self.pulp.set_archetype(ALICE, hero.id, "explorer", "DEX")   # same core: nothing offered
        self.assertFalse(r.core_unrolled)
        self.assertEqual(r.core_reroll, ())
        self.assertEqual(self.get(hero).characteristics["DEX"], 70)
        self.assertFalse(self.get(hero).core_pending)
        # CX12: the value is a warning only; every value the core dice give and quick-fire 90 are clean
        self.assertEqual([v for v in range(0, 100) if not R.core_value_unusual(v)], [70, 75, 80, 85, 90, 95])
        self.assertFalse(R.core_value_unusual(None))

    def test_reroll_core_needs_a_pulp_draft_with_a_core(self):
        hero = self.draft()
        with self.assertRaises(InvalidState):
            self.inv.reroll_core(ALICE, hero.id, SeqRandom([1]))     # no core yet
        std = self.draft(BOB, "Bram", "coc7e")
        with self.assertRaises(InvalidState):
            self.inv.reroll_core(BOB, std.id, SeqRandom([1]))


# --- FX2 ruleset switch resets dependent state -------------------------------------------------------

class RulesetSwitchTests(Base):
    def test_pulp_to_7e_clears_everything_that_depends_on_the_ruleset(self):
        hero = self.draft()
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")
        key = archetype_skill_keys(self.conn, self.get(hero))[0]
        self.svc.allocate_archetype(ALICE, hero.id, {key: 20})
        self.pulp.set_creation_talents(ALICE, hero.id, ["mythos_knowledge", "keen_vision"])
        self.inv.set_low_pulp_hp(ALICE, hero.id, True)
        self.inv.set_resources(ALICE, hero.id, hp=5)
        self.assertEqual(self.get(hero).skills.get("cthulhu_mythos"), 10)
        sw = self.inv.switch_ruleset(ALICE, hero.id, "coc7e")
        self.assertEqual(set(sw.cleared), {"characteristics", "luck", "current_values", "archetype", "talents",
                                           "archetype_points", "low_pulp_hp", "occupation"})
        inv = sw.investigator
        self.assertEqual((inv.ruleset, inv.archetype_key, inv.core_characteristic, inv.low_pulp_hp, inv.talents,
                          inv.occupation_id, inv.luck, inv.hp_current, inv.creation_step),
                         ("coc7e", None, None, False, (), None, None, None, "characteristics"))
        self.assertTrue(all(v is None for v in inv.characteristics.values()))
        self.assertEqual(dict(inv.skills), {})                       # Mythos Knowledge's row went with it
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM investigator_skill_points WHERE investigator_id=?",
                                           (hero.id,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM investigator_occupation_picks "
                                           "WHERE investigator_id=?", (hero.id,)).fetchone()[0], 0)

    def test_standard_occupation_stays_but_pulp_only_skills_go(self):
        """Planted: a standard occupation kept across the switch, with points on Medium (Pulp-only; lane S
        made Lore a standard skill, so it is no longer the example)."""
        hero = self.draft()
        self.svc.set_occupation(ALICE, hero.id, "accountant")
        hero = self.get(hero)
        self.svc.allocate_batch(ALICE, hero.id, {"medium": (0, 20), "listen": (0, 10)})
        sw = self.inv.switch_ruleset(ALICE, hero.id, "coc7e")
        self.assertIn("ruleset_skills", sw.cleared)
        self.assertNotIn("occupation", sw.cleared)
        self.assertEqual(sw.investigator.occupation, "Accountant")
        self.assertEqual(set(load_points(self.conn, hero.id)), {"listen"})

    def test_same_ruleset_is_a_no_op_and_set_ruleset_keeps_its_contract(self):
        hero = self.draft()
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")
        sw = self.inv.switch_ruleset(ALICE, hero.id, "pulp")
        self.assertEqual(sw.cleared, ())
        self.assertEqual(sw.investigator.archetype_key, "beefcake")
        inv = self.inv.set_ruleset(ALICE, hero.id, "coc7e")          # the old entry point returns the hero
        self.assertEqual((inv.ruleset, inv.archetype_key), ("coc7e", None))


# --- FX3 one gate for campaign and investigator ruleset -----------------------------------------------

class RulesetGateTests(Base):
    def test_join_refused_across_rulesets_unless_allowed(self):
        bram = self.ready(BOB, "Bram", "coc7e")
        camp = self.campaign("pulp")
        with self.assertRaises(InvalidState) as e:
            self.seat(camp, BOB, bram)
        self.assertEqual(e.exception.args[0].code, "join_ruleset_mismatch")
        self.camps.set_rules(KEEPER, camp.id, allow_other_ruleset=True)
        self.assertEqual(self.camps.join(BOB, camp.id, bram.id), "active")
        self.assertIn("join_ruleset_mixed", codes(self.camps.join_warnings(camp.id, bram)))
        self.assertIn("other rulesets allowed", rules_note("Night", 3, self.camps.channel_rules(camp.id)[1]))

    def test_approval_rechecks_after_the_campaign_changed(self):
        """Planted: a request made while the rulesets matched, approved after the campaign switched."""
        ada = self.ready(ALICE, "Ada", "pulp")
        camp = self.campaign("pulp")
        self.assertEqual(self.camps.join(ALICE, camp.id, ada.id), "requested")
        self.camps.set_rules(KEEPER, camp.id, ruleset="coc7e")        # no active participant yet: allowed
        with self.assertRaises(InvalidState) as e:
            self.camps.approve(KEEPER, camp.id, ALICE)
        self.assertEqual(e.exception.args[0].code, "join_ruleset_mismatch")

    def test_ruleset_change_and_turning_the_rule_off_refused_with_mixed_participants(self):
        ada = self.ready(ALICE, "Ada", "pulp")
        camp = self.campaign("pulp")
        self.assertEqual(self.seat(camp, ALICE, ada), "active")
        with self.assertRaises(InvalidState) as e:
            self.camps.set_rules(KEEPER, camp.id, ruleset="coc7e")
        self.assertEqual(e.exception.args[0].code, "rules_ruleset_mixed")
        self.assertEqual(self.camps.channel_rules(camp.id)[1].ruleset, "pulp")
        v, rules = self.camps.set_rules(KEEPER, camp.id, ruleset="coc7e", allow_other_ruleset=True)
        self.assertEqual((rules.ruleset, rules.allow_other_ruleset), ("coc7e", True))
        with self.assertRaises(InvalidState):                          # planted: switching the rule off
            self.camps.set_rules(KEEPER, camp.id, allow_other_ruleset=False)
        self.camps.set_rules(KEEPER, camp.id, critical_max=2)          # unrelated edits still work

    def test_rule_field_is_validated_like_the_other_fork_fields(self):
        self.assertTrue(validate({"allow_other_ruleset": True}).allow_other_ruleset)
        for bad in (1, "yes", None):
            with self.subTest(bad=bad), self.assertRaises(RulesError):
                validate({"allow_other_ruleset": bad})
        self.assertFalse(from_json('{"schema": 1}').allow_other_ruleset)


# --- FX4 every skill writer respects the manual-value gate ---------------------------------------------

class ManualGateTests(Base):
    def test_archetype_allocation_refuses_an_unreconciled_value(self):
        hero = self.draft()
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")
        key = archetype_skill_keys(self.conn, self.get(hero))[0]
        self.inv.set_skill(ALICE, hero.id, key, 61)                    # typed before the occupation
        self.author(hero)
        with self.assertRaises(InvalidState) as e:
            self.svc.allocate_archetype(ALICE, hero.id, {key: 20})
        self.assertEqual(e.exception.args[0].code, "reconcile_first")
        self.assertEqual(self.get(hero).skills[key], 61)
        self.assertEqual(load_archetype_points(self.conn, hero.id), {})

    def test_talent_start_never_replaces_a_hand_entered_value_during_creation(self):
        """Planted: the award path (not the creation set) and a value typed after the talent."""
        hero = self.draft()
        self.inv.set_skill(ALICE, hero.id, "cthulhu_mythos", 5)
        with self.assertRaises(InvalidState) as e:       # since CX6 the award path refuses any draft outright
            self.pulp.add_talent(ALICE, hero.id, "mythos_knowledge", "pulp", "award")
        self.assertEqual(e.exception.args[0].code, "pulp_talent_draft")
        with self.assertRaises(InvalidState):
            self.pulp.set_creation_talents(ALICE, hero.id, ["mythos_knowledge", "keen_vision"])
        self.assertEqual(self.get(hero).skills["cthulhu_mythos"], 5)
        self.inv.set_skill(ALICE, hero.id, "cthulhu_mythos", None)
        self.pulp.set_creation_talents(ALICE, hero.id, ["mythos_knowledge", "keen_vision"])
        self.assertEqual(self.get(hero).skills["cthulhu_mythos"], 10)
        self.inv.set_skill(ALICE, hero.id, "cthulhu_mythos", 12)        # typed after the talent
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")             # any later re-sync
        self.assertEqual(self.get(hero).skills["cthulhu_mythos"], 12)

    def test_finished_hero_keeps_the_higher_value(self):
        hero = self.draft()
        self.inv.finalize(ALICE, hero.id)
        self.inv.set_skill(ALICE, hero.id, "cthulhu_mythos", 15)
        ch = self.pulp.add_talent(ALICE, hero.id, "mythos_knowledge", "pulp", "award")
        self.assertEqual((ch.skill_changes, self.get(hero).skills["cthulhu_mythos"]), ((), 15))
        other = self.draft(BOB, "Bo")
        self.inv.finalize(BOB, other.id)
        self.inv.set_skill(BOB, other.id, "cthulhu_mythos", 5)
        self.pulp.add_talent(BOB, other.id, "mythos_knowledge", "pulp", "award")
        self.assertEqual(self.get(other, BOB).skills["cthulhu_mythos"], 10)

    def test_reconcile_convert_counts_archetype_points(self):
        hero = self.draft()
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")
        key = archetype_skill_keys(self.conn, self.get(hero))[0]
        self.svc.allocate_archetype(ALICE, hero.id, {key: 20})
        base = self.get(hero).skills[key] - 20
        # a hand-entered value left over from before this fix (no writer can make one now)
        self.conn.execute("UPDATE investigator_skills SET value=?, source='manual' WHERE investigator_id=? "
                          "AND skill_key=?", (base + 50, hero.id, key))
        self.conn.commit()
        self.svc.reconcile(ALICE, hero.id, key, "convert")
        o, i = load_points(self.conn, hero.id)[key]
        self.assertEqual((o + i, load_archetype_points(self.conn, hero.id)[key]), (30, 20))
        self.assertEqual(self.get(hero).skills[key], base + 50)


# --- FX5 Pulp-only skills unreachable for a standard 7e investigator -----------------------------------

class PulpSkillTests(Base):
    def test_every_write_path_refuses_a_pulp_only_skill(self):
        std = self.draft(BOB, "Bram", "coc7e")
        with self.assertRaises(ValidationError) as e:
            self.inv.set_skill(BOB, std.id, "念力", 20)                # planted: zh alias of Telekinesis
        self.assertEqual(e.exception.args[0].code, "skill_not_in_ruleset")
        self.svc.set_occupation(BOB, std.id, "accountant")
        std = self.get(std, BOB)
        for call in (lambda: self.svc.allocate(BOB, std.id, "telekinesis", 0, 10),
                     lambda: self.svc.allocate_batch(BOB, std.id, {"medium": (0, 10)}),
                     lambda: self.svc.preview_batch(std, {"psychometry": (0, 10)})):
            with self.assertRaises(ValidationError) as e:
                call()
            self.assertEqual(e.exception.args[0].code, "skill_not_in_ruleset")
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                          "VALUES (?, 'divination', '', 30, 'manual')", (std.id,))
        self.conn.commit()
        with self.assertRaises(ValidationError):
            self.svc.reconcile(BOB, std.id, "divination", "convert")
        self.assertEqual(load_points(self.conn, std.id), {})
        self.assertFalse(occ_service.skill_offered(self.conn, "coc7e", "clairvoyance"))
        self.assertTrue(occ_service.skill_offered(self.conn, "pulp", "clairvoyance"))
        self.assertTrue(occ_service.skill_offered(self.conn, "coc7e", "lore"))      # lane S: standard, uncommon
        self.assertTrue(occ_service.skill_offered(self.conn, "coc7e", "listen"))
        self.inv.set_skill(ALICE, self.draft().id, "clairvoyance", 20)    # control: a Pulp hero may


# --- FX6 switching a campaign to Pulp turns Luck spending on ------------------------------------------

class LuckSpendingTests(Base):
    def test_switch_to_pulp_turns_luck_spending_on_unless_set(self):
        camp = self.camps.create(KEEPER, "A")
        self.camps.set_rules(KEEPER, camp.id, ruleset="coc7e", luck_spending=False)   # whatever the env default
        self.assertTrue(self.camps.set_rules(KEEPER, camp.id, ruleset="pulp")[1].luck_spending)
        other = self.camps.create(KEEPER, "B")
        self.camps.set_rules(KEEPER, other.id, ruleset="coc7e", luck_spending=False)
        self.assertFalse(self.camps.set_rules(KEEPER, other.id, ruleset="pulp", luck_spending=False)[1].luck_spending)
        # planted: an edit that keeps the ruleset leaves the Keeper's choice alone
        self.assertFalse(self.camps.set_rules(KEEPER, other.id, ruleset="pulp", critical_max=2)[1].luck_spending)


# --- FX7 table actions respect their trigger -----------------------------------------------------------

class TriggerTests(Base):
    def test_scratch_refused_at_maximum_hit_points(self):
        ada = self.ready(ALICE, "Ada", "pulp")
        with self.assertRaises(InvalidState) as e:
            self.pulp.scratch(ALICE, SeqRandom([3]))
        self.assertEqual(e.exception.args[0].code, "pulp_scratch_full")
        self.assertEqual(self.get(ada).luck, 50)
        # planted: in a campaign, at the campaign's maximum
        camp = self.campaign("pulp")
        self.seat(camp, ALICE, ada)
        with self.assertRaises(InvalidState):
            self.pulp.scratch(ALICE, SeqRandom([3]), channel_id=CH)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pulp_events").fetchone()[0], 0)

    def test_stay_conscious_names_the_next_rounds_cost(self):
        self.ready(ALICE, "Ada", "pulp")
        self.assertEqual([self.pulp.stay_conscious(ALICE, n).next_round_cost for n in (1, 2, 3)], [2, 4, 8])


# --- FX8 low-pulp hit points: Pulp drafts only --------------------------------------------------------

class LowPulpTests(Base):
    def test_pulp_drafts_only(self):
        ada = self.ready(ALICE, "Ada", "pulp")
        with self.assertRaises(InvalidState):
            self.inv.set_low_pulp_hp(ALICE, ada.id, True)
        std = self.draft(BOB, "Bram", "coc7e")                         # planted: a 7e draft
        with self.assertRaises(InvalidState):
            self.inv.set_low_pulp_hp(BOB, std.id, True)
        hero = self.draft(CAROL, "Cora")
        self.assertTrue(self.inv.set_low_pulp_hp(CAROL, hero.id, True).low_pulp_hp)


# --- FX9 creation talents allowed per hero -------------------------------------------------------------

class TalentsAllowedTests(Base):
    def test_per_hero_setting_drives_creation_and_finish(self):
        hero = self.draft()
        self.assertEqual(hero.creation_talents, 2)
        self.inv.set_talents_allowed(ALICE, hero.id, 3)
        r = self.pulp.set_creation_talents(ALICE, hero.id, ["keen_vision", "resilient", "lucky"])
        self.assertEqual(r.problems, ())
        with self.assertRaises(ValidationError):
            self.pulp.set_creation_talents(ALICE, hero.id, ["keen_vision", "resilient", "lucky", "hardened"])
        self.author(hero)
        self.assertNotIn("talents_too_few", codes(self.svc.check(ALICE, hero.id).errors))
        self.inv.set_talents_allowed(ALICE, hero.id, 4)
        self.assertIn("talents_too_few", codes(self.svc.check(ALICE, hero.id).errors))
        for bad in (5, -1):
            with self.assertRaises(ValidationError):
                self.inv.set_talents_allowed(ALICE, hero.id, bad)
        std = self.draft(BOB, "Bram", "coc7e")
        with self.assertRaises(InvalidState):
            self.inv.set_talents_allowed(BOB, std.id, 3)

    def test_required_talent_only_when_a_talent_is_allowed(self):
        cold = pulp_data.archetype("cold_blooded")
        self.assertEqual(R.talent_problems([], cold, 0), ([], []))
        errs, _ = R.talent_problems(["keen_vision"], cold, 1)           # planted: one allowed, wrong one
        self.assertEqual(codes(errs), ["talent_required_missing"])
        self.assertEqual(R.talent_problems(["hardened"], cold, 1), ([], []))

    def test_campaign_talent_number_is_a_join_warning(self):
        ada = self.ready(ALICE, "Ada", "pulp", talents=["keen_vision", "resilient"])
        camp = self.campaign("pulp", pulp_talents=3)
        self.assertEqual(codes(self.camps.join_warnings(camp.id, ada)), ["join_talents_differ"])
        self.assertEqual(self.seat(camp, ALICE, ada), "active")         # a warning, not a block
        self.assertEqual(self.camps.join_warnings(camp.id, ada)[0].params["n"], 3)

    def test_finished_hero_setting_is_frozen(self):
        ada = self.ready(ALICE, "Ada", "pulp")
        with self.assertRaises(InvalidState):
            self.inv.set_talents_allowed(ALICE, ada.id, 3)


# --- FX10 Psychic Power gives one psychic skill ---------------------------------------------------------

class PsychicTests(Base):
    def test_points_on_more_psychic_skills_than_talents_warn(self):
        hero = self.draft()
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")
        self.pulp.set_creation_talents(ALICE, hero.id, ["psychic_power", "keen_vision"])
        self.svc.allocate_batch(ALICE, hero.id, {"medium": (0, 10)})
        w = codes(self.svc.check(ALICE, hero.id).warnings)
        self.assertNotIn("warn_psychic_many", w)
        self.assertIn("warn_psychic_route", w)                         # Beefcake Author: not a psychic route
        self.svc.allocate_batch(ALICE, hero.id, {"psychometry": (0, 10)})        # planted: two, one more than 1
        many = [m for m in self.svc.check(ALICE, hero.id).warnings if m.code == "warn_psychic_many"]
        self.assertEqual((many[0].params["n"], many[0].params["allowed"]), (2, 1))
        self.svc.allocate_batch(ALICE, hero.id, {"clairvoyance": (0, 5)})
        many = [m for m in self.svc.check(ALICE, hero.id).warnings if m.code == "warn_psychic_many"]
        self.assertEqual(many[0].params["n"], 3)

    def test_route_archetype_or_occupation(self):
        self.assertTrue(R.psychic_route_ok("mystic", "pulp_author"))
        self.assertTrue(R.psychic_route_ok("beefcake", "pulp_yogi"))
        self.assertTrue(R.psychic_route_ok(None, "occultist"))
        self.assertTrue(R.psychic_route_ok("beefcake", "pulp_occultist"))
        self.assertFalse(R.psychic_route_ok("beefcake", "pulp_author"))
        hero = self.draft()
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "mystic")
        self.pulp.set_creation_talents(ALICE, hero.id, ["psychic_power", "keen_vision"])
        self.assertNotIn("warn_psychic_route", codes(self.svc.check(ALICE, hero.id).warnings))


# --- FX11 Pulp age 15-90 ---------------------------------------------------------------------------------

class AgeTests(Base):
    def test_pulp_age_range_on_every_writer(self):
        for bad in (14, 91):
            with self.subTest(age=bad), self.assertRaises(ValidationError):
                self.inv.create(ALICE, f"A{bad}", ruleset="pulp", age=bad)
        self.assertEqual(self.inv.create(ALICE, "Low", ruleset="pulp", age=15).age, 15)
        hero = self.inv.create(ALICE, "High", ruleset="pulp", age=90)
        with self.assertRaises(ValidationError):
            self.inv.update_bio(ALICE, hero.id, age=10)
        self.assertEqual(self.inv.create(BOB, "Kid", ruleset="coc7e", age=10).age, 10)   # control
        kid = self.inv.create(CAROL, "Teen", ruleset="coc7e", age=12)                 # planted: the switch
        with self.assertRaises(ValidationError) as e:
            self.inv.set_ruleset(CAROL, kid.id, "pulp")
        self.assertEqual(e.exception.args[0].code, "pulp_age_range")
        self.assertEqual(self.get(kid, CAROL).ruleset, "coc7e")


# --- FX12 the database rejects an unknown ruleset ---------------------------------------------------------

class RulesetTriggerTests(Base):
    def test_insert_and_update_rejected(self):
        hero = self.draft()
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO investigators (owner_user_id, name, status, ruleset) "
                              "VALUES ('9', 'X', 'draft', 'Pulp')")           # planted: wrong case
        with self.assertRaises(sqlite3.IntegrityError):
            repo.update(self.conn, hero.id, {"ruleset": "dnd"})
        self.conn.rollback()
        self.assertEqual(self.get(hero).ruleset, "pulp")
        repo.update(self.conn, hero.id, {"name": "Ada B"})              # other updates unaffected
        self.conn.commit()


# --- FX13 campaign Luck recovery: active campaigns, recorded once ------------------------------------------

class RecoveryTests(Base):
    def setUp(self):
        super().setUp()
        self.ada = self.ready(ALICE, "Ada", "pulp")
        self.cora = self.ready(CAROL, "Cora", "pulp")
        self.camp = self.campaign("pulp")
        self.seat(self.camp, ALICE, self.ada)
        self.seat(self.camp, CAROL, self.cora)

    def null_luck(self, inv):
        self.conn.execute("UPDATE campaign_investigators SET luck=NULL WHERE investigator_id=?", (inv.id,))
        self.conn.commit()

    def test_everyone_skipped_replays_the_first_result(self):
        self.null_luck(self.ada)
        self.null_luck(self.cora)
        first = self.pulp.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([]), request_id="s1")
        self.assertEqual((first.results, first.skipped, first.replayed), ((), (self.ada.id, self.cora.id), False))
        self.conn.execute("UPDATE campaign_investigators SET luck=40 WHERE investigator_id=?", (self.ada.id,))
        self.conn.commit()
        again = self.pulp.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([90, 1, 1]), request_id="s1")
        self.assertEqual((again.results, again.skipped, again.replayed), ((), (self.ada.id, self.cora.id), True))

    def test_partial_skip_replays_results_and_skipped(self):
        """Planted: one skipped, one rolled; the replay must return both lists."""
        self.null_luck(self.cora)
        first = self.pulp.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([90, 2, 3]), request_id="s2")
        again = self.pulp.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([1, 1]), request_id="s2")
        self.assertTrue(again.replayed)
        self.assertEqual(again.skipped, (self.cora.id,))
        self.assertEqual([(r.investigator_id, r.luck_after, r.event_id) for r in again.results],
                         [(r.investigator_id, r.luck_after, r.event_id) for r in first.results])
        with self.assertRaises(InvalidState):                          # same id for a personal action
            self.pulp.ignore_fumble(ALICE, request_id="s2")

    def test_only_an_active_campaign(self):
        self.conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (self.camp.id,))
        self.conn.commit()
        with self.assertRaises(InvalidState) as e:
            self.pulp.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([90, 1, 1]))
        self.assertEqual(e.exception.args[0].code, "pulp_campaign_inactive")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pulp_events").fetchone()[0], 0)


# --- FX14 stored rule profiles stay readable by upstream code ----------------------------------------------

class ProfileJsonTests(unittest.TestCase):
    # Typed from upstream CampaignRules.to_json at 28dc1fe: json.dumps({"schema": 1, **asdict(self)},
    # sort_keys=True) over critical_max, fumble, roll_visibility, luck_spending.
    UPSTREAM_RAW = '{"critical_max": 1, "fumble": "raw", "luck_spending": false, "roll_visibility": "public", "schema": 1}'
    UPSTREAM_STANDALONE = ('{"critical_max": 1, "fumble": "raw", "luck_spending": true, '
                           '"roll_visibility": "public", "schema": 1}')

    def test_default_fork_fields_serialize_as_upstream(self):
        self.assertEqual(CampaignRules().to_json(), self.UPSTREAM_RAW)
        self.assertEqual(CampaignRules(luck_spending=True).to_json(), self.UPSTREAM_STANDALONE)
        planted = CampaignRules(critical_max=3, fumble="only_100", roll_visibility="private")
        self.assertEqual(set(json.loads(planted.to_json())), {"schema", "critical_max", "fumble", "roll_visibility",
                                                              "luck_spending"})

    def test_non_default_fork_fields_are_kept_and_round_trip(self):
        r = CampaignRules(ruleset="pulp", luck_spending=True, pulp_talents=3, allow_other_ruleset=True)
        self.assertEqual(json.loads(r.to_json()), {"schema": 1, "critical_max": 1, "fumble": "raw",
                                                   "luck_spending": True, "roll_visibility": "public",
                                                   "ruleset": "pulp", "pulp_talents": 3,
                                                   "allow_other_ruleset": True})
        self.assertEqual(from_json(r.to_json()), r)


if __name__ == "__main__":
    unittest.main()
