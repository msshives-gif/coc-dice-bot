"""Lane Ha: a campaign chosen at character creation, and the campaign's cap on starting skill values.

docs/PULP.md "Making a character for a campaign". Expected values are written here by hand from the brief (the cap
table, the order of /character create, the talents number), never computed by the code under test.
"""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from cocbot.campaigns.creation import creation_rules, talents_in_force
from cocbot.campaigns.rules import CampaignRules, RulesError, from_json, validate
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvalidState, InvestigatorService, NotFound, StaleScreen, ValidationError
from cocbot.occupations.service import ArchetypeRejected, BatchRejected, CreationService
from cocbot.pulp.service import PulpService
from tests.helpers import fresh_db

KEEPER, ALICE, BOB = "900", "1001", "1002"
GUILD, OTHER_GUILD = 42, 43
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 85, "LUCK": 50}
PULP_FULL = dict(FULL, DEX=80)
# the rules row a campaign stored before the cap existed (upstream's four fields and two of the fork's)
OLD_ROW = '{"critical_max": 1, "fumble": "raw", "luck_spending": true, "roll_visibility": "public", "ruleset": "pulp", "schema": 1}'
THREE = ["alert", "endurance", "fast_load"]


def codes(messages):
    return [getattr(m, "code", None) for m in messages]


def listed(msg):
    """(the (skill, value) pairs a list of skills over a cap names, how many more it counts): read from the
    message's own parts, not from its text."""
    if msg.code == "ha_list_count":
        return [], msg.params["n"]
    more = 0
    if msg.code == "ha_list_more":
        more, msg = msg.params["n"], msg.params["items"]
    items = []
    while msg.code == "ha_list_join":
        items.insert(0, msg.params["next"])
        msg = msg.params["first"]
    items.insert(0, msg)
    return [(m.params["skill"], m.params["total"]) for m in items], more


def cap_errors(check):
    """Every skill the Review's cap error names (lane Ha2: one error lists them all, bounded)."""
    out = []
    for m in check.errors:
        if getattr(m, "code", None) == "ha_over_cap_review":
            out += [(k, t, m.params["cap"], m.params["campaign"]) for k, t in listed(m.params["skills"])[0]]
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv = InvestigatorService(self.conn)
        self.occ = CreationService(self.conn)
        self.pulp = PulpService(self.conn)
        self.camps = CampaignService(self.conn)
        self.n = 0

    def campaign(self, name="Night", ruleset="coc7e", cap=None, guild=GUILD, channel=None, **rules):
        self.n += 1
        cid = self.camps.create(KEEPER, name, channel_id=channel if channel is not None else 5000 + self.n,
                                guild_id=guild).id
        self.camps.set_rules(KEEPER, cid, ruleset=ruleset, skill_cap=cap, **rules)
        return cid

    def hero(self, cid=None, ruleset="coc7e", occupation="government_officials", archetype=None, owner=ALICE):
        self.n += 1
        i = self.inv.create(owner, f"Hero {self.n}", ruleset, creation_campaign_id=cid).id
        if archetype:
            self.pulp.set_archetype(owner, i, archetype, "DEX")
        self.inv.set_characteristics(owner, i, PULP_FULL if ruleset == "pulp" else FULL)
        if occupation:
            self.occ.set_occupation(owner, i, occupation)
        return i

    def get(self, i, owner=ALICE):
        return self.inv.get(owner, i)

    def refused(self, i, proposals, pending=()):
        with self.assertRaises(BatchRejected) as cm:
            self.occ.allocate_batch(ALICE, i, proposals, pending=pending)
        return cm.exception.result.errors

    def review(self, i):
        return self.occ.check_for(self.get(i))

    def rev(self, i):
        return self.conn.execute("SELECT rev FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]


# --- invariant 2: the stored rule -------------------------------------------------------------------------------
class RuleTests(Base):
    def test_a_rules_row_from_before_the_cap_reads_80(self):
        self.assertEqual(from_json(OLD_ROW).skill_cap, 80)
        cid = self.campaign()
        self.conn.execute("UPDATE campaign_rules SET rules_json=? WHERE campaign_id=?", (OLD_ROW, cid))
        self.conn.commit()
        self.assertEqual(self.camps.channel_rules(cid)[1].skill_cap, 80)
        self.assertEqual(creation_rules(self.conn, self.get(self.hero(cid, ruleset="pulp", occupation=None,
                                                                        archetype="adventurer"))).cap, 80)

    def test_the_default_profile_stores_as_before(self):
        self.assertEqual(CampaignRules().skill_cap, 80)
        self.assertNotIn("skill_cap", CampaignRules().to_json())        # the byte pin of C3 stays in test_pulp_fixes

    def test_zero_stores_and_reads_as_off(self):
        cid = self.campaign(cap=0)
        row = self.conn.execute("SELECT rules_json FROM campaign_rules WHERE campaign_id=? ORDER BY version DESC",
                                (cid,)).fetchone()[0]
        self.assertIn('"skill_cap": 0', row)
        self.assertEqual(self.camps.channel_rules(cid)[1].skill_cap, 0)
        cr = creation_rules(self.conn, self.get(self.hero(cid)))
        self.assertEqual((cr.campaign.id, cr.cap), (cid, None))

    def test_out_of_range_and_wrong_types_are_refused(self):
        for bad in (29, 201, True, "80", 1, -1):
            with self.subTest(value=bad):
                with self.assertRaises(RulesError):
                    validate({"skill_cap": bad})
        for good in (0, 30, 80, 200):
            self.assertEqual(validate({"skill_cap": good}).skill_cap, good)
        cid = self.campaign()
        version = self.camps.channel_rules(cid)[0]
        with self.assertRaises(ValidationError) as cm:
            self.camps.set_rules(KEEPER, cid, skill_cap=29)
        self.assertEqual(cm.exception.args[0].code, "ha_rules_skill_cap")
        self.assertEqual(self.camps.channel_rules(cid)[0], version)    # nothing stored


# --- invariant 3: the cap table, 7e and Pulp, at cap 80 ---------------------------------------------------------
class CapTableTests(Base):
    def test_7e_base_20_plus_60_is_accepted(self):
        i = self.hero(self.campaign())
        self.occ.allocate_batch(ALICE, i, {"listen": (60, None)})
        self.assertEqual(self.get(i).skills["listen"], 80)
        self.assertEqual(cap_errors(self.review(i)), [])

    def test_7e_base_20_plus_61_is_refused_at_entry_and_an_error_at_review(self):
        cid = self.campaign(cap=0)
        i = self.hero(cid)
        errors = self.refused(self.hero(self.campaign()), {"listen": (61, None)})
        self.assertEqual(codes(errors), ["ha_over_cap"])
        self.assertEqual(errors[0].params, {"skill": "listen", "total": 81, "cap": 80, "campaign": "Night"})
        self.occ.allocate_batch(ALICE, i, {"listen": (61, None), "credit_rating": (50, None)})   # no cap: saved
        self.assertEqual(self.review(i).errors, [])
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        check = self.review(i)
        self.assertEqual(cap_errors(check), [("listen", 81, 80, "Night")])
        self.assertEqual(codes(check.errors), ["ha_over_cap_review"])        # the only error, and it blocks Finish
        with self.assertRaises(InvalidState) as cm:
            self.inv.finalize(ALICE, i, confirm_unspent=True)
        self.assertEqual(cm.exception.args[0].code, "not_finished")
        self.assertEqual(self.get(i).status, "draft")

    def test_7e_a_base_of_85_with_no_points_is_never_over(self):
        i = self.hero(self.campaign())                                        # Language (Own) = EDU 85
        self.assertEqual(self.get(i).characteristics["EDU"], 85)
        check = self.review(i)
        self.assertIn("language_own", [r.key for r in check.rows])
        self.assertEqual(cap_errors(check), [])
        self.occ.allocate_batch(ALICE, i, {"language_own": (0, 0)})           # nothing to change: accepted

    def test_7e_a_base_of_85_with_one_point_is_refused(self):
        i = self.hero(self.campaign())
        errors = self.refused(i, {"language_own": (None, 1)})
        self.assertEqual(codes(errors), ["ha_over_cap"])
        self.assertEqual(errors[0].params["total"], 86)

    def test_7e_credit_rating_to_90_in_its_range_is_accepted(self):
        i = self.hero(self.campaign())                                        # Government Official: 50-90
        self.occ.allocate_batch(ALICE, i, {"credit_rating": (90, None)})
        self.assertEqual(self.get(i).skills["credit_rating"], 90)
        self.assertEqual(cap_errors(self.review(i)), [])

    def test_7e_a_specialization_is_a_skill_like_any_other(self):
        i = self.hero(self.campaign())
        french = [("language_foreign__french", "language_foreign", "French")]
        errors = self.refused(i, {"language_foreign__french": (None, 80)}, french)
        self.assertEqual([(m.code, m.params["total"]) for m in errors], [("ha_over_cap", 81)])
        self.occ.allocate_batch(ALICE, i, {"language_foreign__french": (None, 79)}, pending=french)
        self.assertEqual(self.get(i).skills["language_foreign__french"], 80)

    def test_7e_cap_off_and_no_campaign_keep_the_99_limit(self):
        for cid in (self.campaign(cap=0), None):
            with self.subTest(campaign=cid):
                i = self.hero(cid)
                self.occ.allocate_batch(ALICE, i, {"listen": (79, None)})
                self.assertEqual(self.get(i).skills["listen"], 99)
                self.assertEqual(codes(self.refused(i, {"listen": (80, None)})), ["batch_over_max"])

    def test_7e_converting_a_hand_entered_value_follows_the_cap(self):
        i = self.hero(self.campaign())
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                          "VALUES (?, 'listen', '', 85, 'manual')", (i,))
        self.conn.commit()
        with self.assertRaises(ValidationError) as cm:
            self.occ.reconcile(ALICE, i, "listen", "convert")
        self.assertEqual(cm.exception.args[0].params["reason"].code, "ha_over_cap")

    # Pulp
    def pulp_hero(self, cid, occupation="pulp_elected_official"):
        return self.hero(cid, ruleset="pulp", occupation=occupation, archetype="adventurer")

    def test_pulp_the_same_table(self):
        i = self.pulp_hero(self.campaign(ruleset="pulp"))
        self.occ.allocate_batch(ALICE, i, {"listen": (60, None), "credit_rating": (90, None)})
        self.assertEqual((self.get(i).skills["listen"], self.get(i).skills["credit_rating"]), (80, 90))
        self.assertEqual(codes(self.refused(i, {"listen": (61, None)})), ["ha_over_cap"])
        self.assertEqual(codes(self.refused(i, {"language_own": (None, 1)})), ["ha_over_cap"])
        check = self.review(i)
        self.assertIn("language_own", [r.key for r in check.rows])
        self.assertEqual(cap_errors(check), [])

    def test_pulp_over_the_cap_is_an_error_at_review(self):
        cid = self.campaign(ruleset="pulp", cap=0)
        i = self.pulp_hero(cid)
        self.occ.allocate_batch(ALICE, i, {"listen": (61, None)})
        self.assertEqual(cap_errors(self.review(i)), [])
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        self.assertEqual(cap_errors(self.review(i)), [("listen", 81, 80, "Night")])

    def test_pulp_archetype_points_count(self):
        i = self.pulp_hero(self.campaign(ruleset="pulp"), occupation="pulp_athlete")      # Climb base 20
        self.occ.allocate_batch(ALICE, i, {"climb": (40, None)})
        with self.assertRaises(ArchetypeRejected) as cm:
            self.occ.allocate_archetype(ALICE, i, {"climb": 21})
        self.assertEqual([(m.code, m.params["total"]) for m in cm.exception.result.errors], [("ha_over_cap", 81)])
        self.occ.allocate_archetype(ALICE, i, {"climb": 20})
        self.assertEqual(self.get(i).skills["climb"], 80)
        # and occupation points on top of archetype points
        self.assertEqual(codes(self.refused(i, {"climb": (41, None)})), ["ha_over_cap"])

    def test_pulp_cap_off_and_no_campaign_keep_the_200_limit(self):
        for cid in (self.campaign(ruleset="pulp", cap=0), None):
            with self.subTest(campaign=cid):
                i = self.pulp_hero(cid)
                self.occ.allocate_batch(ALICE, i, {"listen": (180, None)})
                self.assertEqual(self.get(i).skills["listen"], 200)
                self.assertEqual(codes(self.refused(i, {"listen": (181, None)})), ["pulp_over_limit"])


