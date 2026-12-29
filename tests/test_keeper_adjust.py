"""/adjust (a player's own campaign investigator) and /keeper adjust (the Keepers), one writer.

Expected values are written here by hand, never computed by the code under test: who may change
what and where it is shown; each input's stored value, event row and result line from a known value and maximum
(Ada, a Pulp hero: HP (CON 55 + SIZ 65) / 5 = 24, MP POW 45 / 5 = 9, SAN at most 99, Luck at most 99; Bob, a standard
7e investigator: HP 12); a relative change applied to the value stored at that moment; the Keeper Console's Adjust form
refusing a value changed while it was open; the History and Revert through the panel's own buttons; the wound line
(compared with what /pulp wound says for the same hit) and the Sanity reminder (Keeper Rulebook p. 155); every new
message in English, Chinese and both, within Discord's limits; and a database that a refusal leaves exactly as it was.

Mocked interactions, a real temporary database (tests.test_pulp_discord_play's fixtures).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, set_input, visible_reply
from engine.discord.controls import bare
from engine.discord.sheet_page import card

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of Masks
DORA = 666666666666666666           # a player member of Masks with no hero in it
ERIN = 555555555555555555           # a second participant of Masks (her Pulp hero "Erin")
DM = 700000000000000055             # a direct message: no guild, a channel no campaign holds
LAMP_CH = 700000000000000077        # the channel of "Lamp", a standard 7e campaign Bob plays in

# --- expected refusal messages ---
USE_KEEPER = "⚠️ You are a Keeper of this campaign: change an investigator's values with `/keeper adjust`."
NOT_PARTICIPANT = ("⚠️ You have no investigator playing in this channel's campaign, so there is nothing to change. To "
                   "play, ask the Keeper for an invite, then use `/campaign join`.")
NO_CAMPAIGN = ("⚠️ `/adjust` changes your investigator in a campaign, from one of that campaign's channels. No "
               "campaign plays here: an investigator in no campaign changes its values in the sheet editor "
               "(`/character edit`, then HP·MP·SAN).")
NOTHING = ("Nothing was changed: give hp, mp, san or luck as `7`, `+2` or `-3`, with a value that differs from the "
           "current one.")
KEEPER_ONLY = "⚠️ Only this campaign's Keepers can do that."
NOT_FOUND = "⚠️ Campaign not found, or you are not a member of it."
NO_CAMPAIGNS = "⚠️ You are not a Keeper of any campaign. Create one with `/campaign create`."
CHOOSE = "⚠️ You keep several campaigns; name one with the `campaign` option."
HURT = "**Just hurt.** Below half the maximum (24 ÷ 2) and still above 0: no other effect."


def invalid(field):
    return "⚠️ Enter a number like `7`, `+2` or `-3` for " + field + "."


def out_of_range(field, maximum, value):
    return f"⚠️ {field} must be between 0 and {maximum} (got {value})."


def changed_while_open(field, current, seen):
    return (f"⚠️ {field} changed to {current} while you were confirming (you saw {seen}). Nothing was saved; refresh "
            "and try again.")


PUBLIC, CALLER = "posted", "shown only to the caller"
COLUMNS = ("/adjust", "/keeper adjust here", "/keeper adjust quiet", "/keeper adjust campaign:")
# (who, column) -> (outcome, refusal text or None, whose investigator changed: "Ada" / "Erin" / None). By hand.
A, E = "Ada", "Erin"
TABLE_EXPECTED = {
    ("participant", "/adjust"): (PUBLIC, None, A),
    ("second participant", "/adjust"): (PUBLIC, None, E),
    ("Keeper", "/adjust"): ("refused", USE_KEEPER, None),
    ("assistant", "/adjust"): ("refused", USE_KEEPER, None),
    ("member without a hero", "/adjust"): ("refused", NOT_PARTICIPANT, None),
    ("outsider", "/adjust"): ("refused", NOT_PARTICIPANT, None),
    ("channel of no campaign", "/adjust"): ("refused", NO_CAMPAIGN, None),
    ("direct message", "/adjust"): ("refused", NO_CAMPAIGN, None),
    ("Keeper outside a campaign", "/adjust"): ("refused", NO_CAMPAIGN, None),
}
for _who, _pair in (("participant", None), ("second participant", None), ("member without a hero", None)):
    for _col in COLUMNS[1:]:
        TABLE_EXPECTED[(_who, _col)] = ("refused", KEEPER_ONLY, None)
for _who in ("Keeper", "assistant"):
    TABLE_EXPECTED[(_who, "/keeper adjust here")] = (PUBLIC, None, A)
    TABLE_EXPECTED[(_who, "/keeper adjust quiet")] = (CALLER, None, A)
    TABLE_EXPECTED[(_who, "/keeper adjust campaign:")] = (CALLER, None, A)
for _col in COLUMNS[1:]:
    TABLE_EXPECTED[("outsider", _col)] = ("refused", NOT_FOUND, None)
for _who in ("channel of no campaign", "direct message"):
    TABLE_EXPECTED[(_who, "/keeper adjust here")] = ("refused", NO_CAMPAIGNS, None)
    TABLE_EXPECTED[(_who, "/keeper adjust quiet")] = ("refused", NO_CAMPAIGNS, None)
    TABLE_EXPECTED[(_who, "/keeper adjust campaign:")] = ("refused", KEEPER_ONLY, None)
TABLE_EXPECTED[("Keeper outside a campaign", "/keeper adjust here")] = ("refused", CHOOSE, None)
TABLE_EXPECTED[("Keeper outside a campaign", "/keeper adjust quiet")] = ("refused", CHOOSE, None)
TABLE_EXPECTED[("Keeper outside a campaign", "/keeper adjust campaign:")] = (CALLER, None, A)

# The inputs, per field, from a known value: (field, typed, stored after, the result's change line or the refusal).
# Known values: HP 10 of 24, MP 5 of 9, SAN 40 of 99, Luck 50 of 99. None as the line: nothing changed (NOTHING).
START = {"hp": 10, "mp": 5, "san": 40, "luck": 50}


def _campaigns(conn):
    from cocbot.campaigns.service import CampaignService
    from cocbot.characters.service import InvestigatorService
    from cocbot.pulp.service import PulpService
    ada_id, bob_id = play.heroes(conn)
    cid = play.masks(conn, ada_id)
    svc, inv = CampaignService(conn), InvestigatorService(conn)
    svc.set_assistant(KEEPER, cid, CAROL, True)
    with conn:
        svc._set_member(cid, DORA, "player", "active")
    erin = inv.create(ERIN, "Erin", ruleset="pulp")
    PulpService(conn).set_archetype(ERIN, erin.id, "beefcake")
    inv.set_characteristics(ERIN, erin.id, play.FULL)
    erin_id = inv.finalize(ERIN, erin.id).id
    svc.invite(KEEPER, cid, ERIN)
    svc.join(ERIN, cid, erin_id)
    lamp = svc.create(KEEPER, "Lamp", channel_id=LAMP_CH, guild_id=GUILD)    # standard 7e
    svc.invite(KEEPER, lamp.id, BOB)
    svc.join(BOB, lamp.id, bob_id)
    return ada_id, bob_id, cid, erin_id, lamp.id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperAdjustBase(unittest.TestCase):
    def setUp(self, *, seed=_campaigns):
        play.PulpDiscordTests.setUp(self, seed=seed)
        self.cid, self.erin_id, self.lamp = self.campaign_ids
        from engine.storage.connection import connect
        self.reader = connect(self.db)          # one connection for the test's own reads and writes (suite time)

    def tearDown(self):
        self.reader.close()
        play.PulpDiscordTests.tearDown(self)

    # --- driving the commands ---
    @staticmethod
    def it(uid, channel):
        i = play.it(uid, channel)
        if channel == DM:
            i.guild_id = None
        return i

    def adjust(self, uid=ALICE, channel=TABLE, *, confirm=True, **opts):
        from apps.discord_bot.posts.panels import ConfirmView
        i = self.it(uid, channel)
        self.arun(self.bot.tree.get_command("adjust").callback(i, **opts))
        (call,) = i.response.calls
        if confirm and isinstance(call[2].get("view"), ConfirmView):
            click = self.it(uid, channel)
            self.arun(call[2]["view"].confirm_button.callback(click))
            (call,) = click.response.calls
        return call

    def kadjust(self, investigator="Ada", uid=KEEPER, channel=TABLE, **opts):
        i = self.it(uid, channel)
        return self.keeper_cmd("adjust", i, investigator, **opts)

    @staticmethod
    def shown(call):
        return CALLER if call[2].get("ephemeral") else PUBLIC

    # --- reading the database ---
    def q(self, sql, *args):
        return [tuple(r) for r in self.reader.execute(sql, args)]

    def values(self, iid=None, cid=None):
        return self.q("SELECT hp_current, mp_current, san_current, luck FROM investigators WHERE investigator_id=?",
                      iid or self.ada_id)[0]

    def put(self, iid=None, cid=None, **values):
        """Known stored values (a test writes them directly, as the other campaign tests do)."""
        from cocbot.campaigns.records import COLUMNS
        for f, v in values.items():
            self.reader.execute(f"UPDATE coc_sheets SET {COLUMNS[f]}=? WHERE investigator_id=?",
                                (v, iid or self.ada_id))
        self.reader.commit()

    def snapshot(self):
        """Everything a refusal must leave alone: campaign values, campaign events, personal values."""
        return (self.q("SELECT * FROM campaign_investigators ORDER BY campaign_id, investigator_id"),
                self.q("SELECT * FROM campaign_events ORDER BY event_id"),
                self.q("SELECT investigator_id, hp_current, mp_current, san_current, luck, rev FROM investigators "
                       "ORDER BY investigator_id"))

    def events_since(self, last):
        return self.q("SELECT investigator_id, actor_user_id, kind, field, old_value, new_value, reason "
                      "FROM campaign_events WHERE event_id>? ORDER BY event_id", last)

    def last_event(self):
        return self.q("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events")[0][0]


for _name in ("arun", "conn", "inv", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(KeeperAdjustBase, _name, getattr(play.PulpDiscordTests, _name))     # helpers only: its tests are not collected here


def player_sheet(conn, inv, guild, channel, lang):
    """The owner's first page as the shared sheet draws it."""
    from apps.discord_bot.sheet.sheet_view import owner_sheet
    page = owner_sheet(conn, inv, guild, channel, lang)
    return card(page, page.lines)


