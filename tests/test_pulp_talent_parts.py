"""Lane T1: talent parts (data/pulp), the two tags on every in-play surface, insane talents at their moment,
`talents:false` and the bonus-dice limit (docs/PULP.md "Talents in play").

Expected values: the book (talent tables pp. 24-26, insane talents pp. 77-79, p. 62, p. 86) through the
own-words parts, listed here as an authored census; the tag strings from cocbot.i18n, which the surfaces
render. Each refusal is planted into a copy of the data, beside an unchanged control.
"""
import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cocbot.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.service import CampaignRecovery, PulpActionResult, PulpPreview, TalentChange
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests.helpers import fresh_db
from tests.test_discord_layer import HAVE_DISCORD

LANGS = ("en", "zh", "both")
TAGS = {lang: (render("pp_tag_auto", lang), render("pp_tag_manual", lang)) for lang in ("en", "zh")}
# the talent names the Chinese strings translate (i18n.py); every other name is English data in every language
ZH_NAMES = {"quick_healer": "快速愈合", "resilient": "坚韧", "lucky": "幸运儿"}
ALL_TALENTS = tuple(data.talents()) + tuple(R.insane_talents())


def _names(key):
    return (T.talent_display(key),) + ((ZH_NAMES[key],) if key in ZH_NAMES else ())


def _subject_kind(subject):
    return "characteristic" if subject in data.CHARACTERISTICS + data.CHECK_EXTRA_SUBJECTS else "skill"


# --- T1: parts are data, the one source --------------------------------------------------------------------

class PartsDataTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def tearDown(self):
        self.conn.close()

    def raw(self):
        return {n: copy.deepcopy(data._raw(n)) for n in ("archetypes.json", "talents.json", "tables.json")}

    def validate_with(self, raw):
        with mock.patch.object(data, "_raw", lambda name: raw[name]):
            return data.validate(self.conn)

    def test_control_every_talent_has_parts_and_the_data_validates(self):
        self.assertEqual(data.validate(self.conn), [])
        self.assertEqual(len(data.talents()), 40)
        self.assertEqual(len(R.insane_talents()), 19)
        for key in ALL_TALENTS:
            self.assertTrue(R.talent_parts(key), key)

    def test_old_lists_are_gone_from_the_json_and_derived_from_parts(self):
        raw = json.loads(open(os.path.join(data.data_dir(), "talents.json"), encoding="utf-8").read())
        for t in raw["talents"]:
            self.assertNotIn("bonus_die", t, t["key"])
            self.assertNotIn("reminder", t, t["key"])
            self.assertNotIn("sanity_luck", t.get("effects", {}), t["key"])
        t = data.talents()
        self.assertEqual(t["keen_vision"].bonus_die, ("spot_hidden",))
        self.assertIn("handgun", t["night_vision"].reminder)
        self.assertEqual(t["photographic_memory"].bonus_die, ("EDU",))       # our reading: an EDU roll is Know
        self.assertEqual(R.check_modifiers(["photographic_memory"], "characteristic", "EDU"),
                         (1, ("photographic_memory",), ()))

    def test_validate_refuses_each_planted_violation(self):
        def first(raw, key):
            return next(t for t in raw["talents.json"]["talents"] if t["key"] == key)

        def insane(raw, name):
            return next(e for e in raw["tables.json"]["tables"]["insane_talents"]["entries"] if e["name"] == name)

        cases = [
            (lambda r: first(r, "keen_vision")["parts"][0].update(mode="sometimes"), "unknown mode 'sometimes'"),
            (lambda r: first(r, "tough_guy")["parts"][1]["on"].append("dawn"), "unknown moment 'dawn'"),
            (lambda r: first(r, "scary")["parts"][0]["apply"].append("double"), "unknown apply 'double'"),
            (lambda r: first(r, "keen_vision")["parts"][0].update(on=["check:spot_hiden"]),
             "unknown subject 'spot_hiden'"),
            (lambda r: first(r, "hardened")["parts"][0].pop("how"), "manual part with neither apply nor how"),
            (lambda r: first(r, "psychic_power")["parts"][1].update(resource="sp"), "resource 'sp'"),   # lane T3, V7
            (lambda r: first(r, "keen_vision")["parts"][0].update(resource="san"), "resource 'san'"),  # not manual
            (lambda r: first(r, "lucky").update(parts=[]), "talent lucky: no parts"),
            (lambda r: insane(r, "Insane stealth").pop("parts"), "insane talent Insane stealth: no parts"),
        ]
        self.assertEqual(self.validate_with(self.raw()), [])                 # control: the copy itself is clean
        for mutate, expected in cases:
            raw = self.raw()
            mutate(raw)
            problems = self.validate_with(raw)
            self.assertTrue(any(expected in p for p in problems), (expected, problems))

    def test_effect_values_are_read_from_the_data(self):
        raw = self.raw()
        t = {x["key"]: x for x in raw["talents.json"]["talents"]}
        t["quick_healer"]["effects"]["healing_per_day"] = 5                  # planted values
        t["lucky"]["effects"]["luck_recovery_bonus"] = "1D6"
        try:
            with mock.patch.object(data, "_raw", lambda name: raw[name]):
                data._talents.cache_clear()
                self.assertEqual(R.healing("natural", quick_healer=True).amount, 5)
                self.assertEqual(R.lucky_die_sides(), 6)
        finally:
            data._talents.cache_clear()
        self.assertEqual(R.healing("natural", quick_healer=True).amount, 3)    # control: the real data
        self.assertEqual(R.lucky_die_sides(), 10)

    def test_book_details_written_into_parts(self):
        """GPT audit T-06: the ten rule details checked against the book and written in our own words."""
        census = [
            ("gadget", "build weird science gadgets"),                       # p. 86
            ("master_of_disguise", "a long way"),                            # p. 26
            ("master_of_disguise", "Hard Spot Hidden or Psychology"),        # p. 26
            ("insane_recall", "temporarily insane"),                         # p. 77
            ("insane_language", "initial reading of a tome"),               # p. 77
            ("insane_brutality", "Hard roll of Charm, Fast Talk or Intimidate"),    # p. 78 (reworded, lane T3 V11)
            ("insane_brutality", "only one person may try that each round"),
            ("insane_skill_augmentation", "meeting one gives a partial or flawed result"),   # pp. 78-79
            ("insane_skill_augmentation", "meeting both the full goal"),
            ("insane_skill_augmentation", "at least 1D6 SAN"),             # p. 79
        ]
        for key, words in census:
            text = " ".join(" ".join(filter(None, (p.text, p.how, p.on_fail))) for p in R.talent_parts(key))
            self.assertIn(words, text, key)

    def test_insane_parts_are_manual_and_roll_benefits_declared(self):
        for key, entry in R.insane_talents().items():
            for p in entry.parts:
                self.assertEqual(p.mode, "manual", key)
                if p.apply:
                    self.assertTrue(p.declare and p.on_fail, key)
        mod = {p.id: p for p in R.talent_parts("master_of_disguise")}["die"]
        self.assertEqual((mod.apply, mod.declare, mod.luck, mod.no_improvement), (("bonus_die",), True, 10, True))

    def test_talent_luck_moment_only_on_fixed_cost_talents(self):
        for key, t in data.talents().items():
            fixed = isinstance(t.luck_cost, int) and not isinstance(t.luck_cost, bool)
            uses = any("talent_luck" in p.on for p in t.parts)
            self.assertEqual(uses, fixed, key)


# --- T2/T3: every in-play surface, every talent, every moment, every language --------------------------------

