"""Lane R: out-of-date screens. One revision number per investigator (docs/PULP.md "Out-of-date screens").

Every write to one investigator's own rows adds one to ``investigators.rev`` through one function
(cocbot.characters.service.touch), as the first write of its transaction; a screen sends the number it was
drawn from (``expect_rev``) and nothing is written when the number has moved on.

The lists below are authored, not read from the code: WRITERS from the census of writers (section A, and
the play-time writers of section D that change the investigator's own rows), HELPERS (functions that
write inside a writer's transaction and are never called on their own from outside a writer) and EXEMPT
(writers that do not touch: a new row, a campaign's own values, the migration-time import). The census was
corrected where it was wrong (see the comments).

The runtime guard (X6, Z4) records every write to an investigator's own tables while the recorded tests run, and
RecorderCoverageTests, last in this module, fails when an entry of WRITERS or HELPERS was on the stack of no
recorded write (an entry nothing exercises). Two limits remain, by decision (docs/PULP.md section 7): a writer
that no recorded test runs is not seen at all; and the recorder checks that a revision update came earlier in
the same transaction, not that it was for the investigator being written (nor that it changed a row).
"""
import ast
import os
import re
import sqlite3
import sys
import types
import unittest
from unittest import mock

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
    # talent stage 2: a part declared with /check that costs Luck pays it from the sheet (personal Luck only)
    ("cocbot.pulp.roll_talents", "RollTalentService.check"),
    # X7: starting or stopping to play changes the sheet (campaign values, its buttons): D10, D11 and the
    # Keeper's halves of them (approving a request, removing a player)
    ("cocbot.campaigns.service", "CampaignService.join"),                         # D10
    ("cocbot.campaigns.service", "CampaignService.approve"),
    ("cocbot.campaigns.service", "CampaignService.leave"),                        # D11
    ("cocbot.campaigns.service", "CampaignService.remove_player"),
    # lane Ha: the campaign a draft is made for (its Campaign screen)
    ("cocbot.campaigns.service", "CampaignService.set_creation_campaign"),
]
# Write inside a writer's transaction (or are the deciding function itself); never a transaction of their own
# that a screen reaches without a writer above. The census lists A1, A2, A23-A25, A30, A36, A42, A43 as these.
HELPERS = [
    ("cocbot.characters.service", "touch"),                                       # the one function that decides
    ("cocbot.characters.service", "InvestigatorService.writing"),                 # every writer's first statement (X2)
    ("cocbot.characters.service", "InvestigatorService._write"),                  # A1 (A2 folded into it)
    ("cocbot.characters.service", "InvestigatorService._reroll_core"),
    ("cocbot.characters.service", "InvestigatorService._set_resources"),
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
    ("cocbot.pulp.roll_talents", "RollTalentService._pay"),     # the declared part's Luck, through PulpService._apply
    ("cocbot.campaigns.service", "CampaignService._leave"),                       # D11 and the Keeper's removal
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
# Z4: each with the reason it may write before a revision update (EXEMPT is inherited down the stack: see above)
EXEMPT = [
    # A3: it makes the row, whose revision starts at 0; no screen can hold a revision of it yet
    ("cocbot.characters.service", "InvestigatorService.create"),
    # D6: the Keeper's recovery for a whole campaign: campaign Luck through _apply, which touches only a personal sheet
    ("cocbot.pulp.service", "PulpService.recover_luck_campaign"),
    # A44: migration time: it makes rows before any screen or revision exists
    ("cocbot.db.legacy_import", "import_legacy_characters"),
    # writes campaign rows of its own; for a waiting request it calls approve, a listed writer that touches first
    ("cocbot.campaigns.service", "CampaignService.invite"),
]

# The tables that belong to one investigator (census A); campaign_* rows are the campaign's.
OWNED = ("investigators", "investigator_skills", "investigator_skill_points", "investigator_occupation_picks",
         "investigator_talents", "active_investigators")


class _Image:
    """Lane Q2: a database as it stood, kept as its bytes (``Connection.serialize``) and compared by its dump.

    A dump is read from those bytes, so two equal byte strings have the same dump: equality is answered by the
    bytes when they are equal, and otherwise by the two dumps, made then and compared exactly as before. The
    verdict is the dump's in every case; only the dumps of a database that did not change are skipped. Its repr
    is the dump, so a failure shows what it showed before."""

    def __init__(self, data):
        self.data = data

    def dump(self):
        conn = sqlite3.connect(":memory:")
        try:
            conn.deserialize(self.data)
            return list(conn.iterdump())
        finally:
            conn.close()

    def __eq__(self, other):
        if not isinstance(other, _Image):
            return NotImplemented
        return self.data == other.data or self.dump() == other.dump()

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = None

    def __repr__(self):
        return repr(self.dump())


def dump(conn):
    """The database as this connection reads it (what ``list(conn.iterdump())`` read), as an _Image (lane Q2)."""
    return _Image(conn.serialize())


def live_dump(conn):
    """The database statement by statement as THIS connection reads it now. Unlike dump(), it also shows what only
    the connection holds and that changes what its queries return (a temporary table that shadows a real one: the
    database's bytes stay the same). For a comparison made on the connection the code under test writes through."""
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

    def member(self, joined=True, invited=True):
        """A finished hero and a campaign: joined (invited, then joined), or with a request waiting."""
        from cocbot.campaigns.service import CampaignService
        i = self.draft()
        self.inv.finalize(ALICE, i)
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Night", channel_id=5001, guild_id=GUILD).id
        self.camps.set_rules("100", self.cid, ruleset="coc7e")
        if invited:
            self.camps.invite("100", self.cid, ALICE)
        if joined or not invited:
            self.camps.join(ALICE, self.cid, i)
        return i

    def creation_draft(self):
        """lane Ha: a draft and a campaign linked in this server that it may be made for."""
        from cocbot.campaigns.service import CampaignService
        i = self.draft()
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Night", channel_id=5001, guild_id=GUILD).id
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
                               lambda t, i, e: t.pulp.add_talent(ALICE, i, "keen_vision", "pulp", "award",
                                                                   expect_rev=e)),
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
    "RollTalentService.check": (lambda t: t.finished_pulp(talents=["master_of_disguise"]),
                                lambda t, i, e: _declare(t, "disguise", "master_of_disguise:die:bonus_die", e)),
    "CampaignService.join": (lambda t: t.member(joined=False),
                             lambda t, i, e: t.camps.join(ALICE, t.cid, i, expect_rev=e)),
    "CampaignService.approve": (lambda t: t.member(joined=False, invited=False),
                                lambda t, i, e: t.camps.approve("100", t.cid, ALICE, expect_rev=e)),
    "CampaignService.leave": (lambda t: t.member(), lambda t, i, e: t.camps.leave(ALICE, t.cid, expect_rev=e)),
    "CampaignService.remove_player": (lambda t: t.member(),
                                      lambda t, i, e: t.camps.remove_player("100", t.cid, ALICE, expect_rev=e)),
    "CampaignService.set_creation_campaign": (lambda t: t.creation_draft(), lambda t, i, e: t.camps.set_creation_campaign(
        ALICE, i, t.cid, guild_id=GUILD, expect_rev=e)),
}


def _spend(t, fixture, e):
    _, roll_id = fixture
    return t.rolls.spend_luck(ALICE, roll_id, "regular", expect_rev=e)


def _declare(t, subject, part, e=None, channel=LOUNGE):
    """/check with a talent part declared, as the command makes it (play passes no revision; the driver does)."""
    from cocbot.campaigns.checks import plan_check
    from cocbot.mechanics import dice
    from cocbot.pulp.roll_talents import RollTalentService
    dice.set_rng(__import__("random").Random(1))         # any dice (a fixture before may have queued its own)
    t.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
    plan = plan_check(t.conn, ALICE, GUILD, channel, subject)
    return RollTalentService(t.conn).check(plan, ALICE, guild_id=GUILD, channel_id=channel, declare=part,
                                           expect_rev=e)


# --- the guard (X6): writes seen by SQLite itself while the writer and screen tests run ---------------------
#
# Every connection the code opens while a test of WriterTests or ScreenTests runs gets an authorizer (and no
# statement cache, so every statement is prepared, and so seen, each time it runs). Each write to a table of
# OWNED is recorded with the functions of cocbot/ and apps/ on the stack at that moment, innermost first. At the
# end of the test (Recorded) the guard asserts: the function making the write is in the authored lists; a
# function of HELPERS is reached only through a listed writer; and every write came after the revision update
# (touch) in its transaction, except in EXEMPT functions and inside a trigger. A test that calls a helper
# straight (only HELPERS on the stack) exercises that helper, not a path of the bot, and is not judged.

_CODE = tuple(os.path.join(ROOT, d) + os.sep for d in ("cocbot", "apps"))
_SCHEMA = ("cocbot.db.bootstrap", "cocbot.db.migrate")       # a database being made, not an investigator written
_WRITE_ACTIONS = {sqlite3.SQLITE_INSERT: "INSERT", sqlite3.SQLITE_DELETE: "DELETE", sqlite3.SQLITE_UPDATE: "UPDATE"}


def _module(path):
    return os.path.relpath(path, ROOT)[:-3].replace(os.sep, ".")


_CODE_MODULE = {}       # lane Q2: a code object's file name -> its module under _CODE (None: not ours), worked out once


def _code_module(filename):
    """The module chain() records for frames of this file, or None: the same test as chain() made for each frame
    (abspath, then under _CODE), a function of the file name only, so it is kept."""
    if filename not in _CODE_MODULE:
        path = os.path.abspath(filename)
        _CODE_MODULE[filename] = _module(path) if path.startswith(_CODE) else None
    return _CODE_MODULE[filename]


