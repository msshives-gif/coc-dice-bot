"""Lane T5: the last talent fix round (closing checks of lane T4: Opus F1, N1, "also seen"; GPT M1, m1, m2, n1-n4).

Expected values: whether a talent's consequence is due is authored here per scenario from the dice fed and the book's
rule (a declared insane talent's consequence follows a failed roll, pp. 77-79; Insane language judged against 75), never
read back from the code; names, labels and tags from the own-words data and cocbot.i18n. Each check has a control.
"""
import unittest

from cocbot.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests import test_pulp_talents_t4 as t4
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS, LANGS

ALICE, KEEPER, TABLE = play.ALICE, play.KEEPER, play.TABLE

# Authored here, not read from the code under test: the two tag marks, and how a talent is named.
AUTO_MARK, MANUAL_MARK = "🤖", "✋"


# Y3: the talents with two labelled parts (lane T4, W3), our own words
LABELLED = t4.LABELLED


def _part(key, pid):
    return next(p for p in R.talent_parts(key) if p.id == pid)


class CensusTests(unittest.TestCase):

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


    # --- the reproductions in the GPT report (M1 and its table) and Opus F1 ---------------------------------------
    def test_y1_gpt_m1_language_after_luck(self):
        """French 70, Insane language declared, 78 rolled, 3 Luck spent: 75 meets the check made against 75 (batch 16
        S-6); no instruction anywhere."""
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
                self.assertIn(":** `75`", final)      # the target line, whatever language its label is in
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
