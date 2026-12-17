"""Closing fix round (items CX1-CX16 of the fix-round-2 review thread), service and text side.

One class pin per item, each with a planted member that is not one of the reviewers' inputs. Expected
values: the book via docs/PULP.md (items cited), the review thread's repair statements, the
repository's data files for the longest cases (CX4), and for CX10 the standard 7e answer at 28dc1fe
(cocbot/characters/check_target.py there: "Unknown skill or characteristic: `<text>`.").
"""
import dataclasses
import os
import random
import re
import sqlite3
import unittest
from unittest import mock

from cocbot.campaigns import checks as CK
from cocbot.characters.check_target import CheckTargetError, resolve_check_target
from cocbot.characters.service import InvalidState
from cocbot.i18n import render
from cocbot.pulp import data as pulp_data
from cocbot.pulp import rules as R
from cocbot.pulp.service import CampaignRecovery, PulpActionResult
from cocbot.ui import pulp_text as T
from tests.helpers import SeqRandom
from tests.test_pulp_fixes import ALICE, BOB, CAROL, CH, FULL, GUILD, KEEPER, Base, codes

LANGS = ("en", "zh", "both")
UNKNOWN = "Unknown skill or characteristic: `{}`."        # 28dc1fe check_target.py, unchanged text


def no_default_env():
    return mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ""})


class Fix2Base(Base):
    def finished(self, user=ALICE, name="Ada", ruleset="pulp", talents=()):
        return self.ready(user, name, ruleset, talents)

    def events(self, camp_id, kind):
        return self.conn.execute("SELECT investigator_id, old_value, new_value FROM campaign_events "
                                 "WHERE campaign_id=? AND kind=? ORDER BY event_id", (camp_id, kind)).fetchall()


# --- CX2 the Keeper is told the capped heal ----------------------------------------------------------

class HealCapTests(Fix2Base):
    def test_campaign_heal_reports_the_gap_never_the_roll(self):
        hero = self.finished()
        camp = self.campaign()
        self.seat(camp, ALICE, hero)
        self.conn.execute("UPDATE campaign_investigators SET hp=23 WHERE campaign_id=?", (camp.id,))   # max 24
        self.conn.commit()
        res = self.pulp.heal(ALICE, "first_aid", SeqRandom([3]), guild_id=GUILD, channel_id=CH, request_id="h1")
        self.assertEqual((res.heal_amount, res.heal, res.hp_after, res.applied), (3, 1, 24, False))
        for lang in ("en", "zh"):
            self.assertIn(render("pp_heal_keeper", lang, tag=T.tag("manual"), amount=1), T.heal_text(res, lang))
        self.assertNotIn("add 3 HP", T.heal_text(res, "en"))

    def test_planted_stored_hp_above_the_maximum_gains_nothing(self):
        hero = self.finished()
        camp = self.campaign()
        self.seat(camp, ALICE, hero)
        self.conn.execute("UPDATE campaign_investigators SET hp=30 WHERE campaign_id=?", (camp.id,))
        self.conn.commit()
        res = self.pulp.heal(ALICE, "natural", guild_id=GUILD, channel_id=CH, request_id="h2")
        self.assertGreaterEqual(res.heal, 0)
        self.assertEqual(res.heal, 0)
        self.assertIn("add 0 HP", T.heal_text(res, "en"))


# --- CX3 the talents note belongs to Pulp campaigns ---------------------------------------------------

class JoinWarningTests(Fix2Base):
    def test_talents_note_only_in_a_pulp_campaign(self):
        hero = self.finished(talents=("keen_vision",))                 # 1 creation talent, campaigns say 2
        std = self.campaign("coc7e", allow_other_ruleset=True)
        self.assertEqual(codes(self.camps.join_warnings(std.id, hero)), ["join_ruleset_mixed"])
        pulp = self.camps.create(KEEPER, "Pulpy", channel_id=CH + 1, guild_id=GUILD)
        self.camps.set_rules(KEEPER, pulp.id, ruleset="pulp")
        self.assertEqual(codes(self.camps.join_warnings(pulp.id, hero)), ["join_talents_differ"])

    def test_planted_keeper_approved_request_in_a_7e_campaign(self):
        hero = self.finished(BOB, "Bo", talents=("hardened",))
        std = self.campaign("coc7e", allow_other_ruleset=True)
        self.assertEqual(self.camps.join(BOB, std.id, hero.id), "requested")
        self.assertEqual(self.camps.approve(KEEPER, std.id, BOB), "active")
        self.assertNotIn("join_talents_differ", codes(self.camps.join_warnings(std.id, self.get(hero, BOB))))


