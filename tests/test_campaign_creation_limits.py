"""A campaign chosen at character creation, and the campaign's cap on starting skill values.

docs/PULP.md "Making a character for a campaign". Expected values are written here by hand (the cap
table, the order of /character create, the talents number), never computed by the code under test.
"""
import asyncio
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cocbot.campaigns.creation import creation_rules, talents_in_force
from cocbot.campaigns.rules import from_json
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.errors import InvalidState
from cocbot.occupations.allocation import BatchRejected
from cocbot.occupations.service import CreationService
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
    """Every skill the Review's cap error names (one error lists them all, bounded)."""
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



class ModernSwitchTests(Base):
    def test_modern_only_skills_follow_the_campaign_switch(self):
        """(Keeper Rulebook p. 56; Pulp Cthulhu pp. 35-36): with the modern-game switch off, Computer
        Use and Electronics (Pulp: Electronics only) are not offered and take no points; on, as before; a value held
        stays offered once the switch goes off again, and may be lowered but not raised."""
        from cocbot.campaigns import modern
        cid = self.campaign()
        i = self.hero(cid, occupation="scientist")
        self.assertEqual(modern.hidden(self.conn, self.get(i)), {"computer_use", "electronics"})
        self.assertNotIn("computer_use", self.occ.pick_options(self.get(i), 1, 0))
        self.assertEqual(codes(self.refused(i, {"computer_use": (0, 10)})), ["b16h_modern_refused"])
        p = self.hero(self.campaign(ruleset="pulp"), ruleset="pulp", occupation="pulp_occultist", archetype="adventurer")
        self.assertEqual(modern.hidden(self.conn, self.get(p)), {"electronics"})
        self.camps.set_rules(KEEPER, cid, modern_game=True)
        self.occ.allocate_batch(ALICE, i, {"computer_use": (0, 10)})
        self.camps.set_rules(KEEPER, cid, modern_game=False)
        self.assertEqual(modern.hidden(self.conn, self.get(i)), {"electronics"})
        self.assertEqual(codes(self.refused(i, {"computer_use": (0, 20)})), ["b16h_modern_refused"])
        self.occ.allocate_batch(ALICE, i, {"computer_use": (0, 5)})

    def test_a_modern_occupation_finishes_quick_fire_with_the_switch_off(self):
        """A standard quick-fire Hacker, switch off, cannot give its fixed
        Computer Use and Electronics a value; the step leaves them out and two values may stay, so it finishes."""
        from cocbot import specializations as specs
        from cocbot.occupations.rules import occupation_skills, pick_positions
        from cocbot.occupations.choices import load_picks
        i = self.hero(self.campaign(cap=99), occupation=None)
        self.inv.set_characteristics(ALICE, i, {"STR": 80, "CON": 70, "SIZ": 60, "DEX": 60, "APP": 50, "INT": 50,
                                                "POW": 50, "EDU": 40, "LUCK": 50})
        self.inv.update_bio(ALICE, i, age=30)
        self.occ.set_occupation(ALICE, i, "hacker")
        occ = self.occ.occupation_of(self.get(i))
        for s, p in pick_positions(occ):
            opts = self.occ.pick_options(self.get(i), s, p)
            self.occ.set_pick(ALICE, i, s, p, next(o for o in opts if not specs.is_family(o)))
        six = [k for k in occupation_skills(occ, load_picks(self.conn, i))
               if k not in ("credit_rating", "computer_use", "electronics")]
        self.occ.set_quick_skills(ALICE, i, dict(zip(six, (70, 60, 60, 50, 50, 50)), credit_rating=40))
        self.occ.allocate_batch(ALICE, i, {k: (None, 20) for k in ("climb", "swim", "jump", "stealth")})
        self.assertEqual([x for x in codes(self.review(i).errors) if x], [])
        self.inv.finalize(ALICE, i, confirm_unspent=True)

