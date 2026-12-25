"""Discord screens, the preview and heal services,
public names in apps/, and the read-only wording (mocked interactions against a real temporary
database).

Expected values: docs/PULP.md (items cited per test: dice 1.3, talents 1.8 and 1.20, Luck spends
2.2-2.6, healing 2.15), and for each
refusal the service's own message (the screen must show the service's answer, not its own).
Each test sits beside a control (a standard 7e investigator, a rule left off, another user).
"""
import asyncio
import inspect
import itertools
import os
import random
import unittest
from types import SimpleNamespace
from unittest import mock

from engine.rolling import dice
from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, visible_reply, with_edits, FakeFollowup, FakeResponse, as_discord

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

KEEPER, ALICE, BOB, CAROL = 300000000000000001, 111111111111111111, 222222222222222222, 333333333333333333
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
# Pulp HP (CON 55 + SIZ 65) / 5 = 24; STR 80 is a possible core value for Beefcake (70-95, docs/PULP.md 1.3)
FULL = {"STR": 80, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
_ids = itertools.count(50_000)


def it(user_id, channel_id=LOUNGE, interaction_id=None):
    return with_edits(SimpleNamespace(id=interaction_id or next(_ids), user=SimpleNamespace(id=user_id, display_name="User"),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=None, namespace=SimpleNamespace()))


def choice(value):
    return SimpleNamespace(value=value, name=str(value))


def feed(*values):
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
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from apps.discord_bot.play.luck.pulp_cog import PulpCog

        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.addCleanup(self.env.stop)     # also when set-up fails after this line
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
        self.chars = CharacterCog(self.bot, self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        self.pulp = PulpCog(self.bot, self.db)
        for cog in (self.chars, self.campaign_cog, self.keeper_cog, self.pulp):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    # --- helpers ---------------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def ctx(self, user=ALICE, lang="en"):
        from apps.discord_bot.posts.panels import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def lang(self, user, lang):
        from engine.text.preferences import set_language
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
        from tests.fakes import editor_press
        editor_press(interaction, callback, self.db)
        self.arun(as_discord(callback, interaction, *args))
        return visible_reply(interaction)

    def step(self, iid, step=None, user=ALICE, lang="en", **state):
        from apps.discord_bot.creation.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(user, lang), iid, step, **state))

    def pulp_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.pulp.app_command.get_command(name)
        self.arun(cmd.callback(self.pulp, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def keeper_cmd(self, name, interaction, *args, **kwargs):
        cmd = self.keeper_cog.app_command.get_command(name)
        self.arun(cmd.callback(self.keeper_cog, interaction, *args, **kwargs))
        return visible_reply(interaction)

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

    # --- core characteristic provenance on screen (docs/PULP.md 1.3) ----------------------------
    def test_moving_the_core_offers_a_core_only_reroll_of_both(self):
        """Adventurer (core DEX or APP) chosen over filled characteristics: DEX flagged; moving the core
        to APP re-rolls APP on (1D6+13)x5 = (2+13)x5 = 75 and the old core DEX on 3D6x5 = 45."""
        from apps.discord_bot.creation import pulp_creation_views as P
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


    def test_pending_core_blocks_review_and_an_unusual_value_only_warns(self):
        """(docs/PULP.md 1.3): the stored pending flag, not the value, blocks finishing. Characteristics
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

    # --- ruleset switch -------------------------------------------------------------------
    def test_confirmation_lists_exactly_what_this_hero_loses(self):
        """The confirmation lists preview_switch_ruleset's codes for this hero; a refusal comes first."""
        from apps.discord_bot.creation.pulp_options import render_ruleset
        from cocbot.characters.service import InvestigatorService
        from engine.errors import CharacterError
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


    # --- one gate for campaign and hero ruleset -------------------------------------------
    def test_keeper_rules_shows_and_sets_other_rulesets_and_info_says_so(self):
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

    def test_join_refusal_reads_clearly_and_warnings_reach_player_and_keeper(self):
        from apps.discord_bot.keeper.roster_views import render_request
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
        from apps.discord_bot.posts.panels import Ctx
        ctx = Ctx(self.db, KEEPER, GUILD, channel_id=LOUNGE)
        embed, view = self.build(lambda: render_request(ctx, cid, str(BOB)))
        self.assertIn("plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign", embed.description)
        _, _, kw = self.click(view._approve, user=KEEPER)
        self.assertIn("plays standard Call of Cthulhu 7e in a Pulp Cthulhu campaign", kw["content"])
        # /keeper invite approving a request shows the notes too: Ada holds 0 creation talents, campaign 2
        ada = self.hero(archetype="beefcake", finish=True)
        self.camp_cmd("join", it(ALICE, TABLE), str(ada))
        user = SimpleNamespace(id=ALICE)
        text = text_of(self.keeper_cmd("invite", it(KEEPER, TABLE), user))
        self.assertIn("number of pulp talents at creation is 0; this campaign expects 2", text)
        # a ruleset change refused because of the mixed table reads clearly too
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=False))
        self.assertIn("Active participants play another ruleset than Pulp Cthulhu: Bob. Nothing changed.", text)
        self.assertTrue(self.rules_of(cid).allow_other_ruleset)


    # --- trigger and sequence (docs/PULP.md 2.2, 2.6) -----------------------------------------
    def test_stay_conscious_offers_the_next_round_at_the_service_cost(self):
        self.hero(archetype="beefcake", finish=True)
        call = self.pulp_cmd("conscious", it(ALICE), 1)
        press = it(ALICE)
        self.arun(call[2]["view"].confirm_button.callback(press))
        nxt = press.followup.calls[-1][1]["view"]               # on the public post, not the reply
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
        self.assertEqual(confirm.followup.calls[-1][1]["view"].next_button.label, "Next round (3): 4 Luck")
        replay = it(ALICE, interaction_id=confirm.id)                                 # the same press again
        self.arun(prompt["view"].confirm_button.callback(replay))
        self.assertEqual(self.inv_luck(), 47)

    def inv_luck(self, user=ALICE):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            return InvestigatorService(c).active(user, GUILD).luck

    def test_scratch_at_full_hp_is_refused_with_the_service_answer(self):
        self.hero(archetype="beefcake", finish=True)                             # HP 24 of 24
        call = self.pulp_cmd("scratch", it(ALICE))
        self.assertNotIn("view", call[2])
        self.assertIn("maximum hit points (24)", text_of(call))
        self.assertEqual(self.events(), 0)


    def test_talent_step_uses_the_hero_setting_and_rolls_only_open_talents(self):
        """Setting 3 (docs/PULP.md 1.20): three talents save (the step no longer passes the archetype's 2);
        "Roll randomly" fills the open places and skips talents the hero holds (D4 then D10, 1.8)."""
        from apps.discord_bot.creation import pulp_creation_views as P
        from apps.discord_bot.creation.pulp_steps import creation_talents
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(archetype="beefcake", select=False)
        with self.conn() as c:
            InvestigatorService(c).set_talents_allowed(ALICE, iid, 3)
            # held, not a creation talent (seeded directly: a draft gets no talent outside the Talents step)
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
            self.assertEqual(creation_talents(c, iid), ["keen_vision", "hardened", "resilient"])
        self.assertTrue(kw["view"].random_button.disabled)
        _, _, kw = self.click(kw["view"]._random)
        self.assertIn("nothing to roll", kw["content"])

    def test_table_random_talents_follow_the_acting_hero(self):
        """/pulp table random talents rolls the hero's number, never one it holds; 2 without a hero."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        iid = self.hero(CAROL, "Cora", archetype="beefcake")
        with self.conn() as c:
            InvestigatorService(c).set_talents_allowed(CAROL, iid, 3)
            from cocbot.db import repo_investigators as repo      # seeded directly (drafts refuse add_talent)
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


    # --- a Pulp basic sheet says what was not checked -----------------------------------------
    def test_basic_finish_reads_the_campaign_count_again_at_confirmation(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        cid = self.campaign()
        iid = self.hero(archetype="cold_blooded", talents=("lucky", "keen_vision"))
        with self.conn() as c:
            CampaignService(c).set_creation_campaign(ALICE, iid, cid, GUILD)
        panel = self.build(lambda: render_panel(self.ctx(), iid)[1])
        _, _, warning = self.click(panel.finish_button.callback)
        self.assertIn("Cold Blooded → Hardened", warning["content"])
        self.assertIn("Mystic → Psychic Power", warning["content"])
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, cid, pulp_talents=0)
        _, _, current = self.click(warning["view"].children[0].callback)
        self.assertIn("Talents 0", current["content"])
        self.assertEqual(self.inv(iid).status, "draft")
        with self.assertRaisesRegex(InvalidState, "drop 2"):
            self.click(current["view"].children[0].callback)
        self.assertEqual(self.inv(iid).status, "draft")

    def test_basic_sheet_finish_says_what_is_not_checked(self):
        from apps.discord_bot.sheet.editor import render_panel
        iid = self.hero(archetype="beefcake", select=False)
        panel = self.build(lambda: render_panel(self.ctx(), iid)[1])
        _, _, kw = self.click(panel.finish_button.callback)
        self.assertIn("**archetype**, the **talents** and the **skill points**", kw["content"])
        self.assertIn("Occupation & skills", kw["content"])
        self.assertEqual(kw["view"].children[0].label, "Confirm")
        self.assertEqual(self.inv(iid).status, "draft")
        _, _, kw = self.click(kw["view"].children[0].callback)
        self.assertEqual(self.inv(iid).status, "ready")
        self.assertIn("skipped occupation and skill-point checks", kw["content"])
        self.assertIn("Archetype and talents also unchecked", kw["content"])
        self.assertIn("Pulp heroes take no age adjustments.", kw["content"])
        self.assertNotIn("confirm them with your Keeper", kw["content"])
        # control: a standard 7e basic sheet confirms too (both rulesets), with no Pulp line
        seven = self.hero(BOB, "Bob", "coc7e", select=False)
        panel = self.build(lambda: render_panel(self.ctx(BOB), seven)[1])
        _, _, kw = self.click(panel.finish_button.callback, user=BOB)
        self.assertEqual(self.inv(seven).status, "draft")
        self.assertEqual(kw["view"].children[0].label, "Confirm")
        self.assertNotIn("Pulp", kw["content"])
        _, _, kw = self.click(kw["view"].children[0].callback, user=BOB)
        self.assertEqual(self.inv(seven).status, "ready")
        self.assertNotIn("Pulp", kw["content"])
        self.assertIn("confirm them with your Keeper", kw["content"])


    # --- healing is a service action (docs/PULP.md 2.15) ---------------------------------------
    def test_heal_is_the_service_personal_applies_campaign_returns_the_number(self):
        """First Aid 1D4 (die 3): HP 10 + 3 = 13 on the personal sheet, one pulp_events row, replay changes
        nothing. Natural with Quick Healer and Medicine: 3 + 1 = 4, capped at the maximum 24. In a campaign
        the hit points change too and the row keeps the new HP."""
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
        self.assertIn("HP 10 → 12 of 24 (+2)", text)
        self.assertIn("in the campaign history", text)                   # applied in a campaign too
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT hp_current FROM investigators WHERE investigator_id=?",
                                       (iid,)).fetchone()[0], 12)
            last = c.execute("SELECT campaign_id, hp_before, hp_after FROM pulp_events ORDER BY event_id DESC"
                             ).fetchone()
        self.assertEqual(tuple(last), (cid, 10, 12))
        # no healing arithmetic left in apps/
        from apps.discord_bot.play.luck import pulp_cog
        heal_src = inspect.getsource(pulp_cog.PulpCog.heal.callback)
        self.assertNotIn("healing(", heal_src)
        self.assertNotIn("min(", heal_src)
        self.assertNotIn("set_resources", heal_src)


if __name__ == "__main__":
    unittest.main()
