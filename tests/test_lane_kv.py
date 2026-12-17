"""Lane Kv: the Keeper sees every roll in a campaign's channels; hiding stays where there is no Keeper to see for.

Expected values are authored here by hand from the lane brief (the owner: "The keeper should always be able to see all
rolls"; on the change: "Perfect"), never computed by the code under test:

* the table: who (a participant; the Keeper; an assistant; a member without an active hero; an outsider; anyone outside
  a campaign; a direct message) x the stored rule (public; private, a rules row written by hand as before the lane) x
  hidden (for the commands that have the option: /check, /check with a Keeper-picks request, /roll) x the action, driven
  through the commands: public, shown only to the caller, or refused (the lane's own refusal by its exact text; a
  refusal that is not this lane's, such as a Pulp command by a non-participant in a campaign's channel, as a refusal
  that changes nothing); what /check stores; and, in every cell, no "private roll" line in any campaign's history;
* old rows (a private roll and its Keeper's line, made by hand) read as before;
* the stored format: the rule still reads and validates, "private" included, and is honoured as public; setting it to
  private is refused, public accepted;
* /keeper rules has no visibility option and no summary says private; every new or changed message in both languages.

Mocked interactions, a real temporary database (tests.test_pulp_discord_play's fixtures).
"""
import inspect
import re
import unittest

from cocbot.i18n import CATALOG, render
from tests import test_pulp_discord_play as play
from tests.helpers import old_private_roll, roll_message, store_rules
from tests.test_discord_layer import HAVE_DISCORD

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of the campaign
DORA = 666666666666666666           # a player member of the campaign with no active hero in it
DM = 700000000000000055             # a direct message: no guild, a channel no campaign holds
CJK = re.compile(r"[一-鿿]")

# authored from the brief (V1): the lane's refusal of /check hidden:true by a participant, as the participant sees it
KV_REFUSED = ("⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without "
              "`hidden`; for a roll the table should not see, use your private channel with the Keeper.")
RETIRED = ("Private rolls are no longer a campaign setting: the Keeper sees every roll in the campaign's channels. For "
           "rolls the table should not see, give each player a private channel with you and link it with "
           "`/keeper channel link:True`.")

# who: (user, channel, in the campaign's channel, a participant, a Keeper role)
WHO = {"participant": (ALICE, TABLE, True, True, False),
       "Keeper": (KEEPER, TABLE, True, False, True),
       "assistant": (CAROL, TABLE, True, False, True),
       "member without a hero": (DORA, TABLE, True, False, False),
       "outsider": (BOB, TABLE, True, False, False),
       "outside a campaign": (ALICE, LOUNGE, False, False, False),
       "direct message": (ALICE, DM, False, False, False)}
PUBLIC, CALLER, REFUSED = "public", "shown only to the caller", "refused"
ACTIONS = ("/check", "/check with a Keeper-picks request", "a Pulp Luck spend", "/pulp table", "/pulp heal",
           "a talent change", "/keeper luck_recovery", "/roll")
HIDDEN_OPTION = ("/check", "/check with a Keeper-picks request", "/roll")      # the commands with a hidden option


