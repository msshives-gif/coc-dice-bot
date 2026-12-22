"""Talent effects and their messages (docs/PULP.md "Talents in play").

Expected values: the book (talents pp. 24-26, insane talents pp. 77-79) through the own-words parts; the tag and
receipt strings from engine.text.i18n; the SAN numbers from the model's definition (POW when never edited, capped at
99 - Cthulhu Mythos); the docs table from the data it documents. Each check has a control beside it.
"""
import re
import unittest
from types import SimpleNamespace

from engine.text.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.roll_talents import Choice, declare_choices
from cocbot.pulp.roll_talent_service import TalentDisplay
from engine.text import post_text
from cocbot.ui import pulp_text, roll_talent_text, table_text, talent_text
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS, LANGS, TAGS, _names

ALICE, KEEPER, TABLE = play.ALICE, play.KEEPER, play.TABLE


def _starts(lang):
    return TAGS["en"] + TAGS["zh"] if lang == "both" else TAGS[lang]


def _fixed(t):
    return isinstance(t.luck_cost, int) and not isinstance(t.luck_cost, bool)


# --- the surfaces the walk did not reach ------------------------------------------------------------------

class SurfaceWalkTests(unittest.TestCase):
    """No talent effect without a tag on the talent tables, the Keeper's history lines, and every roll line
    (declared, declared with no effect, applied, no room, the Keeper's consequence), in every language."""

    def assert_tagged(self, text, key, lang, where, heads=()):
        creation = tuple(render("pp_tag_creation", c) for c in ("en", "zh"))   # acts at creation: not an in-play effect
        for line in text.split("\n"):
            if line.startswith(heads + creation):
                continue
            if any(n in line for n in _names(key)):
                self.assertTrue(line.startswith(_starts(lang)), (where, lang, line))

    def assert_parts_tagged(self, text, key, lang, where):
        dl = post_text.data_lang(lang)
        marks = (render("pp_tag_auto", dl), render("pp_tag_manual", dl), render("pp_tag_creation", dl))
        lines = text.split("\n")
        for p in R.talent_parts(key):
            if key in ("rapid_fire", "insane_strength"):
                command = "/check shots:" if key == "rapid_fire" else "/check declare:insane_strength"
                self.assertTrue(any(l.startswith(marks[0]) and command in l for l in lines),
                                (where, lang, key, text))
                continue
            self.assertTrue(any(p.text in l and l.startswith(marks[data.PART_MODES.index(p.mode)]) for l in lines),
                            (where, lang, p.id, text))

    def test_tables_show_each_part_with_its_tag(self):
        walked = 0
        table = data.tables()["insane_talents"]
        for entry in table.entries:
            key = R.insane_talent_key(entry.name)
            for lang in LANGS:
                for campaign in (False, True):
                    text = table_text.table_text(R.TableRoll("insane_talents", table.die, entry.low, entry), lang, campaign)
                    with self.subTest(table="insane", talent=key, lang=lang, campaign=campaign):
                        walked += 1
                        self.assert_tagged(text, key, lang, "insane table", heads=("🎲",))
                        self.assert_parts_tagged(text, key, lang, "insane table")
                        self.assertNotIn(entry.summary, text)            # the untagged summary is gone
        for key, t in data.talents().items():
            for lang in LANGS:
                text = "\n".join(table_text.random_talents_messages([R.RolledTalent(1, t.roll, key)], lang, wanted=1))
                with self.subTest(table="random", talent=key, lang=lang):
                    walked += 1
                    self.assert_tagged(text, key, lang, "random table", heads=("• ",))
                    self.assert_parts_tagged(text, key, lang, "random table")
        self.assertEqual(walked, 19 * 3 * 2 + 40 * 3)

    def test_keeper_history_lines_tag_the_talent(self):
        import json
        cases = [("pulp_talent_spend", {"talent_key": k}, k) for k, t in data.talents().items() if _fixed(t)]
        cases.append(("pulp_halve_sanity", {"sanity_loss": 4, "sanity_loss_after": 0, "halved": True,
                                            "resilient_points": 2}, "resilient"))
        for kind, detail, key in cases:
            for lang in LANGS:
                text = pulp_text.pulp_event_detail(kind, json.dumps(detail), lang)
                with self.subTest(kind=kind, talent=key, lang=lang):
                    for seg in re.split(r" · (?=🤖|✋)|\(|, | / |\n", text):
                        if any(n in seg for n in _names(key)):
                            self.assertTrue(seg.startswith(_starts(lang)), (lang, seg, text))
                    self.assertTrue(any(n in text for n in _names(key)), text)


# --- talent data and text -------------------------------------------------------------------------------------