class WriteRecorder:
    def __init__(self):
        self.writes = []          # (statement, table, chain, after_touch, is_touch, trigger)

    @staticmethod
    def chain():
        out, f = [], sys._getframe(2)
        while f is not None:
            module = _code_module(f.f_code.co_filename)
            if module is not None:
                out.append((module, f.f_code.co_qualname))
            f = f.f_back
        return out

    def authorizer(self):
        state = {"touched": False}

        def seen(action, arg1, arg2, _db, trigger):
            if action == sqlite3.SQLITE_TRANSACTION and arg1 in ("COMMIT", "ROLLBACK", "END"):
                state["touched"] = False
            elif action in _WRITE_ACTIONS and (arg1 or "").lower() in OWNED:
                table = arg1.lower()
                is_touch = action == sqlite3.SQLITE_UPDATE and table == "investigators" and arg2 == "rev"
                chain = self.chain()
                if chain and not any(m in _SCHEMA for m, _ in chain):
                    self.writes.append((_WRITE_ACTIONS[action], table, chain, state["touched"], is_touch, trigger))
                if is_touch:
                    state["touched"] = True
            return sqlite3.SQLITE_OK
        return seen

    def install(self, test):
        from cocbot.db import connection
        real, recorder = sqlite3.connect, self

        def connect(*args, **kwargs):
            kwargs["cached_statements"] = 0
            conn = real(*args, **kwargs)
            conn.set_authorizer(recorder.authorizer())
            return conn
        patch = mock.patch.object(connection, "sqlite3", types.SimpleNamespace(connect=connect, Row=sqlite3.Row))
        patch.start()
        test.addCleanup(patch.stop)

    def problems(self):
        """Every write that breaks one of the guard's rules, as text."""
        listed, writers, helpers, exempt = (set(WRITERS) | set(HELPERS) | set(EXEMPT), set(WRITERS) | set(EXEMPT),
                                            set(HELPERS), set(EXEMPT))
        out = set()
        for statement, table, chain, after_touch, is_touch, trigger in self.writes:
            inner = chain[0]
            if all(f in helpers for f in chain):
                continue                                          # a test calling a helper straight
            if inner not in listed:
                out.add(f"{statement} {table} by {inner[0]}:{inner[1]}, which is in none of the lists")
            elif inner in helpers and not any(f in writers for f in chain):
                out.add(f"{statement} {table} by the helper {inner[1]} reached without a listed writer: "
                        + " <- ".join(q for _, q in chain))
            if not (after_touch or is_touch or trigger or any(f in exempt for f in chain)):
                out.add(f"{statement} {table} by {inner[1]} before the revision update in its transaction: "
                        + " <- ".join(q for _, q in chain))
        return sorted(out)


_SEEN = set()          # (module, function) seen on the stack of a recorded write, over the recorded tests run (Z4)
_RAN = set()           # the ids of the recorded tests run


class Recorded:
    """WriterTests and ScreenTests run under the recorder; each test ends by checking what it saw."""

    def setUp(self):
        self.recorder = WriteRecorder()
        self.recorder.install(self)
        self.addCleanup(self.check_writes)
        super().setUp()

    def check_writes(self):
        for write in self.recorder.writes:                    # Z4: every function on a recorded write's stack
            _SEEN.update(write[2])
        _RAN.add(self.id())
        problems = self.recorder.problems()
        self.assertEqual(problems, [], "writes the guard refuses (X6)")


class WriterTests(Recorded, Fixtures, unittest.TestCase):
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
                before = live_dump(self.conn)                    # the writer's own connection: see live_dump
                with self.assertRaises(StaleScreen) as cm:
                    call(shown)
                self.assertEqual((cm.exception.expected, cm.exception.current), (shown, shown + 1))
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(live_dump(self.conn), before)

    def test_the_writers_comparison_sees_what_only_this_connection_holds(self):
        """A temporary table that shadows a catalogue table changes what this connection reads and leaves the
        database's bytes alone: the live dump differs, the byte image does not, which is why the test above
        compares live dumps (found by the review of lane Q2: a refused writer that planted one went unseen)."""
        inv_id, _ = self.setup_and_call(WRITERS[0][1])
        live, image = live_dump(self.conn), dump(self.conn)
        self.conn.execute("CREATE TEMP TABLE occupations AS SELECT * FROM main.occupations WHERE 0")
        self.conn.commit()
        self.assertNotEqual(live_dump(self.conn), live)
        self.assertEqual(dump(self.conn), image)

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


class DeclaredTalentRevisionTests(Recorded, Fixtures, unittest.TestCase):
    """Talent stage 2: a part declared with /check that pays Luck from the personal sheet moves the revision by one;
    one that pays campaign Luck, or pays nothing, or an automatic die, moves none (roll and roll_talents rows are
    not the investigator's)."""

    def test_personal_luck_moves_the_revision_once(self):
        i = self.finished_pulp(talents=["master_of_disguise"])
        before, luck = rev(self.conn, i), self.inv.get(ALICE, i).luck
        _declare(self, "disguise", "master_of_disguise:die:bonus_die")
        self.assertEqual((rev(self.conn, i), self.inv.get(ALICE, i).luck), (before + 1, luck - 10))

    def test_campaign_luck_moves_no_revision(self):
        from cocbot.campaigns.service import CampaignService
        i = self.finished_pulp(talents=["master_of_disguise"])
        camps = CampaignService(self.conn)
        camp = camps.create("100", "Pulp night", channel_id=5001, guild_id=GUILD)
        camps.set_rules("100", camp.id, ruleset="pulp")
        camps.invite("100", camp.id, ALICE)
        camps.join(ALICE, camp.id, i)
        before, luck = rev(self.conn, i), self.inv.get(ALICE, i).luck
        _declare(self, "disguise", "master_of_disguise:die:bonus_die", channel=5001)
        paid = self.conn.execute("SELECT campaign_id, luck_before - luck_after FROM pulp_events "
                                 "WHERE kind = 'talent_spend'").fetchall()
        self.assertEqual([tuple(r) for r in paid], [(camp.id, 10)])           # control: it did pay, from the campaign
        self.assertEqual((rev(self.conn, i), self.inv.get(ALICE, i).luck), (before, luck))

    def test_a_part_that_pays_nothing_and_an_automatic_die_move_no_revision(self):
        i = self.finished_pulp(talents=["keen_vision"])
        self.pulp.add_talent(ALICE, i, "insane_strength", "insane", "insanity")
        before = rev(self.conn, i)
        _declare(self, "STR", "insane_strength:die:bonus_die")
        _declare(self, "spot_hidden", None)
        rows = self.conn.execute("SELECT talent_key, how FROM roll_talents ORDER BY row_id").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("insane_strength", "declared"), ("keen_vision", "auto")])
        self.assertEqual(rev(self.conn, i), before)


# --- the guard: a new function that writes an investigator's rows must be listed ---------------------------

# --- lane R3 --------------------------------------------------------------------------------------------------------

class R3ServiceTests(Recorded, Fixtures, unittest.TestCase):
    """Z3: a service function's positional parameters keep their order and meaning; a revision goes by keyword.
    Z4: drivers for the listed helpers no other recorded test reaches (the Mythos Knowledge paths)."""

    def pulp_campaign_member(self):
        from cocbot.campaigns.service import CampaignService
        i = self.finished_pulp()
        self.camps = CampaignService(self.conn)
        self.cid = self.camps.create("100", "Masks", channel_id=5001, guild_id=GUILD).id
        self.camps.set_rules("100", self.cid, ruleset="pulp")
        self.camps.invite("100", self.cid, ALICE)
        self.camps.join(ALICE, self.cid, i)
        return i

    def test_z3_gpt_minor_3_add_talent_takes_the_channel_where_it_did(self):
        """audit-ri-b-gpt.md Minor 3: the sixth argument is the channel, as before the merge."""
        import inspect
        i = self.pulp_campaign_member()
        change = self.pulp.add_talent(ALICE, i, "Mythos Knowledge", "pulp", "award", 5001)
        self.assertEqual(change.campaign_name, "Masks")
        self.assertIn("mythos_knowledge", self.inv.get(ALICE, i).talents)
        params = inspect.signature(PulpService.add_talent).parameters
        self.assertEqual(params["expect_rev"].kind, inspect.Parameter.KEYWORD_ONLY)

    def test_z3_a_revision_parameter_never_comes_before_another_positional_one(self):
        """The class: a revision added in front of a parameter that was there shifts every positional caller.
        So expect_rev is a function's last positional parameter, or keyword-only. InvestigatorService.writing
        is the one exception: written with its revision from the start, so no caller had another order."""
        found = []
        for d in ("cocbot", "apps"):
            for dirpath, _, files in os.walk(os.path.join(ROOT, d)):
                for f in files:
                    if not f.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, f)
                    for qual, fn in _functions(path, _module(path)):
                        names = [x.arg for x in fn.args.posonlyargs + fn.args.args]
                        if "expect_rev" in names[:-1] and qual != "InvestigatorService.writing":
                            found.append((_module(path), qual))
        self.assertEqual(found, [])

    def test_z4_mythos_knowledge_at_creation_over_a_hand_entered_base_value(self):
        """PulpService._clear_base_values: a hand-entered Cthulhu Mythos equal to its base goes, so the starting
        value can be written; one revision."""
        i = self.pulp_draft()
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, "
                          "source) VALUES (?, 'cthulhu_mythos', '', 0, 'manual')", (i,))
        self.conn.commit()
        before = rev(self.conn, i)
        self.pulp.set_creation_talents(ALICE, i, ["mythos_knowledge"], allowed=1, expect_rev=before)
        self.assertEqual(rev(self.conn, i), before + 1)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM investigator_skills WHERE investigator_id = ? AND "
                                            "skill_key = 'cthulhu_mythos' AND source = 'manual'", (i,)).fetchone())

    def test_z4_mythos_knowledge_awarded_raises_the_skill(self):
        """PulpService._apply_start: awarded to a finished hero, Cthulhu Mythos rises to its starting value."""
        i = self.finished_pulp()
        before = rev(self.conn, i)
        change = self.pulp.add_talent(ALICE, i, "mythos_knowledge", "pulp", "award", expect_rev=before)
        self.assertEqual(rev(self.conn, i), before + 1)
        self.assertTrue(change.skill_changes)
        with self.assertRaises(StaleScreen):
            self.pulp.remove_talent(ALICE, i, "mythos_knowledge", before)