# --- invariant 4: lowering is always possible --------------------------------------------------------------------
class LoweringTests(Base):
    def test_a_keeper_lowering_the_cap_leaves_the_player_able_to_spend_down(self):
        cid = self.campaign(cap=0)
        i = self.hero(cid)
        self.occ.allocate_batch(ALICE, i, {"listen": (70, None)})            # 90
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        self.occ.allocate_batch(ALICE, i, {"listen": (65, None)})            # 85: lower, accepted
        self.assertEqual(self.get(i).skills["listen"], 85)
        self.assertEqual(cap_errors(self.review(i)), [("listen", 85, 80, "Night")])   # still an error at Review
        self.assertEqual(codes(self.refused(i, {"listen": (71, None)})), ["ha_over_cap"])   # 91: refused
        self.occ.allocate(ALICE, i, "listen", 60)                             # /character allocate: down to 80
        self.assertEqual(cap_errors(self.review(i)), [])


    def test_archetype_points_can_be_lowered_too(self):
        cid = self.campaign(ruleset="pulp", cap=0)
        i = self.hero(cid, ruleset="pulp", occupation="pulp_athlete", archetype="adventurer")
        self.occ.allocate_batch(ALICE, i, {"climb": (40, None)})
        self.occ.allocate_archetype(ALICE, i, {"climb": 30})                  # 90
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        self.occ.allocate_archetype(ALICE, i, {"climb": 25})                  # 85: lower, accepted
        self.assertEqual(self.get(i).skills["climb"], 85)
        with self.assertRaises(ArchetypeRejected):
            self.occ.allocate_archetype(ALICE, i, {"climb": 31})              # 91: refused

    def test_hand_entered_values_and_finished_investigators_are_not_capped(self):
        i = self.hero(self.campaign(), occupation=None)                       # a draft with no occupation
        self.inv.set_skill(ALICE, i, "listen", 90)
        self.assertEqual(self.get(i).skills["listen"], 90)
        self.inv.finalize(ALICE, i)
        self.inv.set_skill(ALICE, i, "spot_hidden", 95)
        self.assertEqual(self.get(i).skills["spot_hidden"], 95)


# --- invariant 5: read live -----------------------------------------------------------------------------------
class LiveTests(Base):
    def test_the_keepers_change_shows_on_the_next_review_and_changes_no_investigator_row(self):
        cid = self.campaign(cap=0)
        i = self.hero(cid)
        self.occ.allocate_batch(ALICE, i, {"listen": (70, None)})
        before = (self.rev(i), list(self.conn.execute("SELECT * FROM investigators WHERE investigator_id=?", (i,))))
        self.assertEqual(cap_errors(self.review(i)), [])
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        self.assertEqual(cap_errors(self.review(i)), [("listen", 90, 80, "Night")])
        self.camps.set_rules(KEEPER, cid, skill_cap=95)
        self.assertEqual(cap_errors(self.review(i)), [])
        self.assertEqual(codes(self.refused(i, {"listen": (76, None)})), ["ha_over_cap"])     # the next form: 96 > 95
        self.assertEqual((self.rev(i), list(self.conn.execute("SELECT * FROM investigators WHERE investigator_id=?",
                                                               (i,)))), before)

    def test_an_archived_or_gone_campaign_means_no_campaign(self):
        cid = self.campaign()
        i = self.hero(cid)
        self.conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (cid,))
        self.conn.commit()
        cr = creation_rules(self.conn, self.get(i))
        self.assertEqual((cr.campaign, cr.cap, cr.talents), (None, None, None))      # Ha3: by hand, not another call
        self.occ.allocate_batch(ALICE, i, {"listen": (79, None)})             # 99: no cap
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self.conn.execute("DELETE FROM campaigns WHERE campaign_id=?", (cid,))
        self.conn.commit()
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.assertIsNone(creation_rules(self.conn, self.get(i)).campaign)


# --- invariant 7: the campaign control (service) --------------------------------------------------------------
class CampaignControlTests(Base):
    def test_saving_raises_the_revision_by_one(self):
        a, b = self.campaign("Alpha"), self.campaign("Beta")
        i = self.hero(a)
        r = self.rev(i)
        inv = self.camps.set_creation_campaign(ALICE, i, b, guild_id=GUILD, expect_rev=r)
        self.assertEqual((inv.creation_campaign_id, self.rev(i)), (b, r + 1))
        inv = self.camps.set_creation_campaign(ALICE, i, None, guild_id=GUILD, expect_rev=r + 1)
        self.assertEqual((inv.creation_campaign_id, self.rev(i)), (None, r + 2))

    def test_an_out_of_date_screen_saves_nothing(self):
        a, b = self.campaign("Alpha"), self.campaign("Beta")
        i = self.hero(a)
        r = self.rev(i)
        self.inv.update_bio(ALICE, i, notes="elsewhere")
        with self.assertRaises(StaleScreen):
            self.camps.set_creation_campaign(ALICE, i, b, guild_id=GUILD, expect_rev=r)
        self.assertEqual((self.get(i).creation_campaign_id, self.rev(i)), (a, r + 1))

    def test_a_finished_investigator_is_refused(self):
        a, b = self.campaign("Alpha"), self.campaign("Beta")
        i = self.hero(a, occupation=None)
        self.inv.finalize(ALICE, i)
        r = self.rev(i)
        with self.assertRaises(InvalidState) as cm:
            self.camps.set_creation_campaign(ALICE, i, b, guild_id=GUILD, expect_rev=r)
        self.assertEqual(cm.exception.args[0].code, "not_draft")
        self.assertEqual((self.get(i).creation_campaign_id, self.rev(i)), (a, r))

    def test_a_campaign_outside_the_players_list_is_refused(self):
        here = self.campaign("Here")
        elsewhere = self.campaign("Elsewhere", guild=OTHER_GUILD)
        i = self.hero(here)
        r = self.rev(i)
        with self.assertRaises(NotFound) as cm:
            self.camps.set_creation_campaign(ALICE, i, elsewhere, guild_id=GUILD, expect_rev=r)
        self.assertEqual(cm.exception.args[0].code, "ha_campaign_not_choosable")
        self.assertEqual((self.get(i).creation_campaign_id, self.rev(i)), (here, r))
        self.camps.invite(KEEPER, elsewhere, ALICE)                          # invited: in the list everywhere
        self.camps.set_creation_campaign(ALICE, i, elsewhere, guild_id=GUILD, expect_rev=r)
        self.assertEqual(self.get(i).creation_campaign_id, elsewhere)
        with self.assertRaises(NotFound):                                    # someone else's investigator
            self.camps.set_creation_campaign(BOB, i, here, guild_id=GUILD)

    def test_the_list_a_player_chooses_from(self):
        b = self.campaign("beta")
        a = self.campaign("Alpha")
        far = self.campaign("Far", guild=OTHER_GUILD)
        member = self.campaign("Member", guild=OTHER_GUILD)
        self.camps.invite(KEEPER, member, ALICE)
        archived = self.campaign("Archived")
        self.conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (archived,))
        self.conn.commit()
        self.assertEqual([c.id for c in self.camps.creation_campaigns(ALICE, GUILD)], [a, b, member])
        self.assertEqual([c.id for c in self.camps.creation_campaigns(ALICE, None)], [member])   # a direct message
        self.assertNotIn(far, [c.id for c in self.camps.creation_campaigns(ALICE, GUILD)])
        view = self.camps.creation_view(a)
        self.assertEqual((view.name, view.ruleset, view.allow_other_ruleset, view.skill_cap, view.pulp_talents),
                         ("Alpha", "coc7e", False, 80, 2))
        self.assertIsNone(self.camps.creation_view(archived))


