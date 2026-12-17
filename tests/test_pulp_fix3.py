"""Fix round 3 (items DX1-DX10 of the fix-round-3 review thread), service and text side.

One class pin per item, each with a planted member that is not one of the reviewers' inputs. Expected
values: the book via docs/PULP.md (items cited: 2.2-2.6 costs, 2.5 halving rounded down and Resilient 1
for 1, 2.9 recovery, 1.16 Computer Use base 00 in Pulp and 05 in standard 7e), the review thread's
repair statements, and Discord's 1024-character embed field limit (DX6).
"""
import dataclasses
import importlib
import json
import os
import pkgutil
import re
import unittest
from unittest import mock

import cocbot.pulp
from cocbot.campaigns import checks as CK
from cocbot.characters.check_target import CheckTarget, resolve_check_target
from cocbot.characters.service import InvalidState
from cocbot.db import repo_investigators as repo
from cocbot.i18n import render
from cocbot.pulp import data as pulp_data
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService
from cocbot.ui import keeper_text as K
from cocbot.ui import pulp_text as T
from tests.helpers import SeqRandom, store_rules
from tests.test_pulp_fixes import ALICE, BOB, CAROL, CH, FULL, GUILD, KEEPER, Base

LANGS = ("en", "zh", "both")
LOUNGE = CH + 100                     # a channel with no campaign
TALENTS = ("resilient", "tough_guy")  # Resilient (2.5) and a fixed-cost talent (Tough Guy 10, talents.json)


def code(e):
    return getattr(e.exception.args[0], "code", None)


class Fix3Base(Base):
    def hero(self, name="Ada", user=ALICE):
        inv = self.ready(user, name, "pulp", talents=TALENTS)
        self.inv.set_resources(user, inv.id, hp=10)           # below the Pulp maximum 24 ((55 + 65) / 5)
        return self.inv.get(user, inv.id)

    def select(self, inv, user=ALICE):
        self.inv.select(user, inv.id, everywhere=True)

    def counts(self):
        return tuple(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                     for t in ("pulp_events", "campaign_events"))

    def seated(self, **rules):
        ada = self.hero()
        camp = self.campaign(**rules)
        self.seat(camp, ALICE, ada)
        self.conn.execute("UPDATE campaign_investigators SET hp=10, luck=60 WHERE campaign_id=?", (camp.id,))
        self.conn.commit()
        return ada, camp

    def camp_luck(self, camp):
        return self.conn.execute("SELECT luck FROM campaign_investigators WHERE campaign_id=?", (camp.id,)).fetchone()[0]


# The six Luck spends: preview options and the action, with dice for the two that heal.
SPENDS = {
    "scratch": ({}, lambda s, **w: s.scratch(ALICE, SeqRandom([3]), **w)),
    "avoid_death": ({}, lambda s, **w: s.avoid_death(ALICE, SeqRandom([3]), **w)),
    "ignore_fumble": ({}, lambda s, **w: s.ignore_fumble(ALICE, **w)),
    "halve_sanity": ({"loss": 4, "use_resilient": 1}, lambda s, **w: s.halve_sanity(ALICE, 4, 1, **w)),
    "stay_conscious": ({"round_number": 2}, lambda s, **w: s.stay_conscious(ALICE, 2, **w)),
    "talent_spend": ({"talent_key": "tough_guy"}, lambda s, **w: s.talent_spend(ALICE, "tough_guy", **w)),
}


# --- DX1 a confirmation executes what it displayed, or nothing ----------------------------------------

