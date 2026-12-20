"""Lane T4: the talent fix round after the stage 2 reviews (docs/PULP.md "Talents in play"; review findings Opus M1,
m1, m2, n1-n4 and GPT M1, m1-m7, n1-n4).

Expected values: the book (talents pp. 24-26, insane talents pp. 77-79) through the own-words data; the rule for the
one after-the-roll effect of a Keeper's-choice part (W1) written here by hand as a table; dice outcomes enumerated
face by face; refusal and tag strings from cocbot.i18n. Each check has a control beside it.
"""
import re
import unittest

from cocbot.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.ui import pulp_text as T
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS, LANGS, TAGS

ALICE, BOB, KEEPER, TABLE = play.ALICE, play.BOB, play.KEEPER, play.TABLE
CAROL = 444444444444444444

# W1: the Keeper's-choice parts (two effects, the Keeper picks; p. 26), authored from the book
KEEPER_CHOICE = {("scary", "intimidate"): "intimidate", ("shadow", "stealth"): "stealth",
                 ("handy", "repair"): "mechanical_repair"}
# W1: the one effect such a part gives after the roll, by required difficulty and net dice (None: no button). Lane Tk,
# K1 (the owner: "Those three should be before the roll"): none, on every row; the effect is named before the roll
AFTER_ROLL = {("regular", -2): None, ("regular", 0): None, ("regular", 4): None,
              ("regular", 5): None, ("hard", -2): None, ("hard", 0): None, ("hard", 5): None,
              ("extreme", 0): None, ("extreme", 5): None}
# W3: the talents with two parts a player chooses between, and their labels (our own words)
LABELLED = {("night_vision", "spot"): "spotting in the dark", ("night_vision", "shoot"): "shooting in the dark",
            ("beady_eye", "small"): "small target", ("beady_eye", "melee"): "into a melee"}


def _starts(lang):
    return TAGS["en"] + TAGS["zh"] if lang == "both" else TAGS[lang]


# --- W1: no choice among outcomes after the dice are seen ---------------------------------------------------------


# --- W2, W3, W9, W10 on the data and the text ---------------------------------------------------------------------

class TextTests(unittest.TestCase):
    def _planted(self, mutate):
        import copy
        from unittest import mock
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import connect
        conn = connect(":memory:")
        bootstrap(conn)
        try:
            self.assertEqual(data.validate(conn), [])
            real = data._raw
            planted = {n: copy.deepcopy(real(n)) for n in ("talents.json", "tables.json")}
            mutate(planted)
            with mock.patch.object(data, "_raw", lambda name: planted.get(name) or real(name)):
                return data.validate(conn)
        finally:
            conn.close()

    @staticmethod
    def _part(planted, key, pid):
        for t in planted["talents.json"]["talents"]:
            if t["key"] == key:
                return next(p for p in t["parts"] if p["id"] == pid)
        for e in planted["tables.json"]["tables"]["insane_talents"]["entries"]:
            if R.insane_talent_key(e["name"]) == key:
                return next(p for p in e["parts"] if p["id"] == pid)
        raise KeyError(key)

    def test_w2_versus_is_data_validated_by_the_loader(self):
        part = next(p for p in R.talent_parts("insane_language") if p.id == "speak")
        self.assertEqual((part.versus, part.declare, part.apply), (75, True, ()))
        found = {(k, p.id): p.versus for k in ALL_TALENTS for p in R.talent_parts(k) if p.versus is not None}
        self.assertEqual(found, {("insane_language", "speak"): 75})
        for bad in ("75", True, 0, 101):
            problems = self._planted(lambda d, b=bad: self._part(d, "insane_language", "speak").update(versus=b))
            self.assertTrue(any("versus" in p for p in problems), (bad, problems))
        problems = self._planted(lambda d: self._part(d, "scary", "intimidate").update(versus=50))   # not declared
        self.assertTrue(any("versus" in p for p in problems), problems)

    def test_w3_labels_are_required_where_a_player_chooses_between_parts(self):
        found = {(k, p.id): p.label for k in ALL_TALENTS for p in R.talent_parts(k) if p.label}
        self.assertEqual(found, LABELLED)
        for k in ALL_TALENTS:                        # every talent with two choosable parts is in the census
            choosable = [p for p in R.talent_parts(k) if p.mode == "manual" and (p.apply or p.declare)]
            if len(choosable) >= 2:
                self.assertTrue(all((k, p.id) in LABELLED for p in choosable), k)
        problems = self._planted(lambda d: self._part(d, "beady_eye", "melee").pop("label"))
        self.assertIn("talent beady_eye part melee: no label (the talent has two parts to choose)", problems)
        problems = self._planted(lambda d: self._part(d, "beady_eye", "melee").update(label="  "))
        self.assertTrue(any("label" in p for p in problems), problems)