class WhoTests(KeeperAdjustBase):

    def test_sheet_flags_shortened_fields_even_with_room_left(self):
        from cocbot.characters.service import InvestigatorService
        from engine.table.contracts import Page
        from engine.text.i18n import label
        from cocbot.rolls.improvement import set_tick
        svc = InvestigatorService(self.reader)
        for n in range(22):
            name = f"Custom skill ({n}{'x' * 21})"
            svc.set_skill(ALICE, self.ada_id, name, 43, base=1)
            set_tick(self.reader, ALICE, self.ada_id, name, True)
        sheet = player_sheet(self.reader, self.inv(), GUILD, TABLE, "both")
        self.assertEqual(sheet.fields[-1].name, label("b1_more_title", "both", 256))
        sample = card(Page("", (("A" * 257, "first line\n" + ", ".join(["entry"] * 200)),), (), "", (),
                           tone="ready", more=("More", "see the other pages")), ())
        self.assertLessEqual(len(sample.fields[0].name), 256)
        # a short first line alone would keep too little: whole entries of the long one follow it
        self.assertTrue(sample.fields[0].value.startswith("first line\nentry, entry"))
        self.assertTrue(sample.fields[0].value.endswith("entry") and len(sample.fields[0].value) <= 1024)
        self.assertEqual(sample.fields[-1].name, "More")

    def test_heavy_bilingual_keeper_sheet_reserves_conditions(self):
        from apps.discord_bot.sheet.sheet_view import keeper_sheet
        from engine.text.i18n import label
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.rolls.improvement import set_tick
        svc = InvestigatorService(self.reader)
        svc.update_bio(ALICE, self.ada_id, notes="n" * 1000)
        for n in range(75):
            name = f"Custom skill ({n}{'x' * 21})"
            svc.set_skill(ALICE, self.ada_id, name, 43, base=1)
            if n < 40:
                set_tick(self.reader, ALICE, self.ada_id, name, True)
        conditions = [str(n) + "c" * 39 for n in range(10)]
        for name in conditions:
            CampaignService(self.reader).add_condition(KEEPER, self.cid, self.ada_id, name)
        for lang in ("en", "zh", "both"):
            shown = keeper_sheet(self.reader, KEEPER, self.cid, self.ada_id, lang)
            sheet = card(shown, shown.lines)
            player = player_sheet(self.reader, self.inv(), GUILD, TABLE, lang)
            for page in (sheet, player):
                self.assertLessEqual(len(page), 6000)
                self.assertLessEqual(len(page.fields), 25)
                self.assertTrue(all(len(f.value) <= 1024 for f in page.fields))
                if not any("Erin" in f.value for f in page.fields):
                    self.assertEqual(page.fields[-1].name, label("b1_more_title", lang, 256))
            self.assertEqual(sheet.fields[0].name, label("s2_field_today", lang, 256))
        self.assertIn("Conditions: " + ", ".join(conditions), sheet.description)
        self.assertIn("状态：" + ", ".join(conditions), sheet.description)

        # The public-edit notice alone pushes this page over 6,000.
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import render_panel
        async def editor():
            return render_panel(Ctx(self.db, ALICE, GUILD, "en", TABLE), self.ada_id)

        for size in (960, 900):
            svc.update_bio(ALICE, self.ada_id, notes="n" * size)
            panel, view = self.arun(editor())
            view.stop()
            self.assertLessEqual(len(panel), 6000)
            self.assertEqual(panel.fields[-1].name, "More")

    def test_waiting_on_keeper_clears_after_ruling(self):
        self.adjust(BOB, LAMP_CH, san="-5")
        self.put(iid=self.bob_id, hp=0)
        choice = self.adjust(BOB, LAMP_CH, hp="-2")[2]["view"]
        panel = self.keeper_cmd("panel", self.it(KEEPER, LAMP_CH))[2]
        self.assertTrue(panel["ephemeral"])
        self.assertTrue(panel["embed"].description.startswith("**Waiting on you (1)**"))
        decisions, rolls = panel["embed"].description.split("**Players still to roll (1)**")
        self.assertIn("killing blow?", decisions)
        self.assertIn("roll INT", rolls)
        self.arun(choice.ignore.callback(self.it(KEEPER, LAMP_CH)))
        refresh = self.it(KEEPER, LAMP_CH)
        self.arun(panel["view"]._refresh(refresh))
        self.assertTrue(refresh.response.calls[0][2]["embed"].description.startswith("**Players still to roll (1)**"))

    def test_player_magic_shortfall_is_private_to_the_player(self):
        choice = self.adjust(mp="-12")[2]["view"]
        self.assertIsNotNone(choice.pay)
        panel = self.keeper_cmd("panel", self.it(CAROL, TABLE))[2]
        self.assertNotIn("Waiting on you", panel["embed"].description)
        self.assertNotIn("Players still to roll", panel["embed"].description)

    def test_the_investigator_option(self):
        """A picked value is the investigator's number; a typed one is the number, else one participant's name in
        any letter case; anything else is refused. The autocomplete lists the active participants for Keepers only."""
        from apps.discord_bot.keeper.adjust_commands import investigator_choices
        for typed, whose in ((str(self.ada_id), self.ada_id), ("ADA", self.ada_id), (" erin ", self.erin_id)):
            self.put(hp=24)
            self.put(iid=self.erin_id, hp=24)
            call = self.kadjust(typed, hp="-1")
            with self.subTest(typed=typed):
                self.assertNotIn("⚠️", play.text_of(call))
                self.assertEqual(self.values(whose)[0], 23)
        before = self.snapshot()
        for typed in ("Bob", "Nobody", "Ad", str(self.bob_id), "99999"):
            call = self.kadjust(typed, hp="-1")
            with self.subTest(typed=typed):
                self.assertTrue(play.text_of(call).startswith("⚠️"), play.text_of(call))
                self.assertTrue(call[2].get("ephemeral"))
                self.assertEqual(self.snapshot(), before)
        self.assertEqual(play.text_of(self.kadjust("Nobody", hp="-1")),
                         "⚠️ No investigator called \"Nobody\" is playing in this campaign. Pick one from the list.")
        self.assertEqual(play.text_of(self.kadjust(str(self.bob_id), hp="-1")),
                         "⚠️ That investigator is not participating in this campaign.")
        i = self.it(KEEPER, TABLE)
        names = [(c.name, c.value) for c in self.arun(investigator_choices(self.db, i, ""))]
        self.assertEqual(names, [("Ada", str(self.ada_id)), ("Erin", str(self.erin_id))])
        self.assertEqual([c.name for c in self.arun(investigator_choices(self.db, self.it(KEEPER, TABLE), "ER"))],
                         ["Erin"])
        for uid in (ALICE, BOB, DORA):
            self.assertEqual(self.arun(investigator_choices(self.db, self.it(uid, TABLE), "")), [])

    def test_shared_investigator_names_identify_the_players(self):
        from cocbot.characters.service import InvestigatorService
        svc = InvestigatorService(self.reader)
        svc.update_bio(ALICE, self.ada_id, name="Erin")
        i = self.it(KEEPER, TABLE)
        members = {ALICE: SimpleNamespace(display_name="Alice")}
        i.guild = SimpleNamespace(get_member=members.get,
                                  fetch_member=AsyncMock(return_value=SimpleNamespace(display_name="Eve")))
        choices = self.arun(self.keeper_cog._adjust_investigators(i, "er"))
        self.assertEqual([(c.name, c.value) for c in choices],
                         [(f"Erin #{self.ada_id} @Alice", str(self.ada_id)),
                          (f"Erin #{self.erin_id} @Eve", str(self.erin_id))])

        for owner, iid in ((ALICE, self.ada_id), (ERIN, self.erin_id)):
            svc.update_bio(owner, iid, name="E" * 64)
        members[ALICE].display_name = "A" * 32
        i.guild.fetch_member.side_effect = TimeoutError()
        first, second = self.arun(self.keeper_cog._adjust_investigators(i, ""))
        self.assertLessEqual(len(first.name), 100)
        self.assertTrue(first.name.endswith(f"#{self.ada_id} @" + "A" * 32))
        self.assertTrue(second.name.endswith(f"#{self.erin_id} <@{ERIN}>"))

    def test_removed_player_no_longer_owes_con(self):
        from cocbot.campaigns.service import CampaignService
        self.kadjust("Erin", hp="-13")
        panel = lambda: self.keeper_cmd("panel", self.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn("roll CON to stay conscious", panel())
        CampaignService(self.reader).remove_player(KEEPER, self.cid, ERIN)
        self.assertNotIn("Players still to roll", panel())

    def test_a_left_participant_is_refused(self):
        """Only active participants: Erin leaves; her /adjust and the Keeper's on her are refused, nothing written."""
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).leave(ERIN, self.cid)
        before = self.snapshot()
        self.assertEqual(play.text_of(self.adjust(ERIN, hp="-1")), NOT_PARTICIPANT)
        self.assertTrue(play.text_of(self.kadjust("Erin", hp="-1")).startswith("⚠️"))
        self.assertTrue(play.text_of(self.kadjust(str(self.erin_id), hp="-1")).startswith("⚠️"))
        self.assertEqual(self.snapshot(), before)


