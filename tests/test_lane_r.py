"""Lane R: out-of-date screens. One revision number per investigator (docs/PULP.md "Out-of-date screens").

Every write to one investigator's own rows adds one to ``investigators.rev`` through one function
(cocbot.characters.service.touch), as the first write of its transaction; a screen sends the number it was
drawn from (``expect_rev``) and nothing is written when the number has moved on.

The lists below are authored, not read from the code: WRITERS from the census of writers (section A, and
the play-time writers of section D that change the investigator's own rows), HELPERS (functions that
write inside a writer's transaction and are never called on their own from outside a writer) and EXEMPT
(writers that do not touch: a new row, a campaign's own values, the migration-time import). The census was
corrected where it was wrong (see the comments).
"""
import ast
import os
import re
import unittest

from cocbot.characters.service import InvestigatorService, NotFound, StaleScreen, touch
from cocbot.occupations.service import CreationService
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService
from tests.helpers import fresh_db

ALICE = "1001"
GUILD, LOUNGE = 42, 5999
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- the authored lists ------------------------------------------------------------------------------
# (module, function). Census A ids in the comments; D for play.
WRITERS = [
    ("cocbot.characters.service", "InvestigatorService.update_bio"),              # A4
    ("cocbot.characters.service", "InvestigatorService.set_characteristics"),     # A5 (+A2: now one transaction)
    ("cocbot.characters.service", "InvestigatorService.roll_characteristics"),    # A6 (+A2)
    ("cocbot.characters.service", "InvestigatorService.reroll_core"),             # A7 (+A2)
    ("cocbot.characters.service", "InvestigatorService.arrange_characteristics"), # A8 (+A2)
    ("cocbot.characters.service", "InvestigatorService.keep_core"),               # A9
    ("cocbot.characters.service", "InvestigatorService.set_ruleset"),             # A10 (wrapper of A12)
    ("cocbot.characters.service", "InvestigatorService.switch_ruleset"),          # A12
    ("cocbot.characters.service", "InvestigatorService.set_talents_allowed"),     # A13
    ("cocbot.characters.service", "InvestigatorService.set_low_pulp_hp"),         # A14
    ("cocbot.characters.service", "InvestigatorService.set_skill"),               # A15
    ("cocbot.characters.service", "InvestigatorService.set_resources"),           # A16
    ("cocbot.characters.service", "InvestigatorService.finalize"),                # A17
    ("cocbot.characters.service", "InvestigatorService.archive"),                 # A18
    ("cocbot.characters.service", "InvestigatorService.restore"),                 # A19
    ("cocbot.characters.service", "InvestigatorService.delete"),                  # A20
    ("cocbot.characters.service", "InvestigatorService.select"),                  # A21
    ("cocbot.characters.service", "InvestigatorService.clear_selection"),         # A22 (touches the one it clears)
    ("cocbot.occupations.service", "CreationService.set_occupation"),             # A26
    ("cocbot.occupations.service", "CreationService.create_homebrew"),            # A27 (catalogue row: own commit)
    ("cocbot.occupations.service", "CreationService.set_pick"),                   # A28
    ("cocbot.occupations.service", "CreationService.set_slot_picks"),             # A29
    ("cocbot.occupations.service", "CreationService.allocate"),                   # A31 (wrapper of A32)
    ("cocbot.occupations.service", "CreationService.allocate_batch"),             # A32
    ("cocbot.occupations.service", "CreationService.allocate_archetype"),         # A33
    ("cocbot.occupations.service", "CreationService.set_formula_stat"),           # A34
    ("cocbot.occupations.service", "CreationService.reconcile"),                  # A35
    ("cocbot.pulp.service", "PulpService.set_archetype"),                         # A37
    ("cocbot.pulp.service", "PulpService.clear_archetype"),                       # A38
    ("cocbot.pulp.service", "PulpService.set_creation_talents"),                  # A39
    ("cocbot.pulp.service", "PulpService.add_talent"),                            # A40 / D13
    ("cocbot.pulp.service", "PulpService.remove_talent"),                         # A41 / D13
    ("cocbot.pulp.service", "PulpService.scratch"),                               # D3
    ("cocbot.pulp.service", "PulpService.avoid_death"),                           # D3
    ("cocbot.pulp.service", "PulpService.ignore_fumble"),                         # D3
    ("cocbot.pulp.service", "PulpService.halve_sanity"),                          # D3
    ("cocbot.pulp.service", "PulpService.stay_conscious"),                        # D3
    ("cocbot.pulp.service", "PulpService.talent_spend"),                          # D3
    ("cocbot.pulp.service", "PulpService.heal"),                                  # D5
    ("cocbot.pulp.service", "PulpService.recover_luck"),                          # D4
    ("cocbot.rolls.service", "RollService.spend_luck"),                           # D1
]
# Write inside a writer's transaction (or are the deciding function itself); never a transaction of their own
# that a screen reaches without a writer above. The census lists A1, A2, A23-A25, A30, A36, A42, A43 as these.
HELPERS = [
    ("cocbot.characters.service", "touch"),                                       # the one function that decides
    ("cocbot.characters.service", "InvestigatorService._write"),                  # A1 (A2 folded into it)
    ("cocbot.characters.service", "InvestigatorService._arrange"),
    ("cocbot.characters.service", "InvestigatorService._keep_core"),
    ("cocbot.characters.service", "InvestigatorService._finalize"),
    ("cocbot.characters.service", "InvestigatorService._set_skill"),
    ("cocbot.occupations.service", "sync_allocated_skills"),                      # A24
    ("cocbot.occupations.service", "CreationService._commit_and_reload"),         # A25
    ("cocbot.occupations.service", "CreationService._drop_occupation_points"),    # A30
    ("cocbot.occupations.service", "CreationService._occupation"),                # A26's write (A27 shares it)
    ("cocbot.pulp.service", "PulpService._finish"),                               # A36
    ("cocbot.pulp.service", "PulpService._drop_archetype_points"),                # census: not named, in A37/A38
    ("cocbot.pulp.service", "PulpService._clear_base_values"),                    # census: not named, in A39/A40
    ("cocbot.pulp.service", "PulpService._apply_start"),                          # census: not named, in A40
    ("cocbot.pulp.service", "PulpService._apply"),                                # D3: touches for a personal sheet
    ("cocbot.pulp.service", "PulpService._run"),                                  # D3-D5
    ("cocbot.rolls.service", "RollService._spend"),                               # D1: touches for a personal sheet
    ("cocbot.db.repo_investigators", "add_talent"),                               # A23
    ("cocbot.db.repo_investigators", "remove_talent"),
    ("cocbot.db.repo_investigators", "insert"),
    ("cocbot.db.repo_investigators", "update"),
    ("cocbot.db.repo_investigators", "delete"),
    ("cocbot.db.repo_investigators", "set_skill"),
    ("cocbot.db.repo_investigators", "remove_skill"),
    ("cocbot.db.repo_investigators", "set_active"),
    ("cocbot.db.repo_investigators", "clear_active"),
]
# Write investigator-owned rows without touching, on purpose.
EXEMPT = [
    ("cocbot.characters.service", "InvestigatorService.create"),                  # A3: a new row starts at 0
    ("cocbot.pulp.service", "PulpService.recover_luck_campaign"),                 # D6: campaign Luck only
    ("cocbot.db.legacy_import", "import_legacy_characters"),                      # A44: migration time
]