class ExpectationTests(Fix3Base):
    def preview(self, kind, channel=LOUNGE):
        return self.pulp.preview(ALICE, kind, GUILD, channel, **SPENDS[kind][0])

    def act(self, kind, p, channel=LOUNGE, request_id=None):
        return SPENDS[kind][1](self.pulp, guild_id=GUILD, channel_id=channel, request_id=request_id,
                               expect=p.expected())

    def refused(self, kind, p, channel=LOUNGE):
        before = self.counts()
        with self.assertRaises(InvalidState) as e:
            self.act(kind, p, channel)
        self.assertEqual(code(e), "pulp_changed")
        self.assertEqual(self.counts(), before)                         # nothing written

    def test_control_unchanged_prompt_runs_and_charges_what_it_showed(self):
        ada = self.hero()
        for kind in SPENDS:
            with self.subTest(kind=kind):
                self.inv.set_resources(ALICE, ada.id, luck=60, hp=10)
                p = self.preview(kind)
                res = self.act(kind, p)
                self.assertEqual((res.investigator_id, res.luck_before, res.luck_cost), (ada.id, 60, p.cost))
                self.assertEqual(self.inv.get(ALICE, ada.id).luck, 60 - p.cost)

    def test_hero_switched_between_prompt_and_press_every_kind(self):
        ada = self.hero()
        bea = self.hero("Bea")                                          # same Luck 50, same talents
        for kind in SPENDS:
            with self.subTest(kind=kind):
                self.select(ada)
                p = self.preview(kind)
                self.select(bea)
                self.refused(kind, p)
                self.assertEqual((self.inv.get(ALICE, ada.id).luck, self.inv.get(ALICE, bea.id).luck), (50, 50))

    def test_luck_changed_between_prompt_and_press_every_kind(self):
        ada = self.hero()
        for kind in SPENDS:
            with self.subTest(kind=kind):
                self.inv.set_resources(ALICE, ada.id, luck=50)
                p = self.preview(kind)
                self.inv.set_resources(ALICE, ada.id, luck=55)          # e.g. a /check Luck spend or an award
                self.refused(kind, p)
                self.assertEqual(self.inv.get(ALICE, ada.id).luck, 55)

    def test_campaign_cost_changed_fumble_10_to_25(self):
        ada, camp = self.seated()
        p = self.preview("ignore_fumble", CH)
        self.assertEqual(p.cost, 10)
        self.camps.set_rules(KEEPER, camp.id, pulp_fumble_cost=25)
        self.refused("ignore_fumble", p, CH)
        self.assertEqual(self.camp_luck(camp), 60)

    def test_planted_campaign_turns_halving_off_between_prompt_and_press(self):
        ada, camp = self.seated()
        p = self.preview("halve_sanity", CH)                            # halve 4: 8, Resilient 1: 9
        self.assertEqual(p.cost, 9)
        self.camps.set_rules(KEEPER, camp.id, pulp_halve_san=False)    # Resilient alone would cost 1
        self.refused("halve_sanity", p, CH)

    def test_campaign_in_the_expectation_is_compared(self):
        ada, camp = self.seated()
        p = self.preview("scratch", CH)
        self.assertEqual(p.expected().campaign_id, camp.id)
        stale = dataclasses.replace(p.expected(), campaign_id=None)     # the prompt said "personal sheet"
        with self.assertRaises(InvalidState) as e:
            self.pulp.scratch(ALICE, SeqRandom([3]), guild_id=GUILD, channel_id=CH, expect=stale)
        self.assertEqual(code(e), "pulp_changed")

    def test_replay_answers_with_the_stored_result_before_comparing(self):
        ada = self.hero()
        p = self.preview("ignore_fumble")
        first = self.act("ignore_fumble", p, request_id="dx1-replay")
        again = self.act("ignore_fumble", p, request_id="dx1-replay")  # Luck is now 40, the prompt said 50
        self.assertTrue(again.replayed)
        self.assertEqual((again.event_id, again.luck_after), (first.event_id, 40))

    def visibility(self, camp, vis):
        """Lane Kv: a private rule is stored by hand (set_rules refuses it); public through set_rules."""
        if vis == "private":
            store_rules(self.conn, camp.id, KEEPER, roll_visibility="private")
        else:
            self.camps.set_rules(KEEPER, camp.id, roll_visibility="public")

    def test_no_action_is_private_whatever_the_stored_rule(self):
        """Lane Kv: the stored rule, whichever way it stood at the prompt and at the action, makes nothing private."""
        ada, camp = self.seated()
        for kind in SPENDS:
            for before, after in (("public", "private"), ("private", "public"), ("private", "private")):
                with self.subTest(kind=kind, switch=f"{before}->{after}"):
                    self.conn.execute("UPDATE campaign_investigators SET hp=10, luck=60 WHERE campaign_id=?",
                                      (camp.id,))
                    self.conn.commit()
                    self.visibility(camp, before)
                    p = self.preview(kind, CH)
                    self.visibility(camp, after)
                    self.assertFalse(self.act(kind, p, CH).private)
        # outside a campaign never private
        self.assertFalse(self.act("ignore_fumble", self.preview("ignore_fumble")).private)

    def test_keeper_recovery_has_no_visibility(self):
        """Lane Kv: the recovery's result carries no private flag any more (its table is always posted)."""
        ada, camp = self.seated()
        for vis in ("private", "public"):
            with self.subTest(vis=vis):
                self.visibility(camp, vis)
                rec = self.pulp.recover_luck_campaign(KEEPER, camp.id, SeqRandom([90, 1, 1]), request_id=vis)
                self.assertEqual([f.name for f in dataclasses.fields(rec)],
                                 ["campaign_id", "results", "skipped", "replayed"])