class InputTests(KeeperAdjustBase):
    def test_unsigned_drop_waits_for_set_and_signed_cost_does_not(self):
        self.put(mp=8)
        before = self.values()
        prompt = self.adjust(mp="2", luck="-1", confirm=False)
        self.assertEqual(before, self.values())
        self.assertIn("-2", play.text_of(prompt))
        self.arun(prompt[2]["view"].cancel_button.callback(self.it(ALICE, TABLE)))
        self.assertEqual(before, self.values())
        stale = self.adjust(mp="2", confirm=False)
        self.adjust(mp="-1")
        self.arun(stale[2]["view"].confirm_button.callback(self.it(ALICE, TABLE)))
        self.assertEqual(7, self.values()[1])
        prompt = self.adjust(mp="2", luck="-1", confirm=False)
        self.arun(prompt[2]["view"].confirm_button.callback(self.it(ALICE, TABLE)))
        self.assertEqual((2, before[3] - 1), self.values()[1::2])
        self.adjust(mp="-1")
        self.assertEqual(1, self.values()[1])


    def test_dead_refuses_only_the_damage_in_a_mixed_adjustment(self):
        self.adjust(hp="-25")
        call = self.adjust(hp="-24", mp="-2", san="-5", luck="-2")
        self.assertIn("Already Dead. HP unchanged (-24 asked)", play.text_of(call))
        self.assertEqual(self.values(), (0, 7, 40, 48))
        self.assertTrue(any("Roll INT" in (b.label or "") for b in call[2]["view"].children))

    def test_ignored_shortfall_does_not_replace_the_size_of_the_hit(self):
        pay = self.adjust(hp="-30", mp="-15")[2]["view"].pay
        press = play.it(ALICE, TABLE)
        self.arun(pay.callback(press))
        text = play.text_of(press.response.calls[0])
        self.assertIn("HP 24 → 0 of 24 (-24) · -30 asked", text)
        self.assertIn("Ignored 6 damage", text)

    def test_several_fields_and_the_reason(self):
        self.put(**START)
        last = self.last_event()
        call = self.adjust(hp="-3", san="-6", luck="+5", mp="", reason="  Ghoul   in the crypt ")
        text = play.text_of(call)
        self.assertIn("HP 10 → 7 of 24 (-3), SAN 40 → 34 of 99 (-6), Luck 50 → 55 of 99 (+5)", text)
        self.assertIn(HURT, text)
        self.assertIn("Sanity lost today 6 · indefinite insanity at 8", text)
        self.assertIn(" — _Ghoul in the crypt_", text.splitlines()[0])
        self.assertEqual(self.values(), (7, 5, 34, 55))
        r = "Ghoul in the crypt"
        self.assertEqual(self.events_since(last), [(self.ada_id, str(ALICE), "resource", "hp", "10", "7", r),
                                                   (self.ada_id, str(ALICE), "resource", "san", "40", "34", r),
                                                   (self.ada_id, str(ALICE), "resource", "luck", "50", "55", r)])
        # a reason of 200 characters is kept; 201 is refused and nothing is written, even with a valid change
        self.put(**START)
        last = self.last_event()
        self.adjust(mp="-1", reason="r" * 200)
        self.assertEqual(self.events_since(last)[0][-1], "r" * 200)
        before = self.snapshot()
        for call in (self.adjust(mp="-1", reason="r" * 201), self.kadjust(mp="-1", reason="r" * 201)):
            self.assertEqual(play.text_of(call), "⚠️ Reason must be at most 200 characters.")
        self.assertEqual(self.snapshot(), before)
        # one bad field refuses the whole command: nothing of the good ones is written
        call = self.adjust(hp="-3", san="abc")
        self.assertEqual(play.text_of(call), invalid("SAN"))
        self.assertEqual(self.snapshot(), before)
        # only the player's /adjust stops at the maximum; a Keeper may set magic points above it
        for call in (self.adjust(hp="-3", mp="10"),):
            self.assertEqual(play.text_of(call), out_of_range("MP", 9, 10))
            self.assertEqual(self.snapshot(), before)
        # no field at all
        self.assertEqual(play.text_of(self.adjust(reason="nothing")), NOTHING)
        self.assertEqual(self.snapshot(), before)
        # a value stored above the maximum counts as the maximum, as the Keeper's adjust logs it
        self.put(hp=30)
        last = self.last_event()
        self.assertEqual(play.text_of(self.adjust(hp="-2")).split("\n")[0], "**Ada** · HP 24 → 22 of 24 (-2)")
        self.assertEqual(self.events_since(last)[0][4:6], ("24", "22"))

