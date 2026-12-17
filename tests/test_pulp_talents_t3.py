"""Lane T3: the talent fix round (docs/PULP.md "Talents in play"; review findings GPT T-M1..T-m5, Opus n5..n10).

Expected values: the book (talents pp. 24-26, insane talents pp. 77-79) through the own-words parts; the tag and
receipt strings from cocbot.i18n; the SAN numbers from the model's definition (POW when never edited, capped at
99 - Cthulhu Mythos); the docs table from the data it documents. Each check has a control beside it.
"""
import re
import unittest
from types import SimpleNamespace

from cocbot.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.roll_talents import Choice, RollTalent, TalentDisplay, declare_choices
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS, LANGS, TAGS, _names

ALICE, KEEPER, TABLE = play.ALICE, play.KEEPER, play.TABLE


def _pulp_rules():
    from cocbot.campaigns.rules import standalone_profile
    from cocbot.rulesets import PULP
    return standalone_profile(PULP)


PULP_RULES = _pulp_rules()


def _starts(lang):
    return TAGS["en"] + TAGS["zh"] if lang == "both" else TAGS[lang]


def _fixed(t):
    return isinstance(t.luck_cost, int) and not isinstance(t.luck_cost, bool)


# --- V6: the surfaces the walk did not reach ------------------------------------------------------------------

class SurfaceWalkTests(unittest.TestCase):
    """No talent effect without a tag on the talent tables, the Keeper's history lines, and every line stage 2 added
    (declared, declared with no effect, applied, no room, the Keeper's consequence), in every language."""

    def assert_tagged(self, text, key, lang, where, heads=()):
        creation = tuple(render("pp_tag_creation", c) for c in ("en", "zh"))   # acts at creation: not an in-play effect
        for line in text.split("\n"):
            if line.startswith(heads + creation):
                continue
            if any(n in line for n in _names(key)):
                self.assertTrue(line.startswith(_starts(lang)), (where, lang, line))

    def assert_parts_tagged(self, text, key, lang, where):
        dl = T.data_lang(lang)
        marks = (render("pp_tag_auto", dl), render("pp_tag_manual", dl), render("pp_tag_creation", dl))
        lines = text.split("\n")
        for p in R.talent_parts(key):
            self.assertTrue(any(p.text in l and l.startswith(marks[data.PART_MODES.index(p.mode)]) for l in lines),
                            (where, lang, p.id, text))

    def test_tables_show_each_part_with_its_tag(self):
        walked = 0
        table = data.tables()["insane_talents"]
        for entry in table.entries:
            key = R.insane_talent_key(entry.name)
            for lang in LANGS:
                for campaign in (False, True):
                    text = T.table_text(R.TableRoll("insane_talents", table.die, entry.low, entry), lang, campaign)
                    with self.subTest(table="insane", talent=key, lang=lang, campaign=campaign):
                        walked += 1
                        self.assert_tagged(text, key, lang, "insane table", heads=("🎲",))
                        self.assert_parts_tagged(text, key, lang, "insane table")
                        self.assertNotIn(entry.summary, text)            # the untagged summary is gone
        for key, t in data.talents().items():
            for lang in LANGS:
                text = "\n".join(T.random_talents_messages([R.RolledTalent(1, t.roll, key)], lang, wanted=1))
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
                text = T.pulp_event_detail(kind, json.dumps(detail), lang)
                with self.subTest(kind=kind, talent=key, lang=lang):
                    for seg in re.split(r" · (?=🤖|✋)|\(|, | / |\n", text):
                        if any(n in seg for n in _names(key)):
                            self.assertTrue(seg.startswith(_starts(lang)), (lang, seg, text))
                    self.assertTrue(any(n in text for n in _names(key)), text)

    def test_planted_untagged_table_and_line_are_caught(self):
        with self.assertRaises(AssertionError):           # the old table text: the entry and its summary, no tags
            self.assert_parts_tagged("🎲 **Insane talent** (1D20): rolled 1 → **Insane strength**\nBonus die on one "
                                     "STR roll.", "insane_strength", "en", "x")
        with self.assertRaises(AssertionError):
            self.assert_tagged("**Insane language**: declared before the roll", "insane_language", "en", "x")

    def test_stage_two_lines_are_tagged(self):
        walked = 0
        for key in ALL_TALENTS:
            for p in R.talent_parts(key):
                if p.mode != "manual" or not (p.subjects or data.ANY_SKILL_CHECK in p.on):
                    continue
                subject = p.subjects[0] if p.subjects else "history"
                kind = "characteristic" if subject in data.CHARACTERISTICS + data.CHECK_EXTRA_SUBJECTS else "skill"
                held = R.HeldPart(key, p)
                displays = {"not used, no button": TalentDisplay((), {1: 0}, (held,), (), frozenset(), True)}
                if p.apply or p.declare:
                    effect = p.apply[0] if p.apply else None
                    row = RollTalent(1, 1, key, p.id, "declared", effect, p.luck or 0, None, "1", "r", "t")
                    displays["declared"] = TalentDisplay((row,), {1: 0}, (), (), frozenset(), True)
                if p.apply and not p.declare:
                    row = RollTalent(1, 2, key, p.id, "applied", p.apply[0], 0, 1, "1", "r", "t")
                    displays["applied"] = TalentDisplay((row,), {2: 1}, (), (), frozenset(), True)
                    displays["button"] = TalentDisplay((), {1: 0}, (held,), (Choice(key, p.id, p.apply[0]),),
                                                       frozenset(), True)
                    displays["no room"] = TalentDisplay((), {1: 0}, (held,), (), frozenset({(key, p.id)}), True)
                for where, d in displays.items():
                    for met in (True, False):
                        for camp in (None, 7):
                            # lane T4: who applies follows the Luck scope (W4); a part judged against its own
                            # number (W2) reads the roll's number, difficulty and rules
                            roll = SimpleNamespace(met=met, campaign_id=camp, subject_kind=kind, subject_key=subject,
                                                   luck_scope="campaign" if camp else "personal",
                                                   effective=10 if met else 99, natural=10 if met else 99,
                                                   difficulty="regular", rules=PULP_RULES)
                            for lang in LANGS:
                                walked += 1
                                text = "\n".join(T.roll_talent_lines(d, roll, lang))
                                with self.subTest(talent=key, part=p.id, where=where, met=met, lang=lang):
                                    self.assert_tagged(text, key, lang, where)
                                    self.assertTrue(text)
                                    if where == "declared" and not met and p.on_fail:     # the Keeper's line
                                        self.assertIn(p.on_fail, text)
                                    if met:
                                        self.assertNotIn("⚠️", text)
        self.assertGreater(walked, 1000)


