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


def cap_errors(check):
    return [(m.params["skill"], m.params["total"], m.params["cap"], m.params["campaign"])
            for m in check.errors if getattr(m, "code", None) == "ha_over_cap_review"]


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
        self.assertEqual(creation_rules(self.conn, self.get(i)), creation_rules(self.conn, self.get(self.hero())))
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
        self.assertEqual((notes[0].params["cap"], notes[0].params["skills"]["en"]), (80, "Library Use 85"))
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
        from cocbot.i18n import render
        cid = self.campaign("Night", 7001)
        i = self.draft(cid, occupation="government_officials")
        with self.conn() as conn:
            before = conn.execute("SELECT rev FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "allocation"))
        self.assertEqual(embed.footer.text, render("footer_saves", "en")
                         + "\nMade for campaign Night · starting skills capped at 80")
        how = next(f.value for f in embed.fields if f.name == render("alloc_how_field", "en"))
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
        self.assertEqual(embed.footer.text, render("footer_saves", "en"))
        how = next(f.value for f in embed.fields if f.name == render("alloc_how_field", "en"))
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