# The tables that belong to one investigator (census A); campaign_* rows are the campaign's.
OWNED = ("investigators", "investigator_skills", "investigator_skill_points", "investigator_occupation_picks",
         "investigator_talents", "active_investigators")


def dump(conn):
    return list(conn.iterdump())


def rev(conn, inv_id):
    row = conn.execute("SELECT rev FROM investigators WHERE investigator_id = ?", (inv_id,)).fetchone()
    return None if row is None else row[0]


class Fixtures:
    """Heroes in the states each writer accepts, on one in-memory database."""

    def setUp(self):
        self.fresh()

    def fresh(self):
        """A new database (each writer's case gets its own: no limit on heroes, nothing shared)."""
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv = InvestigatorService(self.conn)
        self.occ = CreationService(self.conn)
        self.pulp = PulpService(self.conn)
        self.rolls = RollService(self.conn)
        self.n = 0

    def _name(self):
        self.n += 1
        return f"Hero {self.n}"

    def draft(self, chars=True, occupation=None, ruleset="coc7e"):
        i = self.inv.create(ALICE, self._name(), ruleset)
        if chars:
            self.inv.set_characteristics(ALICE, i.id, FULL)
        if occupation:
            self.occ.set_occupation(ALICE, i.id, occupation)
        return i.id

    def pulp_draft(self, occupation=None, core_value=True):
        i = self.inv.create(ALICE, self._name(), "pulp")
        self.pulp.set_archetype(ALICE, i.id, "adventurer", "DEX")
        self.inv.set_characteristics(ALICE, i.id, dict(FULL, DEX=80) if core_value else {"STR": 60})
        if occupation:
            self.occ.set_occupation(ALICE, i.id, occupation)
        return i.id

    def finished_pulp(self, talents=(), hp=None):
        i = self.inv.create(ALICE, self._name(), "pulp")
        self.inv.set_characteristics(ALICE, i.id, FULL)
        if talents:
            self.pulp.set_creation_talents(ALICE, i.id, list(talents), allowed=len(talents))
        self.inv.finalize(ALICE, i.id)
        if hp is not None:
            self.inv.set_resources(ALICE, i.id, hp=hp, luck=50)
        self.inv.select(ALICE, i.id, everywhere=True)
        return i.id

    def archived(self):
        i = self.draft()
        self.inv.archive(ALICE, i)
        return i

    def rolled(self):
        i = self.draft(chars=False)
        self.inv.roll_characteristics(ALICE, i)
        return i

    def manual_on_occupation_draft(self):
        i = self.draft(occupation="antiquarian")
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                          "VALUES (?, 'appraise', '', 40, 'manual')", (i,))
        self.conn.commit()
        return i

    def failed_roll(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.mechanics import dice
        from tests.helpers import SeqRandom
        i = self.draft()
        self.inv.finalize(ALICE, i)
        self.inv.select(ALICE, i, GUILD)
        dice.set_rng(SeqRandom([0, 3]))                     # 30 against Spot Hidden 25: a failure Luck can buy
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "Spot Hidden")
        roll = self.rolls.roll_check(plan, ALICE, guild_id=GUILD, channel_id=LOUNGE)
        return i, roll.id


def _arranged(t, i):
    chars = dict(t.inv.get(ALICE, i).characteristics)
    chars["STR"], chars["CON"] = chars["CON"], chars["STR"]      # both rolled on 3D6: always allowed
    return chars


def _arch_key(t, i):
    from cocbot.occupations.service import archetype_skill_keys
    return archetype_skill_keys(t.conn, t.inv.get(ALICE, i))[0]