# --- V2, V3, V4, V5, V7, V8, V11, V12 on the data and the text ---------------------------------------------------

class PartTextTests(unittest.TestCase):
    def test_v2_paid_manual_parts_say_their_cost_everywhere_but_the_receipt(self):
        """Every manual part of a fixed-cost talent at the talent_luck moment: the wound line, the check line and the
        list say the cost and the command; the payment's receipt does not (it is the payment)."""
        from cocbot.pulp.service import PulpActionResult
        population = [(k, p) for k, t in data.talents().items() if _fixed(t)
                      for p in t.parts if p.mode == "manual" and "talent_luck" in p.on]
        self.assertEqual(len(population), 8)
        for key, p in population:
            cost = data.talent(key).luck_cost
            for lang in LANGS:
                dl = T.data_lang(lang)
                want = render("pp_part_luck", dl, luck=cost)
                surfaces = {"list": T.talents_text(SimpleNamespace(name="Ada", talents=(key,)), lang)}
                if "wound" in p.on:
                    surfaces["wound"] = T.wound_text("Ada", R.wound_outcome(24, 20, 6), None, lang, [key])
                for subject in p.subjects:
                    kind = "characteristic" if subject in data.CHARACTERISTICS + data.CHECK_EXTRA_SUBJECTS else "skill"
                    surfaces[f"check {subject}"] = "\n".join(T.talent_check_lines([key], kind, subject, lang))
                for where, text in surfaces.items():
                    line = next(l for l in text.split("\n") if p.text in l)
                    with self.subTest(talent=key, part=p.id, where=where, lang=lang):
                        self.assertTrue(want in line or render("pp_part_luck_declared", dl, luck=cost) in line, line)
                res = PulpActionResult("talent_spend", 1, "Ada", None, 50, 50 - cost, cost, talent_key=key)
                receipt = T.outcome_text(res, lang)
                self.assertNotIn(want, receipt)
                self.assertIn(p.text, receipt)

    def test_v3_moments_census(self):
        """The moments this round changed, each against the book page that names the wider use."""
        census = {("hardened", "san"): {"check:SAN", "sanity_loss"},                         # p. 25
                  ("insane_recall", "die"): {"check:EDU", data.ANY_SKILL_CHECK},             # p. 77
                  ("resourceful", "find"): {"talent_luck", "check:LUCK"}}                    # p. 26
        for (key, pid), moments in census.items():
            part = next(p for p in R.talent_parts(key) if p.id == pid)
            self.assertEqual(set(part.on), moments, key)
        self.assertIn(data.ANY_SKILL_CHECK, data.PART_MOMENTS)
        _, manual = R.check_parts(["insane_recall"], "skill", "history")
        self.assertEqual([h.talent for h in manual], ["insane_recall"])
        _, manual = R.check_parts(["insane_recall"], "characteristic", "STR")                 # control: not a skill
        self.assertEqual(manual, ())
        self.assertEqual(R.part_commands(next(p for p in R.talent_parts("hardened"))), ("/check", "/pulp sanity"))

    def test_v4_declare_without_apply_is_allowed_and_offered(self):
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
            label = T.declare_choice_label(Choice(key, pid, ""), "en")
            self.assertIn("no change to the dice", label)
        for key, entry in R.insane_talents().items():          # every part with a risk is declared
            for p in entry.parts:
                if p.on_fail:
                    self.assertTrue(p.declare, key)

    def test_v5_insane_language_line_keeps_the_context(self):
        part = next(p for p in R.talent_parts("insane_language"))
        line = "\n".join(T.talent_check_lines(["insane_language"], "skill", "language_foreign", "en"))
        self.assertNotIn("/check 75", line)
        for words in ("does not change the target", "75", "/check declare:", "Keeper"):
            self.assertIn(words, part.how)
        self.assertIn(part.how, line)

    def test_v7_who_changes_a_resource(self):
        census = {("psychic_power", "mp"): "mp", ("insane_skill_augmentation", "cost"): "san",
                  ("resilient", "use"): "san"}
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
                for campaign, want, not_want in ((True, keeper, self_), (False, self_, keeper)):
                    with self.subTest(talent=key, lang=lang, campaign=campaign):
                        lst = T.talents_text(SimpleNamespace(name="Ada", talents=(key,)), lang, campaign)
                        self.assertIn(want, lst)
                        self.assertNotIn(not_want, lst)
                        for subject in part.subjects:
                            kind = "characteristic" if subject in data.CHARACTERISTICS + ("SAN", "LUCK") else "skill"
                            chk = "\n".join(T.talent_check_lines([key], kind, subject, lang, campaign=campaign))
                            self.assertIn(want, chk)
                            roll = SimpleNamespace(met=True, campaign_id=7 if campaign else None,
                                                   luck_scope="campaign" if campaign else "personal",   # T4, W4
                                                   effective=1, difficulty="regular")   # T5, Y2: consequence()
                            d = TalentDisplay((), {1: 0}, (R.HeldPart(key, part),), (), frozenset(), True)
                            self.assertIn(want, "\n".join(T.roll_talent_lines(d, roll, lang)))

    def test_v8_held_insane_talent_has_no_fixed_cost(self):
        from cocbot.characters.service import InvalidState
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

    def test_v9_talents_list_splits_between_talents(self):
        inv = SimpleNamespace(name="Ada", talents=ALL_TALENTS)
        heads = ("• ",)
        for lang in LANGS:
            for limit in (2000, 700):            # 700: above the longest single part line (605)
                msgs = T.talents_messages(inv, lang, limit=limit)
                with self.subTest(lang=lang, limit=limit):
                    self.assertGreater(len(msgs), 1)
                    for m in msgs:
                        self.assertLessEqual(len(m), limit)
                    for m in msgs[1:]:
                        self.assertTrue(m.startswith(heads), m[:80])
                    joined = "\n".join(msgs)
                    for line in T.talents_text(inv, lang).split("\n"):
                        self.assertIn(line, joined)
        # one talent too long for one message: its heading starts every message
        msgs = T.talents_messages(SimpleNamespace(name="Ada", talents=("master_of_disguise",)), "en", limit=320)
        head = "• " + render("pp_talent_head", "en", talent="Master of Disguise", kind=render("pp_talent_kind_pulp", "en"))
        self.assertGreater(len(msgs), 2)
        for m in msgs[1:]:
            self.assertTrue(m.startswith(head), m)
        # control: the old splitter starts a message with a part line
        old = T.split_message(T.talents_text(inv, "zh"), 700)
        self.assertTrue(any(not m.startswith(heads) for m in old[1:]))

    def test_v12_numbers_in_part_texts_agree_with_the_data(self):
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

    def test_v12_docs_table_agrees_with_the_data_row_for_row(self):
        import os
        doc = open(os.path.join(data.repo_root(), "docs", "PULP.md"), encoding="utf-8").read()
        section = doc[doc.index("### Talents in play"):doc.index("## 2. Game system")]
        rows = [r for r in section.split("\n") if r.startswith("| ") and not r.startswith("| Talent |")]
        expected = [doc_row(k, p) for k in ALL_TALENTS for p in R.talent_parts(k)]
        self.assertEqual(len(rows), len(expected))
        for got, want in zip(rows, expected):
            self.assertEqual(got, want)