# --- invariant 8: the campaign's number of talents ---------------------------------------------------------------
class TalentsTests(Base):
    def test_a_pulp_campaigns_number_decides_the_talents(self):
        cid = self.campaign(ruleset="pulp", pulp_talents=3)
        i = self.hero(cid, ruleset="pulp", occupation="pulp_elected_official", archetype="adventurer")
        self.assertEqual(self.get(i).creation_talents, 2)                    # the hero's own setting
        self.assertEqual(talents_in_force(self.conn, self.get(i)), 3)
        self.pulp.set_creation_talents(ALICE, i, THREE[:2])
        self.assertIn("talents_too_few", codes(self.review(i).errors))      # 2 of 3
        self.pulp.set_creation_talents(ALICE, i, THREE)                      # the step takes 3
        self.assertNotIn("talents_too_few", codes(self.review(i).errors))
        self.assertNotIn("warn_talents_over", codes(self.review(i).warnings))

    def test_finish_keeps_the_number_and_joining_raises_no_talent_note(self):
        cid = self.campaign(ruleset="pulp", pulp_talents=3)
        i = self.hero(cid, ruleset="pulp", occupation=None, archetype="adventurer")
        self.pulp.set_creation_talents(ALICE, i, THREE)
        done = self.inv.finalize(ALICE, i)
        self.assertEqual((done.status, done.creation_talents), ("ready", 3))
        self.camps.invite(KEEPER, cid, ALICE)
        self.assertEqual(self.camps.join(ALICE, cid, i), "active")
        self.assertNotIn("join_talents_differ", codes(self.camps.join_warnings(cid, self.get(i))))

    def test_no_campaign_or_a_7e_campaign_leaves_the_heros_own_setting(self):
        seven = self.campaign(ruleset="coc7e", other_rulesets=None, allow_other_ruleset=True, pulp_talents=3)
        for cid in (None, seven):
            with self.subTest(campaign=cid):
                i = self.hero(cid, ruleset="pulp", occupation=None, archetype="adventurer")
                self.assertEqual(talents_in_force(self.conn, self.get(i)), 2)
                with self.assertRaises(ValidationError):
                    self.pulp.set_creation_talents(ALICE, i, THREE)


# --- invariant 9: the join note ------------------------------------------------------------------------------------
class JoinNoteTests(Base):
    def finished(self, skills):
        i = self.hero(occupation=None)
        self.inv.finalize(ALICE, i)
        for key, value in skills.items():
            self.inv.set_skill(ALICE, i, key, value)
        return i

    def join(self, cid, i):
        self.camps.invite(KEEPER, cid, ALICE)
        self.camps.join(ALICE, cid, i)
        notes = [m for m in self.camps.join_warnings(cid, self.get(i)) if m.code == "ha_join_over_cap"]
        reason = self.conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND kind='join'",
                                   (cid,)).fetchone()[0]
        return notes, reason

    def test_a_skill_over_the_cap_is_noted_and_recorded_with_the_join(self):
        i = self.finished({"library_use": 85})                               # base 20
        notes, reason = self.join(self.campaign(), i)
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0].params["cap"], str(notes[0].params["skills"])), (80, "Library Use 85"))
        self.assertIn("Library Use 85", reason)

    def test_cap_off_no_note(self):
        notes, reason = self.join(self.campaign(cap=0), self.finished({"library_use": 85}))
        self.assertEqual((notes, reason), ([], None))

    def test_credit_rating_alone_no_note(self):
        notes, reason = self.join(self.campaign(), self.finished({"credit_rating": 90}))
        self.assertEqual((notes, reason), ([], None))


# --- creation itself: the stored campaign, the ruleset warning -----------------------------------------------------
class CreateServiceTests(Base):
    def test_create_stores_the_campaign_at_insert(self):
        cid = self.campaign()
        inv = self.inv.create(ALICE, "Ada", "coc7e", creation_campaign_id=cid)
        self.assertEqual((inv.creation_campaign_id, inv.rev), (cid, 0))
        self.assertIsNone(self.inv.create(ALICE, "Bea", "coc7e").creation_campaign_id)

    def test_a_draft_of_another_ruleset_gets_a_warning_not_an_error(self):
        cid = self.campaign(ruleset="pulp")
        i = self.hero(cid)                                                    # a 7e draft for a Pulp campaign
        check = self.review(i)
        self.assertIn("ha_warn_ruleset", codes(check.warnings))
        self.assertNotIn("ha_warn_ruleset", codes(check.errors))
        self.camps.set_rules(KEEPER, cid, allow_other_ruleset=True)
        self.assertNotIn("ha_warn_ruleset", codes(self.review(i).warnings))


# --- the Discord layer: /character create (invariant 6), the screens (5, 7, 8), what is shown (H7), limits (10) ----
try:
    from tests.test_discord_layer import HAVE_DISCORD, FakeFollowup, FakeResponse, as_discord, set_input
    from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

D_ALICE, D_KEEPER = 111111111111111111, 333333333333333333
D_GUILD = 900000000000000001
LOUNGE, DM = 6001, 6999
LANGS = ("en", "zh", "both")


def interaction(user, guild=D_GUILD, channel=LOUNGE):
    return SimpleNamespace(id=next(_IDS), user=SimpleNamespace(id=user, display_name="User"), guild_id=guild,
                           channel_id=channel, response=FakeResponse(), followup=FakeFollowup(), locale=None,
                           message=None, namespace=SimpleNamespace())