# --- DX2 a private outcome reaches the Keeper ----------------------------------------------------------

class HistoryDetailTests(Fix3Base):
    def run_all(self, camp):
        w = dict(guild_id=GUILD, channel_id=CH)
        self.conn.execute("UPDATE campaign_investigators SET luck=99, hp=10 WHERE campaign_id=?", (camp.id,))
        self.conn.commit()
        self.pulp.halve_sanity(ALICE, 4, 2, **w)          # T2 input: 4 -> 2 halved (8 Luck), -2 Resilient -> 0
        self.pulp.halve_sanity(ALICE, 5, 0, **w)          # T2 input: 5 -> 2 halved (10 Luck)
        self.pulp.stay_conscious(ALICE, 3, **w)           # planted: round 3 costs 4
        self.pulp.talent_spend(ALICE, "tough_guy", **w)
        self.pulp.ignore_fumble(ALICE, **w)
        self.pulp.scratch(ALICE, SeqRandom([4]), **w)     # 1D6 4: HP 10 -> 14
        self.pulp.avoid_death(ALICE, SeqRandom([3]), **w)  # 1D6+1: 3 + 1, HP 14 -> 18
        self.pulp.recover_luck_campaign(KEEPER, camp.id, SeqRandom([50, 4, 6]))   # planted: 50 > 0: 4 + 6 + 10
        return {ev.id: ev for ev in self.camps.history(KEEPER, camp.id, limit=50)}

    def lines(self, events, lang, kind):
        return [K.event_line(ev, lang) for ev in sorted(events.values(), key=lambda e: e.id) if ev.kind == kind]

    EXPECTED_EN = {
        "pulp_halve_sanity": ["Luck 99 → 89 · Sanity loss 4 → 0 (halved, 🤖 Auto · Resilient 2)",   # lane T3, V6: tagged
                              "Luck 89 → 79 · Sanity loss 5 → 2 (halved)"],
        "pulp_stay_conscious": ["Luck 79 → 75 · round 3"],
        "pulp_talent_spend": ["Luck 75 → 65 · 🤖 Auto · Tough Guy: the bot took the Luck"],             # lane T3, V6
        "pulp_ignore_fumble": ["ignored a fumble: Luck 65 → 55"],
        "pulp_scratch": ["Luck 55 → 35 · 1D6 4: +4 HP"],
        "pulp_avoid_death": ["Luck 35 → 0 · 1D6+1 3 + 1: +4 HP"],
        "pulp_recover_luck": ["Luck 0 → 20 · 1D100 50: +20"],
        "pulp_hp": ["Pulp healing: HP 10 → 14", "Pulp healing: HP 14 → 18"],
    }

    def test_every_kind_in_a_private_campaign(self):
        ada, camp = self.seated()
        store_rules(self.conn, camp.id, KEEPER, roll_visibility="private")     # lane Kv: as stored before
        events = self.run_all(camp)
        for kind, wants in self.EXPECTED_EN.items():
            got = self.lines(events, "en", kind)
            self.assertEqual(len(got), len(wants), kind)
            for line, want in zip(got, wants):
                self.assertIn(want, line)
        # the two Sanity spends the T2 reviewer could not tell apart now differ
        a, b = self.lines(events, "en", "pulp_halve_sanity")
        self.assertNotEqual(a.split(" · ")[-1], b.split(" · ")[-1])
        for lang in ("zh", "both"):
            zh = self.lines(events, lang, "pulp_halve_sanity")
            self.assertIn("理智损失 4 → 0", zh[0])
            self.assertIn("坚韧 2", zh[0])
            self.assertIn("第 3 轮", self.lines(events, lang, "pulp_stay_conscious")[0])
        # the history the Keeper Console shows carries it too
        entry = self.camps.roster(KEEPER, camp.id)[0]
        recent = sorted(events.values(), key=lambda e: -e.id)
        screen = K.detail_screen(entry, recent, "en")
        self.assertIn("Sanity loss 5 → 2", dict(screen.fields)[render("kp_recent", "en")])

    def test_also_in_a_public_campaign(self):
        ada, camp = self.seated()
        events = self.run_all(camp)
        self.assertIn("· round 3", self.lines(events, "en", "pulp_stay_conscious")[0])


