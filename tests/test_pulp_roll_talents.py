"""Lane T2: talents declared before a roll (/check declare:), applied after it (a button), and recorded with it
(migration 105, roll_talents). Mocked interactions against a real temporary database, as tests/test_pulp_discord_play.

Expected values come from the brief's rules (docs/PULP.md "Talents in play"), each written here by hand: the dice
arithmetic table is authored case by case, the distribution claim is checked by enumerating every die face.
"""
import itertools
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD

ALICE, BOB, KEEPER = play.ALICE, play.BOB, play.KEEPER


# --- U1: storage --------------------------------------------------------------------------------------------

class StorageTests(unittest.TestCase):
    COLUMNS = ["row_id", "roll_id", "talent_key", "part_id", "how", "effect", "luck_cost", "replaces_roll_id",
               "actor_user_id", "request_id", "created_at"]

    def test_105_adds_one_table_and_leaves_rolls_and_roll_events_as_they_were(self):
        from pathlib import Path
        from cocbot.db.connection import connect
        from cocbot.db.migrate import MIGRATIONS_DIR, migrate
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = os.path.join(tmp, "sql")
            os.mkdir(old_dir)
            for name in os.listdir(MIGRATIONS_DIR):
                if name[:3].isdigit() and int(name[:3]) <= 104:
                    shutil.copy(os.path.join(MIGRATIONS_DIR, name), old_dir)
            conn = connect(os.path.join(tmp, "db.sqlite3"))
            try:
                migrate(conn, Path(old_dir))

                def schema():
                    return sorted(tuple(r) for r in conn.execute(
                        "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE tbl_name IN ('rolls', 'roll_events')"))
                before = schema()
                self.assertTrue(before)
                # 106 (the investigator revision, lane R) follows; it adds a column to investigators only
                self.assertEqual(migrate(conn), ["105_roll_talents.sql", "106_investigator_rev.sql",
                                                "107_creation_campaign.sql"])
                self.assertEqual(schema(), before)                     # upstream's two tables untouched
                cols = [r[1] for r in conn.execute("PRAGMA table_info(roll_talents)")]
                self.assertEqual(cols, self.COLUMNS)
                self.assertEqual(migrate(conn), [])                    # applied once
            finally:
                conn.close()

    def _db(self):
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import connect
        conn = connect(":memory:")
        bootstrap(conn)
        for _ in range(3):
            conn.execute("INSERT INTO rolls (user_id, luck_scope, subject_kind, subject_label, target, difficulty, "
                         "bonus_penalty, dice_json, natural, natural_level, rules_json, visibility, effective, "
                         "effective_level) VALUES ('1', 'none', 'numeric', 'Target 50', 50, 'regular', 0, '{}', 10, "
                         "'SUCCESS', '{}', 'public', 10, 'SUCCESS')")
        conn.commit()
        return conn

    def ins(self, conn, roll_id=1, how="auto", effect="bonus_die", replaces=None, request=None, luck=0):
        conn.execute("INSERT INTO roll_talents (roll_id, talent_key, part_id, how, effect, luck_cost, replaces_roll_id, "
                     "actor_user_id, request_id) VALUES (?, 'keen_vision', 'die', ?, ?, ?, ?, '1', ?)",
                     (roll_id, how, effect, luck, replaces, request))

    def test_append_only_and_each_constraint(self):
        conn = self._db()
        self.ins(conn)                                          # controls: each kind of row the bot writes
        self.ins(conn, effect=None)
        self.ins(conn, how="declared", request="r1", luck=10)
        self.ins(conn, how="declared", effect=None, request="r0")   # lane T3, V4: a declared part with no effect
        self.ins(conn, roll_id=2, how="applied", effect="easier", replaces=1, request="r2")
        conn.commit()
        for name, sql in {"update": "UPDATE roll_talents SET effect='easier' WHERE row_id=1",
                          "delete": "DELETE FROM roll_talents WHERE row_id=1"}.items():
            with self.subTest(name), self.assertRaises(sqlite3.DatabaseError):
                conn.execute(sql)
        planted = {
            "unknown how": dict(how="other"),
            "unknown effect": dict(effect="halve"),
            "applied without effect": dict(roll_id=3, how="applied", effect=None, replaces=2, request="r5"),
            "applied without the roll it replaces": dict(how="applied"),
            "auto naming a replaced roll": dict(roll_id=3, replaces=1),
            "request id reused": dict(how="declared", request="r1"),
            "a roll replaced twice": dict(roll_id=3, how="applied", replaces=1, request="r3"),
            "replacing a later roll": dict(roll_id=2, how="applied", replaces=3, request="r4"),
            "negative Luck": dict(luck=-1),
        }
        for name, kw in planted.items():
            with self.subTest(name), self.assertRaises(sqlite3.IntegrityError):
                self.ins(conn, **kw)
        conn.close()


