"""Integration pass (lane INT): fix round 1 on the Discord screens, the preview and heal services,
public names in apps/, and the read-only wording (mocked interactions against a real temporary
database).

Expected values: docs/PULP.md (items cited per test: dice 1.3, talents 1.8 and 1.20, Luck spends
2.2-2.6, healing 2.15), the review thread's repair text for each fix item (FX1-FX16), and for each
refusal the service's own message (the screen must show the service's answer, not its own).
Each test sits beside a control (a standard 7e investigator, a rule left off, another user).
"""
import asyncio
import inspect
import itertools
import os
import random
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import SeqRandom
from tests.test_discord_layer import HAVE_DISCORD, FakeFollowup, FakeResponse, as_discord, set_input

KEEPER, ALICE, BOB, CAROL = 300000000000000001, 111111111111111111, 222222222222222222, 333333333333333333
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
# Pulp HP (CON 55 + SIZ 65) / 5 = 24; STR 80 is a possible core value for Beefcake (70-95, docs/PULP.md 1.3)
FULL = {"STR": 80, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ids = itertools.count(50_000)


def it(user_id, channel_id=LOUNGE, interaction_id=None):
    return SimpleNamespace(id=interaction_id or next(_ids), user=SimpleNamespace(id=user_id, display_name="User"),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=None, namespace=SimpleNamespace())


def choice(value):
    return SimpleNamespace(value=value, name=str(value))


def feed(*values):
    from cocbot.mechanics import dice
    dice.set_rng(SeqRandom(values))


def text_of(call):
    kind, args, kw = call
    if args and isinstance(args[0], str):
        return args[0]
    if kw.get("content"):
        return kw["content"]
    if kw.get("embed") is not None:
        return kw["embed"].description or ""
    return ""


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class IntegrationTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.campaign_cog import CampaignCog, KeeperCog
        from apps.discord_bot.characters_cog import CharacterCog
        from apps.discord_bot.main import CocBot, register_commands
        from apps.discord_bot.pulp_cog import PulpCog
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn

        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        self.chars = CharacterCog(self.bot, self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        self.pulp = PulpCog(self.bot, self.db)
        for cog in (self.chars, self.campaign_cog, self.keeper_cog, self.pulp):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        from cocbot.mechanics import dice
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()
        self.tmp.cleanup()
        self.env.stop()

    # --- helpers ---------------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def conn(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def ctx(self, user=ALICE, lang="en"):
        from apps.discord_bot.views import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def lang(self, user, lang):
        from cocbot.preferences import set_language
        with self.conn() as c:
            set_language(c, user, lang)

    def inv(self, iid):
        from cocbot.db import repo_investigators as repo
        with self.conn() as c:
            return repo.get(c, iid)

    def hero(self, user=ALICE, name="Ada", ruleset="pulp", chars=FULL, archetype=None, core=None, talents=(),
             finish=False, select=True):
        """An investigator; archetype before characteristics, so the core is not flagged."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            svc = InvestigatorService(c)
            inv = svc.create(user, name, ruleset)
            if archetype:
                PulpService(c).set_archetype(user, inv.id, archetype, core)
            if chars:
                svc.set_characteristics(user, inv.id, chars)
            if talents:
                PulpService(c).set_creation_talents(user, inv.id, list(talents))
            if finish:
                svc.finalize(user, inv.id)
            if select:
                svc.select(user, inv.id, GUILD)
        return inv.id

    def click(self, callback, *args, user=ALICE):
        interaction = it(user)
        self.arun(as_discord(callback, interaction, *args))
        return interaction.response.calls[0]

    def step(self, iid, step=None, user=ALICE, lang="en", **state):
        from apps.discord_bot.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(user, lang), iid, step, **state))

    def pulp_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.pulp.app_command.get_command(name)
        self.arun(cmd.callback(self.pulp, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def keeper_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.keeper_cog.app_command.get_command(name)
        self.arun(cmd.callback(self.keeper_cog, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def camp_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.campaign_cog.app_command.get_command(name)
        self.arun(cmd.callback(self.campaign_cog, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def campaign(self, ruleset="pulp", **rules):
        """Campaign "Masks" at TABLE, its ruleset set through /keeper rules."""
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            camp = CampaignService(c).create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
        self.keeper_cmd("rules", it(KEEPER, TABLE), ruleset=choice(ruleset), **rules)
        return camp.id

    def rules_of(self, cid):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            return CampaignService(c).channel_rules(cid)[1]

    def events(self):
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM pulp_events").fetchone()[0]

    # --- FX1: core characteristic provenance on screen (docs/PULP.md 1.3) ----------------------------
    def test_fx1_moving_the_core_offers_a_core_only_reroll_of_both(self):
        """Adventurer (core DEX or APP) chosen over filled characteristics: DEX flagged; moving the core
        to APP re-rolls APP on (1D6+13)x5 = (2+13)x5 = 75 and the old core DEX on 3D6x5 = 45."""
        from apps.discord_bot import pulp_creation_views as P
        iid = self.hero(select=False)                                 # DEX 50, APP 50, no archetype
        _, view = self.step(iid, "archetype")
        _, _, kw = self.click(view.take, "adventurer", "DEX")
        self.assertIn("**DEX** (50) was not rolled as the core characteristic", kw["embed"].description)
        self.assertEqual(kw["view"].reroll_button.label, "Re-roll DEX only")
        self.assertEqual(kw["view"].keep_button.label, "Keep DEX 50")
        _, _, kw = self.click(kw["view"].take, "adventurer", "APP")
        desc = kw["embed"].description
        self.assertIn("**APP** (50) was not rolled as the core characteristic", desc)
        self.assertIn("**DEX** (50) was your core before", desc)
        self.assertIn("3D6×5", desc)
        self.assertEqual(kw["view"].reroll_button.label, "Re-roll APP and DEX")
        before = self.inv(iid).characteristics
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([2, 3, 3, 3])):
            _, _, kw = self.click(kw["view"]._reroll)
        after = self.inv(iid).characteristics
        self.assertEqual((after["APP"], after["DEX"]), (75, 45))
        self.assertEqual({k: v for k, v in after.items() if k not in ("APP", "DEX")},
                         {k: v for k, v in before.items() if k not in ("APP", "DEX")})
        self.assertIn("APP re-rolled with (1D6+13)×5: 50 → **75**", kw["content"])
        self.assertIn("DEX re-rolled with 3D6×5: 50 → **45**", kw["content"])
        self.assertIsInstance(kw["view"], P.TalentsStepView)
        # control: the same core again changes nothing and offers nothing (APP 75 is a core value)
        _, view = self.step(iid, "archetype")
        _, _, kw = self.click(view.take, "adventurer", "APP")
        self.assertFalse(hasattr(kw["view"], "reroll_button"))
        self.assertEqual(self.inv(iid).characteristics["APP"], 75)

    def test_fx1_reroll_is_the_service_not_the_view(self):
        """C1 assumption A3: no core dice are rolled in apps/; the button calls InvestigatorService.reroll_core."""
        from apps.discord_bot import pulp_creation_views as P
        src = inspect.getsource(P)
        self.assertNotIn("roll_characteristic(", src)
        self.assertIn("reroll_core(", inspect.getsource(P.ArchetypeStepView._reroll))

    def test_cx12_pending_core_blocks_review_and_an_unusual_value_only_warns(self):
        """CX12 (docs/PULP.md 1.3): the stored pending flag, not the value, blocks finishing. Characteristics
        first, then Beefcake (core STR 80, a value the core dice can give): still pending, re-roll or keep offered,
        review blocks; Keep clears it. STR 60 typed after the core is not pending: a warning naming the core
        dice and quick-fire 90."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        iid = self.hero(select=False)                                   # STR 80 entered, no archetype yet
        with self.conn() as c:
            PulpService(c).set_archetype(ALICE, iid, "beefcake")
            CreationService(c).set_occupation(ALICE, iid, "pulp_archaeologist")
        embed, view = self.step(iid, "archetype")
        self.assertIn("**STR** (80) was not rolled as the core characteristic", embed.description)
        self.assertEqual((view.reroll_button.label, view.keep_button.label), ("Re-roll STR only", "Keep STR 80"))
        embed, review = self.step(iid, "review")
        self.assertIn("STR (80) was filled in before STR became the core characteristic", embed.description)
        self.assertTrue(review.finish_btn.disabled)
        zh, _ = self.step(iid, "review", lang="zh")
        self.assertIn("STR（80）是在它成为核心属性之前填写的", zh.description)
        _, _, kw = self.click(view._keep)                                # the explicit keep choice
        self.assertIn("Kept **STR** 80 as the core characteristic.", kw["content"])
        self.assertFalse(self.inv(iid).core_pending)
        embed, _ = self.step(iid, "review")
        self.assertNotIn("was filled in before", embed.description)
        self.assertNotIn("The core dice", embed.description)
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, iid, {"STR": 60})   # typed after the core
        embed, _ = self.step(iid, "review")
        self.assertIn("STR is 60. The core dice, (1D6+13)×5, give only 70, 75, 80, 85, 90, 95, and quick-fire "
                      "creation uses 90.", embed.description)
        _, view = self.step(iid, "archetype")
        self.assertFalse(hasattr(view, "reroll_button"))                  # nothing pending: nothing offered
        # control: typed after the core, a core value (85) is neither pending nor warned about
        with self.conn() as c:
            InvestigatorService(c).set_characteristics(ALICE, iid, {"STR": 85})
        embed, _ = self.step(iid, "review")
        self.assertNotIn("The core dice", embed.description)

    # --- FX2: ruleset switch -------------------------------------------------------------------
    def test_fx2_confirmation_lists_exactly_what_this_hero_loses(self):
        """The confirmation lists preview_switch_ruleset's codes for this hero; a refusal comes first."""
        from apps.discord_bot.pulp_creation_views import render_ruleset
        from cocbot.characters.service import CharacterError, InvestigatorService
        iid = self.hero(archetype="beefcake", talents=("keen_vision", "hardened"), select=False)
        embed, _ = self.build(lambda: render_ruleset(self.ctx(), iid))
        self.assertIn("**The switch clears:** characteristics, Luck, archetype and core characteristic, talents.",
                      embed.description)
        self.assertNotIn("its choices and skill points", embed.description)       # no occupation to lose
        bare = self.hero(name="Bare", ruleset="coc7e", chars=None, select=False)
        embed, _ = self.build(lambda: render_ruleset(self.ctx(), bare))
        self.assertIn("The switch clears nothing", embed.description)
        with self.conn() as c:
            InvestigatorService(c).update_bio(ALICE, bare, age=12)                 # fine for 7e, not for Pulp
        with self.assertRaises(CharacterError) as e:
            self.build(lambda: render_ruleset(self.ctx(), bare))
        self.assertEqual(e.exception.args[0].code, "pulp_age_range")

    def test_fx2_switch_result_lists_what_was_cleared(self):
        """The result lists the service's cleared codes (InvestigatorService.switch_ruleset)."""
        from apps.discord_bot.pulp_creation_views import render_ruleset
        iid = self.hero(archetype="beefcake", talents=("keen_vision", "hardened"), select=False)
        _, view = self.build(lambda: render_ruleset(self.ctx(), iid))
        _, _, kw = self.click(view._confirm)
        content = kw["content"]
        self.assertIn("Rules are now **Call of Cthulhu 7e**", content)
        self.assertIn("Cleared: characteristics, Luck, archetype and core characteristic, talents", content)
        inv = self.inv(iid)
        self.assertEqual((inv.ruleset, inv.archetype_key, inv.talents, inv.luck), ("coc7e", None, (), None))

    def test_fx2_confirmation_names_every_code_the_service_documents(self):
        """The confirmation's list is the service's documented set of cleared codes (RulesetSwitch), each
        with words in both languages; a code the service adds without words fails here."""
        import re as _re
        from apps.discord_bot import pulp_creation_views as P
        from cocbot.characters.service import RulesetSwitch
        from cocbot.i18n import CATALOG
        doc = " ".join((RulesetSwitch.__doc__ or "").split())
        documented = tuple(_re.search(r"as codes: ([a-z_, ]+) \(", doc).group(1).replace(" ", "").split(","))
        self.assertEqual(P.CLEARED_CODES, documented)
        for code in documented:
            self.assertIn(f"pc_cleared_{code}", CATALOG)

    def test_luck_cap_house_rule_shows_in_a_standard_campaign(self):
        """docs/PULP.md 2.20: the per-roll cap also works in a standard 7e campaign, so the rules say so."""
        self.campaign("coc7e")
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), luck_cap=choice(10)))
        self.assertIn("Luck limit per roll 10 (house rule)", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), luck_cap=choice(0)))
        self.assertNotIn("house rule", text)

    # --- FX3: one gate for campaign and hero ruleset -------------------------------------------
    def test_fx3_keeper_rules_shows_and_sets_other_rulesets_and_info_says_so(self):
        cid = self.campaign()
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE)))
        self.assertIn("Other rulesets: **not allowed** (only Pulp Cthulhu investigators can join)", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=True))
        self.assertIn("Other rulesets: **allowed**", text)
        self.assertTrue(self.rules_of(cid).allow_other_ruleset)
        info = it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, info))
        self.assertIn("Other rulesets allowed", info.response.calls[0][2]["embed"].description)
        self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=False)
        self.assertFalse(self.rules_of(cid).allow_other_ruleset)
        info = it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, info))
        self.assertNotIn("Other rulesets allowed", info.response.calls[0][2]["embed"].description)

    def test_fx3_join_refusal_reads_clearly_and_warnings_reach_player_and_keeper(self):
        from apps.discord_bot.keeper_views import render_request
        cid = self.campaign()
        bob = self.hero(BOB, "Bob", "coc7e", finish=True)
        text = text_of(self.camp_cmd("join", it(BOB, TABLE), str(bob)))
        self.assertIn("**Bob** plays standard Call of Cthulhu 7e and this campaign plays Pulp Cthulhu", text)
        self.assertIn("/keeper rules other_rulesets:True", text)
        self.assertNotIn("coc7e", text)
        self.lang(BOB, "zh")
        text = text_of(self.camp_cmd("join", it(BOB, TABLE), str(bob)))
        self.assertIn("标准克苏鲁的呼唤第七版", text)
        self.assertIn("低俗克苏鲁", text)
        self.lang(BOB, "en")
        self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=True)
        text = text_of(self.camp_cmd("join", it(BOB, TABLE), str(bob)))      # a request: not invited
        self.assertIn("**Bob** plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign", text)
        embed, view = self.build(lambda: render_request(self.ctx(KEEPER), cid, str(BOB)))
        self.assertIn("plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign", embed.description)
        _, _, kw = self.click(view._approve, user=KEEPER)
        self.assertIn("plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign", kw["content"])
        # /keeper invite approving a request shows the notes too: Ada holds 0 creation talents, campaign 2
        ada = self.hero(archetype="beefcake", finish=True)
        self.camp_cmd("join", it(ALICE, TABLE), str(ada))
        user = SimpleNamespace(id=ALICE)
        text = text_of(self.keeper_cmd("invite", it(KEEPER, TABLE), user))
        self.assertIn("took 0 pulp talents at creation; this campaign expects 2", text)
        # a ruleset change refused because of the mixed table reads clearly too
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=False))
        self.assertIn("Active participants play another ruleset than Pulp Cthulhu: Bob. Nothing changed.", text)
        self.assertTrue(self.rules_of(cid).allow_other_ruleset)

    # --- FX6: Luck spending on with the move to Pulp (book p. 60) -------------------------------
    def test_fx6_switching_to_pulp_says_luck_spending_is_on(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            cid = CampaignService(c).create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD).id
        self.assertFalse(self.rules_of(cid).luck_spending)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), ruleset=choice("pulp")))
        self.assertIn("Luck spending on rolls is now **on**", text)
        self.assertTrue(self.rules_of(cid).luck_spending)
        self.assertNotIn("normally allows it", text)                     # C2's old hint is gone
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), talents=3))      # a later edit: no note
        self.assertNotIn("now **on**", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), luck_spending=False))
        self.assertNotIn("now **on**", text)
        # control: a move to Pulp that sets Luck spending itself
        self.keeper_cmd("rules", it(KEEPER, TABLE), ruleset=choice("coc7e"))
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), ruleset=choice("pulp"), luck_spending=False))
        self.assertNotIn("now **on**", text)
        self.assertFalse(self.rules_of(cid).luck_spending)

    # --- FX7: trigger and sequence (docs/PULP.md 2.2, 2.6) -----------------------------------------
    def test_fx7_stay_conscious_offers_the_next_round_at_the_service_cost(self):
        self.hero(archetype="beefcake", finish=True)
        call = self.pulp_cmd("conscious", it(ALICE), 1)
        press = it(ALICE)
        self.arun(call[2]["view"].confirm_button.callback(press))
        kw = press.response.calls[0][2]
        nxt = kw["view"]
        self.assertEqual(nxt.next_button.label, "Next round (2): 2 Luck")           # 1, 2, 4: book p. 61
        other = it(BOB)
        self.arun(nxt.interaction_check(other))                                       # another user: refused
        self.assertIn("belongs to someone else", other.response.calls[0][1][0])
        button = it(ALICE)
        self.arun(nxt.next_button.callback(button))
        prompt = button.response.calls[0][2]
        self.assertIn("round 2", prompt["embed"].description)
        self.assertIn("Luck 49 − 2 = 47", prompt["embed"].description)
        confirm = it(ALICE)
        self.arun(prompt["view"].confirm_button.callback(confirm))
        self.assertEqual(self.inv_luck(), 47)
        self.assertEqual(confirm.response.calls[0][2]["view"].next_button.label, "Next round (3): 4 Luck")
        replay = it(ALICE, interaction_id=confirm.id)                                 # the same press again
        self.arun(prompt["view"].confirm_button.callback(replay))
        self.assertEqual(self.inv_luck(), 47)

    def inv_luck(self, user=ALICE):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            return InvestigatorService(c).active(user, GUILD).luck

    def test_fx7_scratch_at_full_hp_is_refused_with_the_service_answer(self):
        self.hero(archetype="beefcake", finish=True)                             # HP 24 of 24
        call = self.pulp_cmd("scratch", it(ALICE))
        self.assertNotIn("view", call[2])
        self.assertIn("maximum hit points (24)", text_of(call))
        self.assertEqual(self.events(), 0)

    # --- FX8, FX9: Pulp options and talents ---------------------------------------------------------
    def test_fx8_fx9_options_hold_both_draft_settings(self):
        from apps.discord_bot.pulp_creation_views import render_options
        iid = self.hero(archetype="beefcake", select=False)
        embed, view = self.build(lambda: render_options(self.ctx(), iid))
        self.assertEqual([o.value for o in view.talents_select.options], ["0", "1", "2", "3", "4"])
        self.assertEqual([o.value for o in view.talents_select.options if o.default], ["2"])
        self.assertFalse(view.low_button.disabled)
        self.assertIn("Talents at creation:** 2", embed.description)
        _, _, kw = self.click(view.set_talents, "3")
        self.assertIn("Talents at creation: 2 → **3**", kw["content"])
        self.assertEqual(self.inv(iid).creation_talents, 3)
        _, _, kw = self.click(kw["view"].set_talents, "5")                         # the service's range 0-4
        self.assertEqual(self.inv(iid).creation_talents, 3)
        # finished hero: no talents setting, the switch disabled, one line why
        done = self.hero(name="Bea", archetype="beefcake", finish=True, select=False)
        embed, view = self.build(lambda: render_options(self.ctx(), done))
        self.assertIsNone(view.talents_select)
        self.assertTrue(view.low_button.disabled)
        self.assertIn("on a finished hero they are the Keeper's call", embed.description)

    def test_fx9_talent_step_uses_the_hero_setting_and_rolls_only_open_talents(self):
        """Setting 3 (docs/PULP.md 1.20): three talents save (the step no longer passes the archetype's 2);
        "Roll randomly" fills the open places and skips talents the hero holds (D4 then D10, 1.8)."""
        from apps.discord_bot import pulp_creation_views as P
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(archetype="beefcake", select=False)
        with self.conn() as c:
            InvestigatorService(c).set_talents_allowed(ALICE, iid, 3)
            # held, not a creation talent (seeded directly: since CX6 a draft gets no talent outside the Talents step)
            from cocbot.db import repo_investigators as repo
            repo.add_talent(c, iid, "alert", "pulp", "award")
            c.commit()
        embed, view = self.step(iid, "talents")
        self.assertIn("Choose **3**", embed.description)
        self.assertEqual(view.random_button.label, "Roll randomly (3 left)")
        _, _, kw = self.click(view.save, ["keen_vision"])
        view = kw["view"]
        self.assertEqual(view.random_button.label, "Roll randomly (2 left)")
        # (1,1) Keen Vision held, (3,1) Alert held: both rolled again; then (2,1) Hardened, (2,2) Resilient
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 1, 3, 1, 2, 1, 2, 2])):
            _, _, kw = self.click(view._random)
        with self.conn() as c:
            self.assertEqual(P.creation_talents(c, iid), ["keen_vision", "hardened", "resilient"])
        self.assertTrue(kw["view"].random_button.disabled)
        _, _, kw = self.click(kw["view"]._random)
        self.assertIn("nothing to roll", kw["content"])

    def test_fx9_table_random_talents_follow_the_acting_hero(self):
        """C2 assumption A9: /pulp table random talents rolls the hero's number, never one it holds; 2 without a hero."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(CAROL, "Cora", archetype="beefcake")
        with self.conn() as c:
            InvestigatorService(c).set_talents_allowed(CAROL, iid, 3)
            from cocbot.db import repo_investigators as repo      # seeded directly (CX6: drafts refuse add_talent)
            repo.add_talent(c, iid, "keen_vision", "pulp", "award")
            c.commit()
        feed(1, 1, 1, 2, 2, 1, 2, 2)
        text = text_of(self.pulp_cmd("table", it(CAROL), choice("random_talents")))
        self.assertEqual(text.count("• "), 3)
        self.assertNotIn("Keen Vision", text)
        for name in ("Quick Healer", "Hardened", "Resilient"):
            self.assertIn(name, text)
        feed(1, 1, 1, 2)
        text = text_of(self.pulp_cmd("table", it(KEEPER), choice("random_talents")))     # no hero: 2
        self.assertEqual(text.count("• "), 2)
        self.assertIn("Keen Vision", text)

    # --- FX4, FX5, FX10, FX11: the new refusals and warnings where they arise -------------------------
    def test_new_warnings_and_refusals_are_shown_where_they_arise_in_both_languages(self):
        from apps.discord_bot.creation_views import ReviewStepView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.rules import MODE_SET
        from cocbot.occupations.service import CreationService
        for lang in ("en", "zh"):
            self.lang(ALICE, lang)
            self.lang(BOB, lang)
            zh = lang == "zh"
            with self.subTest(lang=lang, case="psychic warnings (FX10)"):
                iid = self.hero(name=f"Psy {lang}", archetype="beefcake", talents=("psychic_power", "keen_vision"),
                                select=False)
                with self.conn() as c:
                    svc = CreationService(c)
                    svc.set_occupation(ALICE, iid, "pulp_archaeologist")
                    svc.allocate(ALICE, iid, "clairvoyance", interest_points=10)
                    svc.allocate(ALICE, iid, "divination", interest_points=10)
                d = self.step(iid, "review", lang=lang)[0].description
                self.assertIn("超能力技能上" if zh else "Points are on 2 psychic skills", d)
                self.assertIn("请把多余" if zh else "Move the points off the extra psychic skills", d)
                self.assertIn("神秘主义者" if zh else "Psychic skills are for the Mystic archetype", d)
            with self.subTest(lang=lang, case="reconcile_first (FX4), archetype points and a talent"):
                iid = self.hero(name=f"Rec {lang}", archetype="adventurer", core="DEX", select=False)
                with self.conn() as c:
                    InvestigatorService(c).set_skill(ALICE, iid, "climb", 50)
                    InvestigatorService(c).set_skill(ALICE, iid, "cthulhu_mythos", 5)
                    CreationService(c).set_occupation(ALICE, iid, "pulp_archaeologist")
                _, view = self.step(iid, "allocation", lang=lang, screen="archetype")
                interaction = it(ALICE)
                self.arun(view.submit(interaction, {"climb": 10}, []))
                content = text_of(interaction.response.calls[0])
                self.assertIn("请先在“检查”步骤中处理" if zh else "Reconcile it first", content)
                _, tview = self.step(iid, "talents", lang=lang)
                interaction = it(ALICE)
                self.arun(tview.save(interaction, ["mythos_knowledge"]))
                self.assertIn("（5）" if zh else "hand-entered value (5)", text_of(interaction.response.calls[0]))
            with self.subTest(lang=lang, case="below_base_arch (FX4)"):
                iid = self.hero(name=f"Arch {lang}", archetype="adventurer", core="DEX", select=False)
                with self.conn() as c:
                    CreationService(c).set_occupation(ALICE, iid, "pulp_archaeologist")
                    CreationService(c).allocate_archetype(ALICE, iid, {"climb": 20}, MODE_SET)
                    # a hand value left from before fix round 1 (no writer makes one now; as tests/test_pulp_fixes.py)
                    c.execute("UPDATE investigator_skills SET value=25, source='manual' WHERE investigator_id=? "
                              "AND skill_key='climb'", (iid,))
                    c.commit()
                _, review = self.step(iid, "review", lang=lang)
                self.assertIsInstance(review, ReviewStepView)
                interaction = it(ALICE)
                self.arun(review.apply_reconcile(interaction, "convert:climb"))
                text = text_of(interaction.response.calls[0])
                self.assertIn("请改为丢弃" if zh else "below its base 20 plus 20 archetype points. Discard it", text)
            with self.subTest(lang=lang, case="skill_not_in_ruleset (FX5)"):
                if lang == "en":
                    self.hero(BOB, "Bob", "coc7e", finish=True)
                interaction = it(BOB)
                cmd = self.chars.app_command.get_command("skill")
                self.arun(cmd.callback(self.chars, interaction, "telekinesis", 30))   # lane S: Lore is 7e too
                text = text_of(interaction.response.calls[0])
                self.assertIn("请选择其他技能" if zh else "Choose another skill", text)
            with self.subTest(lang=lang, case="pulp_age_range (FX11)"):
                from apps.discord_bot.views import BioModal
                modal = self.build(lambda: BioModal(self.ctx(ALICE, lang), None, from_panel=False, ruleset="pulp"))
                set_input(modal.name_input, "Kid")
                set_input(modal.age_input, "12")
                for ti in (modal.occupation_input, modal.residence_input, modal.birthplace_input):
                    set_input(ti, "")
                interaction = it(ALICE)
                self.arun(modal.on_submit(interaction))
                text = text_of(interaction.response.calls[0])
                self.assertIn("15 到 90" if zh else "between 15 and 90 (got 12). Enter an age", text)

    # --- FX15: a Pulp basic sheet says what was not checked -----------------------------------------
    def test_fx15_basic_sheet_finish_says_what_is_not_checked(self):
        from apps.discord_bot.views import render_panel
        iid = self.hero(archetype="beefcake", select=False)
        panel = self.build(lambda: render_panel(self.ctx(), iid)[1])
        _, _, kw = self.click(panel.finish_button.callback)
        self.assertIn("**archetype**, the **talents** and the **skill points**", kw["content"])
        self.assertIn("Occupation & skills", kw["content"])
        self.assertEqual(kw["view"].finish_button.label, "Confirm unchecked")
        self.assertEqual(self.inv(iid).status, "draft")
        _, _, kw = self.click(kw["view"].finish_button.callback)
        self.assertEqual(self.inv(iid).status, "ready")
        self.assertIn("Pulp checks not made on this basic sheet: archetype, talents, skill points.", kw["content"])
        # control: a standard 7e basic sheet confirms too (lane F, F11: both rulesets), with no Pulp line
        seven = self.hero(BOB, "Bob", "coc7e", select=False)
        panel = self.build(lambda: render_panel(self.ctx(BOB), seven)[1])
        _, _, kw = self.click(panel.finish_button.callback, user=BOB)
        self.assertEqual(self.inv(seven).status, "draft")
        self.assertEqual(kw["view"].finish_button.label, "Confirm unchecked")
        self.assertNotIn("Pulp", kw["content"])
        _, _, kw = self.click(kw["view"].finish_button.callback, user=BOB)
        self.assertEqual(self.inv(seven).status, "ready")
        self.assertNotIn("Pulp", kw["content"])

    # --- C2 A1: one plan for the confirmation and the action ------------------------------------------
    def test_preview_is_the_plan_the_action_executes_and_writes_nothing(self):
        """Each of the six spends: the preview's cost and Luck after equal the action's (same state);
        the preview writes nothing; refusals are the action's own (docs/PULP.md 2.2-2.6)."""
        from cocbot.characters.service import CharacterError, InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(archetype="beefcake", finish=True)
        with self.conn() as c:
            PulpService(c).add_talent(ALICE, iid, "tough_guy", "pulp", "award")
            PulpService(c).add_talent(ALICE, iid, "resilient", "pulp", "award")
        cases = [("scratch", {}, lambda s: s.scratch(ALICE, SeqRandom([3]), GUILD, LOUNGE)),
                 ("ignore_fumble", {}, lambda s: s.ignore_fumble(ALICE, GUILD, LOUNGE)),
                 ("halve_sanity", {"loss": 6, "use_resilient": 2},
                  lambda s: s.halve_sanity(ALICE, 6, 2, GUILD, LOUNGE)),
                 ("stay_conscious", {"round_number": 3}, lambda s: s.stay_conscious(ALICE, 3, GUILD, LOUNGE)),
                 ("talent_spend", {"talent_key": "tough_guy"}, lambda s: s.talent_spend(ALICE, "tough_guy", GUILD,
                                                                                        LOUNGE)),
                 ("avoid_death", {}, lambda s: s.avoid_death(ALICE, SeqRandom([2]), GUILD, LOUNGE))]
        for kind, opts, act in cases:
            with self.subTest(kind=kind):
                with self.conn() as c:
                    InvestigatorService(c).set_resources(ALICE, iid, hp=10, luck=60)
                    n = self.events()
                    plan = PulpService(c).preview(ALICE, kind, GUILD, LOUNGE, **opts)
                    self.assertEqual(self.events(), n)
                    self.assertEqual(self.inv(iid).luck, 60)
                    res = act(PulpService(c))
                self.assertEqual((plan.cost, plan.luck_after), (res.luck_cost, res.luck_after))
        # refusals: the preview raises exactly what the action raises
        with self.conn() as c:
            InvestigatorService(c).set_resources(ALICE, iid, hp=24, luck=25)
            svc = PulpService(c)
            for kind, act in (("scratch", lambda: svc.scratch(ALICE, SeqRandom([3]), GUILD, LOUNGE)),
                              ("avoid_death", lambda: svc.avoid_death(ALICE, SeqRandom([3]), GUILD, LOUNGE))):
                with self.assertRaises(CharacterError) as a:
                    svc.preview(ALICE, kind, GUILD, LOUNGE)
                with self.assertRaises(CharacterError) as b:
                    act()
                self.assertEqual(a.exception.args[0].code, b.exception.args[0].code)

    def test_confirmation_text_holds_no_rule_logic(self):
        """C2 assumption A1: cost and refusal logic left cocbot/ui/pulp_text.py."""
        from cocbot.ui import pulp_text
        src = inspect.getsource(pulp_text.confirm_text)
        self.assertNotIn("raise ", src.split('"""')[-1].replace("raise ValueError(p.kind)", ""))
        self.assertNotIn("R.", src)
        self.assertFalse(hasattr(pulp_text, "_need") or hasattr(pulp_text, "_hp"))

    # --- C2 A3: healing is a service action (docs/PULP.md 2.15) ---------------------------------------
    def test_heal_is_the_service_personal_applies_campaign_returns_the_number(self):
        """First Aid 1D4 (die 3): HP 10 + 3 = 13 on the personal sheet, one pulp_events row, replay changes
        nothing. Natural with Quick Healer and Medicine: 3 + 1 = 4, capped at the maximum 24. In a campaign
        the campaign values do not change and the row keeps the sheet's HP; the result gives the number."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(archetype="beefcake", finish=True)
        with self.conn() as c:
            InvestigatorService(c).set_resources(ALICE, iid, hp=10)
            svc = PulpService(c)
            res = svc.heal(ALICE, "first_aid", SeqRandom([3]), guild_id=GUILD, channel_id=LOUNGE, request_id="h1")
            self.assertEqual((res.hp_before, res.heal_amount, res.hp_after, res.applied), (10, 3, 13, True))
            again = svc.heal(ALICE, "first_aid", SeqRandom([4]), guild_id=GUILD, channel_id=LOUNGE, request_id="h1")
            self.assertTrue(again.replayed)
            self.assertEqual(again.hp_after, 13)
            row = c.execute("SELECT kind, luck_before, luck_after, hp_before, hp_after FROM pulp_events").fetchall()
            self.assertEqual([tuple(r) for r in row], [("heal", 50, 50, 10, 13)])
            svc.add_talent(ALICE, iid, "quick_healer", "pulp", "award")
            InvestigatorService(c).set_resources(ALICE, iid, hp=22)
            res = svc.heal(ALICE, "natural", None, medicine_success=True, guild_id=GUILD, channel_id=LOUNGE)
            self.assertEqual((res.heal_amount, res.hp_after, res.heal), (4, 24, 2))
        self.assertEqual(self.inv(iid).hp, 24)
        cid = self.campaign()
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).invite(KEEPER, cid, ALICE)
            CampaignService(c).join(ALICE, cid, iid)
            CampaignService(c).adjust(KEEPER, cid, iid, {"hp": 10}, confirmed=True)
        feed(2)
        text = text_of(self.pulp_cmd("heal", it(ALICE, TABLE), choice("first_aid")))
        self.assertIn("HP 10 + 2 = 12", text)
        self.assertIn("ask them to add 2 HP", text)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT hp FROM campaign_investigators WHERE investigator_id=?",
                                       (iid,)).fetchone()[0], 10)
            last = c.execute("SELECT campaign_id, hp_before, hp_after FROM pulp_events ORDER BY event_id DESC"
                             ).fetchone()
        self.assertEqual(tuple(last), (cid, 10, 10))
        # no healing arithmetic left in apps/
        from apps.discord_bot import pulp_cog
        heal_src = inspect.getsource(pulp_cog.PulpCog.heal.callback)
        self.assertNotIn("healing(", heal_src)
        self.assertNotIn("min(", heal_src)
        self.assertNotIn("set_resources", heal_src)

    # --- C2 A7: apps/ calls no private name -------------------------------------------------------
    def test_apps_call_no_private_name_of_another_module(self):
        """Any name.attr access where attr starts with "_" and name is not self/a view of the same
        module. The two upstream CampaignService._campaign calls predate the fork (not this lane's
        grant; listed in the lane report) and are the only exceptions."""
        allowed = {"svc._campaign(", "CampaignService(conn)._campaign("}
        found = []
        folder = os.path.join(REPO, "apps", "discord_bot")
        pattern = re.compile(r"([A-Za-z_][\w\.]*(?:\([^()]*\))?)\._[a-z]\w*\(?")
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                for no, line in enumerate(fh, 1):
                    for m in pattern.finditer(line):
                        owner = m.group(1)
                        if owner.split(".")[0] in ("self", "view", "cls", "_Base") or m.group(0) in allowed:
                            continue
                        found.append(f"{name}:{no}: {m.group(0)}")
        self.assertEqual(found, [])

    # --- C2 A5: read-only commands in a campaign channel ----------------------------------------------
    def test_read_only_commands_get_read_only_wording_in_a_campaign_channel(self):
        self.campaign()
        self.hero(KEEPER, "Kim", archetype="beefcake", finish=True)
        for name, args in (("wound", (5,)), ("talents", ())):
            with self.subTest(command=name):
                text = text_of(self.pulp_cmd(name, it(KEEPER, TABLE), *args))
                self.assertIn(f"/pulp {name} shows your own hero and changes nothing", text)
                self.assertNotIn("would change your personal sheet", text)
        text = text_of(self.pulp_cmd("scratch", it(KEEPER, TABLE)))                 # control: a spend
        self.assertIn("would change your personal sheet", text)

    # --- FX16: no committed file points at the uncommitted docs/pulp folder ---------------------------
    def test_no_file_refers_to_docs_pulp(self):
        found = []
        for top in ("apps", "cocbot", "data", "tests", "docs"):
            for root, dirs, files in os.walk(os.path.join(REPO, top)):
                dirs[:] = [d for d in dirs if d != "__pycache__" and not (top == "docs" and d == "pulp")]
                for f in files:
                    if f.endswith((".py", ".sql", ".md", ".json")):
                        with open(os.path.join(root, f), encoding="utf-8") as fh:
                            if "docs/" + "pulp/" in fh.read():
                                found.append(os.path.relpath(os.path.join(root, f), REPO))
        self.assertEqual(found, [])

    # --- strings ---------------------------------------------------------------------------------------
    def test_every_lane_key_renders_in_both_languages(self):
        import string
        from cocbot.i18n import CATALOG, render
        path = os.path.join(REPO, "cocbot", "i18n.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        block = src[src.index("BEGIN lane INT"):src.index("END lane INT")]
        keys = re.findall(r'^\s+"(\w+)": \(', block, re.M)
        self.assertGreater(len(keys), 30)
        cjk = re.compile(r"[一-鿿、]")
        for k in keys:
            en, zh = CATALOG[k]
            with self.subTest(key=k):
                fields = {f for _, f, _, _ in string.Formatter().parse(en) if f}
                self.assertEqual(fields, {f for _, f, _, _ in string.Formatter().parse(zh) if f})
                self.assertTrue(cjk.search(zh), zh)
                for lang in ("en", "zh", "both"):
                    self.assertTrue(render(k, lang, **{f: "X" for f in fields}))


class SwitchPreviewTests(unittest.TestCase):
    """InvestigatorService.preview_switch_ruleset (fix round FX2, dispatcher grant): the same codes the
    switch then clears, for several draft states, and nothing written by the preview. Expected codes are
    typed from the switch's documented contract (RulesetSwitch) and the state each case builds."""

    def setUp(self):
        from tests.helpers import fresh_db
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.conn = fresh_db()
        self.svc, self.creation, self.pulp = InvestigatorService(self.conn), CreationService(self.conn), \
            PulpService(self.conn)

    def tearDown(self):
        self.conn.close()
        self.env.stop()

    def snapshot(self, iid):
        rows = {}
        for table in ("investigators", "investigator_skills", "investigator_skill_points",
                      "investigator_occupation_picks", "investigator_talents"):
            rows[table] = sorted(tuple(r) for r in self.conn.execute(
                f"SELECT * FROM {table} WHERE investigator_id=?", (iid,)))
        return rows

    def check(self, iid, target, expected):
        before, changes = self.snapshot(iid), self.conn.total_changes
        preview = self.svc.preview_switch_ruleset(ALICE, iid, target)
        self.assertEqual(self.conn.total_changes, changes)          # the preview writes nothing
        self.assertEqual(self.snapshot(iid), before)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(preview, expected)
        self.assertEqual(self.svc.switch_ruleset(ALICE, iid, target).cleared, preview)
        return self.svc.get(ALICE, iid)

    def test_preview_equals_what_the_switch_clears(self):
        # 1. a standard 7e draft whose occupation Pulp also offers (Accountant): the occupation survives
        a = self.svc.create(ALICE, "Ann", "coc7e")
        self.svc.set_characteristics(ALICE, a.id, FULL)
        self.creation.set_occupation(ALICE, a.id, "accountant")
        inv = self.check(a.id, "pulp", ("characteristics", "luck"))
        self.assertIsNotNone(inv.occupation_id)
        # 2. a full Pulp draft with a Pulp occupation, archetype points and Medium (Pulp-only; Lore is a
        #    standard skill since lane S): the occupation goes
        b = self.svc.create(ALICE, "Bea", "pulp")
        self.pulp.set_archetype(ALICE, b.id, "adventurer", "DEX")
        self.svc.set_characteristics(ALICE, b.id, {**FULL, "DEX": 80})
        self.pulp.set_creation_talents(ALICE, b.id, ["lore", "keen_vision"])
        self.creation.set_occupation(ALICE, b.id, "pulp_archaeologist")
        self.creation.allocate_archetype(ALICE, b.id, {"climb": 20})
        self.creation.allocate(ALICE, b.id, "medium", interest_points=20)
        inv = self.check(b.id, "coc7e", ("characteristics", "luck", "archetype", "talents", "archetype_points",
                                         "occupation", "ruleset_skills"))
        self.assertIsNone(inv.occupation_id)
        # 3. a Pulp draft with only the two per-hero settings changed
        c = self.svc.create(ALICE, "Cy", "pulp")
        self.svc.set_low_pulp_hp(ALICE, c.id, True)
        self.svc.set_talents_allowed(ALICE, c.id, 3)
        self.check(c.id, "coc7e", ("low_pulp_hp", "talents_allowed"))
        # 4. a Pulp draft keeping its occupation, with Medium points on it: only the skill rows go
        d = self.svc.create(ALICE, "Dee", "pulp")
        self.svc.set_characteristics(ALICE, d.id, FULL)
        self.creation.set_occupation(ALICE, d.id, "accountant")
        self.creation.allocate(ALICE, d.id, "medium", interest_points=10)
        inv = self.check(d.id, "coc7e", ("characteristics", "luck", "ruleset_skills"))
        self.assertIsNotNone(inv.occupation_id)
        # 5. the same ruleset: nothing, and the same refusals as the switch
        self.assertEqual(self.check(d.id, "coc7e", ()).ruleset, "coc7e")
        from cocbot.characters.service import CharacterError
        self.svc.update_bio(ALICE, d.id, age=12)
        for call in (lambda: self.svc.preview_switch_ruleset(ALICE, d.id, "pulp"),
                     lambda: self.svc.switch_ruleset(ALICE, d.id, "pulp")):
            with self.assertRaises(CharacterError) as e:
                call()
            self.assertEqual(e.exception.args[0].code, "pulp_age_range")
        eve = self.svc.create(ALICE, "Eve", "coc7e")
        self.svc.set_characteristics(ALICE, eve.id, FULL)
        self.svc.finalize(ALICE, eve.id)
        for call in (lambda: self.svc.preview_switch_ruleset(ALICE, eve.id, "pulp"),
                     lambda: self.svc.switch_ruleset(ALICE, eve.id, "pulp")):
            with self.assertRaises(CharacterError) as e:
                call()
            self.assertEqual(e.exception.args[0].code, "ruleset_draft_only")


if __name__ == "__main__":
    unittest.main()