# --- DX3 the Keep button settles the characteristic it names -------------------------------------------

class KeepCoreTests(Fix3Base):
    def pending(self, hero):
        return bool(self.get(hero).core_pending)

    def test_two_panels_adventurer_dex_then_app(self):
        hero = self.draft(chars={**FULL, "DEX": 75, "APP": 45})        # T2 input
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "DEX")    # panel 1 shows Keep DEX 75
        self.pulp.set_archetype(ALICE, hero.id, "adventurer", "APP")    # panel 2
        with self.assertRaises(InvalidState) as e:
            self.inv.keep_core(ALICE, hero.id, core="DEX")
        self.assertEqual(code(e), "core_keep_changed")
        self.assertTrue(self.pending(hero))
        self.inv.keep_core(ALICE, hero.id, core="APP")
        self.assertFalse(self.pending(hero))

    def test_planted_single_core_archetypes(self):
        hero = self.draft()                                             # STR 60, POW 45 filled
        self.pulp.set_archetype(ALICE, hero.id, "beefcake")             # core STR
        self.pulp.set_archetype(ALICE, hero.id, "mystic")               # core POW, from another panel
        with self.assertRaises(InvalidState) as e:
            self.inv.keep_core(ALICE, hero.id, core="STR")
        self.assertEqual(code(e), "core_keep_changed")
        self.assertIn("POW", render(e.exception.args[0].code, "en", **e.exception.args[0].params))
        self.assertTrue(self.pending(hero))


# --- DX4 a skill's base follows the ruleset in force ---------------------------------------------------

class SkillBaseTests(Fix3Base):
    def target(self, user, ruleset=None):
        return resolve_check_target(self.conn, user, GUILD, "computer use", ruleset=ruleset)

    def test_computer_use_by_ruleset_with_and_without_a_sheet(self):
        # 7e: byte-identical to before (the d6057d1 answer: base 05, "base — no active investigator")
        self.assertEqual(self.target(CAROL, "coc7e"),
                         CheckTarget(value=5, label="Computer Use", detail="base — no active investigator",
                                     kind="skill", investigator=None, base_value=5, key="computer_use"))
        self.ready(BOB, "Bo", "coc7e")
        t = self.target(BOB)
        self.assertEqual((t.value, t.base_value, t.detail), (5, 5, "base"))
        # Pulp: 00 (docs/PULP.md 1.16) with and without a sheet
        t = self.target(CAROL, "pulp")
        self.assertEqual((t.value, t.base_value, t.detail), (0, 0, "base — no active investigator"))
        self.ready(ALICE, "Ada", "pulp")
        t = self.target(ALICE)
        self.assertEqual((t.value, t.base_value, t.detail), (0, 0, "base"))

    def test_keeper_without_a_sheet_in_a_pulp_campaign_channel(self):
        self.campaign()                                                 # T2 input
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": ""}):
            plan = CK.plan_check(self.conn, KEEPER, GUILD, CH, "computer use")
        self.assertEqual(plan.target.value, 0)

    def test_planted_pulp_default_outside_campaigns_and_a_7e_campaign(self):
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            self.assertEqual(CK.plan_check(self.conn, CAROL, GUILD, None, "computer use").target.value, 0)
        self.campaign("coc7e")
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            self.assertEqual(CK.plan_check(self.conn, KEEPER, GUILD, CH, "computer use").target.value, 5)