# writer -> (fixture, call with the revision to expect). Each call is the writer as a screen would make it.
DRIVERS = {
    "InvestigatorService.update_bio": (lambda t: t.draft(), lambda t, i, e: t.inv.update_bio(ALICE, i, expect_rev=e,
                                                                                                notes="from a form")),
    "InvestigatorService.set_characteristics": (lambda t: t.draft(),
                                                lambda t, i, e: t.inv.set_characteristics(ALICE, i, {"STR": 55}, e)),
    "InvestigatorService.roll_characteristics": (lambda t: t.draft(chars=False),
                                                 lambda t, i, e: t.inv.roll_characteristics(ALICE, i, expect_rev=e)),
    "InvestigatorService.reroll_core": (lambda t: t.pulp_draft(),
                                        lambda t, i, e: t.inv.reroll_core(ALICE, i, expect_rev=e)),
    "InvestigatorService.arrange_characteristics": (lambda t: t.rolled(), lambda t, i, e: t.inv.arrange_characteristics(
        ALICE, i, _arranged(t, i), expect_rev=e)),
    "InvestigatorService.keep_core": (lambda t: t.pulp_draft(), lambda t, i, e: t.inv.keep_core(ALICE, i, "DEX", e)),
    "InvestigatorService.set_ruleset": (lambda t: t.draft(), lambda t, i, e: t.inv.set_ruleset(ALICE, i, "pulp", e)),
    "InvestigatorService.switch_ruleset": (lambda t: t.draft(),
                                           lambda t, i, e: t.inv.switch_ruleset(ALICE, i, "pulp", e)),
    "InvestigatorService.set_talents_allowed": (lambda t: t.pulp_draft(),
                                                lambda t, i, e: t.inv.set_talents_allowed(ALICE, i, 3, e)),
    "InvestigatorService.set_low_pulp_hp": (lambda t: t.pulp_draft(),
                                            lambda t, i, e: t.inv.set_low_pulp_hp(ALICE, i, True, e)),
    "InvestigatorService.set_skill": (lambda t: t.draft(),
                                      lambda t, i, e: t.inv.set_skill(ALICE, i, "Language (Arabic)", 40, e)),
    "InvestigatorService.set_resources": (lambda t: t.draft(),
                                          lambda t, i, e: t.inv.set_resources(ALICE, i, expect_rev=e, luck=40)),
    "InvestigatorService.finalize": (lambda t: t.draft(), lambda t, i, e: t.inv.finalize(ALICE, i, expect_rev=e)),
    "InvestigatorService.archive": (lambda t: t.draft(), lambda t, i, e: t.inv.archive(ALICE, i, e)),
    "InvestigatorService.restore": (lambda t: t.archived(), lambda t, i, e: t.inv.restore(ALICE, i, e)),
    "InvestigatorService.delete": (lambda t: t.archived(), lambda t, i, e: t.inv.delete(ALICE, i, e)),
    "InvestigatorService.select": (lambda t: t.draft(), lambda t, i, e: t.inv.select(ALICE, i, GUILD, expect_rev=e)),
    "InvestigatorService.clear_selection": (
        lambda t: (lambda i: (t.inv.select(ALICE, i, GUILD), i)[1])(t.draft()),
        lambda t, i, e: t.inv.clear_selection(ALICE, GUILD, expect_rev=e)),
    "CreationService.set_occupation": (lambda t: t.draft(),
                                       lambda t, i, e: t.occ.set_occupation(ALICE, i, "antiquarian", expect_rev=e)),
    "CreationService.create_homebrew": (lambda t: t.draft(), lambda t, i, e: t.occ.create_homebrew(
        ALICE, i, "Glassblower", "10-40", "EDU*4", expect_rev=e)),
    "CreationService.set_pick": (lambda t: t.draft(occupation="antiquarian"),
                                 lambda t, i, e: t.occ.set_pick(ALICE, i, 1, 0, "acting", e)),
    "CreationService.set_slot_picks": (lambda t: t.draft(occupation="antiquarian"),
                                       lambda t, i, e: t.occ.set_slot_picks(ALICE, i, 1, ["acting"], expect_rev=e)),
    "CreationService.allocate": (lambda t: t.draft(occupation="antiquarian"),
                                 lambda t, i, e: t.occ.allocate(ALICE, i, "appraise", 10, expect_rev=e)),
    "CreationService.allocate_batch": (lambda t: t.draft(occupation="antiquarian"), lambda t, i, e: t.occ.allocate_batch(
        ALICE, i, {"language_foreign__arabic": (None, 10)}, pending=[("language_foreign__arabic", "language_foreign",
                                                                      "Arabic")], expect_rev=e)),
    "CreationService.allocate_archetype": (lambda t: t.pulp_draft(occupation="pulp_archaeologist"),
                                           lambda t, i, e: t.occ.allocate_archetype(ALICE, i, {_arch_key(t, i): 10},
                                                                                    expect_rev=e)),
    "CreationService.set_formula_stat": (lambda t: t.draft(occupation="artist"),
                                         lambda t, i, e: t.occ.set_formula_stat(ALICE, i, "POW", e)),
    "CreationService.reconcile": (lambda t: t.manual_on_occupation_draft(),
                                  lambda t, i, e: t.occ.reconcile(ALICE, i, "appraise", "discard", e)),
    "PulpService.set_archetype": (lambda t: t.draft(ruleset="pulp"),
                                  lambda t, i, e: t.pulp.set_archetype(ALICE, i, "adventurer", "DEX", e)),
    "PulpService.clear_archetype": (lambda t: t.pulp_draft(), lambda t, i, e: t.pulp.clear_archetype(ALICE, i, e)),
    "PulpService.set_creation_talents": (lambda t: t.pulp_draft(), lambda t, i, e: t.pulp.set_creation_talents(
        ALICE, i, ["keen_vision"], expect_rev=e)),
    "PulpService.add_talent": (lambda t: t.finished_pulp(),
                               lambda t, i, e: t.pulp.add_talent(ALICE, i, "keen_vision", "pulp", "award", e)),
    "PulpService.remove_talent": (lambda t: t.finished_pulp(talents=["keen_vision"]),
                                  lambda t, i, e: t.pulp.remove_talent(ALICE, i, "keen_vision", e)),
    "PulpService.scratch": (lambda t: t.finished_pulp(hp=10), lambda t, i, e: t.pulp.scratch(
        ALICE, __import__("random").Random(1), expect_rev=e)),
    "PulpService.avoid_death": (lambda t: t.finished_pulp(hp=0), lambda t, i, e: t.pulp.avoid_death(
        ALICE, __import__("random").Random(1), expect_rev=e)),
    "PulpService.ignore_fumble": (lambda t: t.finished_pulp(), lambda t, i, e: t.pulp.ignore_fumble(ALICE, expect_rev=e)),
    "PulpService.halve_sanity": (lambda t: t.finished_pulp(), lambda t, i, e: t.pulp.halve_sanity(ALICE, 4, expect_rev=e)),
    "PulpService.stay_conscious": (lambda t: t.finished_pulp(), lambda t, i, e: t.pulp.stay_conscious(ALICE, 1,
                                                                                                      expect_rev=e)),
    "PulpService.talent_spend": (lambda t: t.finished_pulp(talents=["tough_guy"]),
                                 lambda t, i, e: t.pulp.talent_spend(ALICE, "tough_guy", expect_rev=e)),
    "PulpService.heal": (lambda t: t.finished_pulp(hp=10), lambda t, i, e: t.pulp.heal(ALICE, "natural", expect_rev=e)),
    "PulpService.recover_luck": (lambda t: t.finished_pulp(), lambda t, i, e: t.pulp.recover_luck(
        ALICE, __import__("random").Random(1), expect_rev=e)),
    "RollService.spend_luck": (lambda t: t.failed_roll(), None),
}


def _spend(t, fixture, e):
    _, roll_id = fixture
    return t.rolls.spend_luck(ALICE, roll_id, "regular", expect_rev=e)


