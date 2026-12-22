"""Talent parts (data/pulp), the two tags on every in-play surface, insane talents at their moment,
`talents:false` and the bonus-dice limit (docs/PULP.md "Talents in play").

Expected values: the book (talent tables pp. 24-26, insane talents pp. 77-79, p. 62, p. 86) through the
own-words parts, listed here as an authored census; the tag strings from engine.text.i18n, which the surfaces
render. Each refusal is planted into a copy of the data, beside an unchanged control.
"""
import copy
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE as MAX
from engine.text.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from engine.text import post_text
from cocbot.ui import talent_text
from tests import test_pulp_discord_play as play
from tests.helpers import fresh_db
from tests.fakes import HAVE_DISCORD

LANGS = ("en", "zh", "both")
TAGS = {lang: (render("pp_tag_auto", lang), render("pp_tag_manual", lang)) for lang in ("en", "zh")}
# the talent names the Chinese strings translate (catalogue.py); every other name is English data in every language
ZH_NAMES = {"quick_healer": "快速愈合", "resilient": "坚韧", "lucky": "幸运儿"}
ALL_TALENTS = tuple(data.talents()) + tuple(R.insane_talents())


def _names(key):
    return (talent_text.talent_display(key),) + ((ZH_NAMES[key],) if key in ZH_NAMES else ())


class OwnSpecializationTests(unittest.TestCase):
    """(book pp. 24-25): a Firearms or Fighting specialization a player named gets the parts on every firearm
    (or melee) skill; a part on one firearm only does not reach it."""

    def test_named_firearm_and_melee_skills(self):
        conn = fresh_db()
        self.addCleanup(conn.close)
        from cocbot.specializations import slot_families
        fams = slot_families(conn)                                  # the lists the rule relies on are the catalogue's
        self.assertEqual({f: fams[f] for f in R.FAMILY_MEMBERS}, R.FAMILY_MEMBERS)

        def parts(key):
            return {f"{h.talent}:{h.part.id}" for h in R.check_parts(
                ["night_vision", "beady_eye", "outmaneuver", "rapid_fire"], "skill", key)[1]}
        self.assertEqual(parts("firearms__air_rifle"), {"night_vision:shoot", "beady_eye:small", "beady_eye:melee"})
        self.assertIn("rapid_fire:shots", parts("handgun"))                     # control: on the handgun only
        self.assertEqual(parts("fighting__bayonet"), {"outmaneuver:build"})
        self.assertEqual(parts("language_foreign__french"), set())


# --- parts are data, the one source --------------------------------------------------------------------

class PartsDataTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def tearDown(self):
        self.conn.close()

    def raw(self):
        return {n: copy.deepcopy(data._raw(n)) for n in ("archetypes.json", "talents.json", "tables.json")}


    def test_control_every_talent_has_parts_and_the_data_validates(self):
        self.assertEqual(data.validate(self.conn), [])
        self.assertEqual(len(data.talents()), 40)
        self.assertEqual(len(R.insane_talents()), 19)
        for key in ALL_TALENTS:
            self.assertTrue(R.talent_parts(key), key)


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
        """The ten rule details checked against the book and written in our own words."""
        census = [
            ("gadget", "build weird science gadgets"),                       # p. 86
            ("master_of_disguise", "a long way"),                            # p. 26
            ("master_of_disguise", "Hard Spot Hidden or Psychology"),        # p. 26
            ("insane_recall", "temporarily insane"),                         # p. 77
            ("insane_language", "initial reading of a tome"),               # p. 77
            ("insane_brutality", "Hard roll of Charm, Fast Talk or Intimidate"),    # p. 78 (reworded)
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


# --- every in-play surface, every talent, every moment, every language --------------------------------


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


    def test_talents_list_tags_each_part_and_names_its_command(self):
        inv = SimpleNamespace(name="Ada", talents=("tough_guy", "lore", "resilient", "insane_strength"))
        for lang in LANGS:
            text = talent_text.talents_text(inv, lang)
            dl = post_text.data_lang(lang)
            marks = (render("pp_tag_auto", dl), render("pp_tag_manual", dl), render("pp_tag_creation", dl))
            for key in inv.talents:
                for p in R.talent_parts(key):
                    if key == "insane_strength":
                        line = next(l for l in text.split("\n") if "`/check declare:insane_strength`" in l)
                        self.assertTrue(line.startswith(marks[0]), line)
                        continue
                    line = next(l for l in text.split("\n") if p.text in l)
                    self.assertTrue(line.startswith(marks[data.PART_MODES.index(p.mode)]), line)
                    for c in R.part_commands(p):
                        self.assertIn(f"`{c}`", line)
        en = talent_text.talents_text(inv, "en")
        self.assertIn("🤖 Auto: The bot takes the 10 Luck and records the spend. · uses `/pulp talent_luck`", en)
        self.assertIn("Creation: Knows one Lore specialization", en)
        self.assertIn("· uses `/pulp sanity`", en)
        self.assertIn("On failure the Keeper chooses breakage or injury", en)

    def test_sheet_marks_each_talents_tags(self):
        from cocbot.ui.sheet_text import _talent_lines
        inv = SimpleNamespace(talents=("keen_vision", "resilient", "lore", "insane_strength"))
        lines = _talent_lines(inv, "en")
        self.assertTrue(lines[0].startswith("**Keen Vision** 🤖: "), lines[0])
        self.assertTrue(lines[1].startswith("**Resilient** 🤖✋: "), lines[1])
        self.assertTrue(lines[2].startswith("**Lore**: "), lines[2])                 # creation only: no tag
        self.assertTrue(lines[3].startswith("🌀 **Insane strength** ✋ `/check declare:insane_strength` (insane talent)"), lines[3])

    def test_refusal_names_the_command_that_uses_the_talent(self):
        from engine.errors import InvalidState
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

    def test_insane_talent_shows_at_its_roll_and_the_failure_is_emphasised(self):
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

    def test_talents_false_keeps_every_line(self):
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        self.give("night_vision")
        desc = self.check(play.ALICE, "spot_hidden", 3, 7, talents=False)["embed"].description
        self.assertIn("✋ Manual · **Keen Vision**: Bonus die on Spot Hidden rolls. Not added: talent dice are off "
                      "for this roll (`talents:false`).", desc)
        self.assertIn("✋ Manual · **Night Vision**: In darkness, Spot Hidden", desc)
        self.assertEqual(self.stored_bp(), 0)

    def test_at_the_dice_limit_one_line_says_not_added(self):
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        desc = self.check(play.ALICE, "spot_hidden", 3, *([7] * (MAX + 1)), bp=MAX)["embed"].description
        self.assertIn(f"✋ Manual · **Keen Vision**: no bonus die added: the roll already has the most bonus dice "
                      f"allowed ({MAX}).", desc)
        self.assertNotIn("added by the bot", desc)
        self.assertEqual(self.stored_bp(), MAX)

    def test_luck_re_render_keeps_the_tagged_lines(self):
        from tests.test_roll_discord import FakeMessage
        self.skill("Spot Hidden", 40)
        self.give("keen_vision")
        self.give("night_vision")
        self.set_res(luck=50)
        kw = self.check(play.ALICE, "spot_hidden", 5, 6, 5)                      # 65, 55 -> 55 against 40: fails
        public = FakeMessage()
        click = play.it(play.ALICE, message=public)
        self.arun(kw["view"].luck_button.callback(click))
        pkw = click.response.calls[0][2]
        press = play.it(play.ALICE)
        self.arun(pkw["view"].option_buttons[0].callback(press))
        desc = public.edits[0]["embed"].description
        self.assertIn("🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot.", desc)
        self.assertIn("✋ Manual · **Night Vision**:", desc)

    def test_check_san_shows_hardened_and_points_resilient_to_pulp_sanity(self):
        self.give("hardened")
        self.give("resilient")
        desc = self.check(play.ALICE, "SAN", 9, 9)["embed"].description
        self.assertIn("✋ Manual · **Hardened**: No Sanity loss from attacking other people", desc)
        self.assertIn("✋ Manual · **Resilient**: Used on the loss after the Sanity roll", desc)
        self.assertIn("/pulp sanity", desc)

    def test_talent_luck_says_what_the_bot_did_and_what_stays_yours(self):
        self.give("tough_guy")
        prompt, press = self.spend("talent_luck", "tough_guy")
        self.assertIn("🤖 Auto · **Tough Guy** for **Ada**: the bot takes the Luck: 50 − 10 = 40.", prompt)
        self.assertIn("Then yours to apply:", prompt)
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points of the damage taken in one round", prompt)
        post = self.public(press)
        self.assertIn("🤖 Auto · **Tough Guy** · **Ada** paid 10 Luck.", post)
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points", post)
        self.assertIn("/pulp wound", post)
        self.give("resilient")
        text = play.text_of(self.pulp_cmd("talent_luck", play.it(play.ALICE), "resilient"))
        self.assertIn("Resilient has no fixed Luck cost; it is used through `/pulp sanity`.", text)

    def test_wound_lists_damage_talents(self):
        self.give("tough_guy")
        self.give("insane_constitution", "insane", "insanity")
        text = play.text_of(self.pulp_cmd("wound", play.it(play.ALICE), 8))
        self.assertIn("✋ Manual · **Tough Guy**: Up to 5 points", text)
        self.assertIn("✋ Manual · **Insane constitution**: When damage is taken, may roll CON", text)
        self.assertIn("✋ Manual · **Insane constitution**: if a roll made with it fails: The hero takes the full damage",
                      text)

    def test_heal_sanity_and_recovery_tag_the_automatic_effects(self):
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
        self.assertNotIn("SAN 45 →", post)  # the loss was reduced to zero
        self.set_res(luck=4)
        play.feed(36, 3, 7, 6)
        text = play.text_of(self.pulp_cmd("recover", play.it(play.ALICE)))
        self.assertIn("🤖 Auto · **Lucky**: +1D10 (6).", text)

    def test_mythos_knowledge_receipt_says_what_the_bot_changed(self):
        self.set_res(san=95)
        i = play.it(play.ALICE)
        self.pulp_cmd("talent_add", i, "mythos_knowledge", play.choice("pulp"))
        text = i.followup.calls[0][0][0]
        self.assertIn("Cthulhu Mythos — → 10", text)
        self.assertIn("SAN 95 → 89", text)
        self.assertEqual(self.inv().san_current, 89)
        call = self.pulp_cmd("talent_add", play.it(play.ALICE), "keen_vision", play.choice("pulp"))
        self.assertNotIn("🤖", play.text_of(call))                             # control: nothing changed by the bot


if __name__ == "__main__":
    unittest.main()
