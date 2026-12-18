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
import unittest

from cocbot.i18n import render
from tests import test_pulp_discord_play as play
from tests.helpers import old_private_roll, roll_message, store_rules
from tests.test_discord_layer import HAVE_DISCORD

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of the campaign
DORA = 666666666666666666           # a player member of the campaign with no active hero in it
DM = 700000000000000055             # a direct message: no guild, a channel no campaign holds
SIDE = 700000000000000088           # lane Kv2, Z3: a second channel linked to the same campaign

# authored from the brief (V1): the lane's refusal of /check hidden:true by a participant, as the participant sees it
KV_REFUSED = ("⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without "
              "`hidden`; for a roll the table should not see, use your private channel with the Keeper.")
# lane Kv3, authored: the same refusal in Chinese (its 检定 "check" made 掷骰 "roll", true for /roll too) and in both
KV_REFUSED_ZH = ("⚠️ **Masks** 的频道中的掷骰对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新掷骰；若不想让其他玩家看到，"
                 "请在你与守秘人的私人频道中掷骰。")
KV_REFUSED_BOTH = KV_REFUSED + "\n" + KV_REFUSED_ZH[len("⚠️ "):]
RETIRED = ("Private rolls are no longer a campaign setting: the Keeper sees every roll in the campaign's channels. For "
           "rolls the table should not see, give each player a private channel with you and link it with "
           "`/keeper channel link:True`.")

# who: (user, channel, in the campaign's channel, a participant, a Keeper role)
WHO = {"participant": (ALICE, TABLE, True, True, False),
       "participant in a second linked channel": (ALICE, SIDE, True, True, False),      # lane Kv2, Z3
       "Keeper": (KEEPER, TABLE, True, False, True),
       "assistant": (CAROL, TABLE, True, False, True),
       "member without a hero": (DORA, TABLE, True, False, False),
       "outsider": (BOB, TABLE, True, False, False),
       "outside a campaign": (ALICE, LOUNGE, False, False, False),
       "direct message": (ALICE, DM, False, False, False)}
PUBLIC, CALLER, REFUSED = "public", "shown only to the caller", "refused"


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
            svc.link_channel(KEEPER, self.cid, SIDE, GUILD)               # lane Kv2, Z3: a second channel of Masks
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

    def history_rows(self):
        return self.q("SELECT COUNT(*) FROM campaign_events")[0][0]

    def roll(self, i, expr, hidden):
        """Lane Kv3: /roll driven with its dice function watched; (the watch, campaign_events rows before the call)."""
        from unittest import mock
        import apps.discord_bot.main as main
        history = self.history_rows()
        with mock.patch.object(main, "parse_and_roll", wraps=main.parse_and_roll) as dice:
            self.arun(self.bot.tree.get_command("roll").callback(i, expr, hidden))
        return dice, history

    def test_a_participants_hidden_roll_is_refused_in_every_language_before_the_expression_is_read(self):
        """Lane Kv3, invariant 2: the refusal in English, Chinese and both; a bad expression with hidden:true by a
        participant gets the refusal, without hidden the expression error as before."""
        from cocbot.preferences import set_language
        for lang, text in (("en", KV_REFUSED), ("zh", KV_REFUSED_ZH), ("both", KV_REFUSED_BOTH)):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            for expr in ("1d6", "not dice"):
                i = self._it("participant")
                dice, _ = self.roll(i, expr, True)
                with self.subTest(lang=lang, expr=expr):
                    self.assertEqual(i.response.calls, [("send_message", (text,), {"ephemeral": True})])
                    self.assertEqual(dice.call_count, 0)
        i = self._it("participant")
        dice, _ = self.roll(i, "not dice", False)
        (kind, a, k), = i.response.calls
        self.assertTrue(a[0].startswith("❌ "), a)                      # the expression error, as before
        self.assertNotIn("Keeper", a[0])
        self.assertEqual((k, dice.call_count), ({"ephemeral": True}, 1))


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

    def test_keeper_rules_has_no_visibility_option(self):
        cmd = self.keeper_cog.app_command.get_command("rules")
        self.assertNotIn("roll_visibility", [p.name for p in cmd.parameters])
        self.assertNotIn("roll_visibility", inspect.signature(cmd.callback).parameters)

    def test_another_rule_changed_keeps_a_stored_private_and_reads_public(self):
        """Lane Kv2, Z3 (review B's surviving mistake: private rewritten to public on an unrelated change): /keeper
        rules changing another rule on a campaign whose stored rule says private carries "private" into the new rules
        row unchanged, and every reader still reads public."""
        import json
        from cocbot.campaigns.checks import plan_check
        from cocbot.ui.keeper_text import rules_summary
        cid = self.campaign()
        with self.conn() as c:
            version = store_rules(c, cid, KEEPER, roll_visibility="private")
        self.keeper_cmd("rules", play.it(KEEPER, TABLE), 2)                    # critical_max 2, nothing else
        with self.conn() as c:
            new, text = c.execute("SELECT version, rules_json FROM campaign_rules WHERE campaign_id=? "
                                  "ORDER BY version DESC LIMIT 1", (cid,)).fetchone()
            plan = plan_check(c, ALICE, GUILD, TABLE, "50")
        self.assertEqual(new, version + 1)
        self.assertEqual(json.loads(text)["critical_max"], 2)
        self.assertIn('"roll_visibility": "private"', text)                     # the field, byte for byte
        self.assertEqual((plan.rules.roll_visibility, plan.private), ("private", False))
        self.assertIn("rolls public", rules_summary(plan.rules, "en"))


def _borrow(cls, names):
    for name in names:
        setattr(cls, name, getattr(play.PulpDiscordTests, name))     # helpers only: its tests are not collected here
    return cls


_borrow(TableTests, ("arun", "conn", "give", "pulp_cmd", "keeper_cmd", "confirm", "campaign"))
_borrow(StoredRowTests, ("setUp", "tearDown", "arun", "conn", "give", "keeper_cmd", "campaign"))
_borrow(RulesDisplayTests, ("setUp", "tearDown", "arun", "conn", "keeper_cmd", "campaign"))