# --- the stored rule -------------------------------------------------------------------------------
class RuleTests(Base):
    def test_a_rules_row_from_before_the_cap_reads_80(self):
        self.assertEqual(from_json(OLD_ROW).skill_cap, 80)
        cid = self.campaign()
        self.conn.execute("UPDATE campaign_settings SET settings=? WHERE campaign_id=?", (OLD_ROW, cid))
        self.conn.commit()
        self.assertEqual(self.camps.channel_rules(cid)[1].skill_cap, 80)
        self.assertEqual(creation_rules(self.conn, self.get(self.hero(cid, ruleset="pulp", occupation=None,
                                                                        archetype="adventurer"))).cap, 80)


# --- the cap table, 7e and Pulp, at cap 80 ---------------------------------------------------------
class CapTableTests(Base):
    def test_quick_fire_counts_archetype_points_and_allows_spending_down(self):
        from cocbot.occupations.service import QuickRejected
        from tests.test_quick_fire_skills import QUICK

        cid = self.campaign(ruleset="pulp", cap=80)
        i = self.hero(cid, "pulp", "pulp_archaeologist", "adventurer")
        self.inv.set_characteristics(ALICE, i, QUICK)
        self.occ.allocate_archetype(ALICE, i, {"mechanical_repair": 10})
        with self.assertRaises(QuickRejected) as refused:
            self.occ.set_quick_skills(ALICE, i, {"mechanical_repair": 80})
        self.assertEqual(codes(refused.exception.result.errors), ["ha_over_cap"])
        self.assertEqual(self.get(i).skills["mechanical_repair"], 20)
        self.occ.set_quick_skills(ALICE, i, {"mechanical_repair": 70})
        self.camps.set_rules(KEEPER, cid, skill_cap=60)
        self.occ.set_quick_skills(ALICE, i, {"mechanical_repair": 60})
        self.assertEqual(self.get(i).skills["mechanical_repair"], 70)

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


    # Pulp
    def pulp_hero(self, cid, occupation="pulp_elected_official"):
        return self.hero(cid, ruleset="pulp", occupation=occupation, archetype="adventurer")


# --- lowering is always possible --------------------------------------------------------------------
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


# --- read live -----------------------------------------------------------------------------------
class LiveTests(Base):
    def test_journal_distinguishes_campaign_hp_from_the_draft_value(self):
        from engine.table.contracts import read_values
        from engine.table.records import Viewer

        cid = self.campaign(ruleset="pulp")
        i = self.hero(cid, "pulp", occupation=None)
        self.camps.set_rules(KEEPER, cid, pulp_low_hp=True)

        def hp():
            value, = read_values(self.conn, i, ("hp",), Viewer(ALICE, i), "private", "rule").items
            return value.now, value.stored

        self.assertEqual(hp(), (12, None))
        self.camps.set_rules(KEEPER, cid, pulp_low_hp=False)
        self.inv.set_resources(ALICE, i, hp=20)
        self.camps.set_rules(KEEPER, cid, pulp_low_hp=True)
        self.assertEqual(hp(), (12, 20))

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


# --- the campaign's number of talents ---------------------------------------------------------------
class TalentsTests(Base):
    def test_the_campaigns_number_is_exact(self):
        """(the owner's decision; Pulp pp. 8, 42): fewer talents than the campaign's number stops Finish
        at every number, the 1 and 4 once read as "up to" included."""
        for n, chosen in ((4, THREE[:2]), (1, ())):
            with self.subTest(n=n):
                i = self.hero(self.campaign(ruleset="pulp", pulp_talents=n), "pulp", "pulp_elected_official",
                              "adventurer")
                self.pulp.set_creation_talents(ALICE, i, chosen)
                self.assertTrue({"talents_too_few", "u1_talents_too_few_1"} & set(codes(self.review(i).errors)))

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