# --- the doc table's row for a part (docs/PULP.md "Talents in play"): columns from the data ---------------------

FIREARMS = {"bow", "flamethrower", "handgun", "heavy_weapon", "machine_gun", "rifle_shotgun", "submachine_gun"}
MELEE = {"axe", "brawl", "chainsaw", "flail", "garrote", "spear", "sword", "whip"}
PSYCHIC = {"clairvoyance", "divination", "medium", "psychometry", "telekinesis"}


def doc_where(p):
    cmds = R.part_commands(p)
    if not cmds:
        return "-"
    subj = list(p.subjects)
    names = []
    if FIREARMS <= set(subj):
        names.append("every firearm")
    elif MELEE <= set(subj):
        names.append("every melee skill")
    elif PSYCHIC <= set(subj):
        names.append("each psychic skill")
    else:
        names += [s if s in data.CHARACTERISTICS + data.CHECK_EXTRA_SUBJECTS else s.replace("_", " ") for s in subj]
    if data.ANY_SKILL_CHECK in p.on:
        names.append("any skill")
    where = ", ".join(f"`{c}`" for c in cmds)
    return f"{where} ({', '.join(names)})" if names else where


def doc_status(key, p):
    if p.mode == "auto":
        return "The bot applies it" + (" (not on Idea rolls)" if "idea" in p.except_aliases else "")
    if p.mode == "creation":
        return "Applied when the hero is made"
    if p.apply and p.declare:
        bits = ["Declared before the roll with `/check declare:`, then applied by the bot"]
        if p.luck:
            bits.append(f"the bot takes the {p.luck} Luck then")
        if p.no_improvement:
            bits.append("no improvement check")
        if p.on_fail:
            bits.append("when the declared roll fails, the consequence is shown for the Keeper")
        return "; ".join(bits)
    if p.apply and R.keeper_choice(p.apply):     # lane Tk, K1: two effects: before the roll only
        return ("Named before the roll with `/check declare:`; in a campaign whose rule says so the Keeper picks the "
                "effect (no button after the roll)")
    if p.apply:
        return "A button applies it after the roll (or `/check declare:` before it)"
    bits = ["Shown, not applied"]
    if p.declare:
        bits.append("declared with `/check declare:` it is recorded (no change to the dice), and when the declared "
                    "roll fails the consequence is shown for the Keeper")
    elif p.on_fail:
        bits.append("failure consequence shown, emphasised after a failed roll")
    luck = T.part_luck(key, p)
    if luck:
        bits.append(f"costs {luck} Luck, paid with `/pulp talent_luck`")
    return "; ".join(bits)