_IDS = iter(range(10 ** 6, 10 ** 7))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.addCleanup(self.env.stop)
        from apps.discord_bot.campaign_cog import CampaignCog, KeeperCog
        from apps.discord_bot.characters_cog import CharacterCog
        from apps.discord_bot.main import CocBot, register_commands
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.bot = CocBot(db_path=self.db)
        self.chars, self.camp_cog, self.keeper = (CharacterCog(self.bot, self.db), CampaignCog(self.bot, self.db),
                                                  KeeperCog(self.bot, self.db))
        for cog in (self.chars, self.camp_cog, self.keeper):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)
        self.addCleanup(lambda: self.loop.run_until_complete(self.bot.close()))

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def make():
            return factory()
        return self.arun(make())

    def conn(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def ctx(self, lang="en", user=D_ALICE, guild=D_GUILD, channel=LOUNGE):
        from apps.discord_bot.views import Ctx
        return Ctx(self.db, user, guild, lang, channel)

    def campaign(self, name, channel=None, guild=D_GUILD, **rules):
        with self.conn() as conn:
            svc = CampaignService(conn)
            cid = svc.create(D_KEEPER, name, channel_id=channel, guild_id=guild if channel else None).id
            if rules:
                svc.set_rules(D_KEEPER, cid, **rules)
        return cid

    def invite(self, cid, user=D_ALICE):
        with self.conn() as conn:
            CampaignService(conn).invite(D_KEEPER, cid, user)

    def heroes(self):
        with self.conn() as conn:
            return InvestigatorService(conn).list(D_ALICE)

    def create(self, *args, guild=D_GUILD, channel=LOUNGE, name="Ada"):
        """/character create, then its form submitted. (modal or None, the reply to the command or to the form)."""
        it = interaction(D_ALICE, guild, channel)
        self.arun(self.chars.create.callback(self.chars, it, *args))
        kind, a, kw = it.response.calls[0]
        if kind != "send_modal":
            return None, (kind, a, kw)
        modal = a[0]
        set_input(modal.name_input, name)
        it2 = interaction(D_ALICE, guild, channel)
        self.arun(modal.on_submit(it2))
        return modal, it2.response.calls[0]

    def made_for(self, name="Ada"):
        return next(i for i in self.heroes() if i.name == name).creation_campaign_id

    # --- invariant 6: which campaign a new draft gets -----------------------------------------------------------
    def test_create_1_the_option(self):
        a, b = self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        _, (_, _, kw) = self.create(None, str(b), channel=7001)              # the option wins over the channel
        self.assertEqual(self.made_for(), b)
        self.assertIn("Made for campaign **Beta**: starting skills capped at 80.", kw["content"])
        self.assertIn("**Campaign**", kw["content"])

    def test_create_1_no_campaign_option(self):
        self.campaign("Alpha", 7001)
        _, (_, _, kw) = self.create(None, "none", channel=7001)
        self.assertIsNone(self.made_for())
        self.assertIn("Made for no campaign: no cap on starting skills.", kw["content"])

    def test_create_2_the_channels_campaign(self):
        a, _ = self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        self.create(channel=7001)
        self.assertEqual(self.made_for(), a)

    def test_create_3_the_servers_only_campaign(self):
        a = self.campaign("Alpha", 7001)
        self.campaign("Elsewhere", 8001, guild=D_GUILD + 1)
        self.create(channel=LOUNGE)
        self.assertEqual(self.made_for(), a)

    def test_create_4_none_with_two_campaigns(self):
        self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        _, (_, _, kw) = self.create(channel=LOUNGE)
        self.assertIsNone(self.made_for())
        self.assertIn("No campaign was chosen, and there are 2 campaigns you could make it for here", kw["content"])

    def test_create_in_a_direct_message(self):
        a, b = self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        self.invite(a)
        self.create(guild=None, channel=DM, name="One")                       # the only one: (3)
        self.assertEqual(self.made_for("One"), a)
        self.invite(b)
        self.create(guild=None, channel=DM, name="Two")                       # two: (4) none
        self.assertIsNone(self.made_for("Two"))
        self.create(None, str(b), guild=None, channel=DM, name="Three")       # the option: (1)
        self.assertEqual(self.made_for("Three"), b)
        other = self.campaign("Other", 7003)                                  # a server's, not a member's
        modal, (kind, args, _) = self.create(None, str(other), guild=None, channel=DM, name="Four")
        self.assertIsNone(modal)
        self.assertEqual(kind, "send_message")
        self.assertIn("cannot be chosen here", args[0])
        self.assertNotIn("Four", [i.name for i in self.heroes()])

    def test_create_takes_the_campaigns_ruleset(self):
        self.campaign("Pulp night", 7001, ruleset="pulp")
        modal, (_, _, kw) = self.create(channel=7001)
        self.assertEqual(modal.ruleset, "pulp")
        self.assertEqual(self.heroes()[0].ruleset, "pulp")
        self.assertIn("Made for campaign **Pulp night**", kw["content"])

    def test_create_refuses_a_ruleset_the_campaign_does_not_take(self):
        from apps.discord_bot.characters_cog import app_commands
        pulp = app_commands.Choice(name="Pulp Cthulhu", value="pulp")
        cid = self.campaign("Seven", 7001, ruleset="coc7e")
        modal, (kind, args, _) = self.create(pulp, channel=7001)
        self.assertIsNone(modal)                                              # no form
        self.assertEqual(kind, "send_message")
        self.assertIn("takes no investigator of another ruleset", args[0])
        self.assertEqual(self.heroes(), [])                                   # no row
        with self.conn() as conn:
            CampaignService(conn).set_rules(D_KEEPER, cid, allow_other_ruleset=True)
        modal, _ = self.create(pulp, channel=7001)
        self.assertEqual((modal.ruleset, self.made_for()), ("pulp", cid))

    def test_create_with_no_campaign_to_choose_says_nothing_new(self):
        _, (_, _, kw) = self.create(channel=LOUNGE)
        self.assertIsNone(self.made_for())
        self.assertNotIn("ampaign", kw["content"])                            # as before lane Ha

    def test_create_option_autocomplete(self):
        self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        it = interaction(D_ALICE)
        found = self.arun(self.chars.campaign_autocomplete(it, "be"))
        self.assertEqual([c.name for c in found][0], "No campaign")
        self.assertEqual([c.name.split(" (#")[0] for c in found][1:], ["Beta"])

    # --- the campaign control (H5) and invariant 7 on the screen -----------------------------------------------------
    def draft(self, cid=None, ruleset="coc7e", name="Ada", occupation=None, archetype=None):
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            i = svc.create(D_ALICE, name, ruleset, creation_campaign_id=cid).id
            if archetype:
                PulpService(conn).set_archetype(D_ALICE, i, archetype, "DEX")
            svc.set_characteristics(D_ALICE, i, PULP_FULL if ruleset == "pulp" else FULL)
            if occupation:
                CreationService(conn).set_occupation(D_ALICE, i, occupation)
        return i

    def click(self, callback, *args):
        it = interaction(D_ALICE)
        self.arun(as_discord(callback, it, *args))
        return it.response.calls[0]

    def test_the_campaign_screen_from_the_editor(self):
        from apps.discord_bot.campaign_choice_views import CampaignChoiceView
        from apps.discord_bot.views import EditorView, render_panel
        a, b = self.campaign("Alpha", 7001), self.campaign("Beta", 7002, ruleset="pulp")
        i = self.draft(a)
        _, editor = self.build(lambda: render_panel(self.ctx(), i))
        _, _, kw = self.click(editor.campaign_button.callback)
        view = kw["view"]
        self.assertIsInstance(view, CampaignChoiceView)
        self.assertEqual([(o.label, o.default) for o in view.campaign_select.options],
                         [("No campaign", False), ("Alpha", True), ("Beta", False)])
        self.assertIn("**Now:** Alpha · starting skills capped at 80", kw["embed"].description)
        _, _, kw = self.click(view.choose, str(b))
        self.assertEqual(kw["content"], "Saved: made for campaign **Beta** (starting skills capped at 80).")
        self.assertIn("plays Pulp Cthulhu; this investigator uses Call of Cthulhu 7e", kw["embed"].description)
        self.assertIn("**Rules**", kw["embed"].description)
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(D_ALICE, i).ruleset, "coc7e")      # no switch
        _, _, kw = self.click(kw["view"].choose, "none")
        self.assertEqual(kw["content"], "Saved: made for no campaign (no cap on starting skills).")
        _, _, kw = self.click(kw["view"].back_button.callback)
        self.assertIsInstance(kw["view"], EditorView)

    def test_the_campaign_screen_from_pulp_options_and_the_campaigns_talents(self):
        from apps.discord_bot.campaign_choice_views import CampaignChoiceView
        from apps.discord_bot.pulp_creation_views import PulpOptionsView, render_options
        cid = self.campaign("Night", 7001, ruleset="pulp", pulp_talents=3)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer")
        embed, view = self.build(lambda: render_options(self.ctx(), i))
        self.assertTrue(view.talents_select.disabled)
        self.assertEqual(view.talents_select.placeholder, "Talents at creation: 3 (set by the campaign)")
        self.assertIn("**Talents at creation:** 3, set by campaign **Night**", embed.description)
        _, _, kw = self.click(view.campaign_button.callback)
        self.assertIsInstance(kw["view"], CampaignChoiceView)
        _, _, kw = self.click(kw["view"].back_button.callback)
        self.assertIsInstance(kw["view"], PulpOptionsView)
        # the Talents step takes the campaign's number
        from apps.discord_bot.creation_views import render_step
        embed, view = self.build(lambda: render_step(self.ctx(), i, "talents"))
        self.assertEqual(view.n, 3)
        self.assertIn("This hero takes **3** talents at creation, as campaign **Night** sets it.", embed.description)

    def test_a_finished_investigator_has_no_campaign_button_and_its_screen_refuses(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.views import render_panel
        cid = self.campaign("Alpha", 7001)
        i = self.draft(cid)
        _, editor = self.build(lambda: render_panel(self.ctx(), i))
        with self.conn() as conn:
            InvestigatorService(conn).finalize(D_ALICE, i)
        _, finished = self.build(lambda: render_panel(self.ctx(), i))
        self.assertNotIn(finished.campaign_button, finished.children)
        with self.assertRaises(InvalidState):
            self.build(lambda: render_campaign_choice(self.ctx(), i))
        kind, args, _ = self.click(editor.campaign_button.callback)            # an editor drawn before: refused
        self.assertEqual(kind, "send_message")
        self.assertIn("only available while the investigator is a draft", args[0])

    # --- invariant 5 on the screens, H7 --------------------------------------------------------------------------
    def test_the_header_line_and_the_help_text_follow_the_keeper_live(self):
        from apps.discord_bot.creation_views import render_step
        cid = self.campaign("Night", 7001)
        i = self.draft(cid, occupation="government_officials")
        with self.conn() as conn:
            before = conn.execute("SELECT rev FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "allocation"))
        self.assertEqual(embed.footer.text, "Changes save immediately · resume any time from the sheet editor"
                         "\nMade for campaign Night · starting skills capped at 80")        # Ha3: written by hand
        how = next(f.value for f in embed.fields if f.name == "How")
        self.assertIn("Max 80 per skill with points (campaign **Night**)", how)
        self.assertNotIn("Max 99", how)
        it = interaction(D_KEEPER)
        self.arun(self.keeper.rules.callback(self.keeper, it, campaign=str(cid), skill_cap=90))
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "allocation"))
        self.assertTrue(embed.footer.text.endswith("Made for campaign Night · starting skills capped at 90"))
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "review"))
        self.assertTrue(embed.footer.text.endswith("Made for campaign Night · starting skills capped at 90"))
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT rev FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0],
                             before)
        plain = self.draft(None, name="Bea", occupation="government_officials")
        embed, _ = self.build(lambda: render_step(self.ctx(), plain, "allocation"))
        self.assertEqual(embed.footer.text, "Changes save immediately · resume any time from the sheet editor")
        how = next(f.value for f in embed.fields if f.name == "How")
        self.assertIn("Max 99 per skill", how)

    def test_the_sheet_says_which_campaign_in_any_channel(self):
        from apps.discord_bot.views import sheet_embed
        cid = self.campaign("Night", 7001)
        i = self.draft(cid)
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            fields = {f.name: f.value for f in sheet_embed(svc, svc.get(D_ALICE, i), None, None, "en").fields}
            self.assertEqual(fields["Made for"], "Campaign **Night** · starting skills capped at 80")
            svc.finalize(D_ALICE, i)
            fields = {f.name: f.value for f in sheet_embed(svc, svc.get(D_ALICE, i), D_GUILD, 7001, "en").fields}
            self.assertEqual(fields["Made for"], "Campaign **Night**")
            plain = self.draft(None, name="Bea")
            self.assertNotIn("Made for", {f.name for f in sheet_embed(svc, svc.get(D_ALICE, plain), None).fields})

    def test_keeper_rules_info_and_roster_show_the_cap(self):
        from apps.discord_bot.keeper_views import render_roster
        cid = self.campaign("Night", 7001)
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it))
        self.assertIn("starting skills capped at 80", it.response.calls[0][1][0])
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it, skill_cap=0))
        self.assertIn("no cap on starting skills", it.response.calls[0][1][0])
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it, skill_cap=29))
        self.assertIn("⚠️", it.response.calls[0][1][0])
        for ruleset in ("pulp", "coc7e"):
            it = interaction(D_KEEPER, channel=7001)
            self.arun(self.keeper.rules.callback(self.keeper, it, ruleset=SimpleNamespace(value=ruleset), skill_cap=75))
            it = interaction(D_ALICE, channel=7001)
            self.arun(self.camp_cog.info.callback(self.camp_cog, it))
            self.assertIn("starting skills capped at 75", it.response.calls[0][2]["embed"].description)
            embed, _ = self.build(lambda: render_roster(self.ctx(user=D_KEEPER, channel=7001), cid))
            self.assertIn("starting skills capped at 75", embed.footer.text)

    # --- invariant 10: limits in every language ----------------------------------------------------------------
    def test_every_new_screen_within_limits_in_every_language(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.creation_views import render_step
        from apps.discord_bot.pulp_creation_views import render_options
        from apps.discord_bot.views import render_panel
        long = "N" * 78
        cids = [self.campaign(f"{long}{n:02d}", 7100 + n, ruleset="pulp" if n % 2 else "coc7e", pulp_talents=3)
                for n in range(30)]
        seven = self.draft(cids[0], occupation="government_officials", name="Seven")
        pulp = self.draft(cids[1], ruleset="pulp", archetype="adventurer", occupation="pulp_elected_official",
                          name="Pulp")
        for lang in LANGS:
            with self.subTest(lang=lang):
                for i in (seven, pulp):
                    embed, view = self.build(lambda: render_campaign_choice(self.ctx(lang), i))
                    check_view_limits(self, view)
                    check_embed_limits(self, embed)
                    self.assertEqual(len(view.campaign_select.options), 25)
                    embed, view = self.build(lambda: render_panel(self.ctx(lang), i))
                    check_view_limits(self, view)
                    check_embed_limits(self, embed)
                    for b in view.children:
                        self.assertLessEqual(len(b.label), 20)
                    for step in ("allocation", "review"):
                        embed, view = self.build(lambda: render_step(self.ctx(lang), i, step))
                        check_view_limits(self, view)
                        check_embed_limits(self, embed)
                embed, view = self.build(lambda: render_options(self.ctx(lang), pulp))
                check_view_limits(self, view)
                check_embed_limits(self, embed)
                embed, view = self.build(lambda: render_step(self.ctx(lang), pulp, "talents"))
                check_view_limits(self, view)
                check_embed_limits(self, embed)
                if lang == "en":
                    embed, view = self.build(lambda: render_campaign_choice(self.ctx(lang), seven))
                    self.assertIsNone(CJK.search(embed.description + view.campaign_select.placeholder))


    # =================================================================================================================
    # lane Ha2 (fix round after the first review). Expected values written by hand from the brief.
    # =================================================================================================================
    def lang(self, user, lang):
        from cocbot.preferences import set_language
        with self.conn() as conn:
            set_language(conn, user, lang)

    def talents_screen(self, i):
        from apps.discord_bot.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(), i, "talents"))[1]

    def review_of(self, i):
        with self.conn() as conn:
            return CreationService(conn).check_for(InvestigatorService(conn).get(D_ALICE, i))

    # --- Z1: taking talents away is always possible --------------------------------------------------------------
    def check_coming_down(self, number):
        cid = self.campaign("Beta", 7001, ruleset="pulp", pulp_talents=3)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer", occupation="pulp_elected_official")
        with self.conn() as conn:
            PulpService(conn).set_creation_talents(D_ALICE, i, ["endurance", "hardened", "alert"])
            CampaignService(conn).set_rules(D_KEEPER, cid, pulp_talents=number)
        view = self.talents_screen(i)
        held = {t: s for t, s in view.table_selects.items() if any(o.default for o in s.options)}
        self.assertEqual(sorted(held), ["combat", "mental", "physical"])
        for s in held.values():                                   # usable for removal, even at 0
            self.assertFalse(s.disabled)
        self.assertIn("warn_talents_over", codes(self.review_of(i).warnings))
        steps = [("physical", ["hardened", "alert"]), ("mental", ["alert"]), ("combat", [])][:3 - number]
        for table, left in steps:
            kind, _, kw = self.click(self.talents_screen(i).save_table, table, [])
            self.assertEqual(kind, "edit_message")
            with self.conn() as conn:
                from apps.discord_bot.pulp_creation_views import creation_talents
                self.assertEqual(creation_talents(conn, i), left)
            # Ha3: one held over 0 is the singular warning, a code of its own
            warned = bool({"warn_talents_over", "ha_warn_talents_over_1"} & set(codes(self.review_of(i).warnings)))
            self.assertEqual(warned, len(left) > number)      # the warning goes when the number is reached
            if len(left) > number:                            # adding while above the number: refused (Ha3: what to do)
                kind, args, _ = self.click(self.talents_screen(i).save_table, "miscellaneous", ["gadget"])
                self.assertEqual(kind, "send_message")
                self.assertEqual(args[0], f"⚠️ Nothing was saved: this hero holds more talents than its number now "
                                          f"({number}), so none can be added. Take talents away first.")
        if number:                                            # at the number, adding is still refused (Ha3: singular)
            kind, args, _ = self.click(self.talents_screen(i).save_table, "miscellaneous", ["gadget"])
            self.assertEqual(args[0], "⚠️ At most 1 talent may be chosen.")
        return i

    def test_z1_three_talents_come_down_to_a_lowered_one_through_the_step(self):
        self.check_coming_down(1)

    def test_z1_three_talents_come_down_to_a_lowered_zero_through_the_step(self):
        i = self.check_coming_down(0)
        view = self.talents_screen(i)                            # nothing held, 0 in force: as before, all closed
        self.assertEqual([s.disabled for s in view.table_selects.values()], [True, True, True, True])

    # --- Z2: lists of skills over a cap are bounded ----------------------------------------------------------------
    def finished_with_languages(self, name):
        i = self.draft(None, name=name)
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            svc.finalize(D_ALICE, i)
            for n in range(1, 61):                                # 60 named Language specializations at 85
                svc.set_skill(D_ALICE, i, f"Language ({'L' * 22}{n:02d})", 85)
        return i

    def history_reason(self, cid):
        with self.conn() as conn:
            return conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND kind='join'",
                                (cid,)).fetchone()[0]

    def assert_bounded_history(self, cid):
        import re
        reason = self.history_reason(cid)
        self.assertLessEqual(len(reason), 200)
        m = re.search(r" and (\d+) more$", reason)
        self.assertIsNotNone(m, reason)
        named = reason.split(": ", 1)[1].rsplit(" and ", 1)[0].split(", ")
        self.assertLessEqual(len(named), 8)
        self.assertEqual(len(named) + int(m.group(1)), 60)
        for n in named:
            self.assertRegex(n, r"^Language \(L{22}\d\d\) 85$")    # whole names, never a cut word

    def test_z2_a_long_join_note_fits_every_place_it_goes(self):
        from apps.discord_bot.keeper_views import RequestView, render_request
        long = "N" * 78
        c1, c2, c3 = (self.campaign(f"{long}0{n}", 7000 + n) for n in (1, 2, 3))
        h1, h2, h3 = (self.finished_with_languages(name) for name in ("One", "Two", "Three"))
        self.lang(D_ALICE, "both")
        self.lang(D_KEEPER, "both")
        tail = "and 52 more"
        # a direct join by an invited player
        self.invite(c1)
        it = interaction(D_ALICE, channel=7001)
        self.arun(self.camp_cog.join.callback(self.camp_cog, it, "One", str(c1)))
        text = it.response.calls[0][1][0] if it.response.calls[0][1] else it.response.calls[0][2]["content"]
        self.assertLessEqual(len(text), 2000)
        self.assertIn(tail, text)
        # Ha3: the eight it names, by hand: the first eight of the sixty, each once in each language's line
        eight = ", ".join(f"Language ({'L' * 22}{n:02d}) 85" for n in range(1, 9))
        self.assertIn(eight + " and 52 more", text)
        for n in range(1, 9):
            self.assertEqual(text.count(f"({'L' * 22}{n:02d}) 85"), 2, n)         # the English line and the Chinese
        self.assert_bounded_history(c1)
        # a request, its screen, approved from it
        it = interaction(D_ALICE, channel=7002)
        self.arun(self.camp_cog.join.callback(self.camp_cog, it, "Two", str(c2)))
        text = it.response.calls[0][1][0] if it.response.calls[0][1] else it.response.calls[0][2]["content"]
        self.assertLessEqual(len(text), 2000)
        self.assertIn(tail, text)
        keeper = self.ctx("both", user=D_KEEPER, channel=7002)
        embed, view = self.build(lambda: render_request(keeper, c2, str(D_ALICE)))
        check_embed_limits(self, embed)
        check_view_limits(self, view)
        self.assertIn(tail, embed.description)
        it = interaction(D_KEEPER, channel=7002)
        self.arun(view._approve(it))
        content = it.response.calls[0][2]["content"]
        self.assertLessEqual(len(content), 2000)
        self.assertIn(tail, content)
        self.assert_bounded_history(c2)
        # a request approved with /keeper invite
        it = interaction(D_ALICE, channel=7003)
        self.arun(self.camp_cog.join.callback(self.camp_cog, it, "Three", str(c3)))
        it = interaction(D_KEEPER, channel=7003)
        self.arun(self.keeper.invite.callback(self.keeper, it, SimpleNamespace(id=D_ALICE), str(c3)))
        text = it.response.calls[0][1][0] if it.response.calls[0][1] else it.response.calls[0][2]["content"]
        self.assertLessEqual(len(text), 2000)
        self.assertIn(tail, text)
        self.assert_bounded_history(c3)

    def test_z2_review_and_the_finish_refusal_are_bounded(self):
        from apps.discord_bot.creation_views import render_step
        from apps.discord_bot.views import error_text
        name = "C" * 80
        cid = self.campaign(name, 7001, skill_cap=0)
        i = self.draft(cid, occupation="government_officials")
        occupation = {"charm": 16, "history": 26, "intimidate": 16, "fast_talk": 26, "listen": 11, "persuade": 21,
                      "psychology": 21}                       # each to 31
        interest = {"brawl": 6, "climb": 11, "drive_auto": 11, "first_aid": 1, "jump": 11, "library_use": 11,
                    "spot_hidden": 6, "stealth": 11, "swim": 11, "throw": 11, "handgun": 11, "rifle_shotgun": 6,
                    "natural_world": 21}                      # each to 31
        with self.conn() as conn:
            proposals = dict({k: (v, None) for k, v in occupation.items()},
                             **{k: (None, v) for k, v in interest.items()}, credit_rating=(50, None))
            CreationService(conn).allocate_batch(D_ALICE, i, proposals)
            CampaignService(conn).set_rules(D_KEEPER, cid, skill_cap=30)
        check = self.review_of(i)
        capped = [m for m in check.errors if m.code == "ha_over_cap_review"]
        self.assertEqual(len(capped), 1)                       # ONE error for the 20 skills
        named, more = listed(capped[0].params["skills"])
        # Ha3: the eight it names, by hand: the occupation's skills in its order (Language (Own) has no points), then
        # the first of the others
        self.assertEqual((named, more), ([("charm", 31), ("history", 31), ("intimidate", 31), ("fast_talk", 31),
                                          ("listen", 31), ("persuade", 31), ("psychology", 31), ("brawl", 31)], 12))
        for lang in LANGS:
            with self.subTest(lang=lang):
                embed, view = self.build(lambda: render_step(self.ctx(lang), i, "review"))
                check_embed_limits(self, embed)
                check_view_limits(self, view)
                self.assertTrue(view.finish_btn.disabled)          # it still blocks Finish
        self.assertIn("Over 30, the cap on starting skills of campaign **" + name + "**: ",
                      self.build(lambda: render_step(self.ctx("en"), i, "review"))[0].description)
        self.assertIn(" and 12 more. Lower their points.",
                      self.build(lambda: render_step(self.ctx("en"), i, "review"))[0].description)
        review_en = self.build(lambda: render_step(self.ctx("en"), i, "review"))[0].description
        self.assertIn(": Charm 31, History 31, Intimidate 31, Fast Talk 31, Listen 31, Persuade 31, Psychology 31, "
                      "Brawl 31 and 12 more.", review_en)                       # Ha3: written by hand
        for skill in ("Charm", "History", "Intimidate", "Fast Talk", "Listen", "Persuade", "Psychology", "Brawl"):
            self.assertEqual(review_en.count(f"{skill} 31"), 1, skill)            # each once
        with self.conn() as conn:
            try:
                InvestigatorService(conn).finalize(D_ALICE, i, confirm_unspent=True)
            except InvalidState as e:
                refusal = e
        self.assertEqual(refusal.args[0].code, "not_finished")
        text = error_text(refusal, self.ctx("both"))
        self.assertLessEqual(len(text), 2000)
        self.assertIn("and 12 more", text)
        self.assertIn("另有 12 项", text)

    # --- Z3: a finished hero is not governed by creation rules ----------------------------------------------------
    def random_talents_text(self):
        from apps.discord_bot.pulp_cog import PulpCog
        cog = PulpCog(self.bot, self.db)
        it = interaction(D_ALICE)
        self.arun(cog.table.callback(cog, it, SimpleNamespace(value="random_talents", name="random_talents")))
        kind, args, kw = it.response.calls[0]
        return args[0] if args else kw.get("content", "")

    def acting(self, i):
        with self.conn() as conn:
            InvestigatorService(conn).select(D_ALICE, i, D_GUILD)

    def test_z3_random_talents_take_the_number_in_force(self):
        cid = self.campaign("Night", 7001, ruleset="pulp", pulp_talents=3)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer")       # its own setting: 2
        self.acting(i)
        self.assertEqual(self.random_talents_text().count("• "), 3)      # a draft: the campaign's 3
        with self.conn() as conn:
            PulpService(conn).set_creation_talents(D_ALICE, i, ["endurance", "hardened", "alert"])
            done = InvestigatorService(conn).finalize(D_ALICE, i)
            self.assertEqual(done.creation_talents, 3)
            CampaignService(conn).set_rules(D_KEEPER, cid, pulp_talents=1)
            self.assertEqual(talents_in_force(conn, InvestigatorService(conn).get(D_ALICE, i)), 3)
        self.assertEqual(self.random_talents_text().count("• "), 3)      # finished: its own 3, not the Keeper's 1
        zero = self.campaign("Zero", 7002, ruleset="pulp", pulp_talents=0)
        j = self.draft(zero, ruleset="pulp", archetype="adventurer", name="Bea")
        self.acting(j)
        text = self.random_talents_text()
        self.assertIn("This hero takes no talents at creation (its number is 0), so nothing was rolled.", text)
        self.assertEqual(text.count("• "), 0)

    def test_z3_the_stored_ruleset_note_names_no_draft_control(self):
        from apps.discord_bot.views import sheet_embed
        cid = self.campaign("Night", 7001, ruleset="pulp")
        i = self.draft(cid, occupation="government_officials")             # a 7e draft for a Pulp-only campaign
        with self.conn() as conn:
            CreationService(conn).allocate_batch(D_ALICE, i, {"credit_rating": (50, None)})
            self.assertIn("ha_warn_ruleset", codes(self.review_of(i).warnings))
            svc = InvestigatorService(conn)
            svc.finalize(D_ALICE, i, confirm_unspent=True)
            fields = {f.name: f.value for f in sheet_embed(svc, svc.get(D_ALICE, i), None, None, "en").fields}
            zh = {f.name: f.value for f in sheet_embed(svc, svc.get(D_ALICE, i), None, None, "zh").fields}
        notes = fields["Keeper notes (from creation)"]
        self.assertIn("• Made for campaign **Night**, which plays Pulp Cthulhu and takes no investigator of another "
                      "ruleset; this investigator plays another one.", notes)
        for control in ("**Rules**", "**Campaign**", "**Switch**", "(**Campaign**)"):
            self.assertNotIn(control, notes)
        self.assertIn("为 **Night** 团创建，该团使用低俗克苏鲁，不接受其他规则的调查员；此调查员使用其他规则。",
                      zh["守秘人备注（来自创建）"])

    # --- Z4: the instructions say the number in force --------------------------------------------------------------
    def test_z4_the_created_message_and_the_preview_say_this_drafts_number(self):
        from apps.discord_bot.creation_views import render_step
        cases = {3: ("three special knacks", "Choose 3 talents.", "三项特殊本领", "选择 3 项天赋。"),
                 1: ("one special knack", "Choose 1 talent.", "一项特殊本领", "选择 1 项天赋。"),
                 0: ("no special knacks (this hero takes none)", "This hero takes no talents.",
                     "不选特殊本领（该英雄不选天赋）", "该英雄不选天赋。")}
        for n, (en_k, en_rule, zh_k, zh_rule) in cases.items():
            with self.subTest(n=n):
                cid = self.campaign(f"Pulp {n}", 7100 + n, ruleset="pulp", pulp_talents=n)
                self.lang(D_ALICE, "en")
                _, (_, _, kw) = self.create(channel=7100 + n, name=f"En{n}")
                self.assertIn(f"3) **Talents**, {en_k}; 4)", kw["content"])
                self.lang(D_ALICE, "zh")
                _, (_, _, kw) = self.create(channel=7100 + n, name=f"Zh{n}")
                self.assertIn(f"3) **天赋**，{zh_k}；4)", kw["content"])
                i = next(h.id for h in self.heroes() if h.name == f"En{n}")
                for lang, rule in (("en", en_rule), ("zh", zh_rule)):
                    embed, _ = self.build(lambda: render_step(self.ctx(lang), i, "archetype", preview="adventurer"))
                    self.assertIn(rule, " ".join(f.value for f in embed.fields))
        self.lang(D_ALICE, "en")                                  # no campaign: as before, two
        it = interaction(D_ALICE)
        from apps.discord_bot.characters_cog import app_commands
        self.arun(self.chars.create.callback(self.chars, it, app_commands.Choice(name="Pulp Cthulhu", value="pulp"),
                                             "none"))
        modal = it.response.calls[0][1][0]
        set_input(modal.name_input, "Plain")
        it2 = interaction(D_ALICE)
        self.arun(modal.on_submit(it2))
        self.assertIn("3) **Talents**, two special knacks; 4)", it2.response.calls[0][2]["content"])

    # --- Z5: the Campaign control ------------------------------------------------------------------------------------
    def test_z5_the_choices_step_keeps_the_campaign_line(self):
        from apps.discord_bot.creation_views import render_step
        cid = self.campaign("Alpha", 7001)
        for ruleset, occupation, archetype in (("coc7e", "government_officials", None),
                                               ("pulp", "pulp_elected_official", "adventurer")):
            with self.subTest(ruleset=ruleset):
                i = self.draft(cid, ruleset=ruleset, occupation=occupation, archetype=archetype, name=ruleset)
                embed, _ = self.build(lambda: render_step(self.ctx(), i, "choices"))
                self.assertTrue(embed.footer.text.startswith("A complete group is saved at once"))
                self.assertTrue(embed.footer.text.endswith("\nMade for campaign Alpha · starting skills capped at 80"))
        plain = self.draft(None, occupation="government_officials", name="Plain")
        embed, _ = self.build(lambda: render_step(self.ctx(), plain, "choices"))
        self.assertNotIn("Made for", embed.footer.text)

    def test_z5_the_select_always_holds_the_drafts_campaign(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        cids = [self.campaign(f"Night{n:02d}", 7100 + n) for n in range(1, 31)]
        for k, expected in ((29, "Night30"), (0, "Night01"), (24, "Night25")):
            with self.subTest(campaign=expected):
                i = self.draft(cids[k], name=expected)
                embed, view = self.build(lambda: render_campaign_choice(self.ctx(), i))
                options = view.campaign_select.options
                self.assertEqual(len(options), 25)
                self.assertEqual([o.label for o in options if o.default], [expected])
                self.assertIn("6 more campaigns you may choose are not shown here (the list holds 24).",
                              embed.description)
                check_view_limits(self, view)
                check_embed_limits(self, embed)
        few = self.draft(None, name="Few")
        with self.conn() as conn:
            conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id > ?", (cids[2],))
            conn.commit()
        embed, view = self.build(lambda: render_campaign_choice(self.ctx(), few))
        self.assertEqual(len(view.campaign_select.options), 4)
        self.assertNotIn("not shown", embed.description)

    def test_z5_back_goes_to_the_editor_when_pulp_options_are_gone(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.pulp_creation_views import PulpOptionsView
        from apps.discord_bot.views import EditorView
        a, b = self.campaign("Alpha", 7001, ruleset="pulp"), self.campaign("Beta", 7002, ruleset="pulp")
        i = self.draft(a, ruleset="pulp", archetype="adventurer")
        _, view = self.build(lambda: render_campaign_choice(self.ctx(), i, "options"))
        _, _, kw = self.click(view.back_button.callback)
        self.assertIsInstance(kw["view"], PulpOptionsView)                 # still a Pulp draft: where it came from
        with self.conn() as conn:
            InvestigatorService(conn).switch_ruleset(D_ALICE, i, "coc7e")   # in another editor
        _, _, kw = self.click(view.choose, str(b))                         # out of date: redrawn, nothing saved
        self.assertIn("out of date", kw["content"])
        kind, _, kw = self.click(kw["view"].back_button.callback)
        self.assertEqual(kind, "edit_message")
        self.assertIsInstance(kw["view"], EditorView)

    def row_labels(self, view, row):
        return [c.label for c in view.children if c.row == row]

    def test_z5_no_campaign_to_choose_no_campaign_button(self):
        from apps.discord_bot.pulp_creation_views import render_options
        from apps.discord_bot.views import render_panel
        seven, pulp = self.draft(None, name="Seven"), self.draft(None, ruleset="pulp", archetype="adventurer",
                                                                  name="Pulp")
        _, editor = self.build(lambda: render_panel(self.ctx(), seven))
        self.assertEqual(self.row_labels(editor, 2), ["Make active", "Rules", "Archive", "Finish unchecked"])
        _, editor = self.build(lambda: render_panel(self.ctx(), pulp))
        self.assertEqual(self.row_labels(editor, 2), ["Make active", "Pulp options", "Archive", "Finish unchecked"])
        _, options = self.build(lambda: render_options(self.ctx(), pulp))
        self.assertIsNone(options.campaign_button)
        self.campaign("Alpha", 7001)                               # now there is one to choose here
        _, editor = self.build(lambda: render_panel(self.ctx(), seven))
        self.assertEqual(self.row_labels(editor, 2), ["Make active", "Rules", "Campaign", "Archive", "Finish unchecked"])
        _, editor = self.build(lambda: render_panel(self.ctx(), pulp))
        self.assertEqual(self.row_labels(editor, 2),
                         ["Make active", "Pulp options", "Campaign", "Archive", "Finish unchecked"])
        _, options = self.build(lambda: render_options(self.ctx(), pulp))
        self.assertIn(options.campaign_button, options.children)
        far = self.campaign("Far", 8001, guild=D_GUILD + 1)       # a draft made for a campaign, nothing to choose here
        made = self.draft(far, name="Made")
        _, editor = self.build(lambda: render_panel(self.ctx(guild=D_GUILD + 2), made))
        self.assertIn("Campaign", self.row_labels(editor, 2))
        _, editor = self.build(lambda: render_panel(self.ctx(guild=D_GUILD + 2), seven))
        self.assertNotIn("Campaign", self.row_labels(editor, 2))

    def test_z5_a_campaign_typed_by_name(self):
        a = self.campaign("Alpha", 7001)
        self.campaign("Twin", 7002), self.campaign("twin", 7003)
        self.create(None, "  aLPHa ", name="One")
        self.assertEqual(self.made_for("One"), a)
        for typed in ("Alph", "Twin", "Nowhere"):
            with self.subTest(typed=typed):
                modal, (kind, args, _) = self.create(None, typed, name="Two")
                self.assertIsNone(modal)
                self.assertIn("cannot be chosen here", args[0])
        self.assertNotIn("Two", [h.name for h in self.heroes()])

    # --- Z6 ----------------------------------------------------------------------------------------------------------
    def test_z6_a_campaign_closed_before_the_form_comes_back(self):
        for how in ("archived", "gone"):
            with self.subTest(how=how):
                cid = self.campaign(f"Alpha {how}", 7001 if how == "archived" else 7002)
                it = interaction(D_ALICE, channel=7001 if how == "archived" else 7002)
                self.arun(self.chars.create.callback(self.chars, it))
                modal = it.response.calls[0][1][0]
                self.assertEqual(modal.campaign_id, cid)
                with self.conn() as conn:
                    if how == "archived":
                        conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (cid,))
                    else:
                        conn.execute("PRAGMA foreign_keys=OFF")
                        conn.execute("DELETE FROM campaigns WHERE campaign_id=?", (cid,))
                    conn.commit()
                set_input(modal.name_input, f"Ada {how}")
                it2 = interaction(D_ALICE)
                self.arun(modal.on_submit(it2))
                kind, args, kw = it2.response.calls[0]
                self.assertEqual(kind, "send_message")
                self.assertIn(f"Campaign **Alpha {how}** is no longer open, so this investigator is made for no "
                              "campaign.", kw["content"])
                self.assertIsNone(self.made_for(f"Ada {how}"))

    def test_z6_allocate_with_two_errors_answers_in_the_readers_language(self):
        cid = self.campaign("Alpha", 7001)
        capped = self.draft(cid, occupation="government_officials")
        plain = self.draft(None, name="Bea", occupation="government_officials")
        self.lang(D_ALICE, "zh")
        expected = {capped: ("⚠️ 图书馆使用：职业点数只能分配给本职技能和信誉。\n"
                             "图书馆使用 将为 81：超过 **Alpha** 团的起始技能上限 80。未保存任何内容。（降低其点数总是可以的。）",
                             61),
                    plain: ("⚠️ 图书馆使用：职业点数只能分配给本职技能和信誉。\n图书馆使用 将达到 119；创建时上限为 99。", 99)}
        for i, (text, points) in expected.items():
            with self.subTest(investigator=i):
                it = interaction(D_ALICE)
                self.arun(self.chars.allocate.callback(self.chars, it, "Library Use", points, None, str(i)))
                self.assertEqual(it.response.calls[0][1][0], text)

    # --- Z7: what the first review showed untested -------------------------------------------------------------------
    def test_z7_the_unlisted_line(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        far = self.campaign("Far", 8001, guild=D_GUILD + 1)
        i = self.draft(far)
        for guild in (D_GUILD, None):
            with self.subTest(guild=guild):
                embed, view = self.build(lambda: render_campaign_choice(self.ctx(guild=guild), i))
                self.assertIn("**Far** is not among the campaigns you may choose here; choosing another replaces it.",
                              embed.description)
                self.assertEqual([o.label for o in view.campaign_select.options], ["No campaign"])

    # =================================================================================================================
    # lane Ha3 (last fixes after the closing review). Expected values written by hand from the brief.
    # =================================================================================================================
    def test_ha3_y1_a_bilingual_line_holds_each_languages_cap_text_once(self):
        from apps.discord_bot.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.creation_views import render_step
        from apps.discord_bot.views import sheet_embed
        en, zh = "starting skills capped at 80", "起始技能上限 80"
        cid = self.campaign("Alpha", 7001, ruleset="pulp")
        i = self.draft(cid, occupation="government_officials")               # a 7e draft for a Pulp campaign
        texts = {"footer": self.build(lambda: render_step(self.ctx("both"), i, "allocation"))[0].footer.text}
        embed, view = self.build(lambda: render_campaign_choice(self.ctx("both"), i))
        texts["now"] = next(line for line in embed.description.split("\n") if line.startswith("**Now:**"))
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            texts["sheet"] = next(f.value for f in sheet_embed(svc, svc.get(D_ALICE, i), None, None, "both").fields
                                  if f.name.startswith("Made for"))
        self.lang(D_ALICE, "both")
        _, (_, _, kw) = self.create(None, str(cid), channel=7001, name="Bo")
        texts["created"] = kw["content"]
        for where, text in texts.items():
            with self.subTest(where=where):
                self.assertEqual((text.count(en), text.count(zh)), (1, 1), text)
        self.assertIn("**Now:** Alpha · starting skills capped at 80", texts["now"])
        self.assertIn("**当前：**Alpha · 起始技能上限 80", texts["now"])
        # the other rendered parameters of lane Ha's lines: the ruleset names on the same screen
        differs = [line for line in embed.description.split("\n") if "Pulp Cthulhu" in line or "低俗克苏鲁" in line]
        self.assertEqual(sum(line.count("Pulp Cthulhu") for line in differs), 1)
        self.assertEqual(sum(line.count("低俗克苏鲁") for line in differs), 1)

    def test_ha3_y2_a_digit_int_refuses_is_refused_as_not_choosable(self):
        self.campaign("Alpha", 7001)
        modal, (kind, args, _) = self.create(None, chr(0xB2), name="Sup")          # superscript two
        self.assertIsNone(modal)
        self.assertEqual(kind, "send_message")
        self.assertIn("That campaign cannot be chosen here.", args[0])
        self.assertNotIn("Sup", [h.name for h in self.heroes()])

    def test_ha3_y4_one_talent_reads_in_the_singular(self):
        from apps.discord_bot.creation_views import render_step
        cid = self.campaign("Beta", 7001, ruleset="pulp", pulp_talents=1)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer", occupation="pulp_elected_official")
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "talents"))
        self.assertIn("This hero takes **1** talent at creation, as campaign **Beta** sets it.", embed.description)
        with self.conn() as conn:
            PulpService(conn).set_creation_talents(D_ALICE, i, ["alert"])
        kind, args, _ = self.click(self.talents_screen(i).save_table, "miscellaneous", ["gadget"])
        self.assertEqual(args[0], "⚠️ At most 1 talent may be chosen.")
        with self.conn() as conn:
            CampaignService(conn).set_rules(D_KEEPER, cid, pulp_talents=0)
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "talents"))
        self.assertIn("1 pulp talent chosen; the usual number is 0. Check with your Keeper.", embed.description)

    def test_ha3_y4_at_number_0_the_talents_step_asks_for_no_choice(self):
        from apps.discord_bot.creation_views import render_step
        cid = self.campaign("Zero", 7001, ruleset="pulp", pulp_talents=0)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer")
        for lang, expected in (("en", "This hero takes none at creation, so there is nothing to choose here."),
                               ("zh", "此英雄创建时不选天赋，因此此处无需选择。")):
            with self.subTest(lang=lang):
                embed, _ = self.build(lambda: render_step(self.ctx(lang), i, "talents"))
                self.assertIn(expected, embed.description)
                self.assertNotIn("Choose **0**", embed.description)
                self.assertNotIn("选择 **0** 项：", embed.description)

    def test_ha3_y4_adding_while_over_the_number_says_to_take_talents_away(self):
        from apps.discord_bot.creation_views import render_step
        cid = self.campaign("Beta", 7001, ruleset="pulp", pulp_talents=3)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer")
        with self.conn() as conn:
            PulpService(conn).set_creation_talents(D_ALICE, i, ["endurance", "hardened", "alert"])
            CampaignService(conn).set_rules(D_KEEPER, cid, pulp_talents=2)
        for lang, expected in (("en", "⚠️ Nothing was saved: this hero holds more talents than its number now (2), "
                                      "so none can be added. Take talents away first."),
                               ("zh", "⚠️ 未保存任何内容：此英雄持有的天赋多于当前数量（2），因此不能添加。请先移除天赋。")):
            with self.subTest(lang=lang):
                view = self.build(lambda: render_step(self.ctx(lang), i, "talents"))[1]
                it = interaction(D_ALICE)
                self.arun(as_discord(view.save_table, it, "miscellaneous", ["gadget"]))
                self.assertEqual(it.response.calls[0][1][0], expected)

    def test_ha3_y5_at_number_0_three_talents_in_one_list_come_down_one_by_one(self):
        cid = self.campaign("Beta", 7001, ruleset="pulp", pulp_talents=3)
        i = self.draft(cid, ruleset="pulp", archetype="adventurer")
        with self.conn() as conn:                     # three of the Combat list
            PulpService(conn).set_creation_talents(D_ALICE, i, ["alert", "heavy_hitter", "nimble"])
            CampaignService(conn).set_rules(D_KEEPER, cid, pulp_talents=0)
        for held, keep in ((3, ["alert", "heavy_hitter"]), (2, ["alert"]), (1, [])):
            with self.subTest(held=held):
                combat = self.talents_screen(i).table_selects["combat"]
                self.assertFalse(combat.disabled)
                self.assertEqual(combat.max_values, held)       # the player can keep all but one of them
                kind, _, _ = self.click(self.talents_screen(i).save_table, "combat", keep)
                self.assertEqual(kind, "edit_message")
                with self.conn() as conn:
                    from apps.discord_bot.pulp_creation_views import creation_talents
                    self.assertEqual(creation_talents(conn, i), keep)
        self.assertTrue(self.talents_screen(i).table_selects["combat"].disabled)     # 0 held at 0: closed

    def test_ha3_y5_an_invited_player_in_a_direct_message_sees_the_campaign_button(self):
        from apps.discord_bot.pulp_creation_views import render_options
        from apps.discord_bot.views import render_panel
        cid = self.campaign("Alpha", 7001)
        seven = self.draft(None, name="Seven")
        pulp = self.draft(None, ruleset="pulp", archetype="adventurer", name="Pulp")
        dm = dict(guild=None, channel=DM)
        _, editor = self.build(lambda: render_panel(self.ctx(**dm), seven))
        self.assertNotIn("Campaign", self.row_labels(editor, 2))            # not invited: nothing to choose there
        self.invite(cid)
        _, editor = self.build(lambda: render_panel(self.ctx(**dm), seven))
        self.assertEqual(self.row_labels(editor, 2), ["Make active", "Rules", "Campaign", "Archive", "Finish unchecked"])
        _, options = self.build(lambda: render_options(self.ctx(**dm), pulp))
        self.assertIn(options.campaign_button, options.children)