class PartTextTests(unittest.TestCase):


    def test_declare_without_apply_is_allowed_and_offered(self):
        from tests.helpers import fresh_db
        conn = fresh_db()
        self.assertEqual(data.validate(conn), [])
        conn.close()
        for key, pid, kind, subject in (("insane_constitution", "halve", "characteristic", "CON"),
                                        ("insane_language", "speak", "skill", "language_foreign"),
                                        ("insane_sense_of_direction", "way", "characteristic", "LUCK")):
            part = next(p for p in R.talent_parts(key) if p.id == pid)
            self.assertTrue(part.declare and not part.apply and part.on_fail, key)
            self.assertEqual([(c.talent_key, c.part_id, c.effect) for c in declare_choices([key], kind, subject)],
                             [(key, pid, "")])
            self.assertEqual([c.value for c in declare_choices([key])], [f"{key}:{pid}:"])
            label = roll_talent_text.declare_choice_label(Choice(key, pid, ""), "en")
            self.assertIn("no change to the dice", label)
        for key, entry in R.insane_talents().items():          # every part with a risk is declared
            for p in entry.parts:
                if p.on_fail:
                    self.assertTrue(p.declare, key)

    def test_insane_language_line_keeps_the_context(self):
        part = next(p for p in R.talent_parts("insane_language"))
        line = "\n".join(roll_talent_text.talent_check_lines(["insane_language"], "skill", "language_foreign", "en"))
        self.assertNotIn("/check 75", line)
        for words in ("instead of the skill", "75", "/check declare:", "Keeper"):
            self.assertIn(words, part.how)
        self.assertIn(part.how, line)

    def test_who_changes_a_resource(self):
        # Psychic Power's magic points are taken by the check's Pay the cost button, so it names no resource
        census = {("insane_skill_augmentation", "cost"): "san", ("resilient", "use"): "san"}
        found = {(k, p.id): p.resource for k in ALL_TALENTS for p in R.talent_parts(k) if p.resource}
        self.assertEqual(found, census)
        # tripwire: a how that has someone change a resource names it
        verbs = re.compile(r"\b(subtract|deduct|take .* off|add .* to|lose|spend)\b", re.I)
        nouns = re.compile(r"\b(magic points|MP|SAN|Sanity|hit points|HP|Luck)\b")
        for k in ALL_TALENTS:
            for p in R.talent_parts(k):
                if p.how and verbs.search(p.how) and nouns.search(p.how) and "/pulp wound" not in p.how:
                    self.assertIsNotNone(p.resource, (k, p.id, p.how))
        for (key, pid), res in census.items():
            part = next(p for p in R.talent_parts(key) if p.id == pid)
            for lang in ("en", "zh"):
                keeper = render("pp_part_who_keeper", lang, res=render(f"res_{res}", lang))
                self_ = render("pp_part_who_self", lang, res=render(f"res_{res}", lang))
                if key == "resilient":                # the loss goes to the Keeper's button or /pulp sanity
                    keeper = render("pp_part_who_resilient_keeper", lang)
                    self_ = render("pp_part_who_resilient_self", lang)
                for campaign, want, not_want in ((True, keeper, self_), (False, self_, keeper)):
                    with self.subTest(talent=key, lang=lang, campaign=campaign):
                        lst = talent_text.talents_text(SimpleNamespace(name="Ada", talents=(key,)), lang, campaign)
                        self.assertIn(want, lst)
                        self.assertNotIn(not_want, lst)
                        for subject in part.subjects:
                            kind = "characteristic" if subject in data.CHARACTERISTICS + ("SAN", "LUCK") else "skill"
                            chk = "\n".join(roll_talent_text.talent_check_lines([key], kind, subject, lang, campaign=campaign))
                            self.assertIn(want, chk)
                            roll = SimpleNamespace(met=True, campaign_id=7 if campaign else None,
                                                   luck_scope="campaign" if campaign else "personal",
                                                   effective=1, difficulty="regular")   # consequence()
                            d = TalentDisplay((), {1: 0}, (R.HeldPart(key, part),), (), frozenset(), True)
                            self.assertIn(want, "\n".join(roll_talent_text.roll_talent_lines(d, roll, lang)))

    def test_held_insane_talent_has_no_fixed_cost(self):
        from engine.errors import InvalidState
        from cocbot.pulp.service import PulpService
        svc = PulpService.__new__(PulpService)
        for key, entry in R.insane_talents().items():
            hero = SimpleNamespace(inv=SimpleNamespace(talents=(key,)))
            with self.assertRaises(InvalidState) as e:
                svc._talent_spend_terms(hero, 50, key)
            msg = e.exception.args[0]
            self.assertEqual((msg.code, msg.params["key"]), ("pulp_talent_no_cost", entry.name), key)
        with self.assertRaises(InvalidState) as e:                              # control: not held
            svc._talent_spend_terms(SimpleNamespace(inv=SimpleNamespace(talents=())), 50, "insane_strength")
        self.assertEqual(e.exception.args[0].code, "talent_not_held")

    def test_talents_list_splits_between_talents(self):
        inv = SimpleNamespace(name="Ada", talents=ALL_TALENTS)
        heads = ("• ",)
        for lang in LANGS:
            for limit in (2000, 700):            # 700: above the longest single part line (605)
                msgs = talent_text.talents_messages(inv, lang, limit=limit)
                with self.subTest(lang=lang, limit=limit):
                    self.assertGreater(len(msgs), 1)
                    for m in msgs:
                        self.assertLessEqual(len(m), limit)
                    for m in msgs[1:]:
                        self.assertTrue(m.startswith(heads), m[:80])
                    joined = "\n".join(msgs)
                    for line in talent_text.talents_text(inv, lang).split("\n"):
                        self.assertIn(line, joined)
        # one talent too long for one message: its heading starts every message
        msgs = talent_text.talents_messages(SimpleNamespace(name="Ada", talents=("master_of_disguise",)), "en", limit=320)
        head = "• " + render("pp_talent_head", "en", talent="Master of Disguise", kind=render("pp_talent_kind_pulp", "en"))
        self.assertGreater(len(msgs), 2)
        for m in msgs[1:]:
            self.assertTrue(m.startswith(head), m)
        # control: the old splitter starts a message with a part line
        old = post_text.split_message(talent_text.talents_text(inv, "zh"), 700)
        self.assertTrue(any(not m.startswith(heads) for m in old[1:]))

    def test_numbers_in_part_texts_agree_with_the_data(self):
        """Every number a part text states that the data also holds (an effect value or a Luck cost) is the same."""
        ties = [("quick_healer", "heal", r"gives (\d+) hit points", lambda t: t.effects["healing_per_day"]),
                ("lucky", "recovery", r"regain (1D\d+)", lambda t: t.effects["luck_recovery_bonus"]),
                ("mythos_knowledge", "start", r"Mythos (\d+)", lambda t: t.effects["starting_skill"]["value"]),
                ("mythos_knowledge", "award", r"rises to (\d+)", lambda t: t.effects["starting_skill"]["value"])]
        numeric = {k for k, t in data.talents().items()
                   if any(e in t.effects for e in ("healing_per_day", "luck_recovery_bonus", "starting_skill"))}
        self.assertEqual({k for k, *_ in ties}, numeric)                      # every talent with a number in effects
        for key, t in data.talents().items():
            if _fixed(t):
                ties.append((key, "luck", r"takes the (\d+) Luck", lambda t: t.luck_cost))
                for p in t.parts:
                    if p.luck:
                        self.assertEqual(p.luck, t.luck_cost, key)
                        ties.append((key, p.id, r"with the (\d+) Luck", lambda t: t.luck_cost))
        for key, pid, pattern, value in ties:
            t = data.talent(key)
            text = next(p.text for p in t.parts if p.id == pid)
            m = re.search(pattern, text)
            with self.subTest(talent=key, part=pid):
                self.assertIsNotNone(m, text)
                self.assertEqual(m.group(1), str(value(t)))