# --- U4: the dice arithmetic ----------------------------------------------------------------------------------

class DiceArithmeticTests(unittest.TestCase):
    # (net, effect) -> expected (tens, net) for tens dice [1, 2, 3][:|net| + 1] and an extra tens die 9; None = refused
    TABLE = {
        (-2, "bonus_die"): ([1, 2], -1), (-1, "bonus_die"): ([1], 0), (0, "bonus_die"): ([1, 9], 1),
        (1, "bonus_die"): ([1, 2, 9], 2), (2, "bonus_die"): ([1, 2, 3, 9], 3),
        (-2, "drop_penalty"): ([1, 2], -1), (-1, "drop_penalty"): ([1], 0), (0, "drop_penalty"): None,
        (1, "drop_penalty"): None, (2, "drop_penalty"): None,
        (-2, "easier"): ([1, 2, 3], -2), (-1, "easier"): ([1, 2], -1), (0, "easier"): ([1], 0),
        (1, "easier"): ([1, 2], 1), (2, "easier"): ([1, 2, 3], 2),
    }

    def test_authored_table_every_net_count_and_effect(self):
        from cocbot.pulp import rules as R
        for (net, effect), expected in self.TABLE.items():
            tens = [1, 2, 3][:abs(net) + 1]
            with self.subTest(net=net, effect=effect):
                self.assertEqual(R.effect_possible(effect, net, "hard"), expected is not None)
                if expected is None:
                    with self.assertRaises(ValueError):
                        R.applied_tens(tens, net, effect, 9)
                else:
                    self.assertEqual(R.applied_tens(tens, net, effect, 9), expected)

    def test_limits_and_difficulty_steps(self):
        from cocbot.pulp import rules as R
        self.assertFalse(R.effect_possible("bonus_die", 5, "regular"))        # at the bot's limit
        self.assertTrue(R.effect_possible("bonus_die", 4, "regular"))
        with self.assertRaises(ValueError):
            R.applied_tens([1] * 6, 5, "bonus_die", 9)
        self.assertEqual([R.effect_possible("easier", 0, d) for d in ("regular", "hard", "extreme")],
                         [False, True, True])
        self.assertEqual(R.with_effect("easier", 0, "extreme"), (0, "hard"))
        self.assertEqual(R.with_effect("easier", 0, "hard"), (0, "regular"))
        self.assertEqual(R.with_effect("drop_penalty", -1, "regular"), (0, "regular"))
        self.assertEqual(R.with_effect("bonus_die", 4, "regular"), (5, "regular"))

    @staticmethod
    def _fresh(n):
        from cocbot.mechanics.dice import bp_candidates_from
        out = Counter()
        for ones in range(10):
            for tens in itertools.product(range(10), repeat=abs(n) + 1):
                out[bp_candidates_from(ones, list(tens), n).chosen] += 1
        total = sum(out.values())
        return {k: Fraction(v, total) for k, v in out.items()}

    def test_rolling_then_applying_has_the_distribution_of_rolling_with_it(self):
        """Every die face enumerated: roll with n dice, then apply (a bonus die; a dropped penalty die), against a
        fresh roll with n + 1."""
        from cocbot.mechanics.dice import bp_candidates_from
        from cocbot.pulp import rules as R
        for effect, nets in (("bonus_die", (-2, -1, 0, 1, 2)), ("drop_penalty", (-2, -1))):
            for n in nets:
                with self.subTest(effect=effect, n=n):
                    out = Counter()
                    extras = range(10) if effect == "bonus_die" and n >= 0 else (None,)
                    for ones in range(10):
                        for tens in itertools.product(range(10), repeat=abs(n) + 1):
                            for extra in extras:
                                new_tens, net = R.applied_tens(list(tens), n, effect, extra)
                                out[bp_candidates_from(ones, new_tens, net).chosen] += 1
                    total = sum(out.values())
                    self.assertEqual({k: Fraction(v, total) for k, v in out.items()}, self._fresh(n + 1))
        # control: the comparison can fail (a bonus die is not the same as no change)
        self.assertNotEqual(self._fresh(0), self._fresh(1))


# --- U7: Sharp Witted, named rolls ----------------------------------------------------------------------------