def expected(who, action, hidden):
    """The table, by hand from the brief: (outcome, refusal text or None, rolls.visibility stored by /check or None).
    The stored rule is not an argument: under "private" every cell is as under "public" (V1)."""
    _, _, here, participant, keeper = WHO[who]
    if action == "/roll":                                               # V2: as today, everywhere
        return (CALLER if hidden else PUBLIC), None, None
    if action == "/check":
        if participant and hidden:                                      # V1
            return REFUSED, KV_REFUSED, None
        return (CALLER, None, "private") if hidden else (PUBLIC, None, "public")     # V2
    if action == "/check with a Keeper-picks request":
        if not participant:                                            # no request: the player names it, or no hero
            return REFUSED, None, None
        return (REFUSED, KV_REFUSED, None) if hidden else (PUBLIC, None, "public")  # V6: the result is the message
    if action == "/keeper luck_recovery":
        return (PUBLIC, None, None) if keeper else (REFUSED, None, None)
    if action == "/pulp table":                                        # C7: anyone; V1: never private
        return PUBLIC, None, None
    if here and not participant:                                       # C6: no Pulp action for a non-participant
        return REFUSED, None, None
    if action == "a Pulp Luck spend":
        return PUBLIC, None, None
    # /pulp heal (V3) and a talent change: public for a participant, shown only to the player elsewhere, as today
    return (PUBLIC if participant else CALLER), None, None


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TableTests(unittest.TestCase):
    def setUp(self):
        play.PulpDiscordTests.setUp(self)
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        self.cid = self.campaign()
        with self.conn() as c:
            svc = CampaignService(c)
            svc.set_assistant(KEEPER, self.cid, CAROL, True)
            svc._set_member(self.cid, DORA, "player", "active")           # a member, no hero in the campaign
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Intimidate", 50)
            InvestigatorService(c).select(ALICE, self.ada_id, None)      # Ada answers in a direct message too
        self.give("scary")

    def tearDown(self):
        play.PulpDiscordTests.tearDown(self)

    # --- the interaction a cell's user sends ---
    @staticmethod
    def _it(who, press=False):
        uid, channel = WHO[who][:2]
        if press:
            from tests.test_lane_tk import _it
            i = _it(uid, channel)
        else:
            i = play.it(uid, channel)
        if channel == DM:
            i.guild_id = None
        return i

    def q(self, sql, *args):
        with self.conn() as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def rows(self):
        return self.q("SELECT COUNT(*) FROM rolls")[0][0]

    def history_rolls(self):
        """Every "private roll" line in any campaign's history (invariant 2)."""
        return self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='roll'")[0][0]

    @staticmethod
    def _shown(call):
        """(public, shown only to the caller) for one reply or follow-up."""
        k = call[-1]                    # a reply (kind, args, kwargs) or a follow-up (args, kwargs)
        return CALLER if k.get("ephemeral") else PUBLIC

    def run_cell(self, who, action, hidden):
        """Drive one cell through the commands. Returns (outcome, the refusal's text or None, rolls.visibility of the
        roll it stored or None)."""
        play.feed(*([3] * 40))
        before = self.rows()
        i = self._it(who)
        if action == "/roll":
            self.arun(self.bot.tree.get_command("roll").callback(i, "1d6", hidden))
            self.assertEqual(self.rows(), before)                       # /roll stores nothing
            return self._shown(i.response.calls[0]), None, None
        if action in ("/check", "/check with a Keeper-picks request"):
            request = action != "/check"
            args = ("intimidate", 0, play.choice("hard"), True, hidden, "scary") if request else \
                ("50", 0, None, True, hidden)
            self.arun(self.bot.tree.get_command("check").callback(i, *args))
            kind, a, k = i.response.calls[0]
            if "embed" not in k and k.get("view") is None:                # a refusal: nothing rolled
                self.assertTrue(k.get("ephemeral"))
                self.assertEqual(self.rows(), before)
                return REFUSED, (a[0] if a[0] == KV_REFUSED else None), None
            if request:                                                # a public request: the Keeper picks, Ada rolls
                from apps.discord_bot.roll_views import KeeperPickView
                view = k["view"]
                self.assertIsInstance(view, KeeperPickView)
                self.assertNotIn("ephemeral", k)
                self.assertEqual(self.rows(), before)
                pick = self._it("Keeper", press=True)
                self.arun(view.pick_buttons["easier"].callback(pick))
                p = self._it(who, press=True)
                self.arun(view.roll_with_button.callback(p))
                self.assertEqual(p.followup.calls, [])                 # nothing only the roller sees
                (kind, _, k), = p.edits                                 # the request message became the result
                self.assertIsNone(k["content"])
                self.assertIsNotNone(k["embed"])
            self.assertEqual(self.rows(), before + 1)
            stored = self.q("SELECT visibility FROM rolls ORDER BY roll_id DESC")[0][0]
            return (PUBLIC if request else self._shown(i.response.calls[0])), None, stored
        if action == "a Pulp Luck spend":
            call = self.pulp_cmd("shrug_fumble", i)
            if call[2].get("view") is None:
                self.assertTrue(call[2].get("ephemeral"))
                return REFUSED, None, None
            self.assertTrue(call[2].get("ephemeral"))                  # the prompt is the player's
            press = self.confirm(call, uid=WHO[who][0], channel=WHO[who][1])
            self.assertEqual(press.response.calls[0][2]["content"], render("pp_posted", "en"))
            self.assertEqual(len(press.followup.calls), 1)
            return self._shown(press.followup.calls[0]), None, None
        if action == "/keeper luck_recovery":
            call = self.keeper_cmd("luck_recovery", i)
            if call[2].get("view") is None:
                self.assertTrue(call[2].get("ephemeral"))
                return REFUSED, None, None
            self.assertTrue(call[2].get("ephemeral"))
            press = self.confirm(call, uid=WHO[who][0], channel=WHO[who][1])
            self.assertEqual(press.response.calls[0][2]["content"], render("pp_posted", "en"))
            self.assertEqual(len(press.followup.calls), 1)
            return self._shown(press.followup.calls[0]), None, None
        if action == "/pulp table":
            call = self.pulp_cmd("table", i, play.choice("bout_real_time"))
        elif action == "/pulp heal":
            call = self.pulp_cmd("heal", i, play.choice("first_aid"))
        else:                                                           # a talent change: added, then removed
            call = self.pulp_cmd("talent_add", i, "keen_vision", play.choice("pulp"))
            if "Added" in play.text_of(call):
                removed = self._it(who)
                again = self.pulp_cmd("talent_remove", removed, "keen_vision")
                self.assertEqual(self._shown(again), self._shown(call))
        if "⚠️" in play.text_of(call):
            self.assertTrue(call[2].get("ephemeral"))
            return REFUSED, None, None
        return self._shown(call), None, None

    def test_the_table(self):
        """Who x stored rule x hidden x action, through the commands, against the table written from the brief."""
        walked = 0
        for rule in ("public", "private"):
            if rule == "private":
                with self.conn() as c:
                    store_rules(c, self.cid, KEEPER, roll_visibility="private")     # as stored before the lane
            for who in WHO:
                for action in ACTIONS:
                    for hidden in ((False, True) if action in HIDDEN_OPTION else (False,)):
                        with self.subTest(rule=rule, who=who, action=action, hidden=hidden):
                            self.assertEqual(self.run_cell(who, action, hidden), expected(who, action, hidden))
                            self.assertEqual(self.history_rolls(), 0)          # invariant 2, in every cell
                        walked += 1
        # authored: 7 who x (3 actions with hidden x 2 + 5 without) = 77 cells per rule, 154 in all
        self.assertEqual(walked, 154)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class StoredRowTests(unittest.TestCase):
    """Invariant 3: rows stored before the lane (made here by hand) keep reading as before."""
    def test_an_old_private_roll_keeps_its_private_luck_flow_its_tag_and_its_keeper_line(self):
        from apps.discord_bot.keeper_views import render_history
        from apps.discord_bot.roll_views import recent_embed
        from apps.discord_bot.views import Ctx
        cid = self.campaign()
        self.give("power_lifter")
        play.feed(9, 9)                                                 # STR 99 against 60
        with self.conn() as c:
            roll = old_private_roll(c, ALICE, GUILD, TABLE, "STR").roll
        self.assertEqual(roll.visibility, "private")
        kw = roll_message(self.db, roll)
        self.assertTrue(kw["ephemeral"])
        # its Luck prompt edits the private message itself, as a private roll's did
        click = play.it(ALICE, TABLE)
        self.arun(kw["view"].luck_button.callback(click))
        self.assertEqual(click.response.calls[0][0], "edit_message")
        # a talent applied to it: the new roll copies its visibility, and the Keeper's line names the replacement
        press = play.it(ALICE, TABLE)
        button = next(b for b in kw["view"].apply_buttons if b.label.startswith("Power Lifter"))
        play.feed(2)
        self.arun(button.callback(press))
        self.assertEqual(press.response.calls[0][0], "edit_message")
        with self.conn() as c:
            self.assertEqual([r[0] for r in c.execute("SELECT visibility FROM rolls ORDER BY roll_id")],
                             ["private", "private"])
        self.assertIn("private", recent_embed(self.db, ALICE, "en").description)
        embed, view = self.arun(_async(lambda: render_history(Ctx(self.db, KEEPER, GUILD, "en"), cid, None)))
        lines = [line for line in view.lines.values() if "private roll" in line]
        self.assertEqual(len(lines), 2)
        self.assertTrue(any(f"#{roll.id} STR 60" in line for line in lines), lines)
        self.assertTrue(any("Power Lifter" in line for line in lines))


