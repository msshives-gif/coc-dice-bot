"""Rearranging rolled characteristics (cocbot.mechanics.arrangement, InvestigatorService.arrange_characteristics,
apps/discord_bot/arrange_views.py; docs/PULP.md, "Rearranging rolled characteristics").

The rule is the owner's: the eight rolls may be placed freely, except that a roll made on stronger dice
may not go to a characteristic rolled on weaker dice in place of a lower roll. Dice, weakest first:
3D6 (STR CON DEX APP POW), 2D6+6 (SIZ INT EDU), and for a Pulp hero the core dice 1D6+13 (one
characteristic). The verdict expected in each case below is worked out by hand from that sentence and
written beside the case. The sentence speaks of two pools and of one swap; two things in these tests are
the fork's reading of it (docs/PULP.md says so): the groups are judged and not single slots, and the Pulp
core dice are a third rank treated the same way. Free placement of the eight rolls is the optional method
on Keeper Rulebook p. 48 (checked in the owner's copy).
"""
import asyncio
import itertools
import json
import os
import random
import re
import tempfile
import unittest

from tests.helpers import SeqRandom, fresh_db
from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction
from tests.test_pulp_discord_creation import check_embed_limits, check_view_limits, screen_texts

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001
KEYS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
LOW, HIGH = ("STR", "CON", "DEX", "APP", "POW"), ("SIZ", "INT", "EDU")
# What the queued dice below give: 3D6 x5 for STR CON DEX APP POW, (2D6+6) x5 for SIZ INT EDU.
ROLLS = {"STR": 45, "CON": 60, "SIZ": 55, "DEX": 80, "APP": 30, "INT": 70, "POW": 50, "EDU": 65}
DICE_7E = [3, 3, 3,  4, 4, 4,  2, 3,  6, 5, 5,  2, 2, 2,  4, 4,  3, 3, 4,  3, 4,  3, 3, 3]     # ... Luck 45
# A Pulp hero with core DEX: DEX is (1D6+13) x5 = 75, APP 85, Luck (2D6+6) x5 = 60; the rest as above.
PULP_ROLLS = {"STR": 45, "CON": 60, "SIZ": 55, "DEX": 75, "APP": 85, "INT": 70, "POW": 50, "EDU": 65}
DICE_PULP = [3, 3, 3,  4, 4, 4,  2, 3,  2,  6, 6, 5,  4, 4,  3, 3, 4,  3, 4,  3, 3]
CJK = re.compile("[%s-%s%s-%s%s-%s]" % tuple(chr(c) for c in (0x3000, 0x303F, 0x4E00, 0x9FFF, 0xFF00, 0xFFEF)))


def traded(rolls, *pairs):
    """``rolls`` after trading the numbers of each pair of characteristics, in order."""
    out = dict(rolls)
    for a, b in pairs:
        out[a], out[b] = out[b], out[a]
    return out


def placed(rolls, **values):
    out = dict(rolls)
    out.update(values)
    assert sorted(out.values()) == sorted(rolls.values()), "a test arrangement must hold the rolled numbers"
    return out