_WRITE_SQL = re.compile(r"\b(INSERT(\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM)\s+(%s)\b" % "|".join(OWNED), re.I)


def _functions(path, module, source=None):
    """(qualified name, node) of every function in a module, with its class (``source``: the file's text, read)."""
    tree = ast.parse(open(path, encoding="utf-8").read() if source is None else source)
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, node))
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append((f"{node.name}.{sub.name}", sub))
    return out


def _callee_names(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            if any(k.arg == "write" and isinstance(k.value, ast.Constant) and k.value.value is False
                   for k in n.keywords):
                continue                                      # touch's read-only form (check_current)
            f = n.func
            if isinstance(f, ast.Attribute):
                if isinstance(f.value, ast.Name) and f.value.id == "repo":
                    yield "repo." + f.attr
                elif f.attr not in ("update", "join"):        # dict.update and str.join are everywhere: repo.update
                    yield f.attr                              # is above; CampaignService.join is called from apps/
            elif isinstance(f, ast.Name):
                yield f.id


_FACTS = {}     # lane Q2: (module, its source text) -> {function: (writes by SQL in its own text, the names it calls)}


def _facts(path, module):
    """For each function of one file: whether its own text has the SQL of a write, and the names it calls. Both
    are read from the file's text alone, so they are kept by (module, text): a file whose text differs (a planted
    function) is read again."""
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    key = (module, source)
    if key not in _FACTS:
        out = {}
        for qual, node in _functions(path, module, source):
            texts = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            out[qual] = (any(_WRITE_SQL.search(t) for t in texts), frozenset(_callee_names(node)))
        _FACTS[key] = out
    return _FACTS[key]


def scan_service_layer(root=ROOT):
    """Every function of the service layer (cocbot/) that writes an investigator-owned table: by SQL in its
    own text, or by calling such a function (by name; repo_investigators functions as ``repo.<name>``)."""
    funcs = {}
    for dirpath, _, files in os.walk(os.path.join(root, "cocbot")):
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(dirpath, f)
                module = os.path.relpath(path, root)[:-3].replace(os.sep, ".")
                for qual, fact in _facts(path, module).items():
                    funcs[(module, qual)] = fact
    direct = {key for key, (by_sql, _) in funcs.items() if by_sql}

    def call_name(key):
        module, qual = key
        name = qual.split(".")[-1]
        return "repo." + name if module == "cocbot.db.repo_investigators" else name

    writes = set(direct)
    while True:
        names = {call_name(k) for k in writes}
        more = {k for k, (_, called) in funcs.items() if k not in writes and names & called}
        if not more:
            return writes
        writes |= more


class RuntimeGuardTests(Fixtures, unittest.TestCase):
    """The recorder itself: code compiled as if it were in cocbot/ (its file name decides) is judged like the
    service layer's own."""

    def planted(self, source, path, name):
        namespace = {}
        exec(compile(source, os.path.join(ROOT, *path), "exec"), namespace)
        obj = namespace
        for part in name.split("."):
            obj = obj[part] if isinstance(obj, dict) else getattr(obj, part)
        return obj

    def run_recorded(self, fn):
        recorder = WriteRecorder()
        recorder.install(self)
        self.fresh()
        i = self.draft()
        fn(self.conn, i)
        self.assertTrue(recorder.writes)                   # it saw the writes of this test
        return recorder.problems()

    def test_a_write_by_an_unlisted_function_is_refused(self):
        planted = self.planted("def planted(conn, i):\n    conn.execute(\"UPDATE investigators SET notes = 'x' "
                               "WHERE investigator_id = ?\", (i,))\n", ("cocbot", "planted.py"), "planted")
        problems = self.run_recorded(lambda conn, i: (planted(conn, i), conn.commit()))
        self.assertTrue(any("cocbot.planted:planted, which is in none of the lists" in p for p in problems), problems)

    def test_a_listed_writer_writing_before_the_revision_is_refused(self):
        source = ("class InvestigatorService:\n    def update_bio(self, conn, i):\n"
                  "        conn.execute(\"UPDATE investigators SET notes = 'x' WHERE investigator_id = ?\", (i,))\n")
        cls = self.planted(source, ("cocbot", "characters", "service.py"), "InvestigatorService")
        problems = self.run_recorded(lambda conn, i: (cls().update_bio(conn, i), conn.commit()))
        self.assertTrue(any("before the revision update" in p for p in problems), problems)

    def test_a_helper_reached_from_an_unlisted_function_is_refused(self):
        source = ("from cocbot.db import repo_investigators as r2\n"
                  "def planted(conn, i):\n    r2.update(conn, i, {'notes': 'x'})\n")
        planted = self.planted(source, ("apps", "discord_bot", "planted.py"), "planted")
        problems = self.run_recorded(lambda conn, i: (planted(conn, i), conn.commit()))
        self.assertTrue(any("reached without a listed writer" in p for p in problems), problems)

    def test_the_writers_as_they_are_pass(self):
        problems = self.run_recorded(lambda conn, i: InvestigatorService(conn).update_bio(ALICE, i, notes="x"))
        self.assertEqual(problems, [])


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
    "OccupationStepView._confirm (homebrew, X5)": ("progress", lambda t, a: t.step(
        a, "occupation", pending=("homebrew", "Glassblower", "10-40", "EDU*4"))[1]._confirm),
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
    # lane Ha: the Campaign screen of a draft (apps/discord_bot/campaign_choice_views.py), saving on selection
    "CampaignChoiceView choose (campaign select)": ("campaigns", lambda t, a: (
        lambda v: (v.choose, v.campaign_select.options[1].value))(t.campaign_choice(a))),
}

# --- lane R2, X2: an out-of-date screen is told so before anything else -----------------------------------------
# (entry point of SCREENS, or a form opened here; fixture; the change made in panel B; what panel A got before the
# revision was compared first). The first six are audit-r-b-gpt.md's table (Minor 1); with the other fifteen they
# are its twenty-one-case matrix, authored again here: each change makes A's action one the present state refuses.


def _resources_hp(t, a):
    return t.form(lambda inv: t.V.ResourcesModal(t.ctx(), inv), hp_input="12", luck_input="50")


def _pulp(conn):
    from cocbot.pulp.service import PulpService
    return PulpService(conn)


STATE_REFUSALS = [
    ("TalentsStepView table select (save_table)", None, "pulp", "allowance lowered to 0",
     lambda t, a: t.svc().set_talents_allowed(OWNER, a, 0), "At most 0 talents"),
    ("PulpOptionsView._toggle_low", None, "pulp", "switched to standard",
     lambda t, a: t.svc().switch_ruleset(OWNER, a, "coc7e"), "Only Pulp heroes"),
    ("AllocationStepView._on_stat (choose_stat)", None, "artist", "occupation changed to Accountant",
     lambda t, a: CreationService(t.c()).set_occupation(OWNER, a, "accountant", force=True), "lets you choose from"),
    ("ReviewStepView._on_reconcile (apply_reconcile)", None, "manual", "the hand-entered Appraise discarded",
     lambda t, a: CreationService(t.c()).reconcile(OWNER, a, "appraise", "discard"), "no hand-entered value"),
    ("ResourcesModal.on_submit (HP 12)", _resources_hp, "plain", "CON and SIZ lowered (HP 6)",
     lambda t, a: t.svc().set_characteristics(OWNER, a, {"CON": 30, "SIZ": 30}), "between 0 and 6"),
    ("EditorView.archive_button", None, "plain", "archived elsewhere",
     lambda t, a: t.svc().archive(OWNER, a), "archived"),
    ("PulpOptionsView._on_talents (set_talents)", None, "pulp", "finished elsewhere",
     lambda t, a: t.svc().finalize(OWNER, a), "draft"),
    ("RulesetView._confirm", None, "plain", "finished elsewhere",
     lambda t, a: t.svc().finalize(OWNER, a), "draft"),
    ("EditorView.roll_button", None, "plain", "finished elsewhere",
     lambda t, a: t.svc().finalize(OWNER, a), "draft"),
    ("EditorView.finish_button", None, "plain", "archived elsewhere",
     lambda t, a: t.svc().archive(OWNER, a), "archived"),
    ("ArrangeView._save", None, "rolled", "a characteristic typed (rearranging ends)",
     lambda t, a: t.svc().set_characteristics(OWNER, a, {"STR": 50}), "rolled"),
    ("ArchetypeStepView._keep", None, "pulp", "archetype cleared",
     lambda t, a: _pulp(t.c()).clear_archetype(OWNER, a), "archetype"),
    ("ArchetypeStepView._reroll", None, "pulp", "archetype cleared",
     lambda t, a: _pulp(t.c()).clear_archetype(OWNER, a), "archetype"),
    ("ArchetypeStepView take (core button)", None, "pulp_bare", "switched to standard",
     lambda t, a: t.svc().switch_ruleset(OWNER, a, "coc7e"), "Pulp"),
    ("TalentsStepView._random", None, "pulp", "switched to standard",
     lambda t, a: t.svc().switch_ruleset(OWNER, a, "coc7e"), "Pulp"),
    ("ChoicesStepView._save", None, "antiquarian", "occupation changed to Accountant",
     lambda t, a: CreationService(t.c()).set_occupation(OWNER, a, "accountant", force=True), "pick"),
    ("PointsModal.on_submit", None, "antiquarian", "archived elsewhere",
     lambda t, a: t.svc().archive(OWNER, a), "archived"),
    ("SkillEditModal.on_submit", None, "antiquarian", "archived elsewhere",
     lambda t, a: t.svc().archive(OWNER, a), "archived"),
    ("InterestScreenView._remove (confirmation)", None, "interest", "its interest points removed elsewhere",
     lambda t, a: CreationService(t.c()).allocate_batch(OWNER, a, {"listen": (None, 0)}), "changed"),
    ("OccupationStepView._on_pick (choose)", None, "plain", "archived elsewhere",
     lambda t, a: t.svc().archive(OWNER, a), "archived"),
    ("ConfirmDeleteView.confirm", None, "archived", "restored elsewhere",
     lambda t, a: t.svc().restore(OWNER, a), "Archive"),
]