class AfterCommitTests(unittest.TestCase):
    """Lane Kv, V8: once the roll service has committed, nothing it raises is a CharacterError (a refusal that wrote
    nothing): the after-roll talent path (RollTalentService.apply) with a NotFound planted at its read after the
    commit raises RollStored, and the new roll is stored. (The /check path is pinned in test_lane_tk's fault census.)"""

    def test_apply_after_its_commit_raises_no_character_error(self):
        from unittest import mock
        from cocbot.campaigns.checks import plan_check
        from cocbot.characters.service import CharacterError, InvestigatorService, NotFound
        from cocbot.i18n import Msg
        from cocbot.pulp.roll_talents import RollStored, RollTalentService
        from cocbot.pulp.service import PulpService
        from cocbot.rolls.service import RollService
        from tests.helpers import fresh_db
        conn = fresh_db()
        self.addCleanup(conn.close)
        inv = InvestigatorService(conn)
        ada = inv.create(ALICE, "Ada", ruleset="pulp")
        PulpService(conn).set_archetype(ALICE, ada.id, "beefcake")
        inv.set_characteristics(ALICE, ada.id, play.FULL)
        ada_id = inv.finalize(ALICE, ada.id).id
        inv.select(ALICE, ada_id, GUILD)
        PulpService(conn).add_talent(ALICE, ada_id, "power_lifter", "pulp", "award")
        svc = RollTalentService(conn)
        play.feed(9, 9)                                                 # STR 99 against 60
        roll = svc.check(plan_check(conn, ALICE, GUILD, LOUNGE, "STR"), ALICE, guild_id=GUILD, channel_id=LOUNGE).roll
        real_get, raised = RollService._get, []

        def get(rs, roll_id):
            if not raised and not rs.conn.in_transaction:
                raised.append(roll_id)
                raise NotFound(Msg("roll_not_found"))
            return real_get(rs, roll_id)
        play.feed(2)
        with mock.patch.object(RollService, "_get", get):
            with self.assertRaises(RollStored) as e:
                svc.apply(ALICE, roll.id, "power_lifter", "lift", "bonus_die", request_id="v8")
        self.assertNotIsInstance(e.exception, CharacterError)
        self.assertIsInstance(e.exception.__cause__, NotFound)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM rolls").fetchone()[0], 2)     # the new roll is stored
        self.assertEqual(raised, [roll.id + 1])