class ParserTests(unittest.TestCase):
    def test_the_keepers_panel_parser_refuses_non_ascii_digits(self):
        """parse_adjust, repaired once, refuses a digit that is not ASCII instead of crashing or reading it."""
        from engine.errors import ValidationError
        from engine.rolling.adjust import parse_adjust
        for typed in ("²", "٣", "３", "+٣", "-²"):
            with self.subTest(typed=typed):
                with self.assertRaises(ValidationError):
                    parse_adjust({"hp": typed}, {"hp": 10})
        self.assertEqual(parse_adjust({"hp": "+3", "mp": "", "san": "7"}, {"hp": 10}), {"hp": 13, "san": 7})


class NothingLostTests(KeeperAdjustBase):
    def test_reverted_hit_has_no_recovered_con_roll(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        hit = self.adjust(hp="-13")[2]["view"]
        event, = self.q("SELECT event_id FROM campaign_events WHERE field='hp'")
        CampaignService(self.reader).revert(KEEPER, self.cid, event[0])
        offer, reason = self.arun(self._make(lambda: recover(self.db, ALICE, TABLE, "en",
                                                           custom=bare(hit.con_button.custom_id))))
        self.assertIsNone(offer)
        self.assertIn("injury was undone", reason)

    def test_recovered_wound_roll_uses_the_named_campaign_in_the_post_channel(self):
        from apps.discord_bot.recovery.question_recovery import recover
        it = self.it(KEEPER, LAMP_CH)
        self.keeper_cmd("adjust", it, "Ada", hp="-13", campaign=str(self.cid))
        custom = bare(it.followup.calls[0][1]["view"].con_button.custom_id)
        view, _ = self.arun(self._make(lambda: recover(self.db, ALICE, LAMP_CH, "en", custom=custom)))
        play.feed(1, 3)
        self.arun(view.con_button.callback(self.it(ALICE, LAMP_CH)))
        self.assertEqual(self.q("SELECT campaign_id, investigator_id, channel_id FROM rolls"),
                         [(self.cid, self.ada_id, str(LAMP_CH))])

    def test_change_sheet_checks_the_selected_field_before_replacing_it(self):
        from apps.discord_bot.keeper.keeper_views import ChangeModal
        from apps.discord_bot.posts.panels import Ctx
        ctx = Ctx(self.db, KEEPER, GUILD, channel_id=TABLE)
        modal = self.arun(self._make(lambda: ChangeModal(ctx, self.cid, self.ada_id, "Ada")))
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "CON", "70")
        set_input(modal.what, "体质")
        set_input(modal.value, "40")
        submit = self.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        self.assertEqual(submit.response.calls[0][0], "defer")
        self.assertIn("70", play.text_of(visible_reply(submit)))
        self.assertEqual(self.q("SELECT char_con FROM investigators WHERE investigator_id=?", self.ada_id), [(70,)])

    def test_second_copy_of_adjust_leads_to_the_first_pending_confirmation(self):
        from apps.discord_bot.recovery.question_recovery import recover
        original = self.open_form()
        recovered, _ = self.arun(self._make(lambda: recover(self.db, KEEPER, TABLE, "en", custom=bare(original.custom_id))))
        click = self.it(KEEPER, TABLE)
        self.arun(recovered.children[0].callback(click))
        copy = click.response.calls[0][1][0]
        first = self.submit(original, hp="-4")[2]["view"]
        pending = self.submit(copy, hp="-7")[2]["view"]
        again = self.it(KEEPER, TABLE)
        self.arun(pending.children[0].callback(again))
        second = again.response.calls[0][2]["view"]
        for decision in (second, first):
            self.arun(decision.confirm_button.callback(self.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[0], 20)

    def test_pending_damage_refuses_a_changed_sanity_total(self):
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_constitution", "insane", "insanity")
        ask = self.adjust(hp="-7", san="40")
        self.assertIn("SAN 40", play.text_of(ask))
        self.adjust(san="-10")
        before = self.snapshot()
        answer = self.it(KEEPER, TABLE)
        self.arun(ask[2]["view"].take.callback(answer))
        self.assertIn("SAN changed to 35", play.text_of(answer.response.calls[0]))
        self.assertEqual(self.snapshot(), before)

    def open_form(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        _, detail = self.arun(self._make(lambda: render_detail(Ctx(self.db, KEEPER, GUILD), self.cid, self.ada_id)))
        click = self.it(KEEPER, TABLE)
        self.arun(detail._adjust(click))
        return click.response.calls[0][1][0]

    @staticmethod
    async def _make(factory):
        return factory()

    def submit(self, modal, **typed):
        for f in ("hp", "mp", "san", "luck"):
            set_input(modal.inputs[f], typed.get(f, ""))
        set_input(modal.reason, "")
        i = self.it(KEEPER, TABLE)
        self.arun(modal.on_submit(i))
        return i.response.calls[0]

    def test_a_relative_change_uses_the_value_stored_at_that_moment(self):
        """The screen showed 24; the Keeper's panel set 20 in between; -3 lands on 20 for both commands."""
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            seen = CampaignService(c).context(ALICE, TABLE).investigator.hp
        self.assertEqual(seen, 24)
        with self.conn() as c:
            CampaignService(c).adjust(KEEPER, self.cid, self.ada_id, {"hp": 20}, confirmed=True)
        last = self.last_event()
        self.assertEqual(play.text_of(self.adjust(hp="-3")).split("\n")[0], "**Ada** · HP 20 → 17 of 24 (-3)")
        self.assertEqual(self.kadjust(hp="-3")[2].get("ephemeral"), False)
        self.assertEqual(self.values()[0], 14)
        self.assertEqual([e[4:6] for e in self.events_since(last)], [("20", "17"), ("17", "14")])

    def test_the_panel_form_refuses_a_value_changed_while_it_was_open(self):
        """A stale set is refused. A signed amount follows HP through preview and confirmation."""
        for typed in ({"hp": "20"}, {"hp": "21"}):
            self.put(hp=24, mp=9)
            modal = self.open_form()
            self.adjust(hp="-3")
            before = self.snapshot()
            call = self.submit(modal, **typed)
            with self.subTest(typed=typed):
                self.assertEqual(call[1][0], changed_while_open("HP", 21, 24))
                self.assertTrue(call[2].get("ephemeral"))
                self.assertEqual(self.snapshot(), before)
        modal = self.open_form()                                   # reopened: it shows 21 and works
        call = self.submit(modal, hp="-2")
        confirm = self.it(KEEPER, TABLE)
        self.arun(call[2]["view"].confirm_button.callback(confirm))
        self.assertEqual(self.values()[0], 19)
        # a player's change to MP while the form is open, the form changing HP only: saved
        modal = self.open_form()
        self.adjust(mp="-1")
        call = self.submit(modal, hp="+1")
        self.assertIn("Saved", call[2]["content"])
        self.assertEqual(self.values()[:2], (20, 8))
        # HP moves before the form is submitted and again before Confirm.
        self.put(hp=24)
        modal = self.open_form()
        self.adjust(hp="-1")
        call = self.submit(modal, hp="-2")
        self.assertIn("23 → 21", play.text_of(call))
        self.adjust(hp="-3")
        confirm = self.it(KEEPER, TABLE)
        self.arun(call[2]["view"].confirm_button.callback(confirm))
        self.assertEqual(self.values()[0], 18)


class RecordTests(KeeperAdjustBase):
    def test_legacy_times_in_roll_detail_and_mixed_waiting_list(self):
        from datetime import datetime, timezone
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        from cocbot.campaigns import questions
        from engine.discord import waiting as queue
        from engine.table.console_text import Waiting
        from cocbot.campaigns.checks import plan_check
        from cocbot.rolls.service import RollService
        from cocbot.ui.keeper_text import waiting_feed

        rolls = RollService(self.reader, clock=lambda: datetime(2026, 1, 15, 12, 1, tzinfo=timezone.utc))
        def posted_at(stamp):
            # Seed the actual SQLite defaults. Roll times are immutable once written.
            self.reader.create_function("strftime", 2, lambda fmt, when: stamp)
            with self.reader:
                questions.ask(self.reader, "int", {"data": {}}, "either", campaign=self.cid, investigator=self.ada_id)
            play.feed(3, 7)
            roll = rolls.roll_check(plan_check(self.reader, ALICE, GUILD, TABLE, "DEX"), ALICE,
                                    guild_id=GUILD, channel_id=TABLE)
            return cards.draw(roll_history.detail(self.db, ALICE, roll.id, "en"), "en").description, rolls.luck_status(ALICE, roll.id)

        text, status = posted_at("2026-01-15 07:00:00-05:00")
        self.assertIn("<t:1768478400:f>", text)
        self.assertTrue(status.eligible)
        posted_at("2026-01-15T11:59:00Z")
        posted_at("2026-01-15 11:58:00")
        text, status = posted_at("bad")
        self.assertIn("—", text)
        self.assertFalse(status.eligible)
        waiting = queue.group(list(queue.rows(self.reader, waiting_feed, self.cid, None, KEEPER, "en")), "en")
        self.assertEqual([line.split(" · ")[-1] for line in waiting.splitlines()[1:]],
                         ["<t:1768478280:R>", "<t:1768478340:R>", "<t:1768478400:R>", "—"])
        # Two names that one cut would make the same stay apart in the list.
        two = [(Waiting("int", "wl_int", name=f"Professor Archibald Fitzgerald {who}"), "roll INT")
               for who in ("Montgomery", "Montague")]
        shown = [line.split("`")[1] for line in queue.group(two, "en").splitlines()[1:]]
        self.assertEqual(len(set(shown)), 2, shown)

    def test_history_and_roll_times_render_in_the_readers_zone(self):
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.keeper.keeper_views import render_detail
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.checks import plan_check
        from cocbot.rolls.service import RollService

        play.feed(3, 7)  # 73 against DEX 70
        rolls = RollService(self.reader)
        roll = rolls.roll_check(plan_check(self.reader, ALICE, GUILD, TABLE, "DEX"), ALICE,
                                guild_id=GUILD, channel_id=TABLE)
        rolls.spend_luck(ALICE, roll.id, "regular")
        self.adjust(hp="-1")
        ctx = Ctx(self.db, KEEPER, GUILD, channel_id=TABLE)
        history, view = self.arun(NothingLostTests._make(lambda: render_history(ctx, self.cid, None)))
        detail, _ = self.arun(NothingLostTests._make(lambda: render_detail(ctx, self.cid, self.ada_id)))
        option = next(o for o in view.revert_select.options if "HP 24 → 23" in o.label)
        self.assertTrue(option.label.startswith(f"#{option.value} "))
        self.assertNotRegex(option.label, r"<t:|\d\d:\d\d")
        click = self.it(KEEPER, TABLE)
        view.revert_select._values = [option.value]
        self.arun(view.revert_select.callback(click))
        check = cards.draw(roll_history.detail(self.db, ALICE, roll.id, "en"), "en")
        for text in (history.description, detail.fields[-1].value, cards.draw(roll_history.recent(self.db, ALICE, "en"), "en").description):
            self.assertRegex(text, r"<t:\d+:R>")
            self.assertNotRegex(text, r"\d\d:\d\d")
        for text in (click.response.calls[0][2]["embed"].description, check.description,
                     check.fields[1].value, check.fields[2].value):
            self.assertRegex(text, r"<t:\d+:[fT]>")
            self.assertNotRegex(text, r"\d\d:\d\d")

    def test_keeper_can_reverse_removing_a_talent_with_its_choice(self):
        from cocbot.campaigns.service import CampaignService
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "talent Fast Load", "add Handgun")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "talent Fast Load", "remove")
        self.assertNotIn("fast_load", self.inv().talents)
        CampaignService(self.reader).revert(KEEPER, self.cid, self.last_event())
        self.assertEqual(next(t.note for t in self.inv().talents if t == "fast_load"), "handgun")

    def test_erased_backstory_remains_visible_to_the_keeper(self):
        from cocbot.characters.sheet_edit import SheetRestService
        rest = SheetRestService(self.reader)
        rest.set_backstory(ALICE, self.ada_id, {"phobias": "Heights", "injuries": "Scar"})
        last = self.last_event()
        rest.set_backstory(ALICE, self.ada_id, {"phobias": "", "injuries": "Scar"})
        self.assertEqual([row[3:6] for row in self.events_since(last)], [("phobias", "Heights", "—")])

    def test_history_and_revert_through_the_panel(self):
        """One resource event per changed field under the player; the Keeper's History shows it with the
        player's mention; Revert restores the old value, and is refused when the value changed since."""
        from tests.fakes import on_private_button
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        self.adjust(hp="-3", san="-2", reason="Bite")
        embed, view = self.arun(NothingLostTests._make(
            lambda: render_history(Ctx(self.db, KEEPER, GUILD, channel_id=TABLE), self.cid, self.ada_id)))
        hp_line = next(line for line in embed.description.split("\n") if "HP 24 → 21" in line)
        self.assertIn(f"<@{ALICE}>", hp_line)
        self.assertIn("_Bite_", hp_line)
        option = next(o.value for o in view.revert_select.options if "HP 24 → 21" in o.label)
        view.revert_select._values = [option]
        click = self.it(KEEPER, TABLE)
        self.arun(view.revert_select.callback(click))
        confirm = self.it(KEEPER, TABLE)
        button = click.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(confirm, button)))
        self.assertEqual(self.values()[0], 24)
        # SAN changed again since: its revert is refused, nothing written
        self.adjust(san="-1")
        embed, view = self.arun(NothingLostTests._make(
            lambda: render_history(Ctx(self.db, KEEPER, GUILD, channel_id=TABLE), self.cid, self.ada_id)))
        option = next(o.value for o in view.revert_select.options if "SAN 45 → 43" in o.label)
        view.revert_select._values = [option]
        click = self.it(KEEPER, TABLE)
        self.arun(view.revert_select.callback(click))
        before = self.snapshot()
        confirm = self.it(KEEPER, TABLE)
        button = click.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(confirm, button)))
        self.assertEqual(confirm.response.calls[0][1][0],
                         "⚠️ SAN changed again since (now 42, that change set 43); adjust it directly instead.")
        self.assertEqual(self.snapshot(), before)