# --- DX5 a confirmation does not promise a public post ---------------------------------------------------

class ConfirmWordingTests(Fix3Base):
    POSTED = {"en": "The result is posted in this channel.", "zh": "结果会发布在本频道。"}

    def test_campaign_prompts_say_the_result_is_posted(self):
        """Lane Kv: in a campaign the result is posted in the channel, under a stored private rule too."""
        ada, camp = self.seated()
        store_rules(self.conn, camp.id, KEEPER, roll_visibility="private")
        for kind in SPENDS:
            p = self.pulp.preview(ALICE, kind, GUILD, CH, **SPENDS[kind][0])
            for lang in ("en", "zh"):
                with self.subTest(kind=kind, lang=lang):
                    text = T.confirm_text(p, lang)
                    self.assertIn(self.POSTED[lang], text)
                    self.assertNotIn({"en": "shown only to you", "zh": "只显示给你"}[lang], text)

    def test_control_personal_prompt_still_says_posted(self):
        self.hero()
        p = self.pulp.preview(ALICE, "scratch", GUILD, LOUNGE)
        self.assertIn(self.POSTED["en"], T.confirm_text(p, "en"))

    def test_keeper_recovery_prompt(self):
        # lane Kv: the table is always posted (before, the prompt could not promise it)
        self.assertIn("The results are posted as one table in this channel", render("pp_kp_recover_confirm", "en",
                                                                                     campaign="N"))
        self.assertIn("结果以一张表发布在本频道", render("pp_kp_recover_confirm", "zh", campaign="N"))
        self.assertNotIn("private", render("pp_kp_recover_confirm", "en", campaign="N"))


# --- DX6 English-only talent data once, never cut silently (Keeper Console field) ------------------------

class KeeperFieldTests(Fix3Base):
    def with_talents(self, keys):
        ada = self.ready(ALICE, "Ada", "pulp")
        for k in keys:
            if k not in self.get(ada).talents:
                repo.add_talent(self.conn, ada.id, k, "pulp" if pulp_data.talent(k) else "insane",
                                "award" if pulp_data.talent(k) else "insanity")
        self.conn.commit()
        return self.get(ada)

    def listed(self, value):
        line = value.split("\n")[1]
        body = line.split(": ", 1)[1] if ": " in line else line.split("：", 1)[1]
        m = re.search(r"\s*(?:\(\+(\d+) more\)|（另有 (\d+) 个）)$", body)   # pp_kp_talents_more, en / zh
        more = int(m.group(1) or m.group(2)) if m else 0
        if m:
            body = body[:m.start()]
        names = [n for n in body.strip().split(", ") if n]
        return names, more

    def test_every_talent_shown_once_within_the_field(self):
        inv = self.with_talents(list(pulp_data.talents()) + list(R.insane_talents()))   # T1/T2 input: all 59
        names = [T.talent_display(k) for k in inv.talents]
        self.assertEqual(len(names), 59)
        for lang in LANGS:                                                # planted: zh
            with self.subTest(lang=lang):
                title, value = T.keeper_pulp_field(inv, lang)
                self.assertLessEqual(len(value), 1024)
                self.assertEqual(self.listed(value), (names, 0))          # all of them, each once, nothing cut
                screen_value = dict(K.detail_screen(self.entry(inv), [], lang).fields)[title]
                self.assertEqual(screen_value, value)

    def test_planted_a_field_too_small_says_how_many_more(self):
        inv = self.with_talents(list(pulp_data.talents()) + list(R.insane_talents()))
        names = [T.talent_display(k) for k in inv.talents]
        for lang in LANGS:
            for limit in (120, 300, 600):
                with self.subTest(lang=lang, limit=limit):
                    title, value = T.keeper_pulp_field(inv, lang, limit=limit)
                    self.assertLessEqual(len(value), limit)
                    shown, more = self.listed(value)
                    self.assertGreater(len(shown), 0)
                    self.assertEqual(shown, names[:len(shown)])
                    self.assertEqual(more, len(names) - len(shown))
                    self.assertGreater(more, 0)

    def entry(self, inv):
        from cocbot.campaigns.service import RosterEntry
        fields = {f.name for f in dataclasses.fields(RosterEntry)}
        participant = type("P", (), {"user_id": ALICE})()
        return RosterEntry(**{k: v for k, v in {"investigator": inv, "participant": participant,
                                                  "conditions": ()}.items() if k in fields})

    def test_small_list_shown_once_in_bilingual_mode(self):
        inv = self.with_talents(["keen_vision", "lucky", "hardened"])
        title, value = T.keeper_pulp_field(inv, "both")
        for k in inv.talents:
            self.assertEqual(value.count(T.talent_display(k)), 1, k)
        self.assertNotIn("(+", value)

    def test_detail_screen_does_not_slice(self):
        src = open(K.__file__, encoding="utf-8").read()
        self.assertNotIn("pulp[1][:1024]", src)