async def _async(fn):
    return fn()


class StoredFormatTests(unittest.TestCase):
    """Invariant 4: the stored rule reads and validates as before, "private" included, and is honoured as public;
    setting it to private is refused, public accepted (V4)."""

    def setUp(self):
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import fresh_db
        self.conn = fresh_db()
        self.svc = CampaignService(self.conn)
        self.camp = self.svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)

    def tearDown(self):
        self.conn.close()

    def test_a_private_row_reads_validates_and_round_trips_unchanged(self):
        from cocbot.campaigns.rules import CampaignRules, from_json
        raw = '{"critical_max": 1, "fumble": "raw", "luck_spending": false, "roll_visibility": "private", "schema": 1}'
        rules = from_json(raw)
        self.assertEqual(rules, CampaignRules(roll_visibility="private"))
        self.assertEqual(rules.to_json(), raw)                          # the stored bytes, unchanged

    def test_setting_private_is_refused_and_public_accepted(self):
        from cocbot.characters.service import ValidationError
        before = self.conn.execute("SELECT COUNT(*) FROM campaign_rules").fetchone()[0]
        with self.assertRaises(ValidationError) as e:
            self.svc.set_rules(KEEPER, self.camp.id, roll_visibility="private")
        self.assertEqual(e.exception.args[0].code, "kv_rules_private_retired")
        self.assertEqual(render("kv_rules_private_retired", "en"), RETIRED)
        with self.assertRaises(ValidationError):                         # with another change: nothing changes
            self.svc.set_rules(KEEPER, self.camp.id, critical_max=3, roll_visibility="private")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM campaign_rules").fetchone()[0], before)
        store_rules(self.conn, self.camp.id, KEEPER, roll_visibility="private")
        version, rules = self.svc.set_rules(KEEPER, self.camp.id, roll_visibility="public")
        self.assertEqual(rules.roll_visibility, "public")
        self.assertEqual(version, 3)

    def test_a_stored_private_rule_is_honoured_as_public(self):
        from cocbot.campaigns.checks import plan_check
        store_rules(self.conn, self.camp.id, KEEPER, roll_visibility="private")
        plan = plan_check(self.conn, KEEPER, GUILD, TABLE, "50")
        self.assertEqual((plan.rules.roll_visibility, plan.private), ("private", False))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RulesDisplayTests(unittest.TestCase):
    """Invariant 5: /keeper rules has no visibility option; no rules summary says private, whatever is stored."""
    PRIVATE_WORDS = ("private", "Private", "Keeper log", "暗骰", "不公开")

    def test_keeper_rules_has_no_visibility_option(self):
        cmd = self.keeper_cog.app_command.get_command("rules")
        self.assertNotIn("roll_visibility", [p.name for p in cmd.parameters])
        self.assertNotIn("roll_visibility", inspect.signature(cmd.callback).parameters)

    def test_no_summary_says_private(self):
        from apps.discord_bot.keeper_views import render_roster
        from apps.discord_bot.views import Ctx
        from cocbot.campaigns.rules import CampaignRules
        from cocbot.preferences import set_language
        from cocbot.ui.keeper_text import rules_summary
        for lang in ("en", "zh", "both"):
            for rules in (CampaignRules(roll_visibility="private"), CampaignRules(ruleset="pulp", roll_visibility="private")):
                text = rules_summary(rules, lang)
                with self.subTest(lang=lang, ruleset=rules.ruleset):
                    self.assertIn({"en": "rolls public", "zh": "检定公开", "both": "rolls public"}[lang], text)
                    for word in self.PRIVATE_WORDS:
                        self.assertNotIn(word, text)
        cid = self.campaign()
        with self.conn() as c:
            store_rules(c, cid, KEEPER, roll_visibility="private")
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, KEEPER, lang)
                set_language(c, ALICE, lang)
            texts = {"/keeper rules": play.text_of(self.keeper_cmd("rules", play.it(KEEPER, TABLE)))}
            i = play.it(ALICE, TABLE)
            self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, i))
            texts["/campaign info"] = i.response.calls[0][2]["embed"].description
            embed, _ = self.arun(_async(lambda: render_roster(Ctx(self.db, KEEPER, GUILD, lang), cid)))
            texts["Keeper panel footer"] = embed.footer.text
            for where, text in texts.items():
                with self.subTest(lang=lang, where=where):
                    self.assertTrue(text)
                    for word in self.PRIVATE_WORDS:
                        self.assertNotIn(word, text)