class LineTests(KeeperAdjustBase):
    def test_low_hp_receipt_uses_the_new_maximum(self):
        from engine.text.preferences import set_language
        set_language(self.reader, KEEPER, "both")
        for start, on, en, zh in (
            (24, True, "HP 24 → 12 of 12 (-12)", "HP 24 → 12，上限 12（-12）"),
            (12, False, "HP 12 → 24 of 24 (+12)", "HP 12 → 24，上限 24（+12）"),
            (11, True, "HP 11 → 1 of 12 (-10)", "HP 11 → 1，上限 12（-10）"),
            (1, False, "HP 1 → 13 of 24 (+12)", "HP 1 → 13，上限 24（+12）"),
        ):
            self.put(hp=start)
            call = self.keeper_cmd("low_hp", self.it(KEEPER, TABLE), "Ada", on)
            with self.subTest(start=start):
                self.assertEqual(self.shown(call), PUBLIC)
                self.assertIn(en, play.text_of(call))
                self.assertIn(zh, play.text_of(call))

    def test_reverting_a_loss_returns_mythos_and_the_sanity_maximum(self):
        from cocbot.campaigns import sanity_mythos
        from cocbot.campaigns.service import CampaignService
        from engine.discord.sheet_receipts import Receipt
        from engine.storage.requests import request
        self.kadjust(san="-9")
        loss, onset = self.q("SELECT ref_id,event_id FROM campaign_events WHERE kind='sanity_insanity'")[0]
        sanity_mythos.mythos(self.reader, KEEPER, self.cid, onset)
        with request(KEEPER, TABLE, "en", path=self.db):
            CampaignService(self.reader).revert(KEEPER, self.cid, loss)
            self.assertIn("SAN 36 → 45 of 99 (+9)", Receipt().text)

    def wound_words(self, hp, damage):
        """What /pulp wound says about this hit, its outcome line (the source of the words)."""
        self.put(hp=hp)
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), damage, False)
        return play.text_of(call).split("\n")[1]

    def test_the_wound_line(self):
        """Each outcome for Ada (HP max 24), by hand; the words are /pulp wound's for the same hit."""
        cases = [(24, "-24", "**Dead.**"), (5, "-30", "**Dead.**"), (10, "-12", "**Dying.**"),
                 (5, "-6", "**Unconscious.**"), (24, "-12", "**CON roll to stay conscious.**"),
                 (24, "-11", "**Just hurt.**")]
        for hp, typed, start in cases:
            words = self.wound_words(hp, int(typed[1:]))
            self.put(hp=hp)
            before = self.last_event()
            lines = play.text_of(self.adjust(hp=typed)).split("\n")
            from cocbot.campaigns.service import CampaignService
            event, = self.q("SELECT event_id FROM campaign_events WHERE event_id>? AND field='hp'", before)
            CampaignService(self.reader).revert(KEEPER, self.cid, event[0])
            with self.subTest(hp=hp, typed=typed):
                self.assertTrue(words.startswith(start), words)
                self.assertEqual(lines[1], words)               # the states' lines may follow
        self.put(hp=10)                                              # a gain: no wound line
        lines = play.text_of(self.adjust(hp="+3")).split("\n")
        self.assertFalse(any(line.startswith("**") for line in lines[1:]), lines)
        # a loss typed as a new total gets the line too (old minus new), for both commands
        words = self.wound_words(10, 5)
        for run in (lambda: self.adjust(hp="5"), lambda: self.kadjust(hp="5")):
            self.put(hp=10)
            self.assertEqual(play.text_of(run()).removeprefix(f"<@{ALICE}>\n").splitlines()[1:], [words])
        # a standard 7e investigator (Bob in Lamp): no Pulp line (a regular hit, below half of 12, says nothing
        # more; a Major Wound gets its own lines)
        text = play.text_of(self.adjust(BOB, LAMP_CH, hp="-5"))
        self.assertEqual(text, "**Bob** · HP 12 → 7 of 12 (-5)")

    def test_a_change_stopped_at_a_bound_is_listed(self):
        """+3 at the maximum is listed (nothing written, shown only to the caller); beside a real change
        it is listed in the post."""
        self.put(hp=24, mp=5)
        before = self.snapshot()
        call = self.adjust(hp="+3")
        self.assertEqual(play.text_of(call), "• HP 24 of 24: already at the maximum (+3 asked)")
        self.assertTrue(call[2].get("ephemeral"))
        self.assertEqual(self.snapshot(), before)
        call = self.adjust(hp="+3", mp="-1")
        self.assertEqual(play.text_of(call).split("\n"),
                         ["**Ada** · MP 5 → 4 of 9 (-1)", "• HP 24 of 24: already at the maximum (+3 asked)"])
        self.assertFalse(call[2].get("ephemeral"))
        self.assertEqual(self.values()[:2], (24, 4))


    def test_the_sanity_line(self):
        """Present at a loss of 5, 6 and a loss stopped at 0 that applied 5; absent at 4, a gain, a set
        value, and a larger loss of which fewer than 5 points were left; in both rulesets. The reminder is the
        Roll INT line of a public post."""
        present = [(40, "-5", 5), (40, "-6", 6), (5, "-8", 5), (40, "30", 10)]      # a typed total too
        absent = [(40, "-4"), (40, "+6"), (40, "36"), (3, "-8")]
        for (iid, cid, uid, ch) in ((self.ada_id, self.cid, ALICE, TABLE), (self.bob_id, self.lamp, BOB, LAMP_CH)):
            for san, typed, n in present:
                self.put(iid=iid, cid=cid, san=san)
                text = play.text_of(self.adjust(uid, ch, san=typed))
                with self.subTest(who=uid, san=san, typed=typed):
                    self.assertIn(f"{n} Sanity lost at once", text)
                    self.assertIn("no INT roll" if san + int(typed) <= 0 else "roll INT for", text)
            for san, typed in absent:
                self.put(iid=iid, cid=cid, san=san)
                text = play.text_of(self.adjust(uid, ch, san=typed))
                with self.subTest(who=uid, san=san, typed=typed):
                    self.assertNotIn("Sanity lost at once", text)


if __name__ == "__main__":
    unittest.main()