class NamedRollTests(unittest.TestCase):
    def test_alias_is_the_canonical_named_roll(self):
        from cocbot.characters.check_target import named_roll_for, stat_key_for
        from cocbot.pulp.data import NAMED_ROLLS
        cases = {"idea": "idea", "Idea": "idea", "灵感": "idea", "know": "know", "知识": "know", "INT": "",
                 "intelligence": "", "EDU": "", "STR": "", "spot hidden": ""}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(named_roll_for(text), expected)
        for alias, stat in NAMED_ROLLS.items():                 # the two lists agree
            self.assertEqual(stat_key_for(alias), stat)

    def test_check_parts_skips_a_part_on_its_excepted_named_roll(self):
        from cocbot.pulp import rules as R
        self.assertEqual(R.check_modifiers(["sharp_witted"], "characteristic", "INT")[:2], (1, ("sharp_witted",)))
        self.assertEqual(R.check_modifiers(["sharp_witted"], "characteristic", "INT", "idea"), (0, (), ()))
        # Photographic Memory is unchanged: its die is on EDU and on Know
        self.assertEqual(R.check_modifiers(["photographic_memory"], "characteristic", "EDU", "know")[0], 1)

    def test_validate_refuses_a_bad_except(self):
        import copy
        from unittest import mock
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import connect
        from cocbot.pulp import data
        conn = connect(":memory:")
        bootstrap(conn)
        self.assertEqual(data.validate(conn), [])
        raw = data._raw("talents.json")
        real = data._raw
        for bad, expected in ((["bogus"], "unknown named roll 'bogus'"), (["know"], "except 'know' names a roll on EDU"),
                              ("idea", "except is not a list")):
            planted = copy.deepcopy(raw)
            part = next(p for t in planted["talents"] if t["key"] == "sharp_witted" for p in t["parts"] if p["id"] == "die")
            part["except"] = bad

            def fake(name, _p=planted):
                return _p if name == "talents.json" else real(name)
            with self.subTest(bad=bad), mock.patch.object(data, "_raw", fake):
                problems = data.validate(conn)
                self.assertTrue(any(expected in p for p in problems), problems)
        conn.close()


# --- U2-U6 through the commands -------------------------------------------------------------------------------