# --- CX5 the Keeper's recovery row adds up -----------------------------------------------------------

class RecoveryRowTests(Fix2Base):
    def _sum_check(self, text, gain, heroes=1):
        rows = [l for l in text.split("\n") if l.startswith("• ")]
        self.assertEqual(len(rows), heroes, text)        # DX9: a table with no row must not pass
        for row in rows:
            terms = re.search(r"[(（]([0-9 +]+)[)）]", row).group(1)
            self.assertEqual(sum(int(x) for x in terms.split("+")), gain, row)

    def test_row_terms_add_up_on_both_branches_with_lucky(self):
        hero = self.finished(talents=("lucky", "keen_vision"))
        camp = self.campaign()
        self.seat(camp, ALICE, hero)
        self.conn.execute("UPDATE campaign_investigators SET luck=80 WHERE campaign_id=?", (camp.id,))
        self.conn.commit()
        # planted: 1D100 50 is not above 80, so 1D10+5: 4 + 5, Lucky 7 -> 16
        rec = self.pulp.recover_luck_campaign(KEEPER, camp.id, SeqRandom([50, 4, 7]), request_id="r1")
        self.assertEqual(rec.results[0].luck_gain, 16)
        for lang in LANGS:
            text = T.recovery_table(rec, "Night", lang)
            self._sum_check(text, 16)
        en = T.recovery_table(rec, "Night", "en")
        self.assertIn("1D10+5 + 1D10 (4 + 5 + 7) = +16", en)
        self.assertIn("🤖 Auto · **Lucky** (", en)                     # lane T1: the Lucky die, tagged, own line
        # 2D10+10 branch: Luck 96, 1D100 99 -> 3 + 3 + 10, Lucky 2 -> 18 (Luck stops at 99)
        rec = self.pulp.recover_luck_campaign(KEEPER, camp.id, SeqRandom([99, 3, 3, 2]), request_id="r2")
        for lang in LANGS:
            self._sum_check(T.recovery_table(rec, "Night", lang), 18)


# --- CX6 talent changes after creation are recorded ----------------------------------------------------

class TalentChangeTests(Fix2Base):
    def test_drafts_are_refused_both_ways(self):
        hero = self.draft()
        self.pulp.set_creation_talents(ALICE, hero.id, ["keen_vision"])
        with self.assertRaises(InvalidState) as e:
            self.pulp.add_talent(ALICE, hero.id, "insane_strength", "insane", "insanity")
        self.assertEqual(e.exception.args[0].code, "pulp_talent_draft")
        with self.assertRaises(InvalidState) as e:                     # planted: removal of a creation talent
            self.pulp.remove_talent(ALICE, hero.id, "keen_vision")
        self.assertEqual(e.exception.args[0].code, "pulp_talent_draft")
        self.assertEqual(self.get(hero).talents, ("keen_vision",))

    def test_every_active_campaign_gets_an_audited_event(self):
        hero = self.finished()
        one = self.campaign()
        self.seat(one, ALICE, hero)
        two = self.camps.create(KEEPER, "Second", channel_id=CH + 1, guild_id=GUILD)
        self.camps.set_rules(KEEPER, two.id, ruleset="pulp")
        self.seat(two, ALICE, hero)
        change = self.pulp.add_talent(ALICE, hero.id, "keen_vision", "pulp", "award")
        self.assertEqual(sorted(change.campaigns), sorted([one.id, two.id]))
        for camp in (one, two):
            self.assertEqual([tuple(r) for r in self.events(camp.id, "pulp_talent_add")],
                             [(hero.id, None, "Keen Vision")])
        change = self.pulp.remove_talent(ALICE, hero.id, "keen_vision")
        self.assertEqual([tuple(r) for r in self.events(one.id, "pulp_talent_remove")], [(hero.id, "Keen Vision", None)])
        # the Keeper reads it in the history in both languages
        hist = self.camps.history(KEEPER, one.id)
        from cocbot.ui.keeper_text import event_line
        lines = [event_line(ev, "en") for ev in hist]
        self.assertTrue(any("talent added: Keen Vision" in l for l in lines), lines)
        self.assertTrue(any("移除天赋：Keen Vision" in event_line(ev, "zh") for ev in hist))

    def test_control_no_campaign_no_event(self):
        hero = self.finished()
        change = self.pulp.add_talent(ALICE, hero.id, "insane_strength", "insane", "insanity")
        self.assertEqual(change.campaigns, ())
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM campaign_events WHERE kind LIKE 'pulp_talent%'")
                         .fetchone()[0], 0)