# --- the doc table's row for a part (docs/PULP.md "Talents in play"): columns from the data ---------------------


# --- through the commands (mocked interactions, real temporary database) -----------------------------------------

class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign",
              "check", "spend", "confirm", "public"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CommandTests(_Helpers):
    def chars(self, **values):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, self.ada_id, values)

    def add_mythos(self, channel=play.LOUNGE):
        i = play.it(ALICE, channel)
        self.pulp_cmd("talent_add", i, "mythos_knowledge", play.choice("pulp"))
        return i.followup.calls[0][0][0]

    def check_target(self, channel):
        kw = self.check(ALICE, "SAN", 0, 0, channel=channel)
        return kw["embed"].description

    def test_a_never_edited_sanity_is_reported(self):
        """POW 95, Mythos 0, SAN 95: the sheet shows 95, the award lowers it to 89."""
        self.chars(POW=95)
        self.set_res(san=95)            # a finished sheet's SAN no longer follows POW
        self.assertEqual(self.inv().san, 95)
        text = self.add_mythos()
        self.assertIn("SAN 95 → 89", text)
        self.assertNotIn("no change", text)
        self.assertEqual(self.inv().san, 89)

    def test_insane_recall_on_any_skill_and_hardened_at_the_sanity_loss(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "History", 40)
        self.give("insane_recall", "insane", "insanity")
        desc = self.check(ALICE, "history", 9, 9)["embed"].description
        self.assertIn("✋ Manual · **Insane recall**: Bonus die on an EDU, Know or skill roll", desc)
        self.assertIn("This roll failed. If you invoked Insane recall", desc)
        desc = self.check(ALICE, "STR", 9, 9)["embed"].description              # control: a characteristic
        self.assertNotIn("Insane recall", desc)
        self.give("hardened")
        self.give("resilient")
        prompt, press = self.spend("sanity", 4, 2)
        self.assertIn("✋ Manual · **Hardened**: No Sanity loss from attacking other people", prompt)
        self.assertIn("✋ Manual · **Hardened**:", self.public(press))

    def test_declaring_a_part_with_no_effect_records_it_and_shows_the_consequence(self):
        self.give("insane_sense_of_direction", "insane", "insanity")
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete
        i = play.it(ALICE)
        i.namespace.target_or_skill = "Luck"
        self.assertEqual([c.value for c in self.arun(cb(i, ""))], ["insane_sense_of_direction:way:"])
        play.feed(9, 9)                                                          # 99 against Luck 50: fails
        i = play.it(ALICE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Luck", 0, None, True, False,
                                                              "insane_sense_of_direction:way:"))
        desc = i.response.calls[0][2]["embed"].description
        with self.conn() as c:
            row = c.execute("SELECT how, effect, luck_cost FROM roll_talents").fetchone()
            bp = c.execute("SELECT bonus_penalty FROM rolls ORDER BY roll_id DESC").fetchone()[0]
        self.assertEqual((tuple(row), bp), (("declared", None, 0), 0))         # nothing added to the dice
        self.assertIn("✋ Manual · **Insane sense of direction**: declared before the roll and recorded", desc)
        self.assertIn("For the Keeper to apply: The hero walks straight into a trap", desc)
        play.feed(1, 0)                                                          # control: 01 succeeds
        i = play.it(ALICE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Luck", 0, None, True, False,
                                                              "insane_sense_of_direction:way:"))
        desc = i.response.calls[0][2]["embed"].description
        self.assertNotIn("For the Keeper to apply", desc)

    def test_talent_luck_with_a_held_insane_talent(self):
        self.give("insane_strength", "insane", "insanity")
        text = play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE), "insane_strength"))
        self.assertIn("Insane strength has no fixed Luck cost.", text)
        self.assertNotIn("does not have", text)

    def test_talents_command_splits_between_talents(self):
        from engine.text.preferences import set_language
        with self.conn() as c:
            set_language(c, ALICE, "zh")
        for k in data.talents():
            if k not in self.inv().talents:
                self.give(k)
        for k in R.insane_talents():
            self.give(k, "insane", "insanity")
        i = play.it(ALICE)
        self.pulp_cmd("talents", i)
        # Insane understanding has a separate question after the list.
        from apps.discord_bot.play.luck.pulp_cog import UnderstandingView
        msgs = [i.response.calls[0][1][0]] + [a[0] for a, kw in i.followup.calls
                                             if not isinstance(kw.get("view"), UnderstandingView)]
        self.assertGreater(len(msgs), 2)
        for m in msgs[1:]:
            self.assertTrue(m.startswith("• "), m[:60])

    def test_luck_turning_a_failure_into_a_success_drops_the_failure_emphasis(self):
        from tests.test_roll_discord import FakeMessage
        self.give("insane_strength", "insane", "insanity")
        self.set_res(luck=50)
        kw = self.check(ALICE, "STR", 5, 6)                                     # 65 against STR 60: fails by 5
        self.assertIn("This roll failed", kw["embed"].description)
        public = FakeMessage()
        click = play.it(ALICE, message=public)
        self.arun(kw["view"].luck_button.callback(click))
        pkw = click.response.calls[0][2]
        press = play.it(ALICE)
        self.arun(pkw["view"].option_buttons[0].callback(press))               # Regular: 5 Luck
        desc = public.edits[0]["embed"].description
        self.assertNotIn("This roll failed", desc)
        self.assertNotIn("⚠️", desc)
        self.assertIn("if a roll made with it fails", desc)                     # the consequence, not emphasised

    def test_check_in_a_campaign_names_the_keeper(self):
        self.give("resilient")
        cid = self.campaign()
        desc = self.check(ALICE, "SAN", 9, 9, channel=TABLE)["embed"].description
        self.assertIn("In a campaign the Keeper enters the loss", desc)
        desc = self.check(ALICE, "SAN", 9, 9)["embed"].description             # control: outside the campaign
        self.assertIn("Use `/pulp sanity` with `resilient:` points", desc)
        self.assertTrue(cid)


if __name__ == "__main__":
    unittest.main()