def _surfaces(key, part, moment, lang):
    """Every text that shows this part at this moment, as the commands build them."""
    if moment.startswith(data.CHECK_PREFIX) or moment == data.ANY_SKILL_CHECK:
        subjects = ([moment[len(data.CHECK_PREFIX):]] if moment.startswith(data.CHECK_PREFIX)
                    else ["history", "spot_hidden"])                    # lane T3, V3: any skill roll
        return {f"check {subject} {variant}": "\n".join(T.talent_check_lines([key], _subject_kind(subject), subject,
                                                                            lang, **opts))
                for subject in subjects
                for variant, opts in (("on", {}), ("off", {"dice_on": False}), ("capped", {"capped_at": 5}),
                                      ("failed", {"failed": True}), ("campaign", {"campaign": True}))}
    if moment == "talent_luck":
        t = data.talent(key)
        p = PulpPreview("talent_spend", 1, "Ada", None, None, 50, t.luck_cost, 50 - t.luck_cost, talent_key=key)
        res = PulpActionResult("talent_spend", 1, "Ada", None, 50, 50 - t.luck_cost, t.luck_cost, talent_key=key)
        return {"confirm": T.confirm_text(p, lang), "receipt": T.outcome_text(res, lang)}
    if moment == "wound":
        return {"wound": T.wound_text("Ada", R.wound_outcome(24, 20, 6), None, lang, [key]),
                "campaign wound": T.wound_text("Ada", R.wound_outcome(24, 20, 6), "Masks", lang, [key])}
    if moment == "sanity_loss":
        p = PulpPreview("halve_sanity", 1, "Ada", None, None, 50, 4, 46, sanity_loss=8, sanity_half=8,
                        sanity_loss_after=4, halved=False, resilient_points=4)
        res = PulpActionResult("halve_sanity", 1, "Ada", None, 50, 46, 4, sanity_loss=8, sanity_loss_after=4,
                               resilient_points=4)
        off = PulpPreview("halve_sanity", 1, "Ada", 7, "Masks", 50, 4, 46, sanity_loss=8, sanity_half=8,
                          sanity_loss_after=4, halved=False, halve_allowed=False, resilient_points=4)
        return {"confirm": T.confirm_text(p, lang, [key]), "receipt": T.outcome_text(res, lang, talents=[key]),
                "campaign receipt": T.outcome_text(res, lang, "Masks", [key]),
                "campaign confirm, halving turned off here": T.confirm_text(off, lang, [key])}       # lane T3, V6
    if moment == "heal":
        res = PulpActionResult("heal", 1, "Ada", None, 50, 50, 0, hp_before=10, hp_after=13, hp_max=24, heal=3,
                               heal_kind="natural", heal_amount=3, quick_healer=True, applied=True)
        return {"heal": T.heal_text(res, lang),
                "campaign heal": T.heal_text(dataclasses_replace(res, applied=False), lang)}
    if moment == "luck_recovery":
        res = PulpActionResult("recover_luck", 1, "Ada", None, 40, 60, 0, recovery_roll=50, recovery_beat_luck=True,
                               recovery_dice=(3, 4), lucky_die=3, luck_gain=20)
        return {"recover": T.recovery_text(res, lang),
                "keeper table": T.recovery_table(CampaignRecovery(1, (res,), ()), "Masks", lang)}
    if moment == "talent_add":
        inv = SimpleNamespace(name="Ada", skills={"cthulhu_mythos": 10})
        changed = TalentChange(inv, key, "pulp", "award", True, (("cthulhu_mythos", 0, 10),), san_before=95,
                               san_after=89, san_max=89)
        same = TalentChange(inv, key, "pulp", "award", True, (), san_before=40, san_after=40, san_max=89)
        return {"added": T.talent_change_text(changed, lang), "added, nothing to change": T.talent_change_text(same, lang)}
    raise AssertionError(f"no surface for moment {moment}")


def dataclasses_replace(obj, **kw):
    import dataclasses
    return dataclasses.replace(obj, **kw)