class WriterTests(Fixtures, unittest.TestCase):
    def setup_and_call(self, qual):
        setup, call = DRIVERS[qual]
        self.fresh()
        fixture = setup(self)
        inv_id = fixture[0] if isinstance(fixture, tuple) else fixture
        if call is None:                                   # spend_luck: the fixture is (investigator, roll)
            return inv_id, (lambda e: _spend(self, fixture, e))
        return inv_id, (lambda e: call(self, inv_id, e))

    def test_every_listed_writer_has_a_driver(self):
        self.assertEqual(sorted(q for _, q in WRITERS), sorted(DRIVERS))

    def test_each_writer_raises_the_revision_by_exactly_one(self):
        for _, qual in WRITERS:
            with self.subTest(writer=qual):
                inv_id, call = self.setup_and_call(qual)
                before = rev(self.conn, inv_id)
                call(None)
                self.assertFalse(self.conn.in_transaction)
                if qual == "InvestigatorService.delete":
                    self.assertIsNone(rev(self.conn, inv_id))           # the row went; nothing to count
                else:
                    self.assertEqual(rev(self.conn, inv_id), before + 1)

    def test_each_writer_with_a_wrong_revision_writes_nothing(self):
        for _, qual in WRITERS:
            with self.subTest(writer=qual):
                inv_id, call = self.setup_and_call(qual)
                shown = rev(self.conn, inv_id)
                touch(self.conn, inv_id)                         # another panel wrote after the screen was drawn
                self.conn.commit()
                before = dump(self.conn)
                with self.assertRaises(StaleScreen) as cm:
                    call(shown)
                self.assertEqual((cm.exception.expected, cm.exception.current), (shown, shown + 1))
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(dump(self.conn), before)

    def test_each_writer_with_the_current_revision_writes(self):
        for _, qual in WRITERS:
            with self.subTest(writer=qual):
                inv_id, call = self.setup_and_call(qual)
                shown = rev(self.conn, inv_id)
                call(shown)
                if qual != "InvestigatorService.delete":
                    self.assertEqual(rev(self.conn, inv_id), shown + 1)


class TouchTests(Fixtures, unittest.TestCase):
    def test_touch_compares_and_writes_in_one_statement(self):
        i = self.draft()
        r = rev(self.conn, i)
        touch(self.conn, i, r)
        self.assertTrue(self.conn.in_transaction)              # it opened the caller's write transaction
        self.conn.commit()
        self.assertEqual(rev(self.conn, i), r + 1)
        with self.assertRaises(StaleScreen):
            touch(self.conn, i, r)
        self.assertFalse(self.conn.in_transaction)
        touch(self.conn, i)                                    # no expectation: a command typed fresh, or play
        self.conn.commit()
        self.assertEqual(rev(self.conn, i), r + 2)
        with self.assertRaises(NotFound):
            touch(self.conn, 9999, 0)

    def test_campaign_values_do_not_touch_the_investigator(self):
        from cocbot.campaigns.service import CampaignService
        i = self.finished_pulp()
        camps = CampaignService(self.conn)
        camp = camps.create("100", "Pulp night", channel_id=5001, guild_id=GUILD)
        camps.set_rules("100", camp.id, ruleset="pulp")
        camps.invite("100", camp.id, ALICE)
        camps.join(ALICE, camp.id, i)
        before = rev(self.conn, i)
        self.pulp.recover_luck_campaign("100", camp.id, __import__("random").Random(1))
        self.pulp.ignore_fumble(ALICE, guild_id=GUILD, channel_id=5001)     # the campaign's Luck, not the sheet's
        self.assertEqual(rev(self.conn, i), before)


# --- the guard: a new function that writes an investigator's rows must be listed ---------------------------

_WRITE_SQL = re.compile(r"\b(INSERT(\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM)\s+(%s)\b" % "|".join(OWNED), re.I)


