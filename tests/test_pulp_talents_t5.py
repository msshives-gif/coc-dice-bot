"""Lane T5: the last talent fix round (closing checks of lane T4: Opus F1, N1, "also seen"; GPT M1, m1, m2, n1-n4).

Expected values: whether a talent's consequence is due is authored here per scenario from the dice fed and the book's
rule (a declared insane talent's consequence follows a failed roll, pp. 77-79; Insane language judged against 75), never
read back from the code; names, labels and tags from the own-words data and cocbot.i18n. Each check has a control.
"""
import json
import unittest
from types import SimpleNamespace

from cocbot.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.roll_talents import RollTalent, TalentDisplay
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests import test_pulp_talents_t4 as t4
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS, LANGS

ALICE, KEEPER, TABLE = play.ALICE, play.KEEPER, play.TABLE

# Authored here, not read from the code under test: the two tag marks, and how a talent is named.
AUTO_MARK, MANUAL_MARK = "🤖", "✋"
NAMES = {"night_vision": "Night Vision", "beady_eye": "Beady Eye"}


def _book_name(key: str) -> str:
    """An insane talent's name as the book's table gives it: the key's words, first letter capital."""
    return key.replace("_", " ").capitalize()


# Y1: every declared part with a failure consequence (census below), and how this walk rolls it: the subject, the
# skill set first (None: a characteristic), the required difficulty, the bonus/penalty asked for, the dice that make
# it fail (units first, then the tens dice), and the free part held for "an applied effect makes it succeed" with the
# extra tens die a bonus die rolls (None: no such part exists for the subject; "-": the effect needs no die).
WALK = {
    ("insane_strength", "die"): ("STR", None, "regular", 0, (5, 9, 9), "power_lifter", 0),
    ("insane_dexterity", "die"): ("DEX", None, "regular", 0, (5, 9, 9), None, None),
    ("insane_power", "die"): ("POW", None, "regular", 0, (5, 9, 9), "arcane_insight", 0),
    ("insane_constitution", "halve"): ("CON", None, "regular", 0, (5, 9), None, None),
    ("insane_appearance", "die"): ("APP", None, "regular", 0, (5, 9, 9), None, None),
    ("insane_recall", "die"): ("EDU", None, "regular", 0, (5, 9, 9), None, None),
    ("insane_speed", "die"): ("CON", None, "regular", 0, (5, 9, 9), None, None),
    ("insane_driver", "die"): ("drive_auto", ("Drive Auto", 50), "regular", 0, (5, 9, 9), None, None),
    ("insane_language", "speak"): ("Language (French)", ("Language (French)", 90), "regular", 0, (5, 9), None, None),
    ("insane_accuracy", "die"): ("handgun", ("Handgun", 50), "regular", -2, (5, 2, 9), "fast_load", "-"),
    # lane Tk, K1: Scary (two effects) has no button after the roll any more, and no other free part acts here
    ("insanely_intimidating", "die"): ("intimidate", ("Intimidate", 50), "regular", 0, (5, 9, 9), None, None),
    ("insanely_hard_to_hit", "die"): ("dodge", ("Dodge", 50), "regular", 0, (5, 9, 9), None, None),
    ("insane_sense_of_direction", "way"): ("Luck", None, "regular", 0, (5, 9), None, None),
    ("insane_vision", "die"): ("spot_hidden", ("Spot Hidden", 50), "hard", 0, (0, 3, 3), "night_vision", "-"),
    ("insane_hearing", "die"): ("listen", ("Listen", 50), "regular", 0, (5, 9, 9), None, None),
    ("insane_stealth", "die"): ("stealth", ("Stealth", 50), "regular", 0, (5, 9, 9), None, None),   # Shadow: as Scary
}
NO_LUCK = {("insane_sense_of_direction", "way")}          # Luck is never spent on a Luck roll
# Y3: the talents with two labelled parts (lane T4, W3), our own words
LABELLED = t4.LABELLED


def _declared_with_consequence():
    return {(k, p.id) for k in ALL_TALENTS for p in R.talent_parts(k)
            if p.mode == "manual" and (p.apply or p.declare) and p.on_fail}


def _part(key, pid):
    return next(p for p in R.talent_parts(key) if p.id == pid)


class CensusTests(unittest.TestCase):
    def test_y1_walk_covers_every_declared_part_with_a_consequence(self):
        self.assertEqual(set(WALK), _declared_with_consequence())
        self.assertEqual(len(WALK), 16)

    def test_y6_beady_eye_summary_keeps_the_aimed_condition(self):
        """Opus N1 (p. 25): the small-target case is for an aimed shot; the part text and the summary both say so."""
        t = data.talents()["beady_eye"]
        self.assertIn("aimed", t.summary.lower())
        self.assertIn("aiming", _part("beady_eye", "small").text.lower())
        self.assertIn("melee", t.summary.lower())                                 # control: the other case stays