# --- CX9 wounds with stored hit points above the maximum ----------------------------------------------

class WoundTests(unittest.TestCase):
    def test_above_the_maximum_counts_as_the_maximum(self):
        w = R.wound_outcome(10, 15, 3)                                  # planted: direct call
        self.assertEqual((w.outcome, w.hp_before, w.hp_after, w.max_hp), ("hurt", 10, 7, 10))
        self.assertEqual(R.wound_outcome(24, 40, 12).outcome, "con_roll")   # half of 24 from 24
        self.assertEqual(R.wound_outcome(24, 40, 24).outcome, "dead")
        with self.assertRaises(ValueError):
            R.wound_outcome(10, -1, 3)


# --- CX10 skills under the ruleset in force -------------------------------------------------------------

class SkillRulesetTests(Fix2Base):
    # lane S: Lore left this list (migration 104: an uncommon standard skill, Keeper Rulebook p. 56)
    PULP_ONLY = ("念力", "念动力", "clairvoyance", "千里眼", "psychometry", "Telekinesis")

    def test_standard_7e_hero_gets_the_28dc1fe_answer(self):
        std = self.finished(BOB, "Bo", "coc7e")
        for text in self.PULP_ONLY:
            with self.subTest(text=text), self.assertRaises(CheckTargetError) as e:
                resolve_check_target(self.conn, BOB, GUILD, text)
            self.assertEqual(str(e.exception), UNKNOWN.format(text))
        # control: a standard skill still resolves, with its standard base
        self.assertEqual(resolve_check_target(self.conn, BOB, GUILD, "computer use").value, 5)
        self.assertEqual(std.ruleset, "coc7e")

    def test_pulp_hero_rolls_all_91(self):
        self.finished()
        keys = [r[0] for r in self.conn.execute("SELECT key FROM skill_defs ORDER BY key")]
        self.assertEqual(len(keys), 91)                                # 85 standard (002) + 6 Pulp (100)
        for key in keys:
            with self.subTest(key=key):
                self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, key).key, key)

    def test_no_investigator_uses_the_campaign_then_the_default(self):
        with no_default_env():
            with self.assertRaises(CheckTargetError) as e:             # outside campaigns: default 7e
                CK.plan_check(self.conn, CAROL, GUILD, None, "telekinesis")
            self.assertEqual(str(e.exception), UNKNOWN.format("telekinesis"))
            self.assertEqual(CK.check_ruleset(self.conn, CAROL, GUILD, None), "coc7e")
            std = self.campaign("coc7e")                               # planted: no hero in a 7e campaign channel
            with self.assertRaises(CheckTargetError):
                CK.plan_check(self.conn, KEEPER, GUILD, CH, "念力")
            self.camps.set_rules(KEEPER, std.id, ruleset="pulp")
            plan = CK.plan_check(self.conn, KEEPER, GUILD, CH, "telekinesis")
            self.assertEqual((plan.target.key, plan.target.value), ("telekinesis", 0))   # base 00 (docs/PULP.md 1.16)
            self.assertEqual(CK.check_ruleset(self.conn, KEEPER, GUILD, CH), "pulp")
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            self.assertEqual(CK.plan_check(self.conn, CAROL, GUILD, None, "telekinesis").target.value, 0)
        self.assertEqual(CK.plan_check(self.conn, CAROL, GUILD, None, "lore").target.value, 1)   # lane S: 7e too

    def test_participant_rolls_under_their_own_ruleset(self):
        hero = self.finished(BOB, "Bo", "coc7e")
        camp = self.campaign("pulp", allow_other_ruleset=True)
        self.seat(camp, BOB, hero)
        self.assertEqual(CK.check_ruleset(self.conn, BOB, GUILD, CH), "coc7e")
        with self.assertRaises(CheckTargetError):
            CK.plan_check(self.conn, BOB, GUILD, CH, "clairvoyance")