# --- W8, W12: every writer and every edit ----------------------------------------------------------------------


# --- the commands ---------------------------------------------------------------------------------------------

class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CommandTests(_Helpers):
    def skill(self, name, value, uid=ALICE, iid=None):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(uid, iid or self.ada_id, name, value)

    def roll(self, text, dice, bp=0, difficulty=None, hidden=False, declare=None, uid=ALICE, channel=play.LOUNGE,
             old_private=False):
        """/check with the dice queued. ``old_private`` (lane Kv): a participant's private roll as stored before,
        made without the command (tests.helpers.old_private_check), for the tests that read such rows."""
        play.feed(*dice)
        i = play.it(uid, channel)
        if old_private:
            from tests.helpers import old_private_check
            self.arun(old_private_check(self.db, i, text, bonus_penalty=bp, difficulty=difficulty or "regular",
                                        declare=declare))
            return i
        self.arun(self.bot.tree.get_command("check").callback(
            i, text, bp, play.choice(difficulty) if difficulty else None, True, hidden, declare))
        from tests.helpers import as_posted     # batch 15, lane W: a weapon skill asks its weapon: No weapon
        return as_posted(self.arun, i, lambda: play.it(uid, channel))

    def desc(self, i):
        return i.response.calls[0][2]["embed"].description

    def q(self, sql, *args):
        with self.conn() as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def counts(self):
        return tuple(self.q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("rolls", "roll_talents", "pulp_events"))

    def last(self):
        return self.q("SELECT roll_id, bonus_penalty, difficulty, natural FROM rolls ORDER BY roll_id DESC")[0]

    def lang(self, uid, lang):
        from cocbot.preferences import set_language
        with self.conn() as c:
            set_language(c, uid, lang)

    def hero(self, uid, name, talents=()):
        """A finished personal Pulp hero for another user (a Keeper's own, or an outsider's)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            svc = InvestigatorService(c)
            h = svc.create(uid, name, ruleset="pulp")
            PulpService(c).set_archetype(uid, h.id, "beefcake")
            svc.set_characteristics(uid, h.id, play.FULL)
            hid = svc.finalize(uid, h.id).id
            svc.select(uid, hid, play.GUILD)
            for k in talents:
                PulpService(c).add_talent(uid, hid, k, "pulp", "award")
        return hid

    def autocomplete(self, subject="", uid=ALICE, channel=play.LOUNGE):
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete
        i = play.it(uid, channel)
        i.namespace.target_or_skill = subject
        return [c.value for c in self.arun(cb(i, ""))]

    # --- W1 -------------------------------------------------------------------------------------------------
    def test_w1_no_roll_message_offers_two_effects_of_one_part(self):
        """Lane Tk, K1: no button at all for a Keeper's-choice part after the roll; its line says to name it before the
        roll; either effect pressed anyway through the service is refused with tk_apply_before_roll, nothing written."""
        from cocbot.characters.service import CharacterError
        from cocbot.pulp.roll_talents import RollTalentService
        for (key, pid), subject in KEEPER_CHOICE.items():
            self.give(key)
            self.skill(subject, 50)
        names = {e: render(f"pp_apply_{e}", "en") for e in ("easier", "bonus_die")}
        walked = 0
        for (difficulty, net), want in AFTER_ROLL.items():
            for (key, pid), subject in KEEPER_CHOICE.items():
                i = self.roll(subject, (5,) + (9,) * (abs(net) + 1), bp=net, difficulty=difficulty)
                view = i.response.calls[0][2].get("view")
                name = T.talent_display(key)
                labels = [b.label for b in (view.apply_buttons if view else ()) if b.label.startswith(name)]
                part = next(p for p in R.talent_parts(key) if p.id == pid)
                line = next(l for l in self.desc(i).split("\n") if part.text in l)
                line = line.split(part.text, 1)[1]          # what the line says beyond the talent's own description
                with self.subTest(talent=key, difficulty=difficulty, net=net):
                    walked += 1
                    self.assertIsNone(want)
                    self.assertEqual(labels, [])
                    self.assertIn("named before the roll, in `/check declare:`", line)
                    for n in names.values():            # the line offers no effect
                        self.assertNotIn(n, line)
                    for e in names:                     # pressed anyway: refused, nothing written
                        before = self.counts()
                        with self.conn() as c, self.assertRaises(CharacterError) as err:
                            RollTalentService(c).apply(ALICE, self.last()[0], key, pid, e)
                        self.assertEqual(err.exception.args[0].code, "tk_apply_before_roll")
                        self.assertEqual(self.counts(), before)
        self.assertEqual(walked, len(AFTER_ROLL) * 3)

    # --- W2 -------------------------------------------------------------------------------------------------
    def test_w2_insane_language_consequence_follows_75(self):
        """GPT M1's four rows (and two at Hard): the consequence line follows the number against 75 at the required
        difficulty, says which number was used, and the part's own text and how stay on the declared roll."""
        self.give("insane_language", "insane", "insanity")
        part = next(p for p in R.talent_parts("insane_language"))
        self.skill("Language (French)", 80)
        rows = [("language_foreign", (5, 5), "regular", 55, False), ("language_foreign", (7, 8), "regular", 87, True),
                ("language_foreign", (1, 0), "regular", 1, False), ("Language (French)", (8, 7), "regular", 78, True),
                ("Language (French)", (0, 4), "hard", 40, True), ("Language (French)", (7, 3), "hard", 37, False)]
        for subject, dice, difficulty, number, due in rows:
            d = self.desc(self.roll(subject, dice, difficulty=difficulty, declare="insane_language:speak:"))
            with self.subTest(subject=subject, number=number, difficulty=difficulty):
                self.assertIn(part.text, d)
                self.assertIn(part.how, d)
                self.assertIn("declared before the roll and recorded", d)
                self.assertIn(f"judged against 75, not the skill: {number:02d}", d.replace("Judged", "judged"))
                (self.assertIn if due else self.assertNotIn)(f"For the Keeper to apply: {part.on_fail}", d)
                self.assertEqual(self.q("SELECT how, effect FROM roll_talents ORDER BY row_id DESC")[0],
                                 ("declared", None))
        # batch 16 S-6 (p. 77): the roll itself is made against 75, not the skill (row 4: 78 against 75 fails)
        self.assertEqual(self.q("SELECT natural, natural_level, target FROM rolls WHERE roll_id=4"), [(78, "FAIL", 75)])

    def test_w2_constitution_and_sense_of_direction_keep_their_part_line(self):
        self.give("insane_constitution", "insane", "insanity")
        self.give("insane_sense_of_direction", "insane", "insanity")
        for key, pid, subject in (("insane_constitution", "halve", "CON"), ("insane_sense_of_direction", "way", "Luck")):
            part = next(p for p in R.talent_parts(key) if p.id == pid)
            for dice, met in (((9, 9), False), ((1, 0), True)):
                d = self.desc(self.roll(subject, dice, declare=f"{key}:{pid}:"))
                with self.subTest(talent=key, met=met):
                    line = next(l for l in d.split("\n") if part.text in l)
                    self.assertTrue(line.startswith("✋ Manual"), line)
                    self.assertIn(part.how, line)
                    (self.assertNotIn if met else self.assertIn)(f"For the Keeper to apply: {part.on_fail}", d)
                    self.assertNotIn("judged against", d)           # the roll as it stands, no other number

    # --- W3 -------------------------------------------------------------------------------------------------
    def test_w3_beady_eye_buttons_name_the_part(self):
        self.skill("Handgun", 40)
        self.give("beady_eye")
        i = self.roll("handgun", (5, 2, 7, 8), bp=-2)
        labels = sorted(b.label for b in i.response.calls[0][2]["view"].apply_buttons)
        self.assertEqual(labels, ["Beady Eye (into a melee): one penalty die fewer",
                                  "Beady Eye (small target): one penalty die fewer"])
        self.assertEqual(sorted(self.autocomplete("handgun")), ["beady_eye:melee:drop_penalty",
                                                                "beady_eye:small:drop_penalty"])

    # --- W4 -------------------------------------------------------------------------------------------------
    def test_w4_who_applies_follows_participation(self):
        self.campaign()
        self.give("resilient")
        self.hero(KEEPER, "Kay", ["resilient"])
        self.hero(CAROL, "Cy", ["resilient"])
        keeper_line = render("pp_part_who_resilient_keeper", "en")
        self_line = render("pp_part_who_resilient_self", "en")
        for uid, channel, scope, want in ((ALICE, TABLE, "campaign", keeper_line),
                                          (KEEPER, TABLE, "none", self_line), (CAROL, TABLE, "none", self_line),
                                          (ALICE, play.LOUNGE, "personal", self_line)):
            d = self.desc(self.roll("SAN", (9, 9), uid=uid, channel=channel))
            with self.subTest(uid=uid, channel=channel):
                self.assertEqual(self.q("SELECT luck_scope FROM rolls ORDER BY roll_id DESC")[0][0], scope)
                self.assertIn(want, d)
                self.assertNotIn(keeper_line if want == self_line else self_line, d)

    # --- W5 -------------------------------------------------------------------------------------------------
    def test_w5_offers_follow_the_rules_in_force(self):
        self.skill("Disguise", 50)
        self.give("master_of_disguise")
        self.give("insane_strength", "insane", "insanity")
        hint = render("pp_part_declare_check", "en")
        # control: personal, Pulp: offered, with no subject and with one, and the hint shows
        self.assertIn("master_of_disguise:die:bonus_die", self.autocomplete())
        self.assertIn("master_of_disguise:die:bonus_die", self.autocomplete("disguise"))
        self.assertIn(hint, self.desc(self.roll("disguise", (9, 9))))
        # not enough Luck is still offered (and refused with its reason)
        self.set_res(luck=5)
        self.assertIn("master_of_disguise:die:bonus_die", self.autocomplete("disguise"))
        # a Pulp hero in a standard campaign: nothing, with or without a subject
        self.campaign(pulp=False)
        self.assertEqual(self.autocomplete(channel=TABLE), [])
        self.assertEqual(self.autocomplete("STR", channel=TABLE), [])
        self.assertEqual(self.autocomplete("not a skill", channel=TABLE), [])
        self.assertNotIn(hint, self.desc(self.roll("disguise", (9, 9), channel=TABLE)))    # and no hint on the roll


    # --- W7 -------------------------------------------------------------------------------------------------
    def test_w7_a_held_talent_is_found_by_key_or_name(self):
        for key in R.insane_talents():
            self.give(key, "insane", "insanity")
        self.give("tough_guy")
        walked = 0
        for lang in LANGS:
            self.lang(ALICE, lang)
            for key, entry in R.insane_talents().items():
                for typed in (key, entry.name, entry.name.upper()):
                    text = play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE), typed))
                    with self.subTest(lang=lang, typed=typed):
                        walked += 1
                        self.assertIn(entry.name, text)
                        self.assertNotIn(render("talent_not_held", "en", key=entry.name), text)
                        self.assertNotIn("没有 " + entry.name + "。", text)
        self.assertEqual(walked, 3 * 3 * len(R.insane_talents()))
        self.lang(ALICE, "en")
        call = self.pulp_cmd("talent_luck", play.it(ALICE), "Tough Guy")       # a pulp talent by its name
        self.assertIn("view", call[2], play.text_of(call))
        text = play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE), "Hardened"))      # control: not held
        self.assertIn("The hero does not have Hardened", text)
        # /check declare: by name; /pulp talent_remove and talent_add by name
        self.roll("STR", (9, 9, 8), declare="Insane strength:die:bonus_die")
        self.assertEqual(self.q("SELECT talent_key, how FROM roll_talents ORDER BY row_id DESC")[0],
                         ("insane_strength", "declared"))
        self.pulp_cmd("talent_remove", play.it(ALICE), "Tough Guy")
        self.assertNotIn("tough_guy", self.inv().talents)
        self.pulp_cmd("talent_add", play.it(ALICE), "Tough Guy", play.choice("pulp"))
        self.assertIn("tough_guy", self.inv().talents)

    # --- W8 -------------------------------------------------------------------------------------------------
    def test_w8_apply_after_a_cancelled_luck_prompt_clears_the_text(self):
        """GPT m6: a private STR roll with Power Lifter; open Spend Luck, Cancel, then press Power Lifter."""
        self.give("power_lifter")
        i = self.roll("STR", (5, 6), hidden=True)                              # 65 against 60
        view = i.response.calls[0][2]["view"]
        click = play.it(ALICE)
        self.arun(view.luck_button.callback(click))
        confirm = click.response.calls[0][2]["view"]
        cancel = play.it(ALICE)
        self.arun(confirm.cancel_button.callback(cancel))
        kind, _, kw = cancel.response.calls[0]
        self.assertEqual((kind, kw["content"]), ("edit_message", render("kp_cancelled", "en")))
        play.feed(2)
        press = play.it(ALICE)
        self.arun(next(b for b in kw["view"].apply_buttons if b.label.startswith("Power Lifter")).callback(press))
        kind, _, kw = press.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIn("content", kw)
        self.assertIsNone(kw["content"])
        self.assertIn("applied after the roll", kw["embed"].description)

    # --- W10 ------------------------------------------------------------------------------------------------
    def history(self, lang="en"):
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import event_line
        with self.conn() as c:
            cid = c.execute("SELECT campaign_id FROM campaigns").fetchone()[0]
            evs = [e for e in CampaignService(c).history(KEEPER, cid) if e.kind == "roll"]
        return [event_line(e, lang) for e in reversed(evs)]

    def test_w10_keeper_record_names_declared_parts_and_replacements(self):
        self.campaign()
        self.give("insane_strength", "insane", "insanity")
        self.give("night_vision")          # lane Tk: a one-effect part (Shadow's button is gone, K1)
        self.skill("Spot Hidden", 60)
        on_fail = next(p for p in R.talent_parts("insane_strength")).on_fail
        self.roll("STR", (9, 9, 8), old_private=True, channel=TABLE, declare="insane_strength:die:bonus_die")   # 89 fails
        self.roll("STR", (3, 9, 2), old_private=True, channel=TABLE, declare="insane_strength:die:bonus_die")   # 23
        i = self.roll("spot_hidden", (5, 7), difficulty="hard", old_private=True, channel=TABLE)                  # 75
        old = self.last()[0]
        self.arun(i.response.calls[0][2]["view"].apply_buttons[0].callback(play.it(ALICE, TABLE)))
        new = self.last()[0]
        self.assertEqual(new, old + 1)
        lines = self.history()
        self.assertEqual(len(lines), 4)
        self.assertIn("🤖 Auto · Insane strength: declared before the roll: a bonus die", lines[0])
        self.assertIn(f"✋ Manual · Insane strength: the roll did not meet its required difficulty; for the Keeper "
                      f"to apply: {on_fail}", lines[0])
        self.assertIn("declared before the roll", lines[1])
        self.assertNotIn(on_fail, lines[1])                                     # control: 23 succeeds
        self.assertNotIn("Night Vision", lines[2])
        self.assertIn(f"#{old} Spot Hidden 60 (hard)", lines[2])
        self.assertIn(f"#{new} Spot Hidden 60 (regular)", lines[3])             # the same subject label
        self.assertIn(f"🤖 Auto · Night Vision (spotting in the dark): the roll one difficulty level easier, applied "
                      f"after the roll; this roll replaces roll #{old}", lines[3])
        for lang in LANGS:                                                      # tagged in every language
            for line in self.history(lang):
                for seg in re.split(r" · (?=🤖|✋)", line)[1:]:
                    self.assertTrue(seg.startswith(_starts(lang)), (lang, seg))
        self.assertIn("由守秘人执行", "\n".join(self.history("zh")))


if __name__ == "__main__":
    unittest.main()