class LoaderTests(unittest.TestCase):
    _planted = t4.TextTests._planted
    _part = staticmethod(t4.TextTests._part)

    def test_y6_label_length_is_bounded(self):
        # authored limit: a label is at most 40 characters (the brief's figure), not read from the loader
        self.assertTrue(all(len(p.label) <= 40 for k in ALL_TALENTS for p in R.talent_parts(k) if p.label))
        for n, refused in ((41, True), (200, True), (40, False)):
            problems = self._planted(lambda d, n=n: self._part(d, "beady_eye", "melee").update(label="x" * n))
            with self.subTest(length=n):
                self.assertEqual(any("label" in p for p in problems), refused, problems)

    def test_y6_versus_is_refused_beside_an_effect_the_bot_applies(self):
        problems = self._planted(lambda d: self._part(d, "insane_strength", "die").update(versus=50))
        self.assertTrue(any("Insane strength part die" in p and "versus" in p for p in problems), problems)
        problems = self._planted(lambda d: self._part(d, "insane_language", "speak").update(versus=60))   # control
        self.assertFalse(any("versus" in p for p in problems), problems)


class RowNameTests(unittest.TestCase):
    """Y3 (GPT m1): every renderer of a recorded talent row names a labelled part with its label."""

    def test_y3_every_row_renderer_names_the_part(self):
        roll = SimpleNamespace(met=True, effective=1, difficulty="regular", campaign_id=None, luck_scope="personal",
                               replaces=None, replaced_by=None)
        walked = 0
        for (key, pid), lab in LABELLED.items():
            part = _part(key, pid)
            for how in ("declared", "applied"):
                row = RollTalent(1, 2, key, pid, how, part.apply[0], 0, 1 if how == "applied" else None, "1", "r", "t")
                record = json.dumps({"roll": 2, "replaced_by": None, "rows": [
                    {"talent": key, "part": pid, "how": how, "effect": part.apply[0], "roll": 2,
                     "replaces": row.replaces_roll_id, "due": False, "versus": None}]})
                for lang in LANGS:
                    surfaces = {
                        "message": "\n".join(T.roll_talent_lines(TalentDisplay((row,), {2: 0}), roll, lang)),
                        "rolls": T.roll_talent_field([row], roll, lang),
                        "keeper": T.roll_event_detail(record, lang),
                    }
                    for surface, text in surfaces.items():
                        walked += 1
                        with self.subTest(talent=key, part=pid, how=how, lang=lang, surface=surface):
                            self.assertIn(NAMES[key], text)
                            self.assertIn(f"{NAMES[key]} ({lab})", text)
        self.assertEqual(walked, len(LABELLED) * 2 * len(LANGS) * 3)
        # control: a part with no label is named by the talent alone
        row = RollTalent(1, 2, "power_lifter", "lift", "applied", "bonus_die", 0, 1, "1", "r", "t")
        self.assertIn("**Power Lifter**: ", "\n".join(T.roll_talent_lines(TalentDisplay((row,), {2: 0}), roll, "en")))


class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign",
              "rolls_detail"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))