class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TalentRollTests(_Helpers):
    # --- helpers ---
    def skill(self, name, value):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, name, value)

    def roll(self, text, dice, bp=0, difficulty=None, talents=True, hidden=False, declare=None, uid=ALICE,
             channel=play.LOUNGE, interaction_id=None, old_private=False):
        """/check with the dice queued (units first, then the tens dice); declare is the new last option.
        ``old_private`` (lane Kv): a participant's private roll as stored before, made without the command."""
        play.feed(*dice)
        i = play.it(uid, channel, interaction_id=interaction_id)
        if old_private:
            from tests.helpers import old_private_check
            self.arun(old_private_check(self.db, i, text, bonus_penalty=bp, difficulty=difficulty or "regular",
                                        talents_on=talents, declare=declare))
            return i
        self.arun(self.bot.tree.get_command("check").callback(
            i, text, bp, play.choice(difficulty) if difficulty else None, talents, hidden, declare))
        return i

    def kw(self, i):
        return i.response.calls[0][2]

    def text(self, i):
        return play.text_of(i.response.calls[0])

    def q(self, sql, *args):
        with self.conn() as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def last_roll(self):
        return self.q("SELECT roll_id, bonus_penalty, difficulty, natural, dice_json FROM rolls ORDER BY roll_id DESC")[0]

    def rows(self, roll_id=None):
        sql = "SELECT roll_id, talent_key, part_id, how, effect, luck_cost, replaces_roll_id FROM roll_talents"
        if roll_id:
            return self.q(sql + " WHERE roll_id=? ORDER BY row_id", roll_id)
        return self.q(sql + " ORDER BY row_id")

    def counts(self):
        return (self.q("SELECT COUNT(*) FROM rolls")[0][0], self.q("SELECT COUNT(*) FROM roll_talents")[0][0],
                self.q("SELECT COUNT(*) FROM pulp_events")[0][0], self.inv().luck)

    def detail(self, roll_id, uid=ALICE):
        i = play.it(uid)
        self.arun(self.bot.tree.get_command("rolls").callback(i, roll_id))
        return {f.name: f.value for f in i.response.calls[0][2]["embed"].fields}

    def recent(self, uid=ALICE):
        i = play.it(uid)
        self.arun(self.bot.tree.get_command("rolls").callback(i, None))
        return i.response.calls[0][2]["embed"].description

    def press(self, view, label_start, uid=ALICE, dice=(), interaction_id=None):
        b = next(b for b in view.apply_buttons if b.label.startswith(label_start))
        if dice:
            play.feed(*dice)
        p = play.it(uid, interaction_id=interaction_id)
        self.arun(b.callback(p))
        return p

    # --- U2: automatic effects recorded with the roll; the message reads the rows -----------------------------
    def test_u2_automatic_die_is_recorded_and_the_message_is_built_from_the_rows(self):
        from apps.discord_bot.roll_views import roll_embed
        from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE as MAX
        from cocbot.rolls.service import RollService
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        i = self.roll("spot_hidden", (3, 7, 2))
        rid = self.last_roll()[0]
        self.assertEqual(self.rows(), [(rid, "keen_vision", "die", "auto", "bonus_die", 0, None)])
        self.assertIn("🤖 Auto · **Keen Vision**: +1 bonus die, added by the bot.", self.kw(i)["embed"].description)
        # a fresh render with nothing in memory shows the same line: it comes from the table
        with self.conn() as c:
            roll = RollService(c).get(ALICE, rid)
        self.assertIn("**Keen Vision**: +1 bonus die", roll_embed(self.db, roll, "User", "en").description)
        # talents off: the part is recorded as not added, and the line says why
        self.roll("spot_hidden", (3, 7), talents=False)
        rid2 = self.last_roll()[0]
        self.assertEqual(self.rows(rid2), [(rid2, "keen_vision", "die", "auto", None, 0, None)])
        # at the limit: not added, the capped line
        i = self.roll("spot_hidden", (3,) + (7,) * (MAX + 1), bp=MAX)
        self.assertIn("no bonus die added: the roll already has the most bonus dice allowed",
                      self.kw(i)["embed"].description)
        # /rolls lists the row
        self.assertIn(f"#{rid} · automatic: **Keen Vision**: a bonus die", self.detail(rid)["Talents"])

    # --- U3: declared before the roll -------------------------------------------------------------------------
    def test_u3_master_of_disguise_pays_luck_adds_the_die_and_withholds_improvement(self):
        self.skill("Disguise", 50)
        self.give("master_of_disguise")
        before = self.counts()
        i = self.roll("disguise", (3, 7, 2), declare="master_of_disguise:die:bonus_die", interaction_id=4242)
        rid, bp, diff, natural, _ = self.last_roll()
        self.assertEqual((bp, natural), (1, 23))                                  # 73 and 23: the lower
        self.assertEqual(self.rows(rid), [(rid, "master_of_disguise", "die", "declared", "bonus_die", 10, None)])
        self.assertEqual(self.q("SELECT kind, luck_before, luck_after, request_id FROM pulp_events"),
                         [("talent_spend", 50, 40, "4242")])
        self.assertEqual(self.inv().luck, 40)
        desc = self.kw(i)["embed"].description
        self.assertIn("🤖 Auto · **Master of Disguise**: declared before the roll: a bonus die, applied by the bot; "
                      "10 Luck paid.", desc)
        self.assertNotIn("Declare it before the roll", desc)                      # no manual line for the used part
        self.assertEqual(self.q("SELECT request_id FROM roll_talents WHERE how='declared'"), [("4242",)])
        # a natural success, but the talent withholds the improvement check (no_improvement)
        self.assertIn("no: 🤖 Auto · Master of Disguise was used on this roll", self.detail(rid)["📈"])   # T5, Y4: tagged
        self.assertIn("declared before the roll: **Master of Disguise**: a bonus die · 10 Luck paid",
                      self.detail(rid)["Talents"])
        # replayed interaction: the same roll, nothing more written or spent
        after = self.counts()
        self.roll("disguise", (3, 7, 2), declare="master_of_disguise:die:bonus_die", interaction_id=4242)
        self.assertEqual(self.counts(), after)
        self.assertEqual(after[:3], (before[0] + 1, before[1] + 1, before[2] + 1))
        # control: the same roll without the talent earns its check
        self.roll("disguise", (3, 2))
        self.assertNotIn("no:", self.detail(self.last_roll()[0])["📈"])

    def test_u3_each_refusal_has_its_own_message_and_writes_nothing(self):
        self.skill("Disguise", 50)
        self.give("night_vision")
        self.give("scary")
        cases = [
            ("talent not held", "disguise", "master_of_disguise:die:bonus_die", "does not have Master of Disguise"),
            ("part not usable on this subject", "STR", "night_vision:spot:easier",
             "has no part that can be used this way on STR"),
            ("effect impossible on this roll", "spot_hidden", "night_vision:spot:easier",
             "cannot give the roll one difficulty level easier on this roll"),
            ("no penalty die to drop", "handgun", "night_vision:shoot:drop_penalty", "cannot give one penalty die fewer"),
            # lane Tk: at Hard both effects are possible and, outside a campaign, the player names one
            ("Keeper's choice without the choice", "intimidate", "scary:intimidate", "Say which use of Scary", "hard"),
        ]
        for name, text, declare, expected, *difficulty in cases:
            before = self.counts()
            with self.subTest(name):
                i = self.roll(text, (3, 7), declare=declare, difficulty=difficulty[0] if difficulty else None)
                self.assertIn(expected, self.text(i))
                self.assertEqual(self.counts(), before)
        # not enough Luck
        self.give("master_of_disguise")
        self.set_res(luck=5)
        before = self.counts()
        i = self.roll("disguise", (3, 7, 2), declare="master_of_disguise:die:bonus_die")
        self.assertIn("Not enough Luck: this costs 10 and the hero has 5", self.text(i))
        self.assertEqual(self.counts(), before)

    def test_u3_refused_where_the_campaign_rules_are_not_pulp(self):
        self.give("insane_strength", "insane", "insanity")
        self.campaign(pulp=False)
        before = self.counts()
        i = self.roll("STR", (3, 7), declare="insane_strength:die:bonus_die", channel=play.TABLE)
        self.assertIn("only where the Pulp ruleset is in force", self.text(i))
        self.assertEqual(self.counts(), before)

    def test_u3_insane_declared_failure_line_for_the_keeper_and_none_on_success(self):
        self.give("insane_strength", "insane", "insanity")
        i = self.roll("STR", (9, 9, 8), declare="insane_strength:die:bonus_die")      # 99, 89: 89 against 60 fails
        rid = self.last_roll()[0]
        self.assertEqual(self.last_roll()[1], 1)
        self.assertEqual(self.rows(rid), [(rid, "insane_strength", "die", "declared", "bonus_die", 0, None)])
        desc = self.kw(i)["embed"].description
        self.assertIn("✋ Manual · **Insane strength**: ⚠️ **This roll did not meet its required difficulty. "
                      "For the Keeper to apply: The Keeper chooses what goes wrong", desc)
        self.assertNotIn("If you invoked", desc)
        i = self.roll("STR", (3, 9, 2), declare="insane_strength:die:bonus_die")      # 93, 23: 23 succeeds
        desc = self.kw(i)["embed"].description
        self.assertIn("declared before the roll: a bonus die", desc)
        self.assertNotIn("The Keeper chooses what goes wrong", desc)

    def test_u3_declared_die_adds_to_the_automatic_one_within_the_limit(self):
        self.skill("Spot Hidden", 60)
        self.give("keen_vision")
        self.give("insane_vision", "insane", "insanity")
        self.roll("spot_hidden", (3, 7, 2, 1), declare="insane_vision:die:bonus_die")
        rid, bp = self.last_roll()[:2]
        self.assertEqual(bp, 2)                                                # one automatic, one declared
        self.assertEqual(sorted(r[3] for r in self.rows(rid)), ["auto", "declared"])
        # typed 4 + declared: 5, the automatic die no longer fits and says so
        i = self.roll("spot_hidden", (3,) + (7,) * 6, bp=4, declare="insane_vision:die:bonus_die")
        rid, bp = self.last_roll()[:2]
        self.assertEqual(bp, 5)
        self.assertIn(("keen_vision", "die", "auto", None), [r[1:5] for r in self.rows(rid)])
        self.assertIn("most bonus dice allowed", self.kw(i)["embed"].description)
        # typed 5: the declared die is impossible; nothing written
        before = self.counts()
        i = self.roll("spot_hidden", (3,) + (7,) * 6, bp=5, declare="insane_vision:die:bonus_die")
        self.assertIn("cannot give a bonus die", self.text(i))
        self.assertEqual(self.counts(), before)

    def test_u3_drop_penalty_and_easier_declared(self):
        self.skill("Spot Hidden", 60)
        self.give("night_vision")
        self.roll("handgun", (3, 7), bp=-1, declare="night_vision:shoot:drop_penalty")
        self.assertEqual(self.last_roll()[1:3], (0, "regular"))
        self.roll("spot_hidden", (3, 7), difficulty="hard", declare="night_vision:spot:easier")
        self.assertEqual(self.last_roll()[1:3], (0, "regular"))
        self.roll("spot_hidden", (3, 7), difficulty="extreme", declare="night_vision:spot")      # one effect: no choice
        self.assertEqual(self.last_roll()[1:3], (0, "hard"))

    def test_u3_declare_autocomplete_lists_held_parts_for_the_subject(self):
        self.give("scary")
        self.give("master_of_disguise")
        self.give("insane_strength", "insane", "insanity")
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete

        def ask(subject):
            i = play.it(ALICE)
            i.namespace.target_or_skill = subject
            return [(c.name, c.value) for c in self.arun(cb(i, ""))]
        # lane Tk, K4: the difficulty not given yet is Regular, where only the bonus die is possible: one entry
        self.assertEqual(ask("intimidate"), [("Scary: a bonus die", "scary:intimidate:bonus_die")])
        self.assertEqual(ask("disguise"), [("Master of Disguise: a bonus die (10 Luck, before the roll)",
                                            "master_of_disguise:die:bonus_die")])
        self.assertEqual(ask("STR"), [("Insane strength: a bonus die (before the roll)", "insane_strength:die:bonus_die")])
        self.assertEqual({v for _, v in ask("not a skill")},
                         {"scary:intimidate:bonus_die", "master_of_disguise:die:bonus_die",
                          "insane_strength:die:bonus_die"})

    # --- U4 / U5 / U6: applied after the roll -----------------------------------------------------------------
    def test_u4_bonus_die_after_the_roll_writes_a_new_roll_and_the_message_follows_it(self):
        self.give("power_lifter")
        i = self.roll("STR", (9, 9))                                           # 99 against STR 60: fails
        old_id, _, _, _, old_dice = self.last_roll()
        view = self.kw(i)["view"]
        self.assertEqual([b.label for b in view.apply_buttons], ["Power Lifter: a bonus die"])
        self.assertIn("Not applied by the bot: press its button below if it applies.", self.kw(i)["embed"].description)
        p = self.press(view, "Power Lifter", dice=(2,))                       # the extra tens die: 29
        new_id, bp, diff, natural, dice = self.last_roll()
        self.assertEqual((new_id, bp, diff, natural), (old_id + 1, 1, "regular", 29))
        self.assertEqual(json.loads(dice), {"candidates": [99, 29], "ones": 9, "tens": [9, 2]})
        self.assertEqual(self.q("SELECT dice_json, natural FROM rolls WHERE roll_id=?", old_id), [(old_dice, 99)])
        self.assertEqual(self.rows(new_id), [(new_id, "power_lifter", "lift", "applied", "bonus_die", 0, old_id)])
        kind, args, kw = p.response.calls[0]
        self.assertEqual(kind, "edit_message")
        desc = kw["embed"].description
        self.assertIn(f"🤖 Auto · **Power Lifter**: a bonus die, applied after the roll by <@{ALICE}>. This roll "
                      f"replaces roll #{old_id}.", desc)
        self.assertIn("## 🎲 `29`", desc)
        self.assertNotIn("press its button", desc)
        self.assertTrue(kw["view"] is None or not kw["view"].apply_buttons)      # the part is used in this chain
        # /rolls: the old roll is shown as replaced and earns nothing; the new one names the old one
        self.assertIn(f"replaced by #{new_id}", self.recent())
        self.assertIn(f"Replaced by roll #{new_id}.", self.detail(old_id)["Talents"])
        d = self.detail(new_id)
        self.assertIn(f"#{new_id} · applied after the roll: **Power Lifter**: a bonus die", d["Talents"])
        self.assertIn(f"Replaces roll #{old_id}.", d["Talents"])

    def test_u4_u6_replaced_skill_roll_earns_no_improvement_and_the_replacement_is_judged_on_its_dice(self):
        self.skill("Spot Hidden", 50)
        self.give("night_vision")          # lane Tk: a one-effect part (Scary's button is gone, K1)
        i = self.roll("spot_hidden", (3, 2), difficulty="hard")                  # 23 against Hard 25: a success
        old_id = self.last_roll()[0]
        self.assertNotIn("no:", self.detail(old_id)["📈"])                       # control before the apply
        self.press(self.kw(i)["view"], "Night Vision (spotting in the dark)")     # Regular, the same 23
        new_id = self.last_roll()[0]
        self.assertIn(f"no: this roll was replaced by roll #{new_id}", self.detail(old_id)["📈"])
        self.assertNotIn("no:", self.detail(new_id)["📈"])

    def test_u4_negative_net_drops_the_last_tens_die_and_easier_keeps_the_dice(self):
        self.skill("Handgun", 40)
        self.give("beady_eye")
        i = self.roll("handgun", (5, 2, 8), bp=-1)                              # 25, 85: penalty keeps 85
        view = self.kw(i)["view"]
        self.assertEqual(len(view.apply_buttons), 2)                            # two parts, each drops a penalty die
        self.press(view, "Beady Eye")
        _, bp, diff, natural, dice = self.last_roll()
        self.assertEqual((bp, natural), (0, 25))
        self.assertEqual(json.loads(dice)["tens"], [2])
        self.give("handy")
        self.give("night_vision")
        self.skill("Mechanical Repair", 40)
        self.skill("Spot Hidden", 40)
        i = self.roll("mechanical_repair", (5, 4), difficulty="hard")          # 45 against Hard 20
        # lane Tk, K1: a Keeper's-choice part gets no button after the roll (it is named before it)
        view = self.kw(i).get("view")
        self.assertEqual([b.label for b in (view.apply_buttons if view else ())], [])
        i = self.roll("spot_hidden", (5, 4), difficulty="hard")                # a one-effect easier part instead
        view = self.kw(i)["view"]
        self.assertEqual(sorted(b.label for b in view.apply_buttons),
                         ["Night Vision (spotting in the dark): the roll one difficulty level easier"])
        self.press(view, "Night Vision (spotting")
        _, bp, diff, natural, dice = self.last_roll()
        self.assertEqual((bp, diff, natural), (0, "regular", 45))

    def test_u4_each_condition_refuses_with_its_own_message_and_writes_nothing(self):
        from cocbot.characters.service import CharacterError, NotFound
        from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE as MAX
        from cocbot.pulp.roll_talents import RollTalentService
        from cocbot.rolls.service import RollService
        self.give("power_lifter")
        self.roll("STR", (9, 9))
        rid = self.last_roll()[0]

        def attempt(uid=ALICE, roll_id=None, part="lift", effect="bonus_die", clock=None, talent="power_lifter"):
            before = self.counts()
            play.feed(2)
            with self.conn() as c:
                try:
                    RollTalentService(c, clock).apply(uid, roll_id or rid, talent, part, effect)
                except NotFound:
                    code = "not yours"
                except CharacterError as e:
                    code = e.args[0].code
                else:
                    code = None
            if code is not None:
                self.assertEqual(self.counts(), before, code)
            return code
        later = lambda: datetime.now(timezone.utc) + timedelta(minutes=31)
        self.assertEqual(attempt(uid=BOB), "not yours")
        self.assertEqual(attempt(clock=later), "rt_apply_expired")
        self.assertEqual(attempt(effect="easier"), "rt_part_not_here")           # not one of the part's effects
        self.assertEqual(attempt(talent="scary", part="intimidate"), "talent_not_held")
        self.assertEqual(attempt(), None)                                        # control: applies
        new_id = self.last_roll()[0]
        self.assertEqual(attempt(), "rt_apply_replaced")                         # the old roll again
        self.assertEqual(attempt(roll_id=new_id), "rt_apply_used")              # same part, same chain
        self.roll("STR", (9, 9))
        self.assertEqual(attempt(roll_id=new_id), "rt_apply_not_latest")
        latest = self.last_roll()[0]
        with self.conn() as c:                                                   # Luck spent first blocks applying
            opts = RollService(c).luck_status(ALICE, latest).options
            RollService(c).spend_luck(ALICE, latest, opts[0].difficulty)
        self.assertEqual(attempt(roll_id=latest), "rt_apply_luck_spent")
        self.give("beady_eye")                                                   # no penalty die to drop
        self.skill("Handgun", 40)
        self.roll("handgun", (5, 8))
        self.assertEqual(attempt(roll_id=self.last_roll()[0], talent="beady_eye", part="small",
                                 effect="drop_penalty"), "rt_impossible")
        self.roll("STR", (9,) + (9,) * (MAX + 1), bp=MAX)                        # a bonus die at the limit
        self.assertEqual(attempt(roll_id=self.last_roll()[0]), "rt_impossible")
        from cocbot.pulp.service import PulpService                              # the hero no longer holds it
        self.roll("STR", (9, 9))
        with self.conn() as c:
            PulpService(c).remove_talent(ALICE, self.ada_id, "power_lifter")
        self.assertEqual(attempt(roll_id=self.last_roll()[0]), "talent_not_held")

    def test_u4_press_is_idempotent_and_only_the_roller_may_press(self):
        self.give("power_lifter")
        i = self.roll("STR", (9, 9))
        view = self.kw(i)["view"]
        before = self.counts()
        bob = self.press(view, "Power Lifter", uid=BOB, dice=(2,))
        self.assertIn("Only the player who rolled can apply a talent", play.text_of(bob.response.calls[0]))
        self.assertEqual(self.counts(), before)
        first = self.press(view, "Power Lifter", dice=(2,), interaction_id=777)
        after = self.counts()
        self.assertEqual(after[0], before[0] + 1)
        again = self.press(view, "Power Lifter", dice=(2,), interaction_id=777)        # the same press again
        self.assertEqual(self.counts(), after)
        # the replay answers with the roll it made (not a refusal): the same message as the first press
        self.assertEqual(again.response.calls[0][0], "edit_message")
        self.assertEqual(again.response.calls[0][2]["embed"].description, first.response.calls[0][2]["embed"].description)
        self.assertEqual(again.response.calls[0][2]["embed"].footer.text, first.response.calls[0][2]["embed"].footer.text)

    def test_u4_private_campaign_roll_gets_the_keeper_record(self):
        """An old row (lane Kv): a talent applied to a participant's private roll stored before."""
        self.give("power_lifter")
        cid = self.campaign(pulp=True)
        i = self.roll("STR", (9, 9), old_private=True, channel=play.TABLE)
        old_id = self.last_roll()[0]
        self.assertTrue(self.kw(i).get("ephemeral"))
        self.press(self.kw(i)["view"], "Power Lifter", dice=(2,))
        new_id = self.last_roll()[0]
        refs = [r[0] for r in self.q("SELECT ref_id FROM campaign_events WHERE campaign_id=? AND kind='roll' "
                                     "ORDER BY event_id", cid)]
        self.assertEqual(refs, [old_id, new_id])
        self.assertEqual(self.q("SELECT visibility, campaign_id, luck_scope FROM rolls WHERE roll_id=?", new_id),
                         self.q("SELECT visibility, campaign_id, luck_scope FROM rolls WHERE roll_id=?", old_id))

    def test_u4_luck_can_be_spent_on_the_new_roll(self):
        from cocbot.rolls.service import RollService
        self.give("power_lifter")
        i = self.roll("STR", (9, 9))
        self.press(self.kw(i)["view"], "Power Lifter", dice=(7,))               # 99, 79: still fails against 60
        new_id = self.last_roll()[0]
        with self.conn() as c:
            status = RollService(c).luck_status(ALICE, new_id)
        self.assertTrue(status.eligible, status.reason)
        self.assertEqual(status.options[0].cost, 79 - 60)

    # --- U5: one view, the wording of each kind of manual part ------------------------------------------------
    def test_u5_luck_and_apply_buttons_share_the_view_and_lines_match_the_buttons(self):
        self.give("power_lifter")
        self.give("insane_strength", "insane", "insanity")
        i = self.roll("STR", (9, 9))
        view = self.kw(i)["view"]
        self.assertIsNotNone(view.luck_button)
        self.assertEqual(len(view.children), 2)
        desc = self.kw(i)["embed"].description
        self.assertIn("**Power Lifter**: Bonus die on STR rolls made to lift things or people. Not applied by the bot: "
                      "press its button below if it applies.", desc)
        self.assertIn("**Insane strength**: Bonus die on one STR roll. Not applied by the bot. Its effect: a bonus die. "
                      "Declare it before the roll with `/check declare:`.", desc)
        self.give("hardened")
        desc = self.kw(self.roll("SAN", (3, 7)))["embed"].description
        self.assertIn("**Hardened**: No Sanity loss", desc)                    # a part with neither keeps its how
        self.assertNotIn("press its button", desc)

    def test_u5_overflow_parts_say_to_declare_next_time(self):
        from cocbot.pulp.roll_talents import RollTalentService
        from cocbot.rolls.service import RollService
        from cocbot.ui.pulp_text import roll_talent_lines
        self.skill("Handgun", 40)
        self.give("beady_eye")
        self.roll("handgun", (5, 2, 8), bp=-1)
        with self.conn() as c:
            roll = RollService(c).get(ALICE, self.last_roll()[0])
            disp = RollTalentService(c).display(roll, luck_eligible=True, room=2)
        self.assertEqual(len(disp.buttons), 1)
        lines = "\n".join(roll_talent_lines(disp, roll, "en"))
        self.assertEqual(lines.count("press its button"), 1)
        self.assertEqual(lines.count("No room for its button on this message: declare it with `/check declare:` "
                                     "next time."), 1)

    def test_u5_labels_fit(self):
        from cocbot.pulp import data
        from cocbot.pulp import rules as R
        from cocbot.pulp.roll_talents import Choice
        from cocbot.ui.pulp_text import apply_button_label, declare_choice_label
        for key in list(data.talents()) + list(R.insane_talents()):
            for p in R.talent_parts(key):
                for e in p.apply:
                    for lang in ("en", "zh", "both"):
                        with self.subTest(key=key, part=p.id, effect=e, lang=lang):
                            self.assertLessEqual(len(apply_button_label(Choice(key, p.id, e), lang)), 80)
                            self.assertLessEqual(len(declare_choice_label(Choice(key, p.id, e), lang)), 100)

    def test_u5_after_luck_the_message_has_no_apply_wording(self):
        self.give("power_lifter")
        self.set_res(luck=50)
        i = self.roll("STR", (5, 6))                                             # 65 against 60: fails
        click = play.it(ALICE)
        self.arun(self.kw(i)["view"].luck_button.callback(click))
        press = play.it(ALICE)
        self.arun(click.response.calls[0][2]["view"].option_buttons[0].callback(press))
        desc = press.response.calls[0][2]["embed"].description
        self.assertIn("**Power Lifter**", desc)
        self.assertNotIn("press its button", desc)

    # --- U7 through /check --------------------------------------------------------------------------------------
    def test_u7_sharp_witted_on_int_not_on_idea(self):
        self.give("sharp_witted")
        i = self.roll("INT", (3, 7, 2))
        rid, bp = self.last_roll()[:2]
        self.assertEqual(bp, 1)
        self.assertEqual(self.rows(rid), [(rid, "sharp_witted", "die", "auto", "bonus_die", 0, None)])
        self.assertIn("🤖 Auto · **Sharp Witted**: +1 bonus die", self.kw(i)["embed"].description)
        i = self.roll("idea", (3, 7))
        rid, bp = self.last_roll()[:2]
        self.assertEqual((bp, self.rows(rid)), (0, []))
        self.assertNotIn("Sharp Witted", self.kw(i)["embed"].description)


class ImprovementRuleTests(unittest.TestCase):
    def test_talent_rows_withhold_the_check(self):
        from cocbot.mechanics.checks import SuccessLevel as L
        from cocbot.rolls.rules import improvement_check_earned as earned
        self.assertTrue(earned("skill", "original", L.SUCCESS, "regular", 0, "pulp"))                  # control
        self.assertFalse(earned("skill", "original", L.SUCCESS, "regular", 0, "pulp", talent_withholds=True))
        self.assertFalse(earned("skill", "original", L.SUCCESS, "regular", 0, "pulp", replaced=True))
        self.assertFalse(earned("skill", "original", L.SUCCESS, "regular", 0, "coc7e", replaced=True))


if __name__ == "__main__":
    unittest.main()