class TagInvariantTests(unittest.TestCase):
    def starts(self, lang):
        return TAGS["en"] + TAGS["zh"] if lang == "both" else TAGS[lang]

    def assert_tagged(self, text, key, lang, where, headers=()):
        """No line names the talent without starting with one of the two tags (a receipt's heading, which
        shows no effect, excepted)."""
        for line in text.split("\n"):
            if line in headers:
                continue
            if any(n in line for n in _names(key)):
                self.assertTrue(line.startswith(self.starts(lang)), (where, lang, line))

    def test_every_talent_every_moment_every_language(self):
        walked = 0
        for key in ALL_TALENTS:
            for part in R.talent_parts(key):
                for moment in part.on:
                    for lang in LANGS:
                        for where, text in _surfaces(key, part, moment, lang).items():
                            walked += 1
                            with self.subTest(talent=key, part=part.id, where=where, lang=lang):
                                dl = T.data_lang(lang)
                                heads = (render("pp_talent_added", dl, talent=T.talent_display(key),
                                                kind=render("pp_talent_kind_pulp", dl), name="Ada"),)
                                self.assert_tagged(text, key, lang, where, heads if where.startswith("added") else ())
                                lines = text.split("\n")
                                if part.mode == "manual":
                                    self.assertIn(part.text, text)
                                    self.assertTrue(any(part.text in l and l.startswith(self.starts(lang))
                                                        for l in lines))
                                elif where.endswith(" off"):          # T4: not added, under the manual tag
                                    self.assertTrue(any(part.text in l and l.startswith(TAGS["en"][1] if lang != "zh"
                                                                                        else TAGS["zh"][1])
                                                        for l in lines), text)
                                elif where.endswith(" capped"):       # T5: one line, not added, why
                                    self.assertNotIn("added by the bot", text)
                                    self.assertTrue(any(l.startswith(self.starts(lang)[1::2] if lang != "both"
                                                                     else (TAGS["en"][1], TAGS["zh"][1]))
                                                        for l in lines if T.talent_display(key) in l))
                                else:                                  # the bot did it: an automatic line
                                    autos = (TAGS["en"][0], TAGS["zh"][0]) if lang == "both" else (TAGS[lang][0],)
                                    self.assertTrue(any(l.startswith(autos) and any(n in l for n in _names(key))
                                                        for l in lines), text)
        self.assertGreater(walked, 500)

    def test_planted_untagged_line_is_caught(self):
        with self.assertRaises(AssertionError):
            self.assert_tagged("💡 Keen Vision may apply here: Bonus die on Spot Hidden rolls.", "keen_vision", "en", "x")

    def test_talents_list_tags_each_part_and_names_its_command(self):
        inv = SimpleNamespace(name="Ada", talents=("tough_guy", "lore", "resilient", "insane_strength"))
        for lang in LANGS:
            text = T.talents_text(inv, lang)
            dl = T.data_lang(lang)
            marks = (render("pp_tag_auto", dl), render("pp_tag_manual", dl), render("pp_tag_creation", dl))
            for key in inv.talents:
                for p in R.talent_parts(key):
                    line = next(l for l in text.split("\n") if p.text in l)
                    self.assertTrue(line.startswith(marks[data.PART_MODES.index(p.mode)]), line)
                    for c in R.part_commands(p):
                        self.assertIn(f"`{c}`", line)
        en = T.talents_text(inv, "en")
        self.assertIn("🤖 Auto: The bot takes the 10 Luck and records the spend. · uses `/pulp talent_luck`", en)
        self.assertIn("Creation: Knows one Lore specialization", en)
        self.assertIn("· uses `/pulp sanity`", en)
        self.assertIn("If the roll fails: The Keeper chooses what goes wrong", en)

    def test_sheet_marks_each_talents_tags(self):
        from cocbot.ui.sheet_text import _talent_lines
        inv = SimpleNamespace(talents=("keen_vision", "resilient", "lore", "insane_strength"))
        lines = _talent_lines(inv, "en")
        self.assertTrue(lines[0].startswith("**Keen Vision** 🤖: "), lines[0])
        self.assertTrue(lines[1].startswith("**Resilient** 🤖✋: "), lines[1])
        self.assertTrue(lines[2].startswith("**Lore**: "), lines[2])                 # creation only: no tag
        self.assertTrue(lines[3].startswith("🌀 **Insane strength** ✋ (insane talent)"), lines[3])

    def test_refusal_names_the_command_that_uses_the_talent(self):
        from cocbot.characters.service import InvalidState
        from cocbot.pulp.service import PulpService
        svc = PulpService.__new__(PulpService)
        hero = SimpleNamespace(inv=SimpleNamespace(talents=("resilient", "hardened")))
        with self.assertRaises(InvalidState) as e:
            svc._talent_spend_terms(hero, 50, "resilient")
        msg = e.exception.args[0]
        self.assertEqual((msg.code, msg.params["commands"]), ("pulp_talent_no_cost_use", "`/pulp sanity`"))
        self.assertIn("Resilient has no fixed Luck cost; it is used through `/pulp sanity`.", render(msg.code, "en", **msg.params))
        with self.assertRaises(InvalidState) as e:                     # control: nothing the bot does with it
            svc._talent_spend_terms(hero, 50, "hardened")
        self.assertEqual(e.exception.args[0].code, "pulp_talent_no_cost")