class RuleTests(unittest.TestCase):
    def verdict(self, rolls, values, core=None):
        from cocbot.mechanics import arrangement
        return not arrangement.problems(rolls, values, core)

    def test_two_pools_by_hand(self):
        cases = [
            ("as rolled", ROLLS, True),
            ("two 3D6 rolls trade places", traded(ROLLS, ("STR", "DEX")), True),
            ("two 2D6+6 rolls trade places", traded(ROLLS, ("SIZ", "INT")), True),
            # DEX's 80 goes up to SIZ; SIZ's 55 comes down in place of the higher 80
            ("a 3D6 roll goes up, a lower 2D6+6 roll comes down", traded(ROLLS, ("DEX", "SIZ")), True),
            # SIZ's 55 would come down in place of APP's 30
            ("a 2D6+6 roll replaces a lower 3D6 roll", traded(ROLLS, ("APP", "SIZ")), False),
            # EDU's 65 would come down in place of CON's 60
            ("a 2D6+6 roll replaces a slightly lower 3D6 roll", traded(ROLLS, ("CON", "EDU")), False),
            # the reading: DEX's 80 went up for SIZ's 55, and the 55 sits on APP (rolled 30), not on DEX.
            # The five 3D6 characteristics together gave an 80 for it, so it is allowed
            ("the number that comes down lands on another 3D6 characteristic than the one that gave",
             placed(ROLLS, SIZ=80, APP=55, DEX=30), True),
            # 80 and 50 go up, 70 and 55 come down: 70 for the 80 is fine, which leaves 55 for the 50
            ("two exchanges, the second a higher number for a lower one",
             placed(ROLLS, DEX=70, INT=80, POW=55, SIZ=50), False),
            # 80 and 60 go up, 70 and 55 come down: 70 for the 80, 55 for the 60. CON, which rolled 60,
            # holds the 70: the group is judged, not the slot
            ("two up, two down, each for a roll at least as high",
             placed(ROLLS, DEX=55, SIZ=80, CON=70, INT=60), True),
            # 80 up, 55 and 70 both cannot come down for one roll: 70 for 80 is fine but 65 for 60 is not
            ("two up, two down, one of them in place of a lower roll",
             placed(ROLLS, DEX=70, INT=80, CON=65, EDU=60), False),
            ("everything reversed within each kind of dice",
             placed(ROLLS, STR=30, APP=45, CON=50, POW=60, SIZ=70, INT=55), True),
        ]
        for name, values, expected in cases:
            with self.subTest(name):
                self.assertEqual(self.verdict(ROLLS, values), expected)

    def test_refused_although_the_group_total_goes_down(self):
        """STR's 90 goes up and CON's 30 goes up; 60 and 40 come down. Pairing 60 with the 90 leaves 40 for
        the 30; pairing 40 with the 90 leaves 60 for the 30: refused either way, though the 3D6 total
        falls from 270 to 250. The reason shown must not claim the numbers are better overall."""
        from cocbot.i18n import CATALOG
        from cocbot.mechanics import arrangement
        rolls = {"STR": 90, "CON": 30, "SIZ": 40, "DEX": 50, "APP": 50, "INT": 60, "POW": 50, "EDU": 60}
        (p,) = arrangement.problems(rolls, placed(rolls, STR=60, CON=40, SIZ=90, INT=30))
        self.assertEqual((p.rolled, p.now), ((90, 50, 50, 50, 30), (60, 50, 50, 50, 40)))
        self.assertLess(sum(p.now), sum(p.rolled))
        for code in ("arr_intro", "arr_bad_low", "arr_refused"):
            self.assertNotIn("better", CATALOG[code][0], code)

    def test_equal_rolls_trade_freely(self):
        rolls = dict(ROLLS, POW=55)                               # POW (3D6) and SIZ (2D6+6) both rolled 55
        self.assertTrue(self.verdict(rolls, traded(rolls, ("POW", "SIZ"))))

    def test_three_trades_cannot_walk_around_the_rule(self):
        """APP 30 and DEX 80 are 3D6 rolls, SIZ 55 a 2D6+6 roll. Wanted: APP 55, DEX 80, SIZ 30, which is
        SIZ's 55 in place of APP's 30 and so refused. Judged one trade at a time against whatever sits in
        the slot at that moment, three trades get there: DEX and SIZ (55 for 80), then APP and SIZ (two 3D6
        rolls), then APP and DEX (55 for 80 again). The check therefore judges the finished arrangement."""
        from cocbot.mechanics.arrangement import pool
        origin = {k: k for k in KEYS}                             # which roll sits in each characteristic
        values = dict(ROLLS)

        def naive_trade(a, b):
            for src, dst in ((a, b), (b, a)):                     # the roll in src moves to dst
                lower_slot = pool(origin[src]) > pool(dst)
                self.assertFalse(lower_slot and values[src] > values[dst], "the naive rule refused a step")
            origin[a], origin[b] = origin[b], origin[a]
            values[a], values[b] = values[b], values[a]

        for a, b in (("DEX", "SIZ"), ("APP", "SIZ"), ("APP", "DEX")):
            naive_trade(a, b)
        self.assertEqual((values["APP"], values["DEX"], values["SIZ"]), (55, 80, 30))
        self.assertFalse(self.verdict(ROLLS, values))

    def test_problem_names_the_group_and_both_lists(self):
        from cocbot.mechanics import arrangement
        (p,) = arrangement.problems(ROLLS, traded(ROLLS, ("APP", "SIZ")))
        self.assertEqual((p.pool, p.keys), (arrangement.POOL_LOW, LOW))
        self.assertEqual(p.rolled, (80, 60, 50, 45, 30))
        self.assertEqual(p.now, (80, 60, 55, 50, 45))

    def test_pulp_core_by_hand(self):
        """Core DEX rolled 75 on the core dice; APP rolled 85 on 3D6; INT 70 and SIZ 55 on 2D6+6."""
        from cocbot.mechanics import arrangement
        R = PULP_ROLLS
        cases = [
            ("as rolled", R, True, ()),
            # APP's 85 goes up to the core; the core's 75 comes down in place of the higher 85
            ("a higher 3D6 roll becomes the core", traded(R, ("DEX", "APP")), True, ()),
            # the core's 75 would come down in place of INT's 70
            ("the core roll replaces a lower 2D6+6 roll", traded(R, ("DEX", "INT")), False,
             (arrangement.POOL_HIGH,)),
            # the core's 75 would come down in place of STR's 45: better numbers for the 3D6 group and
            # for everything below the core dice
            ("the core roll replaces a lower 3D6 roll", traded(R, ("DEX", "STR")), False,
             (arrangement.POOL_LOW, arrangement.POOL_HIGH)),
            # 75 to APP (in place of 85), 85 to INT, INT's 70 to the core: the seven characteristics below
            # the core dice would hold 75 where they rolled 70
            ("the core roll moves down and a lower roll becomes the core",
             placed(R, DEX=70, APP=75, INT=85), False, (arrangement.POOL_HIGH,)),
            # 85 up to the core, the core's 75 to INT, INT's 70 to APP: 75 sits below the core dice where
            # an 85 was, and the 3D6 group holds 70 where it rolled 85
            ("the core roll moves down in place of a higher roll, by way of a third characteristic",
             placed(R, DEX=85, INT=75, APP=70), True, ()),
            ("a 2D6+6 roll replaces a lower 3D6 roll, core untouched", traded(R, ("SIZ", "STR")), False,
             (arrangement.POOL_LOW,)),
        ]
        for name, values, expected, pools in cases:
            with self.subTest(name):
                found = arrangement.problems(R, values, "DEX")
                self.assertEqual(not found, expected)
                self.assertEqual(tuple(p.pool for p in found), pools)

    def test_pulp_core_on_a_2d6_characteristic(self):
        rolls = dict(ROLLS, SIZ=80)                               # core SIZ 80; INT 70 and EDU 65 on 2D6+6
        self.assertFalse(self.verdict(rolls, traded(rolls, ("SIZ", "INT")), "SIZ"))     # 80 for 70
        self.assertTrue(self.verdict(rolls, traded(rolls, ("SIZ", "DEX")), "SIZ"))      # DEX also rolled 80
        self.assertTrue(self.verdict(rolls, traded(rolls, ("INT", "EDU")), "SIZ"))
        self.assertTrue(self.verdict(rolls, traded(rolls, ("SIZ", "INT"))))             # no core: both 2D6+6

    def test_pools(self):
        from cocbot.mechanics import arrangement
        self.assertEqual([arrangement.pool(k) for k in KEYS], [0, 0, 1, 0, 0, 1, 0, 1])
        self.assertEqual([arrangement.pool(k, "pow") for k in KEYS], [0, 0, 1, 0, 0, 1, 2, 1])
        with self.assertRaises(KeyError):
            arrangement.pool("LUCK")

    def test_agrees_with_a_pairing_search_on_real_dice(self):
        """A second way to say the rule, searched by brute force: across each boundary between kinds of
        dice, the numbers that came down can be paired off, each with a number at least as high that went
        up. Compared on dice the bot really rolls, both rulesets, every core; both verdicts must occur."""
        from cocbot.mechanics import arrangement, generation

        def pairing_allows(rolls, values, core):
            pools = {k: arrangement.pool(k, core) for k in KEYS}
            for limit in sorted(set(pools.values()))[:-1]:
                below = [k for k in KEYS if pools[k] <= limit]
                came, went = [values[k] for k in below], [rolls[k] for k in below]
                for v in list(came):                              # numbers on both sides did not cross
                    if v in went:
                        came.remove(v)
                        went.remove(v)
                if not any(all(c <= w for c, w in zip(came, order)) for order in itertools.permutations(went)):
                    return False
            return True

        rng = random.Random(20261216)
        seen = {True: 0, False: 0}
        for n in range(1500):
            ruleset, core = ("coc7e", None) if n % 3 == 0 else ("pulp", KEYS[n % 8])
            rolled = generation.roll_all(rng, ruleset=ruleset, core=core).values
            rolls = {k: rolled[k] for k in KEYS}
            numbers = list(rolls.values())
            if n % 2:
                rng.shuffle(numbers)                              # any arrangement
            else:
                i, j = rng.sample(range(8), 2)                    # one trade
                numbers[i], numbers[j] = numbers[j], numbers[i]
            values = dict(zip(KEYS, numbers))
            got = not arrangement.problems(rolls, values, core)
            self.assertEqual(got, pairing_allows(rolls, values, core), (rolls, values, core))
            seen[got] += 1
        self.assertGreater(seen[True], 200)
        self.assertGreater(seen[False], 200)

    def test_agrees_with_what_single_trades_can_reach(self):
        """The rule said with no groups in it: two characteristics on the same dice may trade; across dice,
        the one on the weaker dice must give up a number at least as high as the one it gets. What such
        trades can reach from the dice as rolled, and nothing else, is allowed. Every arrangement of three
        sets of rolls (with ties, a Pulp core on the 3D6 side and one on the 2D6+6 side) is compared."""
        from cocbot.mechanics import arrangement
        sets = [
            ({"STR": 45, "CON": 60, "SIZ": 55, "DEX": 80, "APP": 45, "INT": 70, "POW": 60, "EDU": 55}, None),
            ({"STR": 45, "CON": 60, "SIZ": 55, "DEX": 75, "APP": 85, "INT": 70, "POW": 45, "EDU": 60}, "DEX"),
            ({"STR": 80, "CON": 50, "SIZ": 80, "DEX": 50, "APP": 30, "INT": 70, "POW": 30, "EDU": 70}, "SIZ"),
        ]
        pairs = list(itertools.combinations(range(8), 2))
        for rolls, core in sets:
            with self.subTest(core=core):
                rank = [arrangement.pool(k, core) for k in KEYS]
                start = tuple(rolls[k] for k in KEYS)
                reached, queue = {start}, [start]
                while queue:
                    held = queue.pop()
                    for i, j in pairs:
                        weak, strong = (i, j) if rank[i] <= rank[j] else (j, i)
                        if rank[weak] != rank[strong] and held[weak] < held[strong]:
                            continue                              # the weaker dice would get the higher number
                        nxt = list(held)
                        nxt[i], nxt[j] = nxt[j], nxt[i]
                        if tuple(nxt) not in reached:
                            reached.add(tuple(nxt))
                            queue.append(tuple(nxt))
                every = set(itertools.permutations(start))
                allowed = {v for v in every if not arrangement.problems(rolls, dict(zip(KEYS, v)), core)}
                self.assertEqual(allowed, reached)
                self.assertTrue(len(every) // 50 < len(allowed) < len(every))

    def test_wrong_input_is_an_error_not_a_verdict(self):
        from cocbot.mechanics import arrangement
        with self.assertRaises(ValueError):
            arrangement.problems(ROLLS, dict(ROLLS, STR=99))      # not the rolled numbers
        with self.assertRaises(ValueError):
            arrangement.problems(ROLLS, {k: v for k, v in ROLLS.items() if k != "EDU"})
        with self.assertRaises(ValueError):
            arrangement.problems(ROLLS, dict(ROLLS, LUCK=45))

    def test_record_round_trip_and_unreadable_records(self):
        from cocbot.mechanics import arrangement
        text = arrangement.dump("pulp", "DEX", PULP_ROLLS)
        record = arrangement.load(text)
        self.assertEqual((record.ruleset, record.core, dict(record.rolls)), ("pulp", "DEX", PULP_ROLLS))
        for bad in (None, "", "{", "[]", "7", json.dumps({"ruleset": "coc7e", "core": None}),
                    json.dumps({"ruleset": "coc7e", "core": "LUCK", "rolls": ROLLS}),
                    json.dumps({"ruleset": "coc7e", "core": None, "rolls": dict(ROLLS, STR="45")}),
                    json.dumps({"ruleset": "coc7e", "core": None, "rolls": dict(ROLLS, STR=True)}),
                    json.dumps({"ruleset": "coc7e", "core": None, "rolls": {"STR": 45}})):
            with self.subTest(bad=bad):
                self.assertIsNone(arrangement.load(bad))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)
        self.inv = self.svc.create(ALICE, "Ada", "coc7e")
        self.rolled = self.svc.roll_characteristics(ALICE, self.inv.id, SeqRandom(DICE_7E))

    def tearDown(self):
        self.conn.close()

    def live(self, inv):
        from cocbot.mechanics import arrangement
        return arrangement.live_rolls(inv)

    def chars(self, inv_id=None, user=ALICE):
        return dict(self.svc.get(user, inv_id or self.inv.id).characteristics)

    def test_roll_is_recorded(self):
        self.assertEqual(dict(self.rolled.characteristics), ROLLS)             # the dice above, by hand
        self.assertEqual(self.rolled.luck, 45)
        self.assertEqual(json.loads(self.rolled.char_rolls), {"ruleset": "coc7e", "core": None, "rolls": ROLLS})
        self.assertEqual(self.live(self.rolled), ROLLS)

    def test_allowed_arrangement_is_written_and_can_be_changed_again(self):
        after = self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("DEX", "SIZ")))
        self.assertEqual(dict(after.characteristics), dict(ROLLS, DEX=55, SIZ=80))
        self.assertEqual(after.luck, 45)                                       # Luck is not part of it
        self.assertEqual(self.live(after), ROLLS)                              # still judged against the dice
        # from here, STR 45 and SIZ 80 cannot trade back-to-front into a better 3D6 group than was rolled:
        from cocbot.characters.service import ValidationError
        with self.assertRaises(ValidationError) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, placed(ROLLS, DEX=55, SIZ=45, STR=80, APP=30))
        self.assertEqual(cm.exception.args[0].code, "arr_refused")
        back = self.svc.arrange_characteristics(ALICE, self.inv.id, ROLLS)
        self.assertEqual(dict(back.characteristics), ROLLS)

    def test_refused_arrangement_changes_nothing(self):
        from cocbot.characters.service import ValidationError
        before = self.conn.execute("SELECT * FROM investigators").fetchall()
        with self.assertRaises(ValidationError) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("APP", "SIZ")))
        self.assertEqual(cm.exception.args[0].code, "arr_refused")
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM investigators")],
                         [tuple(r) for r in before])

    def test_only_the_rolled_numbers_can_be_placed(self):
        from cocbot.characters.service import ValidationError
        missing = {k: v for k, v in ROLLS.items() if k != "EDU"}
        for name, values in (("a number that was not rolled", dict(ROLLS, STR=90)),
                             ("one number twice", dict(ROLLS, STR=60)),
                             ("a characteristic missing", missing),
                             ("Luck included", dict(ROLLS, LUCK=45)),
                             ("one characteristic under two spellings", {"str": 99, **ROLLS}),
                             ("a blank", dict(ROLLS, STR="")),
                             ("not a number", dict(ROLLS, STR="high")),
                             ("out of range", dict(ROLLS, STR=450))):
            with self.subTest(name):
                with self.assertRaises(ValidationError) as cm:
                    self.svc.arrange_characteristics(ALICE, self.inv.id, values)
                self.assertEqual(cm.exception.args[0].code, "arr_not_the_rolls")
        self.assertEqual(self.chars(), ROLLS)

    def test_someone_else_cannot_rearrange(self):
        from cocbot.characters.service import NotFound
        with self.assertRaises(NotFound):
            self.svc.arrange_characteristics(BOB, self.inv.id, traded(ROLLS, ("STR", "DEX")))
        self.assertEqual(self.chars(), ROLLS)

    def test_finished_investigator_cannot_be_rearranged(self):
        from cocbot.characters.service import InvalidState
        self.svc.finalize(ALICE, self.inv.id)
        with self.assertRaises(InvalidState) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("STR", "DEX")))
        self.assertEqual(cm.exception.args[0].code, "arr_draft_only")
        self.assertEqual(self.chars(), ROLLS)

    def test_typed_values_end_rearranging_until_the_rolls_are_back(self):
        from cocbot.characters.service import InvalidState
        typed = self.svc.set_characteristics(ALICE, self.inv.id, {"STR": 90})
        self.assertIsNone(self.live(typed))
        with self.assertRaises(InvalidState) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, dict(ROLLS, STR=90))
        self.assertEqual(cm.exception.args[0].code, "arr_no_rolls")
        luck_only = self.svc.set_characteristics(ALICE, self.inv.id, {"STR": 45, "LUCK": 70})
        self.assertEqual(self.live(luck_only), ROLLS)                          # Luck is free to change
        self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("STR", "DEX")))

    def test_typed_in_sheet_has_nothing_to_rearrange(self):
        from cocbot.characters.service import InvalidState
        other = self.svc.create(ALICE, "Bea", "coc7e")
        typed = self.svc.set_characteristics(ALICE, other.id, dict(ROLLS, LUCK=45))
        self.assertIsNone(typed.char_rolls)
        with self.assertRaises(InvalidState):
            self.svc.arrange_characteristics(ALICE, other.id, traded(ROLLS, ("STR", "DEX")))

    def test_a_typed_arrangement_is_still_judged_against_the_dice(self):
        """Typing the rolled numbers in another order leaves the dice record usable; the service still
        refuses a move that breaks the rule and accepts going back to the dice."""
        from cocbot.characters.service import ValidationError
        self.svc.set_characteristics(ALICE, self.inv.id, {"APP": 55, "SIZ": 30})       # typed past the rule
        with self.assertRaises(ValidationError):
            self.svc.arrange_characteristics(ALICE, self.inv.id, placed(ROLLS, APP=55, SIZ=30, STR=80, DEX=45))
        self.assertEqual(self.chars(), dict(ROLLS, APP=55, SIZ=30))
        self.svc.arrange_characteristics(ALICE, self.inv.id, ROLLS)
        self.assertEqual(self.chars(), ROLLS)

    def test_stored_hit_points_follow_a_lower_maximum(self):
        self.svc.set_resources(ALICE, self.inv.id, hp=11, luck=45)             # max (60+55)//10 = 11
        after = self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("CON", "APP")))
        self.assertEqual((after.characteristics["CON"], after.hp_current), (30, 8))    # (30+55)//10 = 8

    def test_new_roll_replaces_the_record_and_a_ruleset_switch_clears_it(self):
        again = self.svc.roll_characteristics(ALICE, self.inv.id, SeqRandom([1] * 24))
        self.assertEqual(self.live(again), {k: (40 if k in HIGH else 15) for k in KEYS})
        switched = self.svc.set_ruleset(ALICE, self.inv.id, "pulp")
        self.assertIsNone(switched.char_rolls)


class PulpServiceTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)
        self.pulp = PulpService(self.conn)
        self.inv = self.svc.create(ALICE, "Ada", "pulp")
        self.pulp.set_archetype(ALICE, self.inv.id, "adventurer", "DEX")       # Adventurer: core DEX or APP
        self.rolled = self.svc.roll_characteristics(ALICE, self.inv.id, SeqRandom(DICE_PULP))

    def tearDown(self):
        self.conn.close()

    def test_roll_is_recorded_with_its_core(self):
        self.assertEqual(dict(self.rolled.characteristics), PULP_ROLLS)        # the dice above, by hand
        self.assertEqual(self.rolled.luck, 60)
        self.assertEqual(json.loads(self.rolled.char_rolls),
                         {"ruleset": "pulp", "core": "DEX", "rolls": PULP_ROLLS})

    def test_core_takes_a_higher_roll_but_does_not_move_down_for_a_lower_one(self):
        from cocbot.characters.service import ValidationError
        with self.assertRaises(ValidationError):
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(PULP_ROLLS, ("DEX", "INT")))
        with self.assertRaises(ValidationError):
            self.svc.arrange_characteristics(ALICE, self.inv.id, placed(PULP_ROLLS, DEX=70, APP=75, INT=85))
        after = self.svc.arrange_characteristics(ALICE, self.inv.id, traded(PULP_ROLLS, ("DEX", "APP")))
        self.assertEqual((after.characteristics["DEX"], after.characteristics["APP"]), (85, 75))
        self.assertFalse(after.core_pending)

    def test_moving_the_core_ends_rearranging(self):
        from cocbot.characters.service import InvalidState
        from cocbot.mechanics import arrangement
        self.pulp.set_archetype(ALICE, self.inv.id, "adventurer", "APP")
        moved = self.svc.get(ALICE, self.inv.id)
        self.assertIsNone(arrangement.live_rolls(moved))
        with self.assertRaises(InvalidState):
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(PULP_ROLLS, ("STR", "CON")))
        rerolled = self.svc.reroll_core(ALICE, self.inv.id, SeqRandom([6, 1, 1, 1]), previous_core="DEX")
        self.assertIsNone(rerolled.char_rolls)                                 # a partial re-roll drops the record

    def test_reroll_of_the_same_core_drops_the_record(self):
        rerolled = self.svc.reroll_core(ALICE, self.inv.id, SeqRandom([2]))    # the same 75 again
        self.assertEqual(rerolled.characteristics["DEX"], 75)
        self.assertIsNone(rerolled.char_rolls)