# --- CX12 the core characteristic's pending flag ----------------------------------------------------------

class CorePendingTests(Fix2Base):
    def pending(self, hero):
        return self.get(hero).core_pending

    def test_each_writer(self):
        hero = self.draft()                                            # characteristics entered first
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")    # chosen over a filled DEX 70
        self.assertTrue(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "explorer", "DEX")      # same core: flag kept
        self.assertTrue(self.pending(hero))
        self.inv.set_characteristics(ALICE, hero.id, {"STR": 75, "DEX": 70})   # DEX unchanged: still pending
        self.assertTrue(self.pending(hero))
        self.inv.set_characteristics(ALICE, hero.id, {"DEX": 80})       # the core written by entry
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")    # moved over a filled APP
        self.assertTrue(self.pending(hero))
        self.inv.reroll_core(ALICE, hero.id, SeqRandom([1]))
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        self.assertTrue(self.pending(hero))
        self.inv.keep_core(ALICE, hero.id, core="DEX")
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")
        self.inv.roll_characteristics(ALICE, hero.id, random.Random(3))
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        self.pulp.clear_archetype(ALICE, hero.id)
        self.assertFalse(self.pending(hero))
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        self.assertTrue(self.pending(hero))
        self.inv.switch_ruleset(ALICE, hero.id, "coc7e")
        self.assertFalse(self.pending(hero))

    def test_core_chosen_before_characteristics_is_never_pending(self):
        hero = self.draft(chars=None)
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        self.assertFalse(self.pending(hero))
        self.inv.set_characteristics(ALICE, hero.id, FULL)
        self.assertFalse(self.pending(hero))

    def test_pending_blocks_validated_finishing_whatever_the_value(self):
        hero = self.draft(chars={**FULL, "APP": 95})                   # planted: a legal core value, typed first
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")
        check = self.svc.check(ALICE, hero.id)
        self.assertIn("core_pending", codes(check.errors))
        self.assertNotIn("warn_core_value", codes(check.warnings))
        with self.assertRaises(InvalidState) as e:
            self.inv.finalize(ALICE, hero.id, confirm_unspent=True)
        self.assertIn("core_pending", [getattr(m, "code", None) for m in e.exception.args[0].params["errors"]])
        self.inv.keep_core(ALICE, hero.id, core="APP")
        self.assertNotIn("core_pending", codes(self.svc.check(ALICE, hero.id).errors))

    def test_value_outside_the_core_dice_is_a_warning_only(self):
        hero = self.draft(chars=None)
        self.author(hero)
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")
        self.inv.set_characteristics(ALICE, hero.id, {**FULL, "APP": 72})     # planted: 72, between core values
        check = self.svc.check(ALICE, hero.id)
        self.assertNotIn("core_pending", codes(check.errors))
        warn = [m for m in check.warnings if getattr(m, "code", None) == "warn_core_value"]
        self.assertEqual(len(warn), 1)
        self.assertIn("give only 70, 75, 80, 85, 90, 95, and quick-fire creation uses 90", warn[0])
        for value in (65, 99):
            self.inv.set_characteristics(ALICE, hero.id, {"APP": value})
            self.assertIn("warn_core_value", codes(self.svc.check(ALICE, hero.id).warnings))
        for value in (70, 90, 95):
            self.inv.set_characteristics(ALICE, hero.id, {"APP": value})
            self.assertNotIn("warn_core_value", codes(self.svc.check(ALICE, hero.id).warnings))
        self.assertFalse(hasattr(R, "core_problem"))                    # the below-70 error is gone

    def test_keep_needs_a_pulp_draft_with_a_core_value(self):
        hero = self.draft(chars=None)
        with self.assertRaises(InvalidState):
            self.inv.keep_core(ALICE, hero.id, core="DEX")             # no core
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")
        with self.assertRaises(InvalidState) as e:
            self.inv.keep_core(ALICE, hero.id, core="DEX")             # no value to keep
        self.assertEqual(e.exception.args[0].code, "core_keep_empty")