def doc_name(key):
    t = data.talent(key)
    if t is not None:
        return f"{t.name} (p. {t.page})"
    entry = R.insane_talents()[key]
    return f"{entry.name} (insane, p. {77 if entry.low <= 10 else 78})"      # book: rolls 1-10 on p. 77, 11-20 on p. 78


def doc_row(key, p):
    tag = {"auto": "automatic", "manual": "manual", "creation": "creation"}[p.mode]
    return f"| {doc_name(key)} | {p.text} | {tag} | {doc_where(p)} | {doc_status(key, p)} |"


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

    def camp_san(self, cid, san):
        with self.conn() as c:
            c.execute("UPDATE campaign_investigators SET san=? WHERE campaign_id=? AND investigator_id=?",
                      (san, cid, self.ada_id))
            c.commit()

    def add_mythos(self, channel=play.LOUNGE):
        call = self.pulp_cmd("talent_add", play.it(ALICE, channel), "mythos_knowledge", play.choice("pulp"))
        return play.text_of(call)

    def check_target(self, channel):
        kw = self.check(ALICE, "SAN", 0, 0, channel=channel)
        return kw["embed"].description

    def test_v1_a_never_edited_sanity_is_reported(self):
        """GPT T-M1 reproduction A: POW 95, Mythos 0, SAN never edited: the sheet shows 95, the award lowers it to 89."""
        self.chars(POW=95)
        self.assertIsNone(self.inv().san_current)
        self.assertEqual(self.inv().san, 95)
        text = self.add_mythos()
        self.assertIn("🤖 Auto · **Mythos Knowledge**: current SAN 95 → 89", text)
        self.assertNotIn("no change", text)
        self.assertEqual(self.inv().san, 89)

    def test_v1_b_campaign_and_personal_values_differ(self):
        """GPT T-M1 reproduction B, both rows: the receipt states the SAN the campaign roll uses, before and after."""
        for personal, camp_before, camp_after, personal_after in ((45, 95, 89, 45), (95, 45, 45, 89)):
            with self.subTest(personal=personal, campaign=camp_before):
                self.tearDown()
                self.setUp()
                self.chars(POW=95)
                self.set_res(san=personal)
                cid = self.campaign()
                self.camp_san(cid, camp_before)
                text = self.add_mythos(TABLE)
                if camp_after != camp_before:
                    self.assertIn(f"current SAN in **Masks** {camp_before} → {camp_after}", text)
                else:
                    self.assertIn(f"current SAN in **Masks** {camp_after} is within the new maximum (89): no change",
                                  text)
                if personal_after != personal:
                    self.assertIn(f"current SAN {personal} → {personal_after}", text)
                # the next campaign /check SAN rolls against the number the receipt named
                desc = self.check_target(TABLE)
                self.assertIn(f"**Target:** `{camp_after}`".replace("`", chr(96)), desc)

    def test_v3_insane_recall_on_any_skill_and_hardened_at_the_sanity_loss(self):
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

    def test_v4_declaring_a_part_with_no_effect_records_it_and_shows_the_consequence(self):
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

    def test_v8_talent_luck_with_a_held_insane_talent(self):
        self.give("insane_strength", "insane", "insanity")
        text = play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE), "insane_strength"))
        self.assertIn("Insane strength has no fixed Luck cost.", text)
        self.assertNotIn("does not have", text)

    def test_v9_talents_command_splits_between_talents(self):
        from cocbot.preferences import set_language
        with self.conn() as c:
            set_language(c, ALICE, "zh")
        for k in data.talents():
            if k not in self.inv().talents:
                self.give(k)
        for k in R.insane_talents():
            self.give(k, "insane", "insanity")
        i = play.it(ALICE)
        self.pulp_cmd("talents", i)
        msgs = [i.response.calls[0][1][0]] + [a[0] for a, _ in i.followup.calls]
        self.assertGreater(len(msgs), 2)
        for m in msgs[1:]:
            self.assertTrue(m.startswith("• "), m[:60])

    def test_v10_luck_turning_a_failure_into_a_success_drops_the_failure_emphasis(self):
        self.give("insane_strength", "insane", "insanity")
        self.set_res(luck=50)
        kw = self.check(ALICE, "STR", 5, 6)                                     # 65 against STR 60: fails by 5
        self.assertIn("This roll failed", kw["embed"].description)
        click = play.it(ALICE)
        self.arun(kw["view"].luck_button.callback(click))
        pkw = click.response.calls[0][2]
        press = play.it(ALICE)
        self.arun(pkw["view"].option_buttons[0].callback(press))               # Regular: 5 Luck
        desc = press.response.calls[0][2]["embed"].description
        self.assertNotIn("This roll failed", desc)
        self.assertNotIn("⚠️", desc)
        self.assertIn("if a roll made with it fails", desc)                     # the consequence, not emphasised

    def test_v7_check_in_a_campaign_names_the_keeper(self):
        self.give("resilient")
        cid = self.campaign()
        desc = self.check(ALICE, "SAN", 9, 9, channel=TABLE)["embed"].description
        self.assertIn("In a campaign the Keeper changes SAN", desc)
        desc = self.check(ALICE, "SAN", 9, 9)["embed"].description             # control: outside the campaign
        self.assertIn("Change SAN on your sheet yourself.", desc)
        self.assertTrue(cid)


if __name__ == "__main__":
    unittest.main()