class MigrationTests(unittest.TestCase):
    def test_101_upgrades_a_database_at_100_and_keeps_its_rows(self):
        import shutil
        from pathlib import Path
        from cocbot.db.connection import connect
        from cocbot.db.migrate import MIGRATIONS_DIR, discover, migrate
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "sql"
            old.mkdir()
            for m in discover():
                if m.version <= 100:
                    shutil.copy(m.path, old / m.path.name)
            conn = connect(os.path.join(d, "bot.sqlite3"))
            migrate(conn, old)
            conn.execute("INSERT INTO investigators (owner_user_id, name, status, char_str, luck) "
                         "VALUES ('1001', 'Old Ada', 'draft', 55, 40)")
            conn.commit()
            before = dict(conn.execute("SELECT * FROM investigators").fetchone())
            self.assertNotIn("char_rolls", before)
            self.assertEqual(migrate(conn, MIGRATIONS_DIR)[0], "101_characteristic_rolls.sql")
            after = dict(conn.execute("SELECT * FROM investigators").fetchone())
            self.assertEqual({k: after[k] for k in before}, before)
            self.assertEqual({k: after[k] for k in set(after) - set(before)}, {"char_rolls": None, "creation_notes": None,
                                                                              "rev": 0, "creation_campaign_id": None})
            # 103, 106 and 107 too
            self.assertEqual(migrate(conn, MIGRATIONS_DIR), [])
            conn.close()

    def test_101_is_listed_after_100_and_fresh_rows_have_no_record(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.migrate import discover
        names = [m.name for m in discover()]
        self.assertEqual(names[names.index("100_pulp.sql") + 1], "101_characteristic_rolls.sql")
        conn = fresh_db()
        columns = {r[1]: (r[2], r[3], r[4]) for r in conn.execute("PRAGMA table_info(investigators)")}
        self.assertEqual(columns["char_rolls"], ("TEXT", 0, None))             # nullable, no default
        inv = InvestigatorService(conn).create(ALICE, "Ada", "coc7e")
        self.assertIsNone(inv.char_rolls)
        conn.close()


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
            svc = InvestigatorService(conn)
            self.inv_id = svc.create(ALICE, "Ada", "coc7e").id
            svc.roll_characteristics(ALICE, self.inv_id, SeqRandom(DICE_7E))
        self.loop = asyncio.new_event_loop()

    def tearDown(self):
        self.loop.close()
        self.tmp.cleanup()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def ctx(self, lang="en", user=ALICE):
        from apps.discord_bot.views import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def service(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def chars(self, inv_id=None):
        from cocbot.characters.service import InvestigatorService
        with self.service() as conn:
            return dict(InvestigatorService(conn).get(ALICE, inv_id or self.inv_id).characteristics)

    def panel(self, lang="en", inv_id=None):
        from apps.discord_bot.views import render_panel

        async def make():
            return render_panel(self.ctx(lang), inv_id or self.inv_id)
        return self.arun(make())[1]

    def click(self, callback, user=ALICE):
        it = fake_interaction(user)
        self.arun(as_discord(callback, it))
        return it.response.calls[0]

    def open(self, lang="en", inv_id=None):
        kind, _, kw = self.click(self.panel(lang, inv_id).arrange_button.callback)
        self.assertEqual(kind, "edit_message")
        return kw

    def pick(self, view, a, b):
        view.pick._values = [a, b]
        return self.click(view.pick.callback)[2]

    def test_button_is_offered_only_when_there_are_rolls_to_rearrange(self):
        from cocbot.characters.service import InvestigatorService
        panel = self.panel()
        self.assertIn(panel.arrange_button, panel.children)
        self.assertEqual(panel.arrange_button.label, "Rearrange")                # short for a phone (lane U)
        check_view_limits(self, panel)
        with self.service() as conn:
            svc = InvestigatorService(conn)
            typed = svc.create(ALICE, "Bea", "coc7e")
            svc.set_characteristics(ALICE, typed.id, dict(ROLLS, LUCK=45))
            empty = svc.create(ALICE, "Cy", "coc7e")
        for inv_id in (typed.id, empty.id):
            panel = self.panel(inv_id=inv_id)
            self.assertNotIn(panel.arrange_button, panel.children)
        with self.service() as conn:
            InvestigatorService(conn).finalize(ALICE, self.inv_id)
        panel = self.panel()
        self.assertNotIn(panel.arrange_button, panel.children)                 # finished: the Keeper's call

    def test_rolling_from_the_sheet_points_to_the_screen(self):
        from cocbot.characters.service import InvestigatorService
        with self.service() as conn:
            fresh = InvestigatorService(conn).create(ALICE, "Dee", "coc7e").id
        kind, _, kw = self.click(self.panel(inv_id=fresh).roll_button.callback)
        self.assertIn("**Rearrange**", kw["content"])
        self.assertIn(kw["view"].arrange_button, kw["view"].children)

    def test_screen_shows_the_dice_and_saves_nothing_until_save(self):
        from apps.discord_bot.arrange_views import ArrangeView
        kw = self.open()
        view, text = kw["view"], kw["embed"].description
        self.assertIsInstance(view, ArrangeView)
        self.assertIn("**DEX** 80 · 3D6×5", text)
        self.assertIn("**SIZ** 55 · (2D6+6)×5", text)
        self.assertIn("3D6×5, (2D6+6)×5", text)                                # the dice, weakest first
        self.assertIn("as they were rolled", text)
        self.assertNotIn("Luck** ", text)
        self.assertEqual([o.label for o in view.pick.options][:3], ["STR — 45", "CON — 60", "SIZ — 55"])
        self.assertEqual((view.pick.min_values, view.pick.max_values), (2, 2))
        self.assertTrue(view.save_button.disabled)
        self.assertTrue(view.reset_button.disabled)
        check_view_limits(self, view)
        check_embed_limits(self, kw["embed"])
        # trade DEX (3D6, 80) and SIZ (2D6+6, 55): allowed, shown, not saved
        kw = self.pick(view, "DEX", "SIZ")
        view, text = kw["view"], kw["embed"].description
        self.assertIn("**DEX** 55 · 3D6×5 (rolled 80)", text)
        self.assertIn("**SIZ** 80 · (2D6+6)×5 (rolled 55)", text)
        self.assertIn("✅ Allowed", text)
        self.assertFalse(view.save_button.disabled)
        self.assertFalse(view.reset_button.disabled)
        self.assertEqual(view.pick.options[3].description, "3D6×5 · rolled 80")
        self.assertEqual(self.chars(), ROLLS)
        kind, _, kw = self.click(view.save_button.callback)
        self.assertEqual(kind, "edit_message")
        self.assertEqual(self.chars(), dict(ROLLS, DEX=55, SIZ=80))
        self.assertEqual(kw["content"], "🔀 Characteristics rearranged: SIZ 55 → 80, DEX 80 → 55.")
        self.assertIn(kw["view"].arrange_button, kw["view"].children)          # back on the sheet, still offered
        # reopened: the saved arrangement, with the dice still shown
        kw = self.open()
        self.assertIn("on the sheet now", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        kw = self.click(kw["view"].reset_button.callback)[2]
        self.assertIn("✅ Allowed", kw["embed"].description)
        self.click(kw["view"].save_button.callback)
        self.assertEqual(self.chars(), ROLLS)

    def test_refused_arrangement_says_why_and_cannot_be_saved(self):
        kw = self.pick(self.open()["view"], "APP", "SIZ")                      # 55 in place of 30
        view, text = kw["view"], kw["embed"].description
        self.assertIn("❌ Not allowed: STR, CON, DEX, APP, POW are rolled on 3D6×5 and rolled 80, 60, 50, 45, 30; "
                      "here they would hold 80, 60, 55, 50, 45. Lined up highest first, one of these is above "
                      "the roll beside it.", text)
        self.assertTrue(view.save_button.disabled)
        # a press that reaches the callback anyway is refused by the service and writes nothing
        it = fake_interaction(ALICE)
        self.arun(view.save_button.callback(it))
        kind, args, kw2 = it.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertIn("not allowed", args[0])
        self.assertTrue(kw2["ephemeral"])
        self.assertEqual(self.chars(), ROLLS)
        # trading back makes it the dice again
        kw = self.pick(view, "SIZ", "APP")
        self.assertIn("as they were rolled", kw["embed"].description)

    def test_three_trades_on_the_screen_do_not_get_around_the_rule(self):
        kw = self.pick(self.open()["view"], "DEX", "SIZ")                      # DEX 55, SIZ 80
        self.assertIn("✅ Allowed", kw["embed"].description)
        # APP 80, SIZ 30: the 3D6 characteristics now hold 55 where they rolled 30, whichever slot it is in
        kw = self.pick(kw["view"], "APP", "SIZ")
        self.assertIn("❌ Not allowed", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        kw = self.pick(kw["view"], "APP", "DEX")                               # APP 55, DEX 80, SIZ 30
        self.assertIn("❌ Not allowed", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        self.assertEqual(self.chars(), ROLLS)

    def test_old_screen_after_the_sheet_changed(self):
        from cocbot.characters.service import InvestigatorService
        view = self.pick(self.open()["view"], "DEX", "SIZ")["view"]
        with self.service() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, self.inv_id, {"STR": 90})
        it = fake_interaction(ALICE)
        self.arun(as_discord(view.save_button.callback, it))
        # lane R: the revision is compared first; the screen is out of date, nothing is saved, and the
        # current screen is drawn (the sheet: the rolls are no longer on it, so there is nothing to rearrange)
        kind, _, kw = it.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIn("out of date", kw["content"])
        self.assertIn("Nothing was saved", kw["content"])
        self.assertEqual(type(kw["view"]).__name__, "EditorView")
        self.assertEqual(self.chars(), dict(ROLLS, STR=90))
        it = fake_interaction(ALICE)
        self.arun(view.reset_button.callback(it))
        self.assertEqual(it.response.calls[0][0], "send_message")
        self.assertIn("nothing to rearrange", it.response.calls[0][1][0])

    def test_pulp_screen_names_the_core_and_explains_a_core_refusal(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.service() as conn:
            svc = InvestigatorService(conn)
            hero = svc.create(ALICE, "Hero", "pulp").id
            PulpService(conn).set_archetype(ALICE, hero, "adventurer", "DEX")
            svc.roll_characteristics(ALICE, hero, SeqRandom(DICE_PULP))
        kw = self.open(inv_id=hero)
        text = kw["embed"].description
        self.assertIn("**DEX** 75 · (1D6+13)×5 (core)", text)
        self.assertIn("3D6×5, (2D6+6)×5, (1D6+13)×5 (core)", text)
        kw = self.pick(kw["view"], "DEX", "INT")                               # the core's 75 for INT's 70
        self.assertIn("❌ Not allowed: DEX, the core characteristic, rolled 75 and would hold 70.",
                      kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        kw = self.pick(kw["view"], "DEX", "INT")
        kw = self.pick(kw["view"], "DEX", "APP")                               # APP's 85 becomes the core
        self.assertIn("✅ Allowed", kw["embed"].description)
        self.click(kw["view"].save_button.callback)
        self.assertEqual((self.chars(hero)["DEX"], self.chars(hero)["APP"]), (85, 75))

    def test_pulp_roll_message_points_to_the_screen(self):
        from apps.discord_bot.pulp_creation_views import rolled_text
        from cocbot.characters.service import InvestigatorService
        with self.service() as conn:
            inv = InvestigatorService(conn).get(ALICE, self.inv_id)
        self.assertIn("**Rearrange**", rolled_text(inv, "en"))

    def test_someone_else_cannot_use_the_screen(self):
        view = self.open()["view"]
        it = fake_interaction(BOB)
        self.assertFalse(self.arun(view.interaction_check(it)))

    def test_every_language_fits_and_english_has_no_chinese(self):
        for lang in ("en", "zh", "both"):
            with self.subTest(lang=lang):
                kw = self.open(lang)
                screens = [kw, self.pick(kw["view"], "APP", "SIZ"), self.pick(kw["view"], "DEX", "SIZ")]
                for screen in screens:
                    check_view_limits(self, screen["view"])
                    check_embed_limits(self, screen["embed"])
                    texts = screen_texts(screen["embed"], screen["view"])
                    self.assertEqual(any(CJK.search(t) for t in texts), lang != "en", lang)

    def test_strings_have_both_languages_and_the_same_placeholders(self):
        from cocbot.i18n import CATALOG
        keys = [k for k in CATALOG if k.startswith("arr_")]
        self.assertGreaterEqual(len(keys), 20)
        for k in keys:
            en, zh = CATALOG[k]
            self.assertTrue(en and zh, k)
            self.assertEqual(sorted(re.findall(r"\{(\w+)\}", en)), sorted(re.findall(r"\{(\w+)\}", zh)), k)
            self.assertFalse(CJK.search(en), k)


if __name__ == "__main__":
    unittest.main()