# --- CX14 random talents terminate ------------------------------------------------------------------------

class RandomTalentTests(unittest.TestCase):
    def test_fewer_remain_fewer_returned(self):
        keys = list(pulp_data.talents())
        rolled = R.random_talents(2, random.Random(7), exclude=keys[1:])     # 39 held
        self.assertEqual([r.key for r in rolled], [keys[0]])
        self.assertEqual(R.random_talents(2, SeqRandom([]), exclude=keys), [])   # planted: all 40 held, no dice
        rolled = R.random_talents(4, random.Random(11), exclude=keys[2:])   # planted: 38 held, 4 asked
        self.assertEqual(sorted(r.key for r in rolled), sorted(keys[:2]))
        text = T.random_talents_text(rolled, "en", wanted=4)
        self.assertIn("Only 2 of the 4 talents", text)


# --- CX15 the required talent follows the creation check --------------------------------------------------

class RequiredTalentTests(unittest.TestCase):
    def test_required_only_when_a_talent_is_allowed(self):
        cold = pulp_data.archetype("cold_blooded")
        self.assertEqual(R.required_talents(cold, 0), ())
        self.assertEqual(R.required_talents(cold, 1), ("hardened",))
        self.assertEqual(R.required_talents(cold), ("hardened",))        # the archetype's own number
        errors, _ = R.talent_problems([], cold, 0)
        self.assertEqual(codes(errors), [])
        errors, _ = R.talent_problems(["keen_vision"], cold, 1)
        self.assertEqual(codes(errors), ["talent_required_missing"])


# --- CX16 pulp_events Luck values ---------------------------------------------------------------------------

class EventCheckTests(Fix2Base):
    def insert(self, kind, before, after):
        self.conn.execute("INSERT INTO pulp_events (user_id, kind, luck_before, luck_after) VALUES ('1', ?, ?, ?)",
                          (kind, before, after))

    def test_luck_pairs(self):
        for kind in ("scratch", "heal", "recover_luck", "recover_luck_campaign"):
            for before, after in ((None, 50), (50, None)):
                with self.subTest(kind=kind, before=before), self.assertRaises(sqlite3.IntegrityError):
                    self.insert(kind, before, after)                   # planted: half-NULL pairs
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("heal", None, None)                            # planted: NULL pair on an ordinary kind
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("recover_luck_campaign", 10, 20)
        self.insert("recover_luck_campaign", None, None)
        self.insert("scratch", 50, 30)
        self.conn.commit()

    def test_header_note_says_frozen(self):
        text = open(os.path.join(os.path.dirname(__file__), "..", "data", "sql", "100_pulp.sql"), encoding="utf-8").read()
        self.assertIn("FROZEN from the first start of the bot", text)
        self.assertIn("101 and up", text)


# --- CX4 every Pulp message fits, English-only data once ---------------------------------------------------

def _all_talent_keys():
    return list(pulp_data.talents()) + list(R.insane_talents())