# --- lane Ha2: service-level pins (expected values by hand) -------------------------------------------------------
class Ha2ListTests(unittest.TestCase):
    def entries(self, n):
        return [({"en": f"S{k}", "zh": f"技{k}"}, 80 + k) for k in range(1, n + 1)]

    def test_nine_skills_name_eight_and_one_more(self):
        from cocbot.i18n import localize
        from cocbot.occupations.rules import over_cap_list
        msg = over_cap_list(self.entries(9))
        self.assertEqual(str(msg), "S1 81, S2 82, S3 83, S4 84, S5 85, S6 86, S7 87, S8 88 and 1 more")
        self.assertEqual(localize(msg, "zh"), "技1 81、技2 82、技3 83、技4 84、技5 85、技6 86、技7 87、技8 88，另有 1 项")

    def test_eight_skills_are_all_named(self):
        from cocbot.occupations.rules import over_cap_list
        self.assertEqual(str(over_cap_list(self.entries(8))),
                         "S1 81, S2 82, S3 83, S4 84, S5 85, S6 86, S7 87, S8 88")
        self.assertEqual(str(over_cap_list(self.entries(1))), "S1 81")

    def test_a_hard_length_names_what_fits_then_counts(self):
        from cocbot.occupations.rules import fit_over_cap_list
        text = fit_over_cap_list(lambda skills: "Over: " + str(skills), self.entries(60), 40)
        self.assertEqual(text, "Over: S1 81, S2 82, S3 83 and 57 more")
        self.assertEqual(fit_over_cap_list(lambda skills: "Over: " + str(skills), self.entries(60), 10),
                         "Over: 60 skills")