def _borrow(cls, names):
    for name in names:
        setattr(cls, name, getattr(play.PulpDiscordTests, name))     # helpers only: its tests are not collected here
    return cls


_borrow(TableTests, ("arun", "conn", "give", "pulp_cmd", "keeper_cmd", "confirm", "campaign"))
_borrow(StoredRowTests, ("setUp", "tearDown", "arun", "conn", "give", "keeper_cmd", "campaign"))
_borrow(RulesDisplayTests, ("setUp", "tearDown", "arun", "conn", "keeper_cmd", "campaign"))


class WordsTests(unittest.TestCase):
    """Invariant 8: every new or changed message in English, Chinese and both; strings no code uses are gone."""
    NEW = ("kv_hidden_refused", "kv_rules_private_retired")
    CHANGED = ("pp_kp_recover_confirm",)
    GONE = ("rules_vis_private", "pp_done_private", "pp_confirm_footer_campaign", "tk_rolled_private")

    def test_new_and_changed_messages_in_every_language(self):
        for code in self.NEW + self.CHANGED:
            en, zh = CATALOG[code]
            with self.subTest(code=code):
                self.assertEqual(set(re.findall(r"{(\w+)}", en)), set(re.findall(r"{(\w+)}", zh)))
                self.assertIsNone(CJK.search(en))
                self.assertRegex(zh, CJK)
                for lang in ("en", "zh", "both"):
                    text = render(code, lang, campaign="N" * 100)
                    self.assertLessEqual(len(text) + 3, 2000)           # "⚠️ " before it, one Discord message
                    for word in ("shown only to you", "只显示给你", "keeps results private"):
                        self.assertNotIn(word, text)

    def test_retired_strings_are_gone_from_the_catalogue_and_the_code(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for code in self.GONE:
            self.assertNotIn(code, CATALOG)
        for folder in ("cocbot", "apps"):
            for base, _, files in os.walk(os.path.join(root, folder)):
                for name in files:
                    if name.endswith(".py"):
                        with open(os.path.join(base, name), encoding="utf-8") as fh:
                            text = fh.read()
                        for code in self.GONE + ("private_outcome", "VISIBILITY_CHOICES"):
                            self.assertNotIn(code, text, (name, code))

    def test_the_hidden_options_say_what_they_do(self):
        """The /check hidden description (Discord: at most 100 characters) no longer promises a Keeper's log."""
        with open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(
                __import__("os").path.abspath(__file__))), "apps", "discord_bot", "main.py"), encoding="utf-8") as fh:
            src = fh.read()
        desc = re.search(r'hidden="(Only you see the result[^"]*)"', src.split("def check(")[0].split('name="check"')[1])
        self.assertIsNotNone(desc)
        self.assertLessEqual(len(desc.group(1)), 100)
        self.assertNotIn("logged for the Keeper", desc.group(1))