class MessageSizeTests(Fix2Base):
    """The longest case of each message, built from data/pulp, in every display language."""

    def hero_with_everything(self):
        hero = self.finished(name="N" * 64)
        return dataclasses.replace(self.get(hero), talents=tuple(_all_talent_keys()))

    def assert_parts(self, text, limit=None):
        limit = limit or T.MESSAGE_LIMIT
        parts = T.split_message(text, limit)
        for p in parts:
            self.assertLessEqual(len(p), limit)
        self.assertEqual("\n".join(parts), text)                       # nothing cut
        return parts

    def test_talents_list_is_split_and_summaries_appear_once(self):
        inv = self.hero_with_everything()                              # planted: 40 pulp + 19 insane talents
        self.assertEqual(len(inv.talents), 59)
        for lang in LANGS:
            text = T.talents_text(inv, lang)
            parts = self.assert_parts(text)
            self.assertGreater(len(parts), 1, lang)
            if lang == "both":      # lane T1: listed part by part; English-only part texts are not doubled
                en = T.talents_text(inv, "en")
                for key in inv.talents:
                    for part in R.talent_parts(key):
                        self.assertGreaterEqual(text.count(part.text), 1, (key, part.id))
                        self.assertEqual(text.count(part.text), en.count(part.text), (key, part.id))

    def test_every_table_entry_fits_one_message(self):
        for key, table in pulp_data.tables().items():
            for entry in table.entries:
                tr = R.TableRoll(key, table.die, entry.low, entry)
                for lang in LANGS:
                    text = T.table_text(tr, lang)
                    self.assertEqual(len(self.assert_parts(text)), 1)
                    if lang == "both" and key == "insane_talents":    # lane T3, V6: the tagged parts, not the summary
                        for p in entry.parts:
                            self.assertEqual(text.count(p.text), 1)
                    elif lang == "both":
                        self.assertEqual(text.count(entry.summary), 1)

    def test_random_talents_longest_four(self):
        longest = sorted(pulp_data.talents().values(), key=lambda t: -len(t.summary))[:4]
        rolled = [R.RolledTalent(1, 1, t.key) for t in longest]
        for lang in LANGS:          # lane T3: the tagged parts replace the summary; sent split between talents (V9)
            parts = T.random_talents_messages(rolled, lang, wanted=4)
            for p in parts:
                self.assertLessEqual(len(p), T.MESSAGE_LIMIT)
            text = "\n".join(parts)
            self.assertEqual(text, T.random_talents_text(rolled, lang, wanted=4))      # nothing cut
            if lang == "both":
                for t in longest:
                    for part in t.parts:
                        self.assertEqual(text.count(part.text), 1)

    def test_talent_spend_confirmation_and_outcome(self):
        from cocbot.pulp.service import PulpPreview
        for t in pulp_data.talents().values():
            if not isinstance(t.luck_cost, int) or isinstance(t.luck_cost, bool):
                continue
            p = PulpPreview("talent_spend", 1, "N" * 64, 1, "C" * 100, 99, t.luck_cost, 99 - t.luck_cost,
                            talent_key=t.key)
            en = T.confirm_text(p, "en")
            for lang in LANGS:
                text = T.confirm_text(p, lang)
                self.assertLessEqual(len(text), T.EMBED_LIMIT)
                if lang == "both":      # lane T1: part lines replace the summary; English-only data appears once
                    for part in t.parts:
                        self.assertEqual(text.count(part.text), en.count(part.text), part.id)
                    self.assertEqual(text.count(t.name), en.count(t.name))

    def test_check_reminder_lines(self):
        everything = tuple(_all_talent_keys())          # lane T3: insane talents show at their rolls too
        subjects = [("skill", r[0]) for r in self.conn.execute("SELECT key FROM skill_defs")] + [
            ("characteristic", c) for c in pulp_data.CHARACTERISTICS + ("SAN", "LUCK")]
        worst = 0
        for kind, key in subjects:
            _, manual = R.check_parts(everything, kind, key)
            for lang in LANGS:
                for failed in (False, True):
                    lines = T.talent_check_lines(everything, kind, key, lang, capped_at=2, failed=failed)
                    worst = max(worst, len("\n".join(lines)))
                    if lang == "both":
                        for h in manual:
                            self.assertEqual("\n".join(lines).count(h.part.text), 1, (key, h.talent))
        # inside the 4096 check embed description, beside the result lines. Lane T3 raised it from 1500: Insane recall
        # now shows on every skill roll (V3); measured worst 1601 (handgun, every talent held, failed roll).
        self.assertLessEqual(worst, 1800)

    def test_recovery_table_for_a_big_table_is_split(self):
        rows = tuple(PulpActionResult("recover_luck", i, "N" * 64, 1, 98, 99, 0, recovery_roll=100,
                                      recovery_beat_luck=True, recovery_dice=(10, 10), lucky_die=10, luck_gain=40)
                     for i in range(30))
        rec = CampaignRecovery(1, rows, (1, 2, 3))
        for lang in LANGS:
            parts = self.assert_parts(T.recovery_table(rec, "C" * 100, lang))
            self.assertGreater(len(parts), 1)

    def test_planted_single_line_longer_than_a_message(self):
        line = "x" * 4500
        parts = T.split_message("head\n" + line + "\ntail")
        self.assertEqual([len(p) for p in parts], [4, 2000, 2000, 505])
        self.assertEqual("".join(parts[1:3]) + parts[3], line + "\ntail")
        self.assertEqual(T.split_message(""), [""])


if __name__ == "__main__":
    unittest.main()