# --- lane R3, Z2: every form whose screen sends a revision compares it before judging what was typed ----------------
# (case, form class, fixture, opener: draws the screen and fills its form with input the form refuses). The first
# seven are audit-ri-b-gpt.md's Minor 2 paths.

def _modal(t, make, value, pick=None):
    modal = t.build(make)
    inputs = getattr(modal, "inputs", None)
    if inputs:
        ti = inputs[pick] if pick else next(iter(inputs.values()))
        set_input(ti[0] if isinstance(ti, tuple) else ti, value)
    return modal


def _arch_naming(t, a, text):
    view = t.step(a, "allocation", screen="archetype")[1]
    _, _, kw = t.click(view.add_buttons[0].callback)
    return t.spec_form(kw["view"], text)


def _cw():
    from apps.discord_bot import creation_views
    return creation_views


def _edit_one(t, a):
    view = t.step(a, "allocation")[1]
    key = view.edit_select.options[0].value
    modal = t.build(lambda: _cw().SkillEditModal(view, key, key in view.occupation_keys))
    set_input(modal.int_input, "abc")
    return modal.on_submit


def _interest_points(t, view, key):
    modal = t.build(lambda: _cw().InterestPointsModal(view, key))
    set_input(modal.points_input, "abc")
    return modal.on_submit


def _homebrew_bad(t, a):
    submit = t.homebrew(a)
    set_input(submit.__self__.credit_input, "abc")
    return submit


INVALID_FORMS = [
    ("occupation points", "PointsModal", "antiquarian", lambda t, a: (lambda v: _modal(
        t, lambda: _cw().PointsModal(v, "occupation"), "abc").on_submit)(t.step(a, "allocation")[1])),
    ("edit one skill", "SkillEditModal", "antiquarian", _edit_one),
    ("interest screen edit", "InterestPointsModal", "interest", lambda t, a: _interest_points(
        t, t.step(a, "allocation", screen="interest", selected="listen")[1], "listen")),
    ("interest picker", "InterestPointsModal", "antiquarian", lambda t, a: _interest_points(
        t, t.step(a, "allocation", picking=True)[1], "listen")),
    ("interest naming", "SpecNameModal", "antiquarian", lambda t, a: t.spec_form(
        t.step(a, "allocation", picking=True, naming="survival")[1], "Raft", "abc")),
    ("archetype points", "ArchetypePointsModal", "pulp_occupation", lambda t, a: (lambda v: _modal(
        t, lambda: __import__("apps.discord_bot.pulp_creation_views", fromlist=["x"]).ArchetypePointsModal(v),
        "abc").on_submit)(t.step(a, "allocation", screen="archetype")[1])),
    ("specialization naming, whitespace", "SpecNameModal", "antiquarian", lambda t, a: t.spec_form(
        t.step(a, "choices", group=1)[1], "   ")),
    ("archetype specialization naming, whitespace", "SpecNameModal", "pulp_occupation",
     lambda t, a: _arch_naming(t, a, "   ")),
    ("homebrew occupation", "HomebrewModal", "plain", _homebrew_bad),
    ("biography", "BioModal", "plain", lambda t, a: t.form(lambda inv: t.V.BioModal(t.ctx(), inv), age_input="abc")),
    ("characteristics", "CharacteristicsModal", "plain", lambda t, a: t.form(lambda inv: t.V.CharacteristicsModal(
        t.ctx(), inv, ("STR", "CON", "SIZ", "DEX", "APP")), inputs={"STR": "abc"})),
    ("skill", "SkillModal", "plain", lambda t, a: t.form(lambda inv: t.V.SkillModal(t.ctx(), inv),
                                                         skill_input="Spot Hidden", value_input="abc")),
    ("resources", "ResourcesModal", "plain", lambda t, a: t.form(lambda inv: t.V.ResourcesModal(t.ctx(), inv),
                                                                 luck_input="abc")),
]
FORMS_PINNED = ("PointsModal", "SkillEditModal", "InterestPointsModal", "SpecNameModal", "ArchetypePointsModal",
                "HomebrewModal", "BioModal", "CharacteristicsModal", "SkillModal", "ResourcesModal")
# Forms that write nothing of an investigator's from a screen with a revision, each with its reason
FORMS_NOT_JUDGED = {
    "OwnedModal": "the base of the sheet's forms; compare_first is its own on_submit's first statement",
    "SkillSearchModal": "a search: navigation, nothing saved",
    "OccupationSearchModal": "a search: navigation, nothing saved",
    "KeeperModal": "the Keeper's forms' base: the Keeper's screens carry no revision of the investigator",
    "AdjustModal": "the Keeper's: campaign values, no revision sent",
    "ConditionModal": "the Keeper's: campaign values, no revision sent",
}