def _functions(path, module):
    """(qualified name, node) of every function in a module, with its class."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, node))
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append((f"{node.name}.{sub.name}", sub))
    return out


def scan_service_layer(root=ROOT):
    """Every function of the service layer (cocbot/) that writes an investigator-owned table: by SQL in its
    own text, or by calling such a function (by name; repo_investigators functions as ``repo.<name>``)."""
    funcs = {}
    for dirpath, _, files in os.walk(os.path.join(root, "cocbot")):
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(dirpath, f)
                module = os.path.relpath(path, root)[:-3].replace(os.sep, ".")
                for qual, node in _functions(path, module):
                    funcs[(module, qual)] = node
    direct = set()
    for key, node in funcs.items():
        texts = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        if any(_WRITE_SQL.search(t) for t in texts):
            direct.add(key)

    def callee_names(node):
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute):
                    if isinstance(f.value, ast.Name) and f.value.id == "repo":
                        yield "repo." + f.attr
                    elif f.attr != "update":                      # dict.update is everywhere; repo.update is above
                        yield f.attr
                elif isinstance(f, ast.Name):
                    yield f.id

    def call_name(key):
        module, qual = key
        name = qual.split(".")[-1]
        return "repo." + name if module == "cocbot.db.repo_investigators" else name

    writes = set(direct)
    while True:
        names = {call_name(k) for k in writes}
        more = {k for k, node in funcs.items() if k not in writes and names & set(callee_names(node))}
        if not more:
            return writes
        writes |= more


class GuardTests(unittest.TestCase):
    def test_every_function_that_writes_an_investigators_rows_is_listed(self):
        found = scan_service_layer()
        listed = set(WRITERS) | set(HELPERS) | set(EXEMPT)
        self.assertEqual(sorted(found - listed), [], "writes an investigator's rows but is not in the lists")
        self.assertEqual(sorted(listed - found), [], "listed but writes nothing (a stale entry)")

    def test_the_guard_catches_a_new_writer(self):
        """A planted function with the SQL of a write, in a scratch copy of a service module, is found."""
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "cocbot")
            shutil.copytree(os.path.join(ROOT, "cocbot"), copy)
            with open(os.path.join(copy, "occupations", "service.py"), "a", encoding="utf-8") as f:
                f.write("\n\ndef planted(conn):\n    conn.execute('DELETE FROM investigator_skill_points')\n")
            found = scan_service_layer(d)
        self.assertIn(("cocbot.occupations.service", "planted"), found)


# --- screens: every writing entry point ---------------------------------------------------------------------

try:
    from tests import test_specializations as spec_tests
    from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction, set_input
    OWNER = spec_tests.ALICE                           # the screens' player (a Discord user id)
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

STALE_EN = ("⚠️ This screen was out of date: the investigator was changed from another panel or command after it "
            "was drawn. Nothing was saved. This is the screen as it is now; check it and try again.")
PULP_OCC = "pulp_archaeologist"


def _occ_id(conn, ref):
    from cocbot.occupations import catalogue
    return catalogue.find(conn, OWNER, ref).id


# Authored from census B rows 2-36 (the screens), corrected: B1 (create) has no investigator yet; B19 is the
# interest naming form; B44 and the navigation are not writers. Each case: (fixture, opener). The opener draws
# the screen (and fills a form) now and returns (callback, args) of the entry point.
SCREENS = {
    # sheet editor (apps/discord_bot/views.py)
    "BioModal.on_submit": ("plain", lambda t, a: t.form(lambda inv: __import__(
        "apps.discord_bot.views", fromlist=["x"]).BioModal(t.ctx(), inv), name_input="Ada B")),
    "CharacteristicsModal.on_submit (STR-APP)": ("plain", lambda t, a: t.form(lambda inv: t.V.CharacteristicsModal(
        t.ctx(), inv, ("STR", "CON", "SIZ", "DEX", "APP")), inputs={"STR": "65"})),
    "CharacteristicsModal.on_submit (INT-Luck)": ("plain", lambda t, a: t.form(lambda inv: t.V.CharacteristicsModal(
        t.ctx(), inv, ("INT", "POW", "EDU", "LUCK")), inputs={"LUCK": "45"})),
    "SkillModal.on_submit": ("plain", lambda t, a: t.form(lambda inv: t.V.SkillModal(t.ctx(), inv),
                                                          skill_input="Spot Hidden", value_input="70")),
    "ResourcesModal.on_submit": ("plain", lambda t, a: t.form(lambda inv: t.V.ResourcesModal(t.ctx(), inv),
                                                              luck_input="45")),
    "EditorView.roll_button": ("plain", lambda t, a: t.editor(a, "roll").roll_button.callback),
    "EditorView.select_button": ("plain", lambda t, a: t.editor(a).select_button.callback),
    "EditorView.finish_button": ("plain", lambda t, a: t.editor(a, "finish").finish_button.callback),
    "EditorView.archive_button": ("plain", lambda t, a: t.editor(a, "archive").archive_button.callback),
    "ConfirmDeleteView.confirm": ("archived", lambda t, a: t.build(lambda: t.V.ConfirmDeleteView(
        t.ctx(), t.get(a))).confirm.callback),
    "ArrangeView._save": ("rolled", lambda t, a: t.arrange(a).save_button.callback),
    # creation steps (apps/discord_bot/creation_views.py)
    "OccupationStepView._on_pick (choose)": ("plain", lambda t, a: (
        t.step(a, "occupation")[1].choose, _occ_id(t.c(), "antiquarian"), False)),
    "OccupationStepView._confirm": ("progress", lambda t, a: t.step(
        a, "occupation", pending=_occ_id(t.c(), "accountant"))[1]._confirm),
    "HomebrewModal.on_submit": ("plain", lambda t, a: t.homebrew(a)),
    "ChoicesStepView.picker_selected_many (a full group saved at once)": ("antiquarian", lambda t, a: (
        lambda v: (v.picker_selected_many, [t.plain_key(v)]))(t.step(a, "choices", group=0)[1])),
    "ChoicesStepView._save": ("antiquarian", lambda t, a: (
        lambda v: t.step(a, "choices", group=0, draft=(t.plain_key(v),))[1]._save)(t.step(a, "choices", group=0)[1])),
    "ChoiceSpecView._save": ("antiquarian", lambda t, a: t.step(
        a, "choices", group=1, draft=("language_foreign__french",),
        named_specs=(("language_foreign__french", "language_foreign", "French"),))[1]._save),
    "ChoiceSpecView.use (SpecNameModal)": ("antiquarian", lambda t, a: t.spec_form(
        t.step(a, "choices", group=1)[1], "French")),
    "InterestSpecView.use (SpecNameModal with points)": ("antiquarian", lambda t, a: t.spec_form(
        t.step(a, "allocation", picking=True, naming="survival")[1], "Raft", "10")),
    "AllocationStepView._on_stat (choose_stat)": ("artist", lambda t, a: (
        lambda v: (v.choose_stat, v.stat_select.options[-1].value))(t.step(a, "allocation")[1])),
    "PointsModal.on_submit": ("antiquarian", lambda t, a: t.points_form(t.step(a, "allocation")[1])),
    "SkillEditModal.on_submit": ("antiquarian", lambda t, a: t.edit_form(t.step(a, "allocation")[1])),
    "InterestPointsModal.on_submit": ("antiquarian", lambda t, a: t.interest_form(
        t.step(a, "allocation", picking=True)[1], "listen")),
    "InterestScreenView._remove (confirmation)": ("interest", lambda t, a: t.step(
        a, "allocation", screen="interest", selected="listen", confirm_remove=True)[1]._remove),
    "ReviewStepView._on_reconcile (apply_reconcile)": ("manual", lambda t, a: (
        t.step(a, "review")[1].apply_reconcile, "discard:appraise")),
    "ReviewStepView._finish": ("finishable", lambda t, a: t.step(a, "review", confirm=True)[1]._finish),
    # Pulp steps and panels (apps/discord_bot/pulp_creation_views.py)
    "ArchetypeStepView take (core button)": ("pulp_bare", lambda t, a: (
        t.step(a, "archetype", preview="adventurer")[1].take, "adventurer", "DEX")),
    "ArchetypeStepView._reroll": ("pulp", lambda t, a: t.step(a, "archetype", reroll=("DEX",))[1]._reroll),
    "ArchetypeStepView._keep": ("pulp", lambda t, a: t.step(a, "archetype", reroll=("DEX",))[1]._keep),
    "ArchetypeStepView._roll": ("pulp_unrolled", lambda t, a: t.step(a, "archetype")[1]._roll),
    "TalentsStepView table select (save_table)": ("pulp", lambda t, a: (
        lambda v: (v.save_table, *t.first_talent(v)))(t.step(a, "talents")[1])),
    "TalentsStepView._random": ("pulp", lambda t, a: t.step(a, "talents")[1]._random),
    "ArchetypePointsModal.on_submit": ("pulp_occupation", lambda t, a: t.arch_form(
        t.step(a, "allocation", screen="archetype")[1])),
    "PulpOptionsView._on_talents (set_talents)": ("pulp", lambda t, a: (t.options(a).set_talents, "3")),
    "PulpOptionsView._toggle_low": ("pulp", lambda t, a: t.options(a)._toggle_low),
    "RulesetView._confirm": ("plain", lambda t, a: t.ruleset(a)._confirm),
}

# Slash commands typed fresh carry no revision and always proceed (census B37-B43, B49, B50); play (B45-B48,
# B52) and the Keeper's campaign screens (B53-B64) write the campaign's values or carry their own checks.
COMMANDS = ["/character select", "/character unselect", "/character skill", "/character archive",
            "/character restore", "/character occupation", "/character allocate", "/pulp talent_add",
            "/pulp talent_remove"]


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ScreenTests(spec_tests.ScreenTests):
    """Runs only the tests defined here, not the base class's own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot import views
        from apps.discord_bot.characters_cog import CharacterCog
        self.V = views
        self.conns = []
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))

    # --- helpers ---
    def c(self):
        from cocbot.db.connection import connect
        conn = connect(self.db)
        self.conns.append(conn)
        return conn

    def tearDown(self):
        for conn in self.conns:                   # before the base removes the database file
            conn.close()
        super().tearDown()

    def svc(self):
        return InvestigatorService(self.c())

    def get(self, a):
        return self.svc().get(OWNER, a)

    def rev(self, a):
        return rev(self.c(), a)

    def dump(self):
        return dump(self.c())

    def editor(self, a, confirm=None):
        return self.build(lambda: self.V.EditorView(self.ctx(), self.get(a), confirm=confirm))

    def form(self, make, inputs=None, **fields):
        """A form opened now (prefilled from the investigator as its button reads it); returns its submit."""
        a = self.current
        modal = self.build(lambda: make(self.get(a)))
        for name, value in fields.items():
            set_input(getattr(modal, name), value)
        for key, value in (inputs or {}).items():
            set_input(modal.inputs[key], value)
        return modal.on_submit

    def arrange(self, a):
        from apps.discord_bot.arrange_views import render_arrange
        chars = dict(self.get(a).characteristics)
        chars["STR"], chars["CON"] = chars["CON"], chars["STR"]
        return self.build(lambda: render_arrange(self.ctx(), a, chars))[1]

    def homebrew(self, a):
        from apps.discord_bot.creation_views import HomebrewModal
        view = self.step(a, "occupation")[1]
        modal = self.build(lambda: HomebrewModal(view))
        set_input(modal.name_input, "Glassblower")
        set_input(modal.credit_input, "10-40")
        set_input(modal.formula_input, "EDU*4")
        return modal.on_submit

    def plain_key(self, view):
        return next(k for k in view.picker.keys if not k.startswith(("language", "lore", "pilot", "survival")))

    def spec_form(self, view, name, points=None):
        from apps.discord_bot.creation_views import SpecNameModal
        modal = self.build(lambda: SpecNameModal(view))
        set_input(modal.name_input, name)
        if points is not None:
            set_input(modal.points_input, points)
        return modal.on_submit

    def points_form(self, view):
        from apps.discord_bot.creation_views import PointsModal
        modal = self.build(lambda: PointsModal(view, "interest"))
        set_input(next(iter(modal.inputs.values()))[0], "5")
        return modal.on_submit

    def edit_form(self, view):
        from apps.discord_bot.creation_views import SkillEditModal
        key = view.edit_select.options[0].value
        modal = self.build(lambda: SkillEditModal(view, key, key in view.occupation_keys))
        set_input(modal.int_input, "5")
        return modal.on_submit

    def interest_form(self, view, key):
        from apps.discord_bot.creation_views import InterestPointsModal
        modal = self.build(lambda: InterestPointsModal(view, key))
        set_input(modal.points_input, "5")
        return modal.on_submit

    def arch_form(self, view):
        from apps.discord_bot.pulp_creation_views import ArchetypePointsModal
        modal = self.build(lambda: ArchetypePointsModal(view))
        set_input(next(iter(modal.inputs.values()))[0], "5")
        return modal.on_submit

    def first_talent(self, view):
        table, sel = next(iter(view.table_selects.items()))
        return table, [sel.options[0].value]

    def options(self, a):
        from apps.discord_bot.pulp_creation_views import render_options
        return self.build(lambda: render_options(self.ctx(), a))[1]

    def ruleset(self, a):
        from apps.discord_bot.pulp_creation_views import render_ruleset
        return self.build(lambda: render_ruleset(self.ctx(), a))[1]

    def fixture(self, kind):
        from cocbot.pulp.service import PulpService
        conn = self.c()
        inv, occ, pulp = InvestigatorService(conn), CreationService(conn), PulpService(conn)
        if kind == "plain":
            return self.hero(occupation=None)
        if kind == "archived":
            a = self.hero(occupation=None)
            inv.archive(OWNER, a)
            return a
        if kind == "rolled":
            a = inv.create(OWNER, "Ada", "coc7e").id
            inv.roll_characteristics(OWNER, a)
            return a
        if kind in ("antiquarian", "artist"):
            return self.hero(occupation=kind)
        if kind == "progress":
            a = self.hero(occupation="antiquarian")
            occ.set_slot_picks(OWNER, a, 1, ["acting"])
            return a
        if kind == "interest":
            a = self.hero(occupation="antiquarian")
            occ.allocate_batch(OWNER, a, {"listen": (None, 10)})
            return a
        if kind == "manual":
            a = self.hero(occupation="antiquarian")
            conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                         "VALUES (?, 'appraise', '', 40, 'manual')", (a,))
            conn.commit()
            return a
        if kind == "finishable":
            from apps.discord_bot.creation_views import choice_slots
            from cocbot import specializations as specs
            from cocbot.occupations.rules import choice_count
            a = self.hero(occupation="accountant")
            o = occ.occupation_of(inv.get(OWNER, a))
            for i in choice_slots(o):
                opts = [k for k in occ.pick_options(inv.get(OWNER, a), i, 0) if not specs.is_family(k)]
                occ.set_slot_picks(OWNER, a, i, opts[:choice_count(o.slots[i])])
            occ.allocate(OWNER, a, "credit_rating", occupation_points=40)
            return a
        if kind == "pulp_bare":
            return self.hero("pulp", occupation=None)
        if kind == "pulp":
            return self.hero("pulp", occupation=None, archetype="adventurer")
        if kind == "pulp_unrolled":
            a = inv.create(OWNER, "Ada", "pulp").id
            pulp.set_archetype(OWNER, a, "adventurer", "DEX")
            return a
        if kind == "pulp_occupation":
            return self.hero("pulp", occupation=PULP_OCC, archetype="adventurer")
        raise KeyError(kind)

    def elsewhere(self, a):
        """Another panel or command writes the investigator after the screen was drawn."""
        svc = self.svc()
        if svc.get(OWNER, a).is_archived:
            svc.restore(OWNER, a)
            svc.archive(OWNER, a)
        else:
            svc.update_bio(OWNER, a, notes="written from another panel")

    def retire(self, a):
        svc = self.svc()
        try:
            if not svc.get(OWNER, a).is_archived:
                svc.archive(OWNER, a)
        except NotFound:
            pass

    def open(self, name, a):
        self.current = a
        got = SCREENS[name][1](self, a)
        return (got[0], got[1:]) if isinstance(got, tuple) else (got, ())

    def use(self, callback, args):
        it = fake_interaction(OWNER)
        self.arun(as_discord(callback, it, *args))
        return it.response.calls[0]

    # --- the tests ---
    def test_every_screen_entry_point_refuses_when_the_investigator_changed_elsewhere(self):
        for name, (kind, _) in SCREENS.items():
            with self.subTest(entry=name):
                a = self.fixture(kind)
                try:
                    callback, args = self.open(name, a)                 # drawn now
                    self.elsewhere(a)
                    before, now = self.dump(), self.rev(a)
                    kind_, _, kw = self.use(callback, args)
                    self.assertEqual(self.dump(), before)                  # nothing written, anywhere
                    self.assertEqual(kind_, "edit_message")
                    self.assertEqual(kw["content"], STALE_EN)
                    self.assertIsNotNone(kw["view"])                       # the current screen, drawn again
                    self.assertEqual(kw["view"].rev, now)                  # carrying the new revision
                finally:
                    self.retire(a)

    def test_every_screen_entry_point_saves_when_nothing_changed(self):
        for name, (kind, _) in SCREENS.items():
            with self.subTest(entry=name):
                a = self.fixture(kind)
                try:
                    callback, args = self.open(name, a)
                    before = self.rev(a)
                    kind_, args_, kw = self.use(callback, args)
                    text = (args_[0] if args_ and isinstance(args_[0], str) else "") + str(kw.get("content") or "")
                    self.assertNotIn("out of date", text)
                    after = self.rev(a)
                    if name == "ConfirmDeleteView.confirm":
                        self.assertIsNone(after)
                    else:
                        self.assertEqual(after, before + 1, text)          # one write, one transaction
                finally:
                    self.retire(a)

    def test_every_writing_call_in_a_screen_sends_the_revision(self):
        """Every call from apps/discord_bot to a writer of WRITERS passes expect_rev, except the commands typed
        fresh and play (COMMANDS, the Pulp prompts and the Luck buttons), which pass none."""
        writers = {q.split(".")[-1] for _, q in WRITERS}
        fresh = {("characters_cog.py", n) for n in ("select", "unselect", "skill", "archive", "restore",
                                                     "occupation", "allocate", "create")}
        fresh |= {("pulp_cog.py", n) for n in ("heal", "recover", "talent_add", "talent_remove")}
        fresh = {("characters_cog.py", f"CharacterCog.{n}") for n in (
            "select", "unselect", "skill", "archive", "restore", "occupation", "allocate", "create")}
        fresh |= {("pulp_cog.py", f"PulpCog.{n}") for n in ("heal", "recover", "talent_add", "talent_remove")}
        fresh |= {("pulp_views.py", "start_spend"), ("roll_views.py", "LuckConfirmView._spend")}      # play
        fresh |= {("views.py", "BioModal.apply", "select")}  # the create path's first selection (no revision yet)
        missing, extra = [], []
        apps = os.path.join(ROOT, "apps", "discord_bot")
        for f in sorted(os.listdir(apps)):
            if not f.endswith(".py"):
                continue
            for qual, fn in _functions(os.path.join(apps, f), f):
                for call in ast.walk(fn):
                    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                            and call.func.attr in writers):
                        continue
                    passes = any(k.arg == "expect_rev" for k in call.keywords)
                    where = (f, qual, call.lineno)
                    if (f, qual) in fresh or (f, qual, call.func.attr) in fresh:
                        if passes:
                            extra.append(where)
                    elif not passes:
                        missing.append(where)
        self.assertEqual(missing, [], "a screen's write without the revision it was drawn from")
        self.assertEqual(extra, [], "a command typed fresh, or play, sending a revision")

    def test_commands_typed_fresh_proceed_after_a_change_elsewhere(self):
        a = self.hero(occupation=None)
        svc = self.svc()
        svc.finalize(OWNER, a)
        for name, run in (
                ("/character select", lambda it: self.cog.select.callback(self.cog, it, str(a))),
                ("/character skill", lambda it: self.cog.skill.callback(self.cog, it, "Spot Hidden", 60, str(a))),
                ("/character unselect", lambda it: self.cog.unselect.callback(self.cog, it)),
                ("/character archive", lambda it: self.cog.archive.callback(self.cog, it, str(a))),
                ("/character restore", lambda it: self.cog.restore.callback(self.cog, it, str(a)))):
            with self.subTest(command=name):
                self.elsewhere(a)
                before = self.rev(a)
                it = fake_interaction(OWNER)
                self.arun(run(it))
                self.assertEqual(self.rev(a), before + 1, it.response.calls)

    # --- the four reproductions -------------------------------------------------------------------------
    def interest_named(self, a, family, text, points, lang="en"):
        _, view = self.step(a, "allocation", lang=lang, picking=True, query=family.split("_")[0])
        _, _, kw = self.click(view.picker_selected, family)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, text)
        set_input(modal.points_input, points)
        return self.click(modal.on_submit)[2]

    def modal_submit(self, opener, value):
        _, (modal,), _ = self.click(opener)
        set_input(modal.points_input, value)
        return self.click(modal.on_submit)[2]

    def test_finish_confirmation_after_a_ruleset_switch_elsewhere_finishes_nothing(self):
        """audit-g-b-gpt.md, the major finding: Review's finish confirmation in one panel, a ruleset switch and new
        characteristics in another; the confirmation used to finish an unchecked sheet that could not be reopened."""
        from apps.discord_bot.pulp_creation_views import render_ruleset
        a = self.fixture("finishable")
        _, review = self.step(a, "review")
        _, _, kw = self.click(review._finish)
        confirm = kw["view"]
        self.assertIn("lose", confirm.finish_btn.label)
        panel_b = self.build(lambda: render_ruleset(self.ctx(), a))[1]
        self.click(panel_b._confirm)                                       # switched in panel B
        self.svc().set_characteristics(OWNER, a, dict(spec_tests.FULL, DEX=80))
        kind, _, kw = self.click(confirm._finish)
        self.assertEqual(kw["content"], STALE_EN)
        inv = self.get(a)
        self.assertEqual((inv.status, inv.creation_validated), ("draft", False))
        self.step(a)                                                       # the creation steps still open

    def test_stale_characteristics_form_after_a_luck_spend_writes_nothing_back(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.mechanics import dice
        from tests.helpers import SeqRandom
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        self.current = a
        submit = self.form(lambda inv: self.V.CharacteristicsModal(self.ctx(), inv, ("INT", "POW", "EDU", "LUCK")))
        dice.set_rng(SeqRandom([0, 3]))                     # 30 against Spot Hidden 25
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        conn = self.c()
        plan = plan_check(conn, OWNER, spec_tests.GUILD, 5999, "Spot Hidden")
        roll = RollService(conn).roll_check(plan, OWNER, guild_id=spec_tests.GUILD, channel_id=5999)
        RollService(conn).spend_luck(OWNER, roll.id, "regular")             # Luck 50 -> 45 from a /check
        self.assertEqual(self.get(a).luck, 45)
        kind, _, kw = self.use(submit, ())                                  # the form still says 50
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.get(a).luck, 45)

    def test_stale_interest_removal_removes_nothing(self):
        a = self.hero()
        self.interest_named(a, "survival", "Raft", "10")
        _, panel_a = self.step(a, "allocation", screen="interest", selected="survival__raft")
        _, panel_b = self.step(a, "allocation", screen="interest", selected="survival__raft")
        confirm_a = self.click(panel_a._remove)[2]["view"]
        self.modal_submit(panel_b._edit, "33")
        _, _, kw = self.click(confirm_a._remove)
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 33))
        self.assertEqual(kw["view"].remove_button.label, "Confirm remove")   # the confirmation, as it is now
        self.assertIn("Remove all 33 interest points", "\n".join(f.value for f in kw["embed"].fields))

    def test_stale_save_choices_saves_nothing(self):
        a = self.hero(occupation="antiquarian")
        _, first = self.step(a, "choices", group=0)
        k1, k2 = [k for k in first.picker.keys if k != self.plain_key(first)][:1] + [self.plain_key(first)]
        _, panel_a = self.step(a, "choices", group=0, draft=(k1,))
        _, panel_b = self.step(a, "choices", group=0, draft=(k2,))
        self.click(panel_b._save)
        _, _, kw = self.click(panel_a._save)
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.picks(a)[(1, 0)], k2)

    # --- R5 -----------------------------------------------------------------------------------------
    def test_edit_again_after_add_skill_and_back_keeps_the_name(self):
        """audit-g-b-gpt.md minor 1: Survival (Raft) with zero points, Add skill, Back, Edit again, 12."""
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "0")
        _, _, kw = self.click(kw["view"]._add)
        _, _, kw = self.click(kw["view"]._back)
        again = kw["view"].previous_button
        self.assertIn("Survival (Raft)", again.label)
        _, (modal,), _ = self.click(again.callback)
        self.assertIn("Survival (Raft)", modal.title)
        set_input(modal.points_input, "12")
        kw = self.click(modal.on_submit)[2]
        self.assertNotIn("Unknown skill", kw["content"])
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 12))

    def test_a_form_whose_definition_was_removed_elsewhere_is_out_of_date(self):
        from apps.discord_bot.creation_views import SkillEditModal
        a = self.hero()
        self.interest_named(a, "lore", "Dream", "10")
        _, overview = self.step(a, "allocation")
        modal = self.build(lambda: SkillEditModal(overview, "lore__dream", False))
        set_input(modal.int_input, "15")
        with self.conn() as conn:                                          # its last allocation goes elsewhere
            CreationService(conn).allocate_batch(OWNER, a, {"lore__dream": (None, 0)})
        before = self.dump()
        kind, _, kw = self.use(modal.on_submit, ())
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)

    def test_back_from_naming_abandons_the_whole_tick(self):
        """audit-g-b-gpt.md minor 2: Doctor, the two-skill group, tick Language and Lore, name Arabic, Back."""
        from apps.discord_bot.creation_views import ChoicesStepView
        a = self.hero(occupation="doctor")
        _, view = self.step(a, "choices", group=1, category="knowledge")
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        _, _, kw = self.click(kw["view"]._back)
        back = kw["view"]
        self.assertIsInstance(back, ChoicesStepView)
        self.assertEqual(back.draft, ())                                   # nothing from that tick
        self.assertTrue(back.save_button.disabled)                         # and no Save for half of it
        self.assertNotIn("Arabic", kw["embed"].description)
        self.assertEqual({k for (s, _), k in self.picks(a).items() if s == 6}, set())

    def test_skill_refusals_name_the_skill_in_the_viewers_language(self):
        """audit-g-b-gpt.md minor 3: `/character skill` and the sheet's Skill form, typed in the other language."""
        from cocbot.preferences import set_language
        a = self.hero()
        with self.conn() as conn:
            CreationService(conn).allocate_batch(OWNER, a, {"language_foreign__french": (None, 5)},
                                                 pending=[("language_foreign__french", "language_foreign", "french")])
        self.current = a
        for lang, typed, name, other in (("en", "外语 (french)", "Language (french)", "外语"),
                                         ("zh", "Language (french)", "外语 (french)", "Language")):
            with self.subTest(lang=lang):
                with self.conn() as conn:
                    set_language(conn, OWNER, lang)
                it = fake_interaction(OWNER)
                it.locale = None
                self.arun(self.cog.skill.callback(self.cog, it, typed, 45, str(a)))
                text = it.response.calls[0][1][0]
                self.assertIn(name, text)
                self.assertNotIn(other, text)
                submit = self.form(lambda inv: self.V.SkillModal(self.ctx(lang), inv), skill_input=typed,
                                   value_input="45")
                kind, args_, kw = self.use(submit, ())
                self.assertIn(name, args_[0])
                self.assertNotIn(other, args_[0])

    def test_skill_receipt_names_a_removed_specialization_as_stored(self):
        """audit-g-a-opus.md: a blank value removing a specialization's last value; the receipt names it."""
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "Language (French)", 40, str(a)))
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "language (FRENCH)", None, str(a)))
        text = it.response.calls[0][1][0]
        self.assertIn("Language (French)", text)
        with self.conn() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'language_foreign__french'").fetchone())

    # --- R6 -----------------------------------------------------------------------------------------
    def test_homebrew_form_asks_before_clearing_picks(self):
        from apps.discord_bot.creation_views import OccupationStepView
        a = self.fixture("progress")
        before = self.get(a).occupation_id
        submit = self.homebrew(a)
        _, _, kw = self.use(submit, ())
        view = kw["view"]
        self.assertIsInstance(view, OccupationStepView)
        self.assertIsNotNone(view.pending)                                 # the ordinary confirmation
        self.assertIn("Glassblower", "\n".join(f.value for f in kw["embed"].fields))
        self.assertEqual(self.get(a).occupation_id, before)
        self.assertEqual(self.picks(a)[(1, 0)], "acting")
        self.click(view._confirm)
        self.assertEqual(self.get(a).occupation_id, view.pending)
        self.assertEqual(self.picks(a), {})

    def test_homebrew_form_without_progress_sets_at_once(self):
        a = self.hero(occupation="antiquarian")
        _, _, kw = self.use(self.homebrew(a), ())
        self.assertIn("Glassblower", kw["content"])
        self.assertEqual(self.get(a).occupation, "Glassblower")


# The base class's own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(ScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