for _name in ("skill", "roll", "desc", "q", "last", "lang"):
    setattr(_Helpers, _name, getattr(t4.CommandTests, _name))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperAgreementTests(_Helpers):
    """Y1 (Opus F1, GPT M1) and Y2 (GPT n2) through /check, the Spend Luck and talent buttons, and the Keeper's
    History screen (apps.discord_bot.keeper_views.render_history), as the Keeper sees it."""

    def setUp(self):
        super().setUp()
        self.cid = self.campaign()

    def set_luck(self, value):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).adjust(KEEPER, self.cid, self.ada_id, {"luck": value}, confirmed=True)

    def keeper_lines(self, lang):
        """{roll id: its line on the Keeper's History screen}; each line is checked to be on the screen."""
        from apps.discord_bot.keeper_views import render_history
        from apps.discord_bot.views import Ctx
        from cocbot.campaigns.service import CampaignService

        async def build():
            return render_history(Ctx(self.db, KEEPER, play.GUILD, lang), self.cid, None)
        embed, view = self.arun(build())
        with self.conn() as c:
            events = [e for e in CampaignService(c).history(KEEPER, self.cid) if e.kind == "roll"]
        out = {}
        for e in events:
            line = view.lines[str(e.id)]
            out[e.ref_id] = line
        return out, embed.description

    def spend(self, level_index, lang):
        """Press Spend Luck on the latest roll's message, then the option at level_index; the final message."""
        click = play.it(ALICE, TABLE)
        self.arun(self.view.luck_button.callback(click))
        pkw = click.response.calls[0][2]
        press = play.it(ALICE, TABLE)
        self.arun(pkw["view"].option_buttons[level_index].callback(press))
        return press.response.calls[0][2]["embed"].description

    def apply(self, free, extra):
        name = T.talent_display(free)
        button = next(b for b in self.view.apply_buttons if b.label.startswith(name))
        if extra not in (None, "-"):
            play.feed(extra)
        press = play.it(ALICE, TABLE)
        self.arun(button.callback(press))
        kw = press.response.calls[0][2]
        self.view = kw["view"]
        return kw["embed"].description

    def scenario(self, key, pid, kind, lang):
        """Roll the part's declared failing (or, for "met", succeeding) roll privately in the campaign, then change it
        as ``kind`` says. (player's final message, {roll id: Keeper line}, history text, first roll id, last roll id)."""
        subject, skill, difficulty, bp, dice, free, extra = WALK[(key, pid)]
        part = _part(key, pid)
        if kind == "met":
            dice = (dice[0],) + (1,) * (len(dice) - 1)
        if subject == "Luck":
            self.set_luck(50)
        i = self.roll(subject, dice, bp=bp, difficulty=difficulty if difficulty != "regular" else None, old_private=True,
                      channel=TABLE, declare=f"{key}:{pid}:{part.apply[0] if part.apply else ''}")
        kw = i.response.calls[0][2]
        self.assertIn("embed", kw, play.text_of(i.response.calls[0]))
        first = self.last()[0]
        self.view = kw.get("view")
        final = kw["embed"].description
        if kind in ("luck_turn", "luck_fail"):
            self.set_luck(99)
            final = self.spend(1 if (kind == "luck_turn" and part.versus) else 0, lang)
        elif kind == "applied":
            final = self.apply(free, extra)
        lines, screen = self.keeper_lines(lang)
        return final, lines, screen, first, self.last()[0]

    def test_y1_keeper_line_and_player_message_agree(self):
        """Every declared part with a consequence x {no change, the control that meets, Luck turning it, an applied
        effect turning it, Luck leaving it failed (a part judged against its own number)} x every language."""
        self.give("power_lifter")
        self.give("arcane_insight")
        self.give("fast_load")
        self.give("scary")
        self.give("night_vision")
        self.give("shadow")
        for key, _ in WALK:
            self.give(key, "insane", "insanity")
        for _, skill, *_ in WALK.values():
            if skill:
                self.skill(*skill)
        walked = {}
        for lang in LANGS:
            self.lang(ALICE, lang)
            for (key, pid), cfg in WALK.items():
                part = _part(key, pid)
                kinds = {"none": True, "met": False}                       # authored: is the consequence due?
                if (key, pid) not in NO_LUCK:
                    kinds["luck_turn"] = False
                if cfg[5]:
                    kinds["applied"] = False
                if part.versus:
                    kinds["luck_fail"] = True                              # 95 -> 90: meets the skill, not 75
                for kind, due in kinds.items():
                    final, lines, screen, first, last = self.scenario(key, pid, kind, lang)
                    walked[kind] = walked.get(kind, 0) + 1
                    with self.subTest(talent=key, kind=kind, lang=lang):
                        self.assertEqual(part.on_fail in final, due, final)          # the player's final message
                        self.assertIn(lines[last], screen)                           # the line is on the screen
                        self.assertEqual(part.on_fail in lines[last], due, lines[last])
                        if kind == "applied":
                            self.assertEqual(last, first + 1)
                            self.assertNotIn(part.on_fail, lines[first])              # replaced: no instruction
                            want = render("ev_rt_replaced_by", T.data_lang(lang), tag=T.tag("auto"), new=last)
                            self.assertIn(want, lines[first])
                            self.assertIn(AUTO_MARK, lines[first])                    # authored: the bot's tag
                            self.assertIn(_book_name(key), lines[first])                   # its history stays
                        else:
                            self.assertEqual(last, first)
                            self.assertIn(_book_name(key), lines[last])
                        if due:
                            self.assertIn(MANUAL_MARK, lines[last])                   # authored: the Keeper's to apply
        # lane Tk: two parts fewer with an applied effect (Scary, Shadow), in three languages: 18 - 6
        self.assertEqual(walked, {"none": 48, "met": 48, "luck_turn": 45, "applied": 12, "luck_fail": 3})

    # --- the reproductions in the GPT report (M1 and its table) and Opus F1 ---------------------------------------
    def test_y1_gpt_m1_language_after_luck(self):
        """French 70, Insane language declared, 78 rolled, 8 Luck spent: 70 meets 75; no instruction anywhere."""
        self.give("insane_language", "insane", "insanity")
        on_fail = _part("insane_language", "speak").on_fail
        self.skill("Language (French)", 70)
        for lang in LANGS:
            self.lang(ALICE, lang)
            i = self.roll("Language (French)", (8, 7), old_private=True, channel=TABLE, declare="insane_language:speak:")
            self.view = i.response.calls[0][2]["view"]
            self.assertIn(on_fail, i.response.calls[0][2]["embed"].description)          # control: 78 is due
            self.set_luck(50)
            final = self.spend(0, lang)
            lines, _ = self.keeper_lines(lang)
            with self.subTest(lang=lang):
                self.assertIn("70", final)
                self.assertNotIn(on_fail, final)
                self.assertNotIn(on_fail, lines[self.last()[0]])

    def test_y1_gpt_table_rows(self):
        """Insane accuracy (four applies, then 55 -> 50 with Luck); Insanely intimidating (lane Tk: Scary no longer applied after the roll, the line stands);
        Insane vision (Hard 32 -> 25 with Luck): the player's message and the Keeper's history both cleared."""
        for k in ("insane_accuracy", "insanely_intimidating", "insane_vision"):
            self.give(k, "insane", "insanity")
        for k in ("fast_load", "beady_eye", "rapid_fire", "scary"):
            self.give(k)
        for name in ("Handgun", "Intimidate", "Spot Hidden"):
            self.skill(name, 50)
        for lang in LANGS:
            self.lang(ALICE, lang)
            with self.subTest(row="accuracy", lang=lang):
                on_fail = _part("insane_accuracy", "die").on_fail
                i = self.roll("handgun", (5, 5, 9, 9, 9, 9), bp=-5, old_private=True, channel=TABLE,
                              declare="insane_accuracy:die:bonus_die")          # net -4: 95
                first = self.last()[0]
                self.view = i.response.calls[0][2]["view"]
                for _ in range(4):
                    self.assertIn(on_fail, self.apply(self.view.apply_buttons[0].label.split(" (")[0].split(":")[0],
                                                      "-"))
                self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id DESC")[0], (55,))
                lines, _ = self.keeper_lines(lang)          # 55 still fails: the chain's current roll carries it
                self.assertIn(on_fail, lines[self.last()[0]])
                for rid in range(first, self.last()[0]):
                    self.assertNotIn(on_fail, lines[rid], (rid, lines[rid]))
                self.set_luck(50)
                final = self.spend(0, lang)
                lines, _ = self.keeper_lines(lang)
                self.assertNotIn(on_fail, final)
                for rid in range(first, self.last()[0] + 1):
                    self.assertNotIn(on_fail, lines[rid], (rid, lines[rid]))
            with self.subTest(row="intimidating", lang=lang):
                on_fail = _part("insanely_intimidating", "die").on_fail
                i = self.roll("intimidate", (0, 4, 4), difficulty="hard", old_private=True, channel=TABLE,
                              declare="insanely_intimidating:die:bonus_die")    # 40 fails Hard 25
                first = self.last()[0]
                self.assertIn(on_fail, i.response.calls[0][2]["embed"].description)
                # lane Tk, K1: Scary is no longer applied after the roll: no button, and the Keeper's line stands
                view = i.response.calls[0][2].get("view")
                self.assertFalse([b for b in (view.apply_buttons if view else ()) if b.label.startswith("Scary")])
                lines, _ = self.keeper_lines(lang)
                self.assertIn(on_fail, lines[first])
                self.assertEqual(self.last()[0], first)
            with self.subTest(row="vision", lang=lang):
                on_fail = _part("insane_vision", "die").on_fail
                i = self.roll("spot_hidden", (2, 3, 3), difficulty="hard", old_private=True, channel=TABLE,
                              declare="insane_vision:die:bonus_die")            # 32 fails Hard 25
                self.view = i.response.calls[0][2]["view"]
                self.set_luck(50)
                final = self.spend(0, lang)
                lines, _ = self.keeper_lines(lang)
                self.assertIn("25", final)
                self.assertNotIn(on_fail, final)
                self.assertNotIn(on_fail, lines[self.last()[0]])

    # --- Y2 -----------------------------------------------------------------------------------------------------
    def test_y2_undeclared_versus_part_is_judged_against_its_number(self):
        """GPT n2: Insane language held, not declared: its failure emphasis follows 75 at the required difficulty."""
        self.give("insane_language", "insane", "insanity")
        part = _part("insane_language", "speak")
        name = T.talent_display("insane_language")
        emphasis = render("pp_part_failed", "en", tag=T.tag("manual"), talent=name, text=part.on_fail)
        plain = render("pp_part_on_fail", "en", tag=T.tag("manual"), talent=name, text=part.on_fail)
        # (skill, dice, difficulty, number, due): authored from 75 / 37 (Hard) / 15 (Extreme)
        rows = [(1, (5, 5), None, 55, False), (1, (5, 7), None, 75, False), (1, (6, 7), None, 76, True),
                (90, (6, 7), None, 76, True), (90, (0, 8), None, 80, True), (90, (7, 3), "hard", 37, False),
                (90, (8, 3), "hard", 38, True), (90, (5, 1), "extreme", 15, False), (90, (6, 1), "extreme", 16, True)]
        for skill, dice, difficulty, number, due in rows:
            self.skill("Language (French)", skill)
            d = self.desc(self.roll("Language (French)", dice, difficulty=difficulty))
            with self.subTest(skill=skill, number=number, difficulty=difficulty):
                self.assertEqual(self.last()[3], number)
                if due:
                    self.assertNotIn(plain, d)
                    self.assertNotIn(emphasis, d)               # never "This roll failed" when the skill succeeded
                    self.assertIn(f"Judged against 75, not the skill: {number:02d} does not meet", d)
                    self.assertIn(part.on_fail, d)
                else:
                    self.assertIn(plain, d)
                    self.assertNotIn("⚠️", d.split(name, 1)[1] if name in d else d)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class MessageTests(_Helpers):
    def test_y3_gpt_m1_beady_eye_applied_lines_name_the_part(self):
        """Handgun 40, two penalty dice (units 5, tens 2, 7, 8): melee, then small target: 85 -> 75 -> 25."""
        self.skill("Handgun", 40)
        self.give("beady_eye")
        for lang in LANGS:
            self.lang(ALICE, lang)
            i = self.roll("handgun", (5, 2, 7, 8), bp=-2)
            view = i.response.calls[0][2]["view"]
            desc = ""
            for pid in ("melee", "small"):
                b = next(b for b in view.apply_buttons if f"({LABELLED[('beady_eye', pid)]})" in b.label)
                press = play.it(ALICE)
                self.arun(b.callback(press))
                kw = press.response.calls[0][2]
                view, desc = kw["view"], kw["embed"].description
            with self.subTest(lang=lang):
                self.assertEqual(self.last()[3], 25)
                applied = [l for l in desc.split("\n") if "Beady Eye" in l and "<@" in l]
                self.assertEqual(len(applied), 2, desc)
                self.assertTrue(any("Beady Eye (into a melee)" in l for l in applied), applied)
                self.assertTrue(any("Beady Eye (small target)" in l for l in applied), applied)

    def test_y4_improvement_line_says_each_thing_once_and_tags_the_talent(self):
        """GPT m2: Master of Disguise declared on Disguise 50, 23 rolled; /rolls detail in every language. Control: a
        roll with no talent says its reason once too."""
        self.skill("Disguise", 50)
        self.give("master_of_disguise")
        self.roll("disguise", (3, 7, 2), declare="master_of_disguise:die:bonus_die")
        mod = self.last()[0]
        self.roll("disguise", (3, 7))                                           # 73 fails: not earned
        plain = self.last()[0]
        name = "Master of Disguise"                                             # authored
        for lang in LANGS:
            self.lang(ALICE, lang)
            text = self.rolls_detail(ALICE, mod)
            with self.subTest(lang=lang, roll="talent"):
                self.assertEqual(text.count(name), 1, text)
                tag = AUTO_MARK                                                  # authored: the bot withholds it
                self.assertIn(tag, text)
                self.assertLess(text.index(tag), text.index(name))
                self.assertEqual(text.count("Improvement check") + text.count("成长检定"), 1, text)
            text = self.rolls_detail(ALICE, plain)
            with self.subTest(lang=lang, roll="plain"):
                heads = {"en": ("Improvement check",), "zh": ("成长检定",), "both": ("Improvement check", "成长检定")}
                for h in heads[lang]:
                    self.assertEqual(text.count(h), 1, text)
                for word in (render("rolls_improvement_no", "en"), render("rolls_improvement_no", "zh")):
                    self.assertLessEqual(text.count(word), 1, text)


if __name__ == "__main__":
    unittest.main()