# Slash commands typed fresh carry no revision and always proceed (census B37-B43, B49, B50); play (B45-B48,
# B52) and the Keeper's campaign screens (B53-B64) write the campaign's values or carry their own checks.
COMMANDS = ["/character select", "/character unselect", "/character skill", "/character archive",
            "/character restore", "/character occupation", "/character allocate", "/pulp talent_add",
            "/pulp talent_remove"]


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ScreenTests(Recorded, spec_tests.ScreenTests):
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

    # Lane Q2: get, rev and dump read through one connection kept for the test (made by c(), as before), not a new
    # connection per read. Outside a transaction each read sees what is committed at that moment, as a new
    # connection would (SQLite checks the file for changes at the start of every read); none of them writes, so it
    # never holds a transaction. It is dropped when the test puts the database file back (probe_edits), since a
    # file put back can carry a change counter it has seen before.
    def reader(self):
        if getattr(self, "_reader", None) is None:
            self._reader = self.c()
        return self._reader

    def drop_reader(self):
        if getattr(self, "_reader", None) is not None:
            self._reader.close()
            self._reader = None

    def get(self, a):
        return InvestigatorService(self.reader()).get(OWNER, a)

    def rev(self, a):
        return rev(self.reader(), a)

    def dump(self):
        return dump(self.reader())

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

    def homebrews(self, name):
        return self.c().execute("SELECT COUNT(*) FROM occupations WHERE source = 'homebrew' AND name_en = ?",
                                (name,)).fetchone()[0]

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

    def campaign_choice(self, a):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        return self.build(lambda: render_campaign_choice(self.ctx(), a))[1]

    def fixture(self, kind):
        from cocbot.pulp.service import PulpService
        conn = self.c()
        inv, occ, pulp = InvestigatorService(conn), CreationService(conn), PulpService(conn)
        if kind == "plain":
            return self.hero(occupation=None)
        if kind == "campaigns":          # lane Ha: a draft, and a campaign of this server it may be made for
            from cocbot.campaigns.service import CampaignService
            CampaignService(conn).create("900", "Night", channel_id=7001, guild_id=spec_tests.GUILD)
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
                    self.assertIsNotNone(kw["embed"])                      # whole: not only the buttons (X3)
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
        # CampaignService.join shares its name with str.join, which is everywhere: its one caller is the
        # /campaign join command (CampaignCog.join), a command typed fresh, which passes none
        # RollTalentService.check shares its name with CreationService.check (a read) and others: its one caller
        # is run_check in roll_views.py (the path of /check and of the Keeper request's two roll buttons), play,
        # which passes none
        writers = {q.split(".")[-1] for _, q in WRITERS} - {"join", "check"}
        fresh = {("characters_cog.py", n) for n in ("select", "unselect", "skill", "archive", "restore",
                                                     "occupation", "allocate", "create")}
        fresh |= {("pulp_cog.py", n) for n in ("heal", "recover", "talent_add", "talent_remove")}
        fresh = {("characters_cog.py", f"CharacterCog.{n}") for n in (
            "select", "unselect", "skill", "archive", "restore", "occupation", "allocate", "create")}
        fresh |= {("pulp_cog.py", f"PulpCog.{n}") for n in ("heal", "recover", "talent_add", "talent_remove")}
        fresh |= {("pulp_views.py", "start_spend"), ("roll_views.py", "LuckConfirmView._spend")}      # play
        # X7: a player's /campaign leave, and the Keeper's removal and approval (the Keeper's screens are not drawn
        # from the investigator: they carry no revision of it)
        fresh |= {("campaign_cog.py", "CampaignCog.leave"), ("campaign_cog.py", "KeeperCog.remove"),
                  ("keeper_views.py", "RequestView._approve")}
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

    def test_stale_characteristics_form_after_a_declared_talent_pays_luck_writes_nothing_back(self):
        """Talent stage 2: /check with a part declared that costs Luck takes it from the sheet, so a form drawn before
        is out of date: nothing saved, the out-of-date message, and the screen drawn again shows the new Luck."""
        from cocbot.campaigns.checks import plan_check
        from cocbot.mechanics import dice
        from cocbot.pulp.roll_talents import RollTalentService
        conn = self.c()
        a = InvestigatorService(conn).create(OWNER, "Ada", "pulp").id
        InvestigatorService(conn).set_characteristics(OWNER, a, FULL)
        PulpService(conn).set_creation_talents(OWNER, a, ["master_of_disguise"], allowed=1)
        InvestigatorService(conn).finalize(OWNER, a)
        InvestigatorService(conn).select(OWNER, a, spec_tests.GUILD)
        self.current = a
        self.assertEqual(self.get(a).luck, 50)
        submit = self.form(lambda inv: self.V.CharacteristicsModal(self.ctx(), inv, ("INT", "POW", "EDU", "LUCK")))
        dice.set_rng(__import__("random").Random(1))
        self.addCleanup(lambda: dice.set_rng(__import__("random").Random()))
        plan = plan_check(conn, OWNER, spec_tests.GUILD, 5999, "Disguise")
        RollTalentService(conn).check(plan, OWNER, guild_id=spec_tests.GUILD, channel_id=5999,
                                      declare="master_of_disguise:die:bonus_die")    # as /check sends it: no revision
        self.assertEqual(self.get(a).luck, 40)                              # 10 Luck paid from the sheet
        before = self.dump()
        kind, _, kw = self.use(submit, ())                                  # the form still says 50
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)                               # nothing saved
        self.assertEqual(self.get(a).luck, 40)
        self.assertEqual(kw["view"].rev, self.rev(a))                       # the screen drawn again, current
        shown = "\n".join([kw["embed"].description or ""] + [f"{f.name}: {f.value}" for f in kw["embed"].fields])
        self.assertIn("**Luck** 40", shown)                                 # showing the new Luck
        redrawn = self.form(lambda inv: self.V.CharacteristicsModal(self.ctx(), inv, ("LUCK",)))
        self.assertEqual(redrawn.__self__.inputs["LUCK"].default, "40")     # a form opened from it says 40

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
        # the screen as it is now (X1: rebuilt from storage, so the stale confirmation is not carried over)
        self.assertEqual(kw["view"].remove_button.label, "Remove")
        self.assertIn("33 interest points", "\n".join(f.value for f in kw["embed"].fields))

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

    # --- lane R2, X2 ---------------------------------------------------------------------------------------
    def test_state_refusals_come_after_the_out_of_date_answer(self):
        """STATE_REFUSALS: every one is answered as out of date, with the screen drawn again, and nothing written."""
        self.assertEqual(len(STATE_REFUSALS), 21)
        for name, opener, kind, change, make_change, _old in STATE_REFUSALS:
            with self.subTest(entry=name, change=change):
                a = self.fixture(kind)
                try:
                    self.current = a
                    got = opener(self, a) if opener else SCREENS[name][1](self, a)
                    callback, args = (got[0], got[1:]) if isinstance(got, tuple) else (got, ())
                    make_change(self, a)
                    before, now = self.dump(), self.rev(a)
                    kind_, args_, kw = self.use(callback, args)
                    self.assertEqual((kind_, kw.get("content")), ("edit_message", STALE_EN), (args_, kw))
                    self.assertEqual(self.dump(), before)
                    self.assertEqual(kw["view"].rev, now)
                    self.assertIsNotNone(kw["embed"])                              # the whole screen (X3)
                finally:
                    self.retire(a)

    def test_a_refusal_after_the_comparison_rolls_the_revision_back(self):
        """With a current revision a writer refuses on the present state as before, and its revision update
        is rolled back with everything else."""
        a = self.fixture("pulp")
        conn = self.c()
        svc = InvestigatorService(conn)
        svc.switch_ruleset(OWNER, a, "coc7e")
        now, before = self.rev(a), self.dump()
        with self.assertRaises(Exception):
            svc.set_low_pulp_hp(OWNER, a, True, expect_rev=now)
        self.assertFalse(conn.in_transaction)
        self.assertEqual((self.rev(a), self.dump()), (now, before))

    # --- lane R2, X1: a screen sends the revision its unsaved values came from -------------------------------
    # Each: draw in panel A, change in panel B, navigate in A, save from A. Nothing saved, the out-of-date
    # message, and a redrawn screen with B's values and nothing left over from A.

    def stale_save(self, callback, *args):
        before = self.dump()
        kind, _, kw = self.click(callback, *args)
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)                              # nothing saved, anywhere
        return kw

    def accountant_with_history(self):
        a = self.hero(occupation="accountant")
        _, view = self.step(a, "choices", group=0)
        _, _, kw = self.click(view.picker_navigate, "knowledge", "", 0)
        _, _, kw = self.click(kw["view"].picker_selected_many, ["history"])
        _, _, kw = self.click(kw["view"]._save)                           # one of two saved; Save disabled again
        self.assertEqual(self.picks(a), {(6, 0): "history"})
        self.assertTrue(kw["view"].save_button.disabled)
        return a, kw["view"]

    def b_saves_medicine(self, a):
        _, panel_b = self.step(a, "choices", group=0, draft=("medicine",))
        self.click(panel_b._save)
        self.assertEqual(self.picks(a), {(6, 0): "medicine"})

    def test_reproduction_a_navigation_after_a_change_elsewhere_keeps_the_old_revision(self):
        """audit-r-b-gpt.md Major 1, reproduction A, with the retry after the refusal."""
        a, panel_a = self.accountant_with_history()
        self.b_saves_medicine(a)
        _, _, kw = self.click(panel_a.picker_navigate, "physical", "", 0)   # A: the Physical category
        self.assertEqual(kw["view"].draft, ("history",))                    # the old selection, with its revision
        self.assertNotEqual(kw["view"].rev, self.rev(a))
        kw = self.stale_save(kw["view"].picker_selected_many, ["climb"])    # A: tick Climb
        redrawn = kw["view"]
        self.assertEqual((redrawn.saved, redrawn.draft), (("medicine",), ("medicine",)))   # B's, nothing of A's
        self.assertEqual(redrawn.rev, self.rev(a))
        self.click(redrawn.picker_selected_many, ["climb"])                 # the retry
        self.assertEqual(self.picks(a), {(6, 0): "medicine", (6, 1): "climb"})

    def test_reproduction_a_navigation_before_the_change_then_the_retry(self):
        """The related failure: A navigates first, B changes, A's tick is refused; the redrawn screen holds no
        History, so the retry keeps Medicine."""
        a, panel_a = self.accountant_with_history()
        _, _, kw = self.click(panel_a.picker_navigate, "physical", "", 0)
        nav = kw["view"]
        self.b_saves_medicine(a)
        kw = self.stale_save(nav.picker_selected_many, ["climb"])
        self.assertEqual(kw["view"].draft, ("medicine",))
        self.click(kw["view"].picker_selected_many, ["climb"])
        self.assertEqual(self.picks(a), {(6, 0): "medicine", (6, 1): "climb"})

    def pick_two(self, view, a, b):
        view.pick._values = [a, b]
        return self.click(view.pick.callback)[2]

    def test_reproduction_b_rearrange_keeps_the_revision_of_its_arrangement(self):
        """audit-r-b-gpt.md Major 1, reproduction B: STR 65, APP 40, CON 70, DEX 75 rolled."""
        from apps.discord_bot.arrange_views import render_arrange
        from cocbot.characters.models import CHAR_COLUMNS
        from cocbot.db import repo_investigators as repo
        from cocbot.mechanics import arrangement
        a = self.fixture("rolled")
        values = dict(self.get(a).characteristics, STR=65, APP=40, CON=70, DEX=75)
        with self.conn() as conn:                                            # the rolls of the reproduction
            repo.update(conn, a, {**{CHAR_COLUMNS[k]: v for k, v in values.items()},
                                  "char_rolls": arrangement.dump("coc7e", None, values)})
            conn.commit()
        panel_a = self.build(lambda: render_arrange(self.ctx(), a))[1]
        panel_b = self.build(lambda: render_arrange(self.ctx(), a))[1]
        self.click(self.pick_two(panel_b, "STR", "APP")["view"]._save)       # B swaps STR and APP and saves
        kw = self.pick_two(panel_a, "CON", "DEX")                           # A swaps CON and DEX
        kw = self.stale_save(kw["view"]._save)
        chars = self.get(a).characteristics
        self.assertEqual([chars[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 70, 75])
        redrawn = kw["view"]
        self.assertEqual([redrawn.pending[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 70, 75])
        self.click(self.pick_two(redrawn, "CON", "DEX")["view"]._save)      # the retry
        chars = self.get(a).characteristics
        self.assertEqual([chars[k] for k in ("STR", "APP", "CON", "DEX")], [40, 65, 75, 70])

    def test_naming_screens_carry_the_revision_of_the_tick(self):
        """Doctor: Language and Lore ticked together after another panel saved the group; naming both is the
        save, and it is refused."""
        from apps.discord_bot.creation_views import ChoicesStepView
        from cocbot import specializations as specs
        a = self.hero(occupation="doctor")
        _, view = self.step(a, "choices", group=1, category="knowledge")   # panel A
        other = next(k for k in view.picker.keys if not specs.is_family(k))
        _, panel_b = self.step(a, "choices", group=1, draft=(other,))
        self.click(panel_b._save)                                          # panel B saves the group
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        # the first name from the naming menu (navigation: Z2 has a form refuse at once, so a form cannot name it)
        first = "Arabic"
        _, _, kw = self.click(kw["view"].named, first)                     # as the menu names it; next: Lore
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Dream")
        submit = modal.on_submit
        before = self.dump()
        it = fake_interaction(OWNER)
        self.arun(as_discord(submit, it))
        kw = it.response.calls[0][2]
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)
        self.assertIsInstance(kw["view"], ChoicesStepView)
        self.assertEqual(kw["view"].draft, (other,))
        self.assertNotIn(first, kw["embed"].description)

    def test_interest_removal_confirmed_after_a_change_elsewhere(self):
        a = self.hero()
        self.interest_named(a, "survival", "Raft", "10")
        _, panel_a = self.step(a, "allocation", screen="interest", selected="survival__raft")
        _, panel_b = self.step(a, "allocation", screen="interest", selected="survival__raft")
        self.modal_submit(panel_b._edit, "33")                             # B: 33
        _, _, kw = self.click(panel_a._remove)                             # A asks to remove (shows 33 now)
        kw = self.stale_save(kw["view"]._remove)                           # and confirms
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 33))
        self.assertFalse(kw["view"].confirm_remove)
        self.assertIn("33 interest points", "\n".join(f.value for f in kw["embed"].fields))

    def test_interest_naming_carries_the_revision_of_the_picker(self):
        from apps.discord_bot.creation_views import InterestPickerView
        a = self.hero()
        _, picker = self.step(a, "allocation", picking=True, query="survival")    # panel A
        with self.conn() as conn:                                                  # panel B
            CreationService(conn).allocate_batch(OWNER, a, {"listen": (None, 10)})
        _, _, kw = self.click(picker.picker_selected, "survival")                  # naming: navigation
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Raft")
        set_input(modal.points_input, "10")
        before = self.dump()
        it = fake_interaction(OWNER)
        self.arun(as_discord(modal.on_submit, it))
        kw = it.response.calls[0][2]
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)
        self.assertIsInstance(kw["view"], InterestPickerView)                     # no naming carried over
        self.assertEqual(self.points(a)[0], {"listen": (0, 10)})

    def test_archetype_points_carry_the_names_given_on_them(self):
        from apps.discord_bot.pulp_creation_views import ArchetypePointsModal, ArchetypePointsView
        a = self.fixture("pulp_occupation")
        _, panel_a = self.step(a, "allocation", screen="archetype")
        self.assertTrue(panel_a.add_buttons)
        self.svc().update_bio(OWNER, a, notes="panel B")                           # panel B
        _, _, kw = self.click(panel_a.add_buttons[0].callback)                    # naming: navigation
        # named from the naming menu (navigation: Z2 has a form refuse at once, so a form cannot name it)
        _, _, kw = self.click(kw["view"].named, "Zeppelin")                       # as the menu names it
        view = kw["view"]
        key = view.named[0]
        self.assertIn(key, view.keys)
        form = self.build(lambda: ArchetypePointsModal(view))
        set_input(form.inputs[key][0], "5")
        before = self.dump()
        it = fake_interaction(OWNER)
        self.arun(as_discord(form.on_submit, it))
        kw = it.response.calls[0][2]
        self.assertEqual(kw["content"], STALE_EN)
        self.assertEqual(self.dump(), before)
        self.assertIsInstance(kw["view"], ArchetypePointsView)
        self.assertEqual(kw["view"].named, ())                                    # the name was A's, unsaved

    def test_archetype_preview_carries_the_revision_it_was_chosen_on(self):
        from cocbot.pulp import data as pulp_data
        from cocbot.pulp.service import PulpService
        a = self.fixture("pulp")                                                  # adventurer, core DEX
        _, panel_a = self.step(a, "archetype")
        other = next(x for x in pulp_data.archetypes().values() if x.key != "adventurer")
        with self.conn() as conn:                                                 # panel B
            PulpService(conn).set_archetype(OWNER, a, other.key, other.core[0])
        panel_a.arch_select._values = ["adventurer"]
        _, _, kw = self.click(panel_a.arch_select.callback)                       # A previews Adventurer
        self.assertIsNotNone(kw["view"].preview)
        kw = self.stale_save(kw["view"].take, "adventurer", "DEX")                # and takes it
        self.assertEqual(self.get(a).archetype_key, other.key)
        self.assertIsNone(kw["view"].preview)

    def test_review_confirmation_carries_the_revision_of_the_review(self):
        a = self.fixture("finishable")
        _, review = self.step(a, "review")                                        # panel A
        with self.conn() as conn:                                                 # panel B spends 10 more
            CreationService(conn).allocate_batch(OWNER, a, {"accounting": (10, None)})
        _, _, kw = self.click(review._finish)                                     # A: Finish asks first
        self.assertTrue(kw["view"].confirm)
        kw = self.stale_save(kw["view"]._finish)                                  # A confirms
        self.assertEqual(self.get(a).status, "draft")
        self.assertFalse(kw["view"].confirm)

    def test_an_occupation_change_awaiting_confirmation_is_not_carried_by_navigation(self):
        """The occupation step's confirmation is dropped by every navigation of that screen (its pages and
        Cancel redraw from storage), so it is never sent after a change elsewhere; a direct stale press is
        refused (SCREENS)."""
        a = self.fixture("progress")
        _, panel_a = self.step(a, "occupation", pending=_occ_id(self.c(), "accountant"))
        self.svc().update_bio(OWNER, a, notes="panel B")
        for nav in (panel_a._page(0), panel_a._page(1)):
            _, _, kw = self.click(nav)
            self.assertIsNone(kw["view"].pending)
            self.assertEqual(kw["view"].rev, self.rev(a))

    def test_talents_carry_nothing_unsaved_so_navigation_reads_them_again(self):
        """The talents step holds no unsaved values: after a change elsewhere, navigating to it draws the
        talents as they are (and the revision with them), and a save there keeps the other panel's talent."""
        from cocbot.pulp.service import PulpService
        a = self.fixture("pulp")
        _, panel_a = self.step(a, "archetype")
        _, panel_b = self.step(a, "talents")
        table, keys = self.first_talent(panel_b)
        self.click(panel_b.save_table, table, keys)                               # panel B saves a talent
        _, _, kw = self.click(panel_a._goto("talents"))                           # A navigates
        view = kw["view"]
        self.assertEqual(view.chosen, keys)
        self.assertEqual(view.rev, self.rev(a))
        other_table = [t for t in view.table_selects if t != table][0]
        extra = view.table_selects[other_table].options[0].value
        self.click(view.save_table, other_table, [extra])
        with self.conn() as conn:
            from apps.discord_bot.pulp_creation_views import creation_talents
            self.assertEqual(set(creation_talents(conn, a)), {*keys, extra})

    # --- lane R2, X3: the redrawn screen is the whole screen ---------------------------------------------------
    def test_the_redrawn_deletion_confirmation_names_whom_it_deletes(self):
        """audit-r-b-gpt.md Minor 2: archive Ada, open the deletion, elsewhere restore, rename her Grace and archive
        her again; the stale press is refused and the confirmation drawn again names Grace, with the warning."""
        a = self.fixture("archived")
        it = fake_interaction(OWNER)
        self.arun(self.cog.delete.callback(self.cog, it, str(a)))
        confirm = it.response.calls[0][2]["view"]
        svc = self.svc()
        svc.restore(OWNER, a)
        svc.update_bio(OWNER, a, name="Grace")
        svc.archive(OWNER, a)
        kw = self.stale_save(confirm.confirm.callback)
        self.assertIn("Grace", kw["embed"].title)
        self.assertIn("Permanently delete **Grace** and all their skills? This cannot be undone.",
                      kw["embed"].description)
        self.click(kw["view"].confirm.callback)                               # the next press deletes Grace
        self.assertIsNone(self.rev(a))

    # --- lane R2, X4: /character skill clears; its number refusals name the skill in the viewer's language --------
    def test_the_skill_command_value_is_optional_and_leaving_it_out_clears(self):
        """audit-r-b-gpt.md Minor 3: the command as Discord sees it, then a call without the value."""
        param = next(p for p in self.cog.skill.parameters if p.name == "value")
        self.assertFalse(param.required)
        self.assertEqual((param.min_value, param.max_value), (0, 200))
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "Language (French)", 40, str(a)))
        it = fake_interaction(OWNER)
        self.arun(self.cog.skill.callback(self.cog, it, "language (FRENCH)", investigator=str(a)))   # value left out
        text = it.response.calls[0][1][0]
        self.assertIn("Language (French)", text)
        self.assertIn("cleared", text)
        self.assertNotIn("None", text)
        self.assertNotIn("language_foreign__french", self.get(a).skills)

    def test_skill_number_refusals_name_the_skill_in_the_viewers_language(self):
        """audit-r-b-gpt.md Minor 4: Language (French) stored; the form typed in the other language with 201 or
        abc; and every number refusal of the skill writer (whole number, range, Cthulhu Mythos above 99)."""
        from cocbot.preferences import set_language
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        self.svc().set_skill(OWNER, a, "Language (French)", 30)
        self.current = a
        cases = (("en", "外语 (French)", "201", "Language (French) must be between 0 and 200 (got 201).", "外语"),
                 ("zh", "Language (French)", "abc", "外语 (French) 必须为整数（输入为 'abc'）。", "Language"),
                 ("en", "外语 (French)", "abc", "Language (French) must be a whole number (got 'abc').", "外语"),
                 ("zh", "Language (French)", "300", "外语 (French) 必须在 0 到 200 之间（输入为 300）。", "Language"),
                 ("zh", "Cthulhu Mythos", "120", "克苏鲁神话 不能超过 99", "Cthulhu"))
        for lang, typed, value, expected, other in cases:
            with self.subTest(lang=lang, typed=typed, value=value):
                with self.conn() as conn:
                    set_language(conn, OWNER, lang)
                submit = self.form(lambda inv: self.V.SkillModal(self.ctx(lang), inv), skill_input=typed,
                                   value_input=value)
                kind, args_, kw = self.use(submit, ())
                self.assertIn(expected, args_[0])
                self.assertNotIn(other, args_[0])

    # --- lane R2, X5: a cancelled homebrew occupation leaves nothing ---------------------------------------------
    def test_a_cancelled_homebrew_occupation_leaves_nothing(self):
        """audit-r-a-opus.md MINOR-2: asked three times and cancelled each time; then confirmed once."""
        a = self.fixture("progress")
        for _ in range(3):
            kw = self.use(self.homebrew(a), ())[2]
            self.assertEqual(kw["view"].pending, ("homebrew", "Glassblower", "10-40", "EDU*4"))
            self.click(kw["view"]._page(0))                                   # Cancel
        self.assertEqual(self.homebrews("Glassblower"), 0)
        self.assertEqual(self.picks(a)[(1, 0)], "acting")
        kw = self.use(self.homebrew(a), ())[2]
        self.click(kw["view"]._confirm)
        self.assertEqual(self.homebrews("Glassblower"), 1)
        self.assertEqual(self.get(a).occupation, "Glassblower")

    # --- lane R2, X7: the active investigator displaced, and campaign membership --------------------------------
    def test_making_another_investigator_active_moves_the_displaced_ones_revision(self):
        """audit-r-a-opus.md NOTE-3."""
        a, b = self.hero(occupation=None), None
        with self.conn() as conn:
            b = InvestigatorService(conn).create(OWNER, "Bea", "coc7e").id
        before_a, before_b = self.rev(a), self.rev(b)
        self.svc().select(OWNER, b, spec_tests.GUILD)                          # a was active here
        self.assertEqual((self.rev(a), self.rev(b)), (before_a + 1, before_b + 1))

    def test_a_sheet_drawn_before_joining_a_campaign_is_out_of_date_after(self):
        """audit-r-a-opus.md NOTE-6: the sheet's buttons depend on campaign membership."""
        from cocbot.campaigns.service import CampaignService
        a = self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        channel = 5001
        ctx = self.V.Ctx(self.db, OWNER, spec_tests.GUILD, "en", channel)
        _, editor = self.build(lambda: self.V.render_panel(ctx, a))
        self.assertFalse(editor.resources_button.disabled)
        with self.conn() as conn:
            camps = CampaignService(conn)
            cid = camps.create("100", "Night", channel_id=channel, guild_id=spec_tests.GUILD).id
            camps.set_rules("100", cid, ruleset="coc7e")
            camps.invite("100", cid, OWNER)
            camps.join(OWNER, cid, a)
        kw = self.stale_save(editor.select_button.callback)
        self.assertTrue(kw["view"].resources_button.disabled)                  # the campaign sheet, as it is now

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
        self.assertEqual(self.homebrews("Glassblower"), 0)                 # X5: nothing made before Confirm
        self.click(view._confirm)
        self.assertEqual(self.get(a).occupation, "Glassblower")
        self.assertEqual(self.homebrews("Glassblower"), 1)
        self.assertEqual(self.picks(a), {})

    def test_homebrew_form_without_progress_sets_at_once(self):
        a = self.hero(occupation="antiquarian")
        _, _, kw = self.use(self.homebrew(a), ())
        self.assertIn("Glassblower", kw["content"])
        self.assertEqual(self.get(a).occupation, "Glassblower")

    # --- lane R3 -------------------------------------------------------------------------------------------------
    # Z1: an "Edit ... again" button (or any edit on the interest screen) is offered only when pressing it can save.

    def offered_edits(self, view):
        """The edits the interest screen offers: Edit (a skill selected) and Edit ... again."""
        out = [] if view.edit_button.disabled else [view.edit_button]
        again = getattr(view, "previous_button", None)
        return out + ([again] if again is not None and again in view.children else [])

    def probe_edits(self, view, a):
        """Press every edit the screen offers, enter 12, and put the database back as it was: each either saves
        or is answered as out of date, never as an unknown skill; the button and the form name the skill by its
        display name, never its key."""
        from apps.discord_bot.creation_views import InterestScreenView
        from cocbot.occupations.rules import MODE_SET
        self.assertIsInstance(view, InterestScreenView)
        for button in self.offered_edits(view):
            with self.subTest(button=button.label):
                snap, src = sqlite3.connect(":memory:"), sqlite3.connect(self.db)
                src.backup(snap)
                src.close()
                try:
                    _, (modal,), _ = self.click(button.callback)
                    # The skill expected is the one the BUTTON names to the player, looked up in storage by that
                    # name; it is not taken from the form the press returned (a press that opened another
                    # skill's form must fail here). The plain Edit button names no skill: the form's title does.
                    named = re.match(r"^Edit (.+) again$", button.label)
                    shown = named.group(1) if named else modal.title.rsplit(" = ", 1)[0]
                    self.assertTrue(modal.title.startswith(shown + " = "), (button.label, modal.title))
                    self.assertNotIn("__", button.label)
                    self.assertNotIn("__", modal.title)
                    before_all, before = self.points(a)[0], self.dump()
                    set_input(modal.points_input, "12")
                    _, args_, kw = self.click(modal.on_submit)
                    text = str(kw.get("content") or "") + (args_[0] if args_ and isinstance(args_[0], str) else "")
                    self.assertNotIn("Unknown skill", text)
                    if kw.get("content") == STALE_EN:
                        self.assertEqual(self.dump(), before)
                    else:
                        key = self.key_named(shown)                # after the save: a carried name is defined now
                        self.assertIsNotNone(key, "no skill named %r in storage after the save" % shown)
                        want = 12 if view.mode == MODE_SET else before_all.get(key, (0, 0))[1] + 12
                        after_all = self.points(a)[0]
                        self.assertEqual(after_all.get(key, (0, 0))[1], want, text)
                        changed = {k for k in set(before_all) | set(after_all)
                                   if before_all.get(k, (0, 0)) != after_all.get(k, (0, 0))}
                        self.assertLessEqual(changed, {key}, "the save changed another skill's points")
                finally:
                    self.drop_reader()             # lane Q2: the file is put back; the next read opens it afresh
                    dst = sqlite3.connect(self.db)
                    snap.backup(dst)
                    dst.close()
                    snap.close()

    def key_named(self, shown):
        """The key of the skill whose English name is `shown`, read straight from storage."""
        conn = sqlite3.connect(self.db)
        try:
            row = conn.execute("SELECT d.key FROM skill_defs d JOIN skill_def_i18n n ON n.skill_id = d.skill_id "
                               "WHERE n.lang = 'en' AND n.name = ?", (shown,)).fetchone()
        finally:
            conn.close()
        return row[0] if row else None

    def no_edit_again(self, view):
        again = getattr(view, "previous_button", None)
        self.assertFalse(again is not None and again in view.children, "an Edit ... again that cannot save")

    def test_z1_gpt_minor_1_zero_points_add_skill_back_after_a_change_elsewhere(self):
        """audit-ri-b-gpt.md Minor 1, first reproduction, with the retry."""
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "0")                 # Survival (Raft), zero points
        self.probe_edits(kw["view"], a)
        self.svc().update_bio(OWNER, a, notes="panel B")                      # B edits the biography
        _, _, kw = self.click(kw["view"]._add)
        _, _, kw = self.click(kw["view"]._back)
        screen = kw["view"]
        self.probe_edits(screen, a)
        _, (modal,), _ = self.click(screen.previous_button.callback)          # Edit Survival (Raft) again: 12
        set_input(modal.points_input, "12")
        kw = self.stale_save(modal.on_submit)
        self.no_edit_again(kw["view"])                                        # the key was not kept
        self.assertIsNone(kw["view"].last)
        self.probe_edits(kw["view"], a)
        self.assertEqual(self.points(a)[0], {})

    def test_z1_gpt_minor_1_last_allocation_removed_elsewhere_then_the_old_edit_form(self):
        """audit-ri-b-gpt.md Minor 1, second reproduction: Raft holds 10, B removes it, A submits its old form."""
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "10")
        screen = kw["view"]
        _, (modal,), _ = self.click(screen.edit_button.callback)
        with self.conn() as conn:                                             # B removes its last allocation
            CreationService(conn).allocate_batch(OWNER, a, {"survival__raft": (None, 0)})
        set_input(modal.points_input, "12")
        kw = self.stale_save(modal.on_submit)
        self.no_edit_again(kw["view"])
        self.probe_edits(kw["view"], a)
        self.probe_edits(screen, a)                                           # the old screen: out of date

    def test_z1_refused_zero_and_removing_saves_offer_only_edits_that_can_save(self):
        from apps.discord_bot.creation_views import InterestPointsModal
        a = self.hero()
        with self.conn() as conn:
            CreationService(conn).allocate_batch(OWNER, a, {"listen": (None, 5)})
        kw = self.interest_named(a, "survival", "Raft", "0")
        self.probe_edits(kw["view"], a)
        screen = kw["view"]
        modal = self.build(lambda: InterestPointsModal(screen, "survival__raft"))
        set_input(modal.points_input, "999")                                  # refused: over the budget
        kw = self.click(modal.on_submit)[2]
        self.assertNotEqual(kw["content"], STALE_EN)
        self.probe_edits(kw["view"], a)
        kw = self.interest_named(a, "lore", "Dream", "10")
        self.probe_edits(kw["view"], a)
        _, (modal,), _ = self.click(kw["view"].edit_button.callback)          # a zero save: its last use goes
        set_input(modal.points_input, "0")
        kw = self.click(modal.on_submit)[2]
        self.probe_edits(kw["view"], a)
        kw["view"].skill_select._values = ["listen"]
        kw = self.click(kw["view"].skill_select.callback)[2]
        self.probe_edits(kw["view"], a)
        kw = self.click(kw["view"]._remove)[2]                                # a removing save, confirmed
        kw = self.click(kw["view"]._remove)[2]
        self.probe_edits(kw["view"], a)

    def test_z1_add_skill_then_back(self):
        a = self.hero()
        kw = self.interest_named(a, "survival", "Raft", "0")
        _, _, kw = self.click(kw["view"]._add)
        _, _, kw = self.click(kw["view"]._back)
        self.assertIn("Survival (Raft)", kw["view"].previous_button.label)
        self.probe_edits(kw["view"], a)

    def test_z1_a_definition_removed_from_another_panel(self):
        a = self.hero()
        with self.conn() as conn:
            CreationService(conn).allocate_batch(OWNER, a, {"listen": (None, 5)})
        kw = self.interest_named(a, "lore", "Dream", "10")
        kw["view"].skill_select._values = ["listen"]
        screen = self.click(kw["view"].skill_select.callback)[2]["view"]     # Edit Lore (Dream) again offered
        self.assertIn("Lore (Dream)", screen.previous_button.label)
        with self.conn() as conn:                                             # its last allocation goes elsewhere
            CreationService(conn).allocate_batch(OWNER, a, {"lore__dream": (None, 0)})
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'lore__dream'").fetchone())
        self.probe_edits(screen, a)
        _, (modal,), _ = self.click(screen.previous_button.callback)
        set_input(modal.points_input, "12")
        kw = self.stale_save(modal.on_submit)
        self.no_edit_again(kw["view"])
        self.probe_edits(kw["view"], a)

    def test_z1_a_carried_specialization_is_drawn_again_only_while_it_can_be_made(self):
        """The rule at the one place the screen is drawn: a last edit neither defined nor carried is dropped."""
        a = self.hero()
        _, view = self.step(a, "allocation", screen="interest", last="survival__raft")
        self.no_edit_again(view)
        self.assertIsNone(view.last)
        _, view = self.step(a, "allocation", screen="interest", last="survival__raft",
                            named_specs=(("survival__raft", "survival", "Raft"),))
        self.assertIn("Survival (Raft)", view.previous_button.label)
        self.probe_edits(view, a)

    # Z2: a form sent from an out-of-date screen is told so before its own input is judged.
    def test_z2_every_form_compares_before_judging_what_was_typed(self):
        self.assertEqual(sorted({c for _, c, _, _ in INVALID_FORMS}), sorted(FORMS_PINNED))
        for name, _cls, kind, opener in INVALID_FORMS:
            for changed in (True, False):
                with self.subTest(form=name, changed_elsewhere=changed):
                    a = self.fixture(kind)
                    try:
                        self.current = a
                        submit = opener(self, a)
                        if changed:
                            self.elsewhere(a)
                        before, now = self.dump(), self.rev(a)
                        kind_, args_, kw = self.use(submit, ())
                        self.assertEqual(self.dump(), before)                  # nothing saved
                        if changed:
                            self.assertEqual((kind_, kw.get("content")), ("edit_message", STALE_EN), (args_, kw))
                            self.assertEqual(kw["view"].rev, now)              # the screen drawn again, current
                            self.assertIsNotNone(kw["embed"])
                        else:                                                  # control: the input is refused
                            text = str(kw.get("content") or "") + (args_[0] if args_ and isinstance(args_[0], str)
                                                                   else "")
                            self.assertNotIn("out of date", text)
                            self.assertTrue(text, (kind_, args_, kw))
                    finally:
                        self.retire(a)

    def test_z2_every_form_in_the_bot_is_pinned_or_named_as_not_judged(self):
        import discord
        import importlib
        for m in ("views", "creation_views", "pulp_creation_views", "keeper_views", "pulp_views", "roll_views",
                  "characters_cog", "campaign_cog", "pulp_cog", "arrange_views"):
            try:
                importlib.import_module("apps.discord_bot." + m)
            except ImportError:                                                # pragma: no cover
                pass

        def subclasses(c):
            for s in c.__subclasses__():
                yield s
                yield from subclasses(s)
        found = {c.__name__ for c in subclasses(discord.ui.Modal) if c.__module__.startswith("apps.discord_bot")}
        self.assertEqual(found, set(FORMS_PINNED) | set(FORMS_NOT_JUDGED))

    # Z5: a screen drawn again from an out-of-date sheet editor shows what the current sheet allows.
    def z5_joined_after_the_editor(self, ruleset="coc7e"):
        from cocbot.campaigns.service import CampaignService
        a = self.fixture("pulp") if ruleset == "pulp" else self.hero(occupation=None)
        self.svc().finalize(OWNER, a)
        channel = 5001
        ctx = self.V.Ctx(self.db, OWNER, spec_tests.GUILD, "en", channel)
        _, editor = self.build(lambda: self.V.render_panel(ctx, a))
        self.assertFalse(editor.resources_button.disabled)
        with self.conn() as conn:
            camps = CampaignService(conn)
            cid = camps.create("100", "Night", channel_id=channel, guild_id=spec_tests.GUILD).id
            camps.set_rules("100", cid, ruleset=ruleset)
            camps.invite("100", cid, OWNER)
            camps.join(OWNER, cid, a)
        return a, editor

    def test_z5_gpt_note_2_resources_on_the_editor_drawn_before_joining(self):
        """audit-ri-b-gpt.md Note 2: open the editor, join the campaign, press HP·MP·SAN on the old editor."""
        a, editor = self.z5_joined_after_the_editor()
        luck = self.get(a).luck
        kind, args_, kw = self.click(editor.resources_button.callback)
        self.assertEqual((kind, kw.get("content")), ("edit_message", STALE_EN))   # no form: the sheet as it is now
        self.assertTrue(kw["view"].resources_button.disabled)
        self.assertEqual(self.get(a).luck, luck)

    def test_z5_the_archive_confirmation_drawn_from_the_old_editor_reads_the_campaign_from_storage(self):
        a, editor = self.z5_joined_after_the_editor()
        kw = self.click(editor.archive_button.callback)[2]                    # the archive confirmation
        self.assertTrue(kw["view"].resources_button.disabled)
        self.assertTrue(kw["view"].in_campaign)

    def test_z5_the_pulp_options_opened_from_the_old_editor_read_the_campaign_from_storage(self):
        from cocbot.i18n import render
        _, editor = self.z5_joined_after_the_editor("pulp")
        kw = self.click(editor.pulp_options_button.callback)[2]               # the Pulp options panel
        self.assertTrue(kw["view"].in_campaign)
        self.assertIn(render("pc_options_campaign", "en"), kw["embed"].description)