# --- the join note ------------------------------------------------------------------------------------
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
        reason = self.conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND kind='join' ORDER BY event_id",
                                   (cid,)).fetchone()[0]
        return notes, reason

    def test_a_skill_over_the_cap_is_noted_and_recorded_with_the_join(self):
        i = self.finished({"library_use": 85})                               # base 20
        notes, reason = self.join(self.campaign(), i)
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0].params["cap"], str(notes[0].params["skills"])), (80, "Library Use 85"))
        self.assertIn("Library Use 85", reason)


# --- the Discord layer: /character create, the screens and their limits --------------------------------------------
try:
    from tests.fakes import HAVE_DISCORD, visible_reply, with_edits, FakeFollowup, FakeResponse, as_discord, set_input
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

D_ALICE, D_KEEPER = 111111111111111111, 333333333333333333
D_GUILD = 900000000000000001
LOUNGE, DM = 6001, 6999


def interaction(user, guild=D_GUILD, channel=LOUNGE):
    return with_edits(SimpleNamespace(id=next(_IDS), user=SimpleNamespace(id=user, display_name="User"), guild_id=guild,
                           channel_id=channel, response=FakeResponse(), followup=FakeFollowup(), locale=None,
                           message=None, namespace=SimpleNamespace()))


_IDS = iter(range(10 ** 6, 10 ** 7))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.addCleanup(self.env.stop)
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.bot = GameBot(db_path=self.db)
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
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def ctx(self, lang="en", user=D_ALICE, guild=D_GUILD, channel=LOUNGE):
        from apps.discord_bot.posts.panels import Ctx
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

    # --- which campaign a new draft gets -----------------------------------------------------------
    def test_create_1_the_option(self):
        a, b = self.campaign("Alpha", 7001), self.campaign("Beta", 7002)
        _, (_, _, kw) = self.create(None, str(b), channel=7001)              # the option wins over the channel
        self.assertEqual(self.made_for(), b)
        self.assertIn("Made for campaign **Beta**: starting skills capped at 80.", kw["content"])
        self.assertIn("**Campaign**", kw["content"])


    # --- the campaign control on the screen -------------------------------------------------------------------------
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
        return visible_reply(it)

    def test_the_campaign_screen_from_the_editor(self):
        from apps.discord_bot.creation.campaign_choice_views import CampaignChoiceView
        from engine.discord.sheet_editor import EditorView
        from apps.discord_bot.sheet.editor import render_panel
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


    # --- live skill caps on the screens -----------------------------------------------------------------------------
    def test_the_header_line_and_the_help_text_follow_the_keeper_live(self):
        from apps.discord_bot.creation.creation_views import render_step
        cid = self.campaign("Night", 7001)
        i = self.draft(cid, occupation="government_officials")
        with self.conn() as conn:
            before = conn.execute("SELECT rev FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
        embed, _ = self.build(lambda: render_step(self.ctx(), i, "allocation"))
        self.assertTrue(embed.footer.text.endswith("\nMade for campaign Night · starting skills capped at 80"))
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
        self.assertNotIn("Made for", embed.footer.text)
        how = next(f.value for f in embed.fields if f.name == "How")
        self.assertIn("Max 99 per skill", how)


    def test_party_suggestions_follow_the_channel_rules(self):
        self.campaign("Night", 7001)
        self.campaign("Masks", 7002, ruleset="pulp")

        def offered(channel, skill):
            return [c.value for c in self.arun(self.keeper._party_what(interaction(D_KEEPER, channel=channel), skill))]

        self.assertNotIn("computer_use", offered(7001, "Computer Use"))
        self.assertIn("computer_use", offered(7002, "Computer Use"))
        self.assertNotIn("electronics", offered(7002, "Electronics"))
        self.arun(self.keeper.rules.callback(self.keeper, interaction(D_KEEPER, channel=7002), modern=True))
        self.assertIn("electronics", offered(7002, "Electronics"))

    def test_keeper_rules_info_and_roster_show_the_cap(self):
        from apps.discord_bot.keeper.roster_views import render_roster
        cid = self.campaign("Night", 7001)
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it))
        self.assertIn("starting skills capped at 80", it.response.calls[0][1][0])
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it, skill_cap=0))
        self.assertIn("no cap on starting skills", visible_reply(it)[1][0])
        it = interaction(D_KEEPER, channel=7001)
        self.arun(self.keeper.rules.callback(self.keeper, it, skill_cap=29))
        self.assertIn("⚠️", visible_reply(it)[1][0])
        for ruleset in ("pulp", "coc7e"):
            it = interaction(D_KEEPER, channel=7001)
            self.arun(self.keeper.rules.callback(self.keeper, it, ruleset=SimpleNamespace(value=ruleset), skill_cap=75))
            it = interaction(D_ALICE, channel=7001)
            self.arun(self.camp_cog.info.callback(self.camp_cog, it))
            self.assertIn("starting skills capped at 75", it.response.calls[0][2]["embed"].description)
            embed, _ = self.build(lambda: render_roster(self.ctx(user=D_KEEPER, channel=7001), cid))
            self.assertIn("starting skills capped at 75", embed.footer.text)


    # =================================================================================================================
    # Expected values written by hand.
    # =================================================================================================================
    def lang(self, user, lang):
        from engine.text.preferences import set_language
        with self.conn() as conn:
            set_language(conn, user, lang)

    def talents_screen(self, i):
        from apps.discord_bot.creation.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(), i, "talents"))[1]

    def review_of(self, i):
        with self.conn() as conn:
            return CreationService(conn).check_for(InvestigatorService(conn).get(D_ALICE, i))

    # --- taking talents away is always possible --------------------------------------------------------------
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
        self.assertIn("sw_o_talents_over", codes(self.review_of(i).errors))    # the campaign binds a draft
        steps = [("physical", ["hardened", "alert"]), ("mental", ["alert"]), ("combat", [])][:3 - number]
        for table, left in steps:
            kind, _, kw = self.click(self.talents_screen(i).save_table, table, [])
            self.assertEqual(kind, "edit_message")
            with self.conn() as conn:
                from apps.discord_bot.creation.pulp_steps import creation_talents
                self.assertEqual(creation_talents(conn, i), left)
            # over the campaign's number stops Finish, until the number is reached
            warned = "sw_o_talents_over" in codes(self.review_of(i).errors)
            self.assertEqual(warned, len(left) > number)      # the error goes when the number is reached
            if len(left) > number:                            # adding while above the number: refused with instructions
                kind, args, _ = self.click(self.talents_screen(i).save_table, "miscellaneous", ["gadget"])
                self.assertEqual(kind, "send_message")
                self.assertEqual(args[0], f"⚠️ Nothing was saved: this hero holds more talents than its number now "
                                          f"({number}), so none can be added. Take talents away first.")
        if number:                                            # at the number, adding is still refused (singular)
            kind, args, _ = self.click(self.talents_screen(i).save_table, "miscellaneous", ["gadget"])
            self.assertEqual(args[0], "⚠️ At most 1 talent may be chosen.")
        return i

    def test_three_talents_come_down_to_a_lowered_one_through_the_step(self):
        self.check_coming_down(1)


    # --- a finished hero is not governed by creation rules ----------------------------------------------------
    def random_talents_text(self):
        from apps.discord_bot.play.luck.pulp_cog import PulpCog
        cog = PulpCog(self.bot, self.db)
        it = interaction(D_ALICE)
        self.arun(cog.table.callback(cog, it, SimpleNamespace(value="random_talents", name="random_talents")))
        kind, args, kw = it.response.calls[0]
        return args[0] if args else kw.get("content", "")

    def acting(self, i):
        with self.conn() as conn:
            InvestigatorService(conn).select(D_ALICE, i, D_GUILD)


    def test_allocate_with_two_errors_answers_in_the_readers_language(self):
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
                kw = it.response.calls[0][2]            # the preview lists each refusal; nothing to save
                for line in text.split(" ", 1)[1].split("\n"):
                    self.assertIn("❌ " + line, kw["embed"].description)
                self.assertTrue(kw["view"].save_button.disabled)


    # =================================================================================================================
    # Expected values written by hand.
    # =================================================================================================================
    def test_a_bilingual_line_holds_each_languages_cap_text_once(self):
        from apps.discord_bot.creation.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.sheet.sheet_view import owner_sheet
        en, zh = "starting skills capped at 80", "起始技能上限 80"
        cid = self.campaign("Alpha", 7001, ruleset="pulp")
        i = self.draft(cid, occupation="government_officials")               # a 7e draft for a Pulp campaign
        texts = {"footer": self.build(lambda: render_step(self.ctx("both"), i, "allocation"))[0].footer.text}
        embed, view = self.build(lambda: render_campaign_choice(self.ctx("both"), i))
        texts["now"] = next(line for line in embed.description.split("\n") if line.startswith("**Now:**"))
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            texts["sheet"] = next(value for name, value in owner_sheet(conn, svc.get(D_ALICE, i), None, None,
                                                                       "both").fields if name.startswith("Made for"))
        self.lang(D_ALICE, "both")
        _, (_, _, kw) = self.create(None, str(cid), channel=7001, name="Bo")
        texts["created"] = kw["content"]
        for where, text in texts.items():
            with self.subTest(where=where):
                self.assertEqual((text.count(en), text.count(zh)), (1, 1), text)
        self.assertIn("**Now:** Alpha · starting skills capped at 80", texts["now"])
        self.assertIn("**当前：**Alpha · 起始技能上限 80", texts["now"])
        # the other rendered parameters of the same lines: the ruleset names on the same screen
        differs = [line for line in embed.description.split("\n") if "Pulp Cthulhu" in line or "低俗克苏鲁" in line]
        self.assertEqual(sum(line.count("Pulp Cthulhu") for line in differs), 1)
        self.assertEqual(sum(line.count("低俗克苏鲁") for line in differs), 1)


    def test_one_talent_reads_in_the_singular(self):
        from apps.discord_bot.creation.creation_views import render_step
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
        self.assertIn("❌ Talents chosen: 1 (Alert); this campaign allows 0: drop 1 on the Talents step.",
                      embed.description)                  # the campaign's number binds the draft