# --- the Discord commands (mocked interactions, real temporary database) -------------------------------------

class _PlayHelpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "confirm", "spend",
              "public", "check"):
    setattr(_PlayHelpers, _name, getattr(play.PulpDiscordTests, _name))   # helpers only, no tests collected twice


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TalentCommandTests(_PlayHelpers):
    def skill(self, name, value):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(play.ALICE, self.ada_id, name, value)

    def stored_bp(self):
        with self.conn() as c:
            return c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0]

    def test_t3_insane_talent_shows_at_its_roll_and_the_failure_is_emphasised(self):
        self.give("insane_strength", "insane", "insanity")
        desc = self.check(play.ALICE, "STR", 9, 9)["embed"].description          # 99 against STR 60: fails
        self.assertIn("✋ Manual · **Insane strength**: Bonus die on one STR roll. Not applied by the bot.", desc)
        self.assertIn("✋ Manual · **Insane strength**: ⚠️ **This roll failed. If you invoked Insane strength and "
                      "the failure stands: The Keeper chooses what goes wrong", desc)
        self.assertEqual(self.stored_bp(), 0)                                    # never an automatic die
        desc = self.check(play.ALICE, "STR", 3, 2)["embed"].description          # control: 23 succeeds
        self.assertIn("**Insane strength**: if a roll made with it fails: The Keeper chooses what goes wrong", desc)
        self.assertNotIn("This roll failed", desc)
        desc = self.check(play.ALICE, "DEX", 9, 9)["embed"].description          # another subject: nothing
        self.assertNotIn("Insane strength", desc)

    def test_t4_talents_false_keeps_every_line(self):
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        self.give("night_vision")
        desc = self.check(play.ALICE, "spot_hidden", 3, 7, talents=False)["embed"].description
        self.assertIn("✋ Manual · **Keen Vision**: Bonus die on Spot Hidden rolls. Not added: talent dice are off "
                      "for this roll (`talents:false`).", desc)
        self.assertIn("✋ Manual · **Night Vision**: In darkness, Spot Hidden", desc)
        self.assertEqual(self.stored_bp(), 0)

    def test_t5_at_the_dice_limit_one_line_says_not_added(self):
        from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE as MAX
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        desc = self.check(play.ALICE, "spot_hidden", 3, *([7] * (MAX + 1)), bp=MAX)["embed"].description
        self.assertIn(f"✋ Manual · **Keen Vision**: no bonus die added: the roll already has the most bonus dice "
                      f"allowed ({MAX}).", desc)
        self.assertNotIn("added by the bot", desc)
        self.assertEqual(self.stored_bp(), MAX)

    def test_t2a_luck_re_render_keeps_the_tagged_lines(self):
        self.skill("Spot Hidden", 40)
        self.give("keen_vision")
        self.give("night_vision")
        self.set_res(luck=50)
        kw = self.check(play.ALICE, "spot_hidden", 5, 6, 5)                      # 65, 55 -> 55 against 40: fails
        click = play.it(play.ALICE)
        self.arun(kw["view"].luck_button.callback(click))
        pkw = click.response.calls[0][2]
        press = play.it(play.ALICE)
        self.arun(pkw["view"].option_buttons[0].callback(press))
        desc = press.response.calls[0][2]["embed"].description
        self.assertIn("🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot.", desc)
        self.assertIn("✋ Manual · **Night Vision**:", desc)

    def test_t2a_check_san_shows_hardened_and_points_resilient_to_pulp_sanity(self):
        self.give("hardened")
        self.give("resilient")
        desc = self.check(play.ALICE, "SAN", 9, 9)["embed"].description
        self.assertIn("✋ Manual · **Hardened**: No Sanity loss from attacking other people", desc)
        self.assertIn("✋ Manual · **Resilient**: Used on the loss after the Sanity roll", desc)
        self.assertIn("/pulp sanity", desc)

    def test_t2b_talent_luck_says_what_the_bot_did_and_what_stays_yours(self):
        self.give("tough_guy")
        prompt, press = self.spend("talent_luck", "tough_guy")
        self.assertIn("🤖 Auto · **Tough Guy** for **Ada**: the bot takes the Luck: 50 − 10 = 40.", prompt)
        self.assertIn("Then yours to apply:", prompt)
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points of the damage taken in one round", prompt)
        post = self.public(press)
        self.assertIn("🤖 Auto · **Tough Guy**: ✨ **Ada** paid its Luck: 50 − 10 = 40.", post)
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points", post)
        self.assertIn("/pulp wound", post)
        self.give("resilient")
        text = play.text_of(self.pulp_cmd("talent_luck", play.it(play.ALICE), "resilient"))
        self.assertIn("Resilient has no fixed Luck cost; it is used through `/pulp sanity`.", text)

    def test_t2c_wound_lists_damage_talents(self):
        self.give("tough_guy")
        self.give("insane_constitution", "insane", "insanity")
        text = play.text_of(self.pulp_cmd("wound", play.it(play.ALICE), 8))
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points", text)
        self.assertIn("✋ Manual · **Insane constitution**: When damage is taken, may roll CON", text)
        self.assertIn("✋ Manual · **Insane constitution**: if a roll made with it fails: The hero takes the full damage",
                      text)

    def test_t2d_heal_sanity_and_recovery_tag_the_automatic_effects(self):
        self.give("quick_healer")
        self.give("resilient")
        self.give("lucky")
        self.set_res(hp=10)
        text = play.text_of(self.pulp_cmd("heal", play.it(play.ALICE), play.choice("natural")))
        self.assertIn("3 a day = 3 hit points", text)
        self.assertIn("🤖 Auto · **Quick Healer**: 3 a day instead of 2, counted above.", text)
        prompt, press = self.spend("sanity", 4, 2)
        self.assertIn("🤖 Auto · **Resilient** talent: 2 more Luck removes 2 more points", prompt)
        post = self.public(press)
        self.assertIn("🤖 Auto · **Resilient**: 2 more points removed for 2 Luck.", post)
        self.assertIn("✋ Manual · The bot does not change SAN", post)
        self.set_res(luck=4)
        play.feed(36, 3, 7, 6)
        text = play.text_of(self.pulp_cmd("recover", play.it(play.ALICE)))
        self.assertIn("🤖 Auto · **Lucky**: +1D10 (6).", text)

    def test_t2e_mythos_knowledge_receipt_says_what_the_bot_changed(self):
        self.set_res(san=95)
        call = self.pulp_cmd("talent_add", play.it(play.ALICE), "mythos_knowledge", play.choice("pulp"))
        text = play.text_of(call)
        self.assertIn("🤖 Auto · **Mythos Knowledge**: Cthulhu Mythos 0 → 10.", text)
        self.assertIn("🤖 Auto · **Mythos Knowledge**: current SAN 95 → 89", text)
        self.assertEqual(self.inv().san_current, 89)
        call = self.pulp_cmd("talent_add", play.it(play.ALICE), "keen_vision", play.choice("pulp"))
        self.assertNotIn("🤖", play.text_of(call))                             # control: nothing changed by the bot


if __name__ == "__main__":
    unittest.main()