# The base class's own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(ScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()


# --- the talent tests that pay Luck, run again under the recorder (talent stage 2) ---------------------------------
# A part declared with /check pays Luck (RollTalentService.check), /pulp talent_luck pays it (talent_spend) and the
# Luck button on a roll with talents spends it (spend_luck): each of these tests, as its own file wrote it, runs here
# with every write it makes judged by the guard. Only the named tests run; the rest of each class runs in its file.

def _recorded(base, names):
    skip = {n: None for n in dir(base) if n.startswith("test") and n not in names}
    missing = [n for n in names if not callable(getattr(base, n, None))]
    assert not missing, missing                       # a renamed test must be renamed here too
    return type("Recorded" + base.__name__, (Recorded, base), dict(skip, __module__=__name__))


try:
    from tests import test_pulp_roll_talents as _rt, test_pulp_talent_parts as _tp
    from tests import test_pulp_talents_t3 as _t3, test_pulp_talents_t4 as _t4, test_pulp_talents_t5 as _t5
except ImportError:                                    # pragma: no cover
    _rt = None

if _rt is not None and HAVE_DISCORD:
    RecordedTalentRollTests = _recorded(_rt.TalentRollTests, (
        "test_u3_master_of_disguise_pays_luck_adds_the_die_and_withholds_improvement",
        "test_u3_each_refusal_has_its_own_message_and_writes_nothing",
        "test_u4_each_condition_refuses_with_its_own_message_and_writes_nothing",
        "test_u5_luck_and_apply_buttons_share_the_view_and_lines_match_the_buttons",
        "test_u5_after_luck_the_message_has_no_apply_wording"))
    RecordedT3CommandTests = _recorded(_t3.CommandTests, (
        "test_v8_talent_luck_with_a_held_insane_talent",
        "test_v10_luck_turning_a_failure_into_a_success_drops_the_failure_emphasis"))
    RecordedT4CommandTests = _recorded(_t4.CommandTests, (
        "test_w6_declare_refusals_follow_the_language_and_stay_short",
        "test_w7_a_held_talent_is_found_by_key_or_name",
        "test_w8_apply_after_a_cancelled_luck_prompt_clears_the_text"))
    RecordedT5KeeperTests = _recorded(_t5.KeeperAgreementTests, (
        "test_y1_gpt_m1_language_after_luck",
        "test_y1_gpt_table_rows"))
    RecordedT5MessageTests = _recorded(_t5.MessageTests, (
        "test_y4_improvement_line_says_each_thing_once_and_tags_the_talent",))
    RecordedTalentCommandTests = _recorded(_tp.TalentCommandTests, (
        "test_t2a_luck_re_render_keeps_the_tagged_lines",
        "test_t2b_talent_luck_says_what_the_bot_did_and_what_stays_yours"))


# --- lane R3, Z4: every listed writer and helper is seen by the recorder ----------------------------------------------
# Last in the module, so that it runs after every recorded test above (pytest and unittest both run a module's
# classes in the order they are written). It judges only a run that ran them all: a run of part of the module
# (-k, one class) is skipped, not passed.

class RecorderCoverageTests(unittest.TestCase):
    def test_every_writer_and_helper_was_seen_on_a_recorded_write(self):
        module = sys.modules[__name__]
        wanted = set()
        for case in _flatten(unittest.TestLoader().loadTestsFromModule(module)):
            if isinstance(case, Recorded):
                wanted.add(case.id())
        missing_runs = wanted - _RAN
        if missing_runs:
            self.skipTest(f"{len(missing_runs)} recorded tests of this module did not run here")
        unseen = [entry for entry in WRITERS + HELPERS if entry not in _SEEN]
        self.assertEqual(unseen, [], "listed, but on the stack of no recorded write: nothing exercises it")


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item