# --- service-level pins (expected values by hand) -------------------------------------------------------
class CampaignCreationLimitsListTests(unittest.TestCase):
    def entries(self, n):
        return [({"en": f"S{k}", "zh": f"技{k}"}, 80 + k) for k in range(1, n + 1)]

    def test_nine_skills_name_eight_and_one_more(self):
        from engine.text.i18n import localize
        from cocbot.occupations.rules import over_cap_list
        msg = over_cap_list(self.entries(9))
        self.assertEqual(str(msg), "S1 81, S2 82, S3 83, S4 84, S5 85, S6 86, S7 87, S8 88 and 1 more")
        self.assertEqual(localize(msg, "zh"), "技1 81、技2 82、技3 83、技4 84、技5 85、技6 86、技7 87、技8 88，另有 1 项")


class CampaignCreationLimitsServiceTests(Base):
    def finished(self, skills):
        i = self.hero(occupation=None)
        self.inv.finalize(ALICE, i)
        for key, value in skills.items():
            self.inv.set_skill(ALICE, i, key, value)
        return i

    def reason(self, cid):
        return self.conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND kind='join' ORDER BY event_id",
                                 (cid,)).fetchone()[0]


    def test_the_join_note_leaves_out_cthulhu_mythos(self):
        i = self.finished({"cthulhu_mythos": 85, "library_use": 85, "credit_rating": 95})
        notes = [m for m in self.camps.join_warnings(self.campaign(), self.get(i)) if m.code == "ha_join_over_cap"]
        self.assertEqual([str(m.params["skills"]) for m in notes], ["Library Use 85"])