class Ha2ServiceTests(Base):
    def finished(self, skills):
        i = self.hero(occupation=None)
        self.inv.finalize(ALICE, i)
        for key, value in skills.items():
            self.inv.set_skill(ALICE, i, key, value)
        return i

    def reason(self, cid):
        return self.conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND kind='join'",
                                 (cid,)).fetchone()[0]

    def test_z1_a_pure_removal_is_accepted_whatever_the_number(self):
        cid = self.campaign(ruleset="pulp", pulp_talents=3)
        i = self.hero(cid, ruleset="pulp", occupation=None, archetype="adventurer")
        self.pulp.set_creation_talents(ALICE, i, ["endurance", "hardened", "alert"])
        self.camps.set_rules(KEEPER, cid, pulp_talents=1)
        with self.assertRaises(ValidationError):                       # a swap adds one: judged, refused
            self.pulp.set_creation_talents(ALICE, i, ["endurance", "hardened", "gadget"])
        self.pulp.set_creation_talents(ALICE, i, ["endurance", "hardened", "alert"])     # the same set: accepted
        self.pulp.set_creation_talents(ALICE, i, ["alert", "hardened"])                  # removal: accepted
        self.assertEqual(sorted(self.get(i).talents), ["alert", "hardened"])
        with self.assertRaises(ValidationError):
            self.pulp.set_creation_talents(ALICE, i, ["alert", "hardened", "gadget"])
        self.camps.set_rules(KEEPER, cid, pulp_talents=0)
        self.pulp.set_creation_talents(ALICE, i, [])
        self.assertEqual(list(self.get(i).talents), [])

    def test_z3_a_finished_heroes_number_is_its_own(self):
        cid = self.campaign(ruleset="pulp", pulp_talents=3)
        i = self.hero(cid, ruleset="pulp", occupation=None, archetype="adventurer")
        self.pulp.set_creation_talents(ALICE, i, THREE)
        self.inv.finalize(ALICE, i)
        self.camps.set_rules(KEEPER, cid, pulp_talents=1)
        self.assertEqual(talents_in_force(self.conn, self.get(i)), 3)

    def test_z6_the_join_note_leaves_out_cthulhu_mythos(self):
        i = self.finished({"cthulhu_mythos": 85, "library_use": 85, "credit_rating": 95})
        notes = [m for m in self.camps.join_warnings(self.campaign(), self.get(i)) if m.code == "ha_join_over_cap"]
        self.assertEqual([str(m.params["skills"]) for m in notes], ["Library Use 85"])

    def test_z7_the_join_note_is_kept_on_the_approve_and_invite_paths(self):
        for path in ("approve", "invite"):
            with self.subTest(path=path):
                i = self.finished({"library_use": 85})
                cid = self.campaign(f"Night {path}")
                self.assertEqual(self.camps.join(ALICE, cid, i), "requested")
                if path == "approve":
                    self.camps.approve(KEEPER, cid, ALICE)
                else:
                    self.camps.invite(KEEPER, cid, ALICE)
                name = {"approve": "Hero 1", "invite": "Hero 3"}[path]         # Ha3: by hand (hero() numbers them)
                self.assertEqual(self.reason(cid),
                                 f"**{name}** has skills over the cap on starting skills (80): Library Use 85")

    def test_z7_the_join_note_skips_a_skill_over_the_cap_only_through_its_base(self):
        i = self.finished({"language_own": 85, "library_use": 85})          # Language (Own) = EDU 85: its base
        notes = [m for m in self.camps.join_warnings(self.campaign(), self.get(i)) if m.code == "ha_join_over_cap"]
        self.assertEqual([str(m.params["skills"]) for m in notes], ["Library Use 85"])

    def test_z7_finish_with_an_occupation_stores_the_campaigns_number(self):
        cid = self.campaign(ruleset="pulp", pulp_talents=3)
        i = self.hero(cid, ruleset="pulp", occupation="pulp_elected_official", archetype="adventurer")
        self.pulp.set_creation_talents(ALICE, i, THREE)
        self.occ.allocate_batch(ALICE, i, {"credit_rating": (60, None)})
        self.assertEqual(self.review(i).errors, [])
        done = self.inv.finalize(ALICE, i, confirm_unspent=True)
        self.assertEqual((done.status, done.creation_talents), ("ready", 3))

    def test_z7_review_counts_archetype_points_as_points(self):
        cid = self.campaign(ruleset="pulp", cap=0)
        i = self.hero(cid, ruleset="pulp", occupation="pulp_athlete", archetype="adventurer")   # Climb base 20
        self.occ.allocate_archetype(ALICE, i, {"climb": 70})                  # archetype points only: 90
        self.camps.set_rules(KEEPER, cid, skill_cap=80)
        self.assertEqual(cap_errors(self.review(i)), [("climb", 90, 80, "Night")])

    def test_z7_a_deleted_campaign_row_leaves_no_campaign(self):
        cid = self.campaign()
        i = self.hero(cid)
        r = self.rev(i)
        self.conn.execute("PRAGMA foreign_keys=ON")
        for table in ("campaign_rules", "campaign_channels", "campaign_members", "campaign_investigators"):
            self.conn.execute(f"DELETE FROM {table} WHERE campaign_id=?", (cid,))
        self.conn.execute("DELETE FROM campaigns WHERE campaign_id=?", (cid,))
        self.conn.commit()
        self.assertIsNone(self.get(i).creation_campaign_id)
        self.assertEqual(self.rev(i), r)
        self.assertIsNone(creation_rules(self.conn, self.get(i)).campaign)


# --- lane Ha3: service-level pins (expected values by hand) -------------------------------------------------------
class Ha3ServiceTests(Base):
    def test_y3_a_campaign_with_no_row_or_archived_means_no_campaign(self):
        made = self.inv.create(ALICE, "Ghost", creation_campaign_id=9999)       # no such campaign
        self.assertEqual((made.name, made.creation_campaign_id), ("Ghost", None))
        cid = self.campaign()
        self.conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (cid,))
        self.conn.commit()
        made = self.inv.create(ALICE, "Arch", creation_campaign_id=cid)
        self.assertEqual((made.name, made.creation_campaign_id), ("Arch", None))
        open_ = self.campaign(name="Open")
        self.assertEqual(self.inv.create(ALICE, "Kept", creation_campaign_id=open_).creation_campaign_id, open_)