# --- DX7 a maximum of 0 hit points is a polite refusal ----------------------------------------------------

class ZeroMaximumTests(Fix3Base):
    def test_con_1_siz_1(self):
        ada = self.ready(ALICE, "Ada", "pulp")
        self.inv.set_characteristics(ALICE, ada.id, {"CON": 1, "SIZ": 1})   # T2 input: (1 + 1) / 5 = 0
        inv = self.get(ada)
        self.assertEqual(inv.derived().hp_max, 0)
        with self.assertRaises(InvalidState) as e:
            PulpService.hit_points(inv)
        self.assertEqual(code(e), "pulp_hp_max_zero")

    def test_planted_low_pulp_cheat_death_refused_before_spending(self):
        d = self.draft(chars={**FULL, "CON": 4, "SIZ": 5})
        self.inv.set_low_pulp_hp(ALICE, d.id, True)                     # (4 + 5) / 10 = 0 (docs/PULP.md 1.19)
        ada = self.inv.finalize(ALICE, d.id)
        self.select(ada)
        self.assertEqual(self.get(ada).derived().hp_max, 0)
        before = self.counts()
        with self.assertRaises(InvalidState) as e:
            self.pulp.preview(ALICE, "avoid_death", GUILD, LOUNGE)
        self.assertEqual(code(e), "pulp_hp_max_zero")
        with self.assertRaises(InvalidState):
            self.pulp.avoid_death(ALICE, SeqRandom([3]), guild_id=GUILD, channel_id=LOUNGE)
        self.assertEqual((self.get(ada).luck, self.counts()), (50, before))


# --- DX8 every name in a cocbot.pulp __all__ exists --------------------------------------------------------

def missing_exports(module):
    return [n for n in getattr(module, "__all__", ()) if not hasattr(module, n)]


class ExportTests(unittest.TestCase):
    def modules(self):
        return [importlib.import_module(f"cocbot.pulp.{m.name}") for m in pkgutil.iter_modules(cocbot.pulp.__path__)]

    def test_every_exported_name_is_defined(self):
        mods = self.modules()
        self.assertGreaterEqual(len(mods), 3)                           # data, rules, service
        for mod in mods:
            with self.subTest(module=mod.__name__):
                self.assertEqual(missing_exports(mod), [])

    def test_planted_name_is_caught(self):
        with mock.patch.object(pulp_data, "__all__", list(pulp_data.__all__) + ["NoSuchThing"]):
            self.assertEqual(missing_exports(pulp_data), ["NoSuchThing"])


if __name__ == "__main__":
    unittest.main()
