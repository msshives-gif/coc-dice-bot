"""Lane Rs1: /adjust (a player's own campaign investigator) and /keeper adjust (the Keepers), one writer.

Expected values are written here by hand from the lane brief, never computed by the code under test: who may change
what and where it is shown; each input's stored value, event row and result line from a known value and maximum
(Ada, a Pulp hero: HP (CON 55 + SIZ 65) / 5 = 24, MP POW 45 / 5 = 9, SAN at most 99, Luck at most 99; Bob, a standard
7e investigator: HP 12); a relative change applied to the value stored at that moment; the Keeper Console's Adjust form
refusing a value changed while it was open; the History and Revert through the panel's own buttons; the wound line
(compared with what /pulp wound says for the same hit) and the Sanity reminder (Keeper Rulebook p. 155); every new
message in English, Chinese and both, within Discord's limits; and a database that a refusal leaves exactly as it was.

Mocked interactions, a real temporary database (tests.test_pulp_discord_play's fixtures).
"""
import re
import unittest

from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, set_input

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of Masks
DORA = 666666666666666666           # a player member of Masks with no hero in it
ERIN = 555555555555555555           # a second participant of Masks (her Pulp hero "Erin")
DM = 700000000000000055             # a direct message: no guild, a channel no campaign holds
LAMP_CH = 700000000000000077        # the channel of "Lamp", a standard 7e campaign Bob plays in
CJK = re.compile(r"[一-鿿]")

# --- authored messages (the brief's refusals, in the lane's words) ---
USE_KEEPER = "⚠️ You are a Keeper of this campaign: change an investigator's values with `/keeper adjust`."
NOT_PARTICIPANT = ("⚠️ You have no investigator playing in this channel's campaign, so there is nothing to change. To "
                   "play, ask the Keeper for an invite, then use `/campaign join`.")
NO_CAMPAIGN = ("⚠️ `/adjust` changes your investigator in a campaign, from one of that campaign's channels. No "
               "campaign plays here: change your personal values in the sheet editor (`/character edit`, then "
               "HP·MP·SAN).")
NOTHING = ("Nothing was changed: give hp, mp, san or luck as `7`, `+2` or `-3`, with a value that differs from the "
           "current one.")
KEEPER_ONLY = "⚠️ Only this campaign's Keepers can do that."
NOT_FOUND = "⚠️ Campaign not found, or you are not a member of it."
NO_CAMPAIGNS = "⚠️ You are not a Keeper of any campaign. Create one with `/campaign create`."
CHOOSE = "⚠️ You keep several campaigns; name one with the `campaign` option."
SAN_LINE = ("🧠 {n} Sanity lost at once (5 or more): the investigator makes an INT roll. On a success they are temporarily "
            "insane, for 1D10 hours; on a failure they are not. Keeper Rulebook p. 155.")
HURT = "**Just hurt.** Below half the maximum (24 ÷ 2) and still above 0: no other effect."


def invalid(field):
    return "⚠️ Enter a number like `7`, `+2` or `-3` for " + field + "."


def out_of_range(field, maximum, value):
    return f"⚠️ {field} must be between 0 and {maximum} (got {value})."


def changed_while_open(field, current, seen):
    return (f"⚠️ {field} changed to {current} while you were confirming (you saw {seen}). Nothing was saved; refresh "
            "and try again.")


PUBLIC, CALLER = "posted", "shown only to the caller"
# who: (user, channel); the Keeper's column "another channel with campaign:" is always run from LOUNGE
WHO = {"participant": (ALICE, TABLE), "second participant": (ERIN, TABLE), "Keeper": (KEEPER, TABLE),
       "assistant": (CAROL, TABLE), "member without a hero": (DORA, TABLE), "outsider": (BOB, TABLE),
       "channel of no campaign": (ALICE, LOUNGE), "direct message": (ALICE, DM),
       "Keeper outside a campaign": (KEEPER, LOUNGE)}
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
INPUTS = [
    ("hp", "-3", 7, "• HP 10 → 7 of 24 (-3)"),
    ("hp", "+2", 12, "• HP 10 → 12 of 24 (+2)"),
    ("hp", "7", 7, "• HP 10 → 7 of 24 (-3)"),
    ("hp", "-15", 0, "• HP 10 → 0 of 24 (-10) · -15 asked, stopped at 0 ⚠️ reaches 0"),
    ("hp", "+20", 24, "• HP 10 → 24 of 24 (+14) · +20 asked, stopped at 24"),
    ("hp", "0", 0, "• HP 10 → 0 of 24 (-10) ⚠️ reaches 0"),
    ("hp", "24", 24, "• HP 10 → 24 of 24 (+14)"),
    ("hp", "25", 10, out_of_range("HP", 24, 25)),
    ("hp", "+0", 10, None),
    ("hp", "", 10, None),
    ("hp", " - 3 ", 7, "• HP 10 → 7 of 24 (-3)"),
    ("hp", "abc", 10, invalid("HP")),
    ("hp", "1000", 10, invalid("HP")),
    ("hp", "+1000", 10, invalid("HP")),
    ("hp", "²", 10, invalid("HP")),
    ("hp", "٣", 10, invalid("HP")),
    ("hp", "-３", 10, invalid("HP")),
    ("mp", "-3", 2, "• MP 5 → 2 of 9 (-3)"),
    ("mp", "+2", 7, "• MP 5 → 7 of 9 (+2)"),
    ("mp", "7", 7, "• MP 5 → 7 of 9 (+2)"),
    ("mp", "-8", 0, "• MP 5 → 0 of 9 (-5) · -8 asked, stopped at 0 ⚠️ reaches 0"),
    ("mp", "+6", 9, "• MP 5 → 9 of 9 (+4) · +6 asked, stopped at 9"),
    ("mp", "0", 0, "• MP 5 → 0 of 9 (-5) ⚠️ reaches 0"),
    ("mp", "9", 9, "• MP 5 → 9 of 9 (+4)"),
    ("mp", "10", 5, out_of_range("MP", 9, 10)),
    ("mp", "+0", 5, None),
    ("mp", "", 5, None),
    ("mp", "x1", 5, invalid("MP")),
    ("mp", "1234", 5, invalid("MP")),
    ("mp", "²", 5, invalid("MP")),
    ("san", "-3", 37, "• SAN 40 → 37 of 99 (-3)"),
    ("san", "+2", 42, "• SAN 40 → 42 of 99 (+2)"),
    ("san", "7", 7, "• SAN 40 → 7 of 99 (-33)"),
    ("san", "-45", 0, "• SAN 40 → 0 of 99 (-40) · -45 asked, stopped at 0 ⚠️ reaches 0"),
    ("san", "+70", 99, "• SAN 40 → 99 of 99 (+59) · +70 asked, stopped at 99"),
    ("san", "0", 0, "• SAN 40 → 0 of 99 (-40) ⚠️ reaches 0"),
    ("san", "99", 99, "• SAN 40 → 99 of 99 (+59)"),
    ("san", "100", 40, out_of_range("SAN", 99, 100)),
    ("san", "+0", 40, None),
    ("san", "", 40, None),
    ("san", "lots", 40, invalid("SAN")),
    ("san", "9999", 40, invalid("SAN")),
    ("san", "٣", 40, invalid("SAN")),
    ("luck", "-3", 47, "• Luck 50 → 47 of 99 (-3)"),
    ("luck", "+2", 52, "• Luck 50 → 52 of 99 (+2)"),
    ("luck", "7", 7, "• Luck 50 → 7 of 99 (-43)"),
    ("luck", "-60", 0, "• Luck 50 → 0 of 99 (-50) · -60 asked, stopped at 0 ⚠️ reaches 0"),
    ("luck", "+60", 99, "• Luck 50 → 99 of 99 (+49) · +60 asked, stopped at 99"),
    ("luck", "0", 0, "• Luck 50 → 0 of 99 (-50) ⚠️ reaches 0"),
    ("luck", "99", 99, "• Luck 50 → 99 of 99 (+49)"),
    ("luck", "100", 50, out_of_range("LUCK", 99, 100)),
    ("luck", "+0", 50, None),
    ("luck", "", 50, None),
    ("luck", "ten", 50, invalid("LUCK")),
    ("luck", "-1000", 50, invalid("LUCK")),
    ("luck", "²", 50, invalid("LUCK")),
]


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RsBase(unittest.TestCase):
    def setUp(self):
        play.PulpDiscordTests.setUp(self)
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self.cid = self.campaign()                                   # Masks (Pulp) at TABLE, Ada joined
        with self.conn() as c:
            svc, inv = CampaignService(c), InvestigatorService(c)
            svc.set_assistant(KEEPER, self.cid, CAROL, True)
            svc._set_member(self.cid, DORA, "player", "active")
            erin = inv.create(ERIN, "Erin", ruleset="pulp")
            PulpService(c).set_archetype(ERIN, erin.id, "beefcake")
            inv.set_characteristics(ERIN, erin.id, play.FULL)
            self.erin_id = inv.finalize(ERIN, erin.id).id
            svc.invite(KEEPER, self.cid, ERIN)
            svc.join(ERIN, self.cid, self.erin_id)
            lamp = svc.create(KEEPER, "Lamp", channel_id=LAMP_CH, guild_id=GUILD)    # standard 7e
            svc.invite(KEEPER, lamp.id, BOB)
            svc.join(BOB, lamp.id, self.bob_id)
            self.lamp = lamp.id
        from cocbot.db.connection import connect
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

    def adjust(self, uid=ALICE, channel=TABLE, **opts):
        i = self.it(uid, channel)
        self.arun(self.bot.tree.get_command("adjust").callback(i, **opts))
        (call,) = i.response.calls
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
        return self.q("SELECT hp, mp, san, luck FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                      cid or self.cid, iid or self.ada_id)[0]

    def put(self, iid=None, cid=None, **values):
        """Known stored values (a test writes them directly, as the other campaign tests do)."""
        for f, v in values.items():
            self.reader.execute(f"UPDATE campaign_investigators SET {f}=? WHERE campaign_id=? AND investigator_id=?",
                                (v, cid or self.cid, iid or self.ada_id))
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
    setattr(RsBase, _name, getattr(play.PulpDiscordTests, _name))     # helpers only: its tests are not collected here


class WhoTests(RsBase):
    def test_who_table(self):
        """Invariant 1 (and 7 in its refused cells): who x command, through the commands, against the table above."""
        walked = 0
        for who, (uid, channel) in WHO.items():
            for col in COLUMNS:
                self.put(hp=24)
                self.put(iid=self.erin_id, hp=24)
                before, last = self.snapshot(), self.last_event()
                if col == "/adjust":
                    call = self.adjust(uid, channel, hp="-3", reason="Bite")
                elif col == "/keeper adjust campaign:":
                    call = self.kadjust("ada", uid, LOUNGE if channel != DM else DM, hp="-3", reason="Bite",
                                        campaign=str(self.cid))
                else:
                    call = self.kadjust("ada", uid, channel, hp="-3", reason="Bite", quiet=col.endswith("quiet"))
                outcome, refusal, whose = TABLE_EXPECTED[(who, col)]
                with self.subTest(who=who, column=col):
                    text = play.text_of(call)
                    if outcome == "refused":
                        self.assertEqual(text, refusal)
                        self.assertTrue(call[2].get("ephemeral"))
                        self.assertEqual(self.snapshot(), before)                   # invariant 7
                    else:
                        self.assertEqual(self.shown(call), outcome)
                        iid = self.ada_id if whose == A else self.erin_id
                        self.assertEqual(text, f"📝 **{whose}** (Masks):\n• HP 24 → 21 of 24 (-3)\n{HURT}\n_Bite_")
                        self.assertEqual(self.values(iid)[0], 21)
                        other = self.erin_id if whose == A else self.ada_id
                        self.assertEqual(self.values(other)[0], 24)
                        self.assertEqual(self.events_since(last), [(iid, str(uid), "resource", "hp", "24", "21", "Bite")])
                walked += 1
        self.assertEqual(walked, 36)        # authored: 9 who x 4 columns

    def test_the_investigator_option(self):
        """R3: a picked value is the investigator's number; a typed one is the number, else one participant's name in
        any letter case; anything else is refused. The autocomplete lists the active participants for Keepers only."""
        from apps.discord_bot.adjust_commands import investigator_choices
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


class InputTests(RsBase):
    def test_inputs_table(self):
        """Invariant 2 (and 7): each input from a known value, through /adjust and /keeper adjust: stored value, event
        rows, the exact change line or refusal."""
        walked = 0
        for field, typed, stored, line in INPUTS:
            for command in ("/adjust", "/keeper adjust"):
                self.put(**START)
                before, last = self.snapshot(), self.last_event()
                actor = ALICE if command == "/adjust" else KEEPER
                call = (self.adjust(**{field: typed}) if command == "/adjust"
                        else self.kadjust(**{field: typed}))
                text = play.text_of(call)
                with self.subTest(field=field, typed=typed, command=command):
                    self.assertEqual(self.values()[("hp", "mp", "san", "luck").index(field)], stored)
                    if line is None or line.startswith("⚠️"):
                        self.assertEqual(text, NOTHING if line is None else line)
                        self.assertTrue(call[2].get("ephemeral"))
                        self.assertEqual(self.snapshot(), before)                   # invariant 7
                    else:
                        self.assertEqual(text.split("\n")[1], line)
                        self.assertEqual(self.events_since(last),
                                         [(self.ada_id, str(actor), "resource", field, str(START[field]), str(stored),
                                           None)])
                walked += 1
        self.assertEqual(walked, 2 * 56)

    def test_several_fields_and_the_reason(self):
        self.put(**START)
        last = self.last_event()
        call = self.adjust(hp="-3", san="-6", luck="+5", mp="", reason="  Ghoul   in the crypt ")
        self.assertEqual(play.text_of(call),
                         "📝 **Ada** (Masks):\n• HP 10 → 7 of 24 (-3)\n• SAN 40 → 34 of 99 (-6)\n"
                         "• Luck 50 → 55 of 99 (+5)\n" + HURT + "\n" + SAN_LINE.format(n=6) + "\n_Ghoul in the crypt_")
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
        for call in (self.adjust(hp="-3", mp="10"), self.kadjust(hp="-3", mp="10")):
            self.assertEqual(play.text_of(call), out_of_range("MP", 9, 10))
            self.assertEqual(self.snapshot(), before)
        # no field at all
        self.assertEqual(play.text_of(self.adjust(reason="nothing")), NOTHING)
        self.assertEqual(self.snapshot(), before)
        # A2/H1: a value stored above the maximum counts as the maximum, as the Keeper's adjust logs it
        self.put(hp=30)
        last = self.last_event()
        self.assertEqual(play.text_of(self.adjust(hp="-2")).split("\n")[1], "• HP 24 → 22 of 24 (-2)")
        self.assertEqual(self.events_since(last)[0][4:6], ("24", "22"))

class ParserTests(unittest.TestCase):
    def test_the_keepers_panel_parser_refuses_non_ascii_digits(self):
        """B3: parse_adjust, repaired once, refuses a digit that is not ASCII instead of crashing or reading it."""
        from cocbot.characters.service import ValidationError
        from cocbot.ui.keeper_text import parse_adjust
        for typed in ("²", "٣", "３", "+٣", "-²"):
            with self.subTest(typed=typed):
                with self.assertRaises(ValidationError):
                    parse_adjust({"hp": typed}, {"hp": 10})
        self.assertEqual(parse_adjust({"hp": "+3", "mp": "", "san": "7"}, {"hp": 10}), {"hp": 13, "san": 7})


class NothingLostTests(RsBase):
    def open_form(self):
        from apps.discord_bot.keeper_views import render_detail
        from apps.discord_bot.views import Ctx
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
        """Invariant 3: the screen showed 24; the Keeper's panel set 20 in between; -3 lands on 20 for both commands."""
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            seen = CampaignService(c).context(ALICE, TABLE).investigator.hp
        self.assertEqual(seen, 24)
        with self.conn() as c:
            CampaignService(c).adjust(KEEPER, self.cid, self.ada_id, {"hp": 20}, confirmed=True)
        last = self.last_event()
        self.assertEqual(play.text_of(self.adjust(hp="-3")).split("\n")[1], "• HP 20 → 17 of 24 (-3)")
        self.assertEqual(self.kadjust(hp="-3")[2].get("ephemeral"), False)
        self.assertEqual(self.values()[0], 14)
        self.assertEqual([e[4:6] for e in self.events_since(last)], [("20", "17"), ("17", "14")])

    def test_the_panel_form_refuses_a_value_changed_while_it_was_open(self):
        """R5: form opened at HP 24; /adjust -3 in between; relative and set input refused, nothing written; reopened,
        it works. A change to a field the form leaves alone does not stop it."""
        for typed in ({"hp": "-2"}, {"hp": "20"}, {"hp": "21"}):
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
        # B6 kept: submitted (preview), then a player's /adjust, then Confirm: refused, nothing written
        self.put(hp=24)
        modal = self.open_form()
        call = self.submit(modal, hp="-2")
        self.adjust(hp="-3")
        before = self.snapshot()
        confirm = self.it(KEEPER, TABLE)
        self.arun(call[2]["view"].confirm_button.callback(confirm))
        self.assertEqual(confirm.response.calls[0][1][0], changed_while_open("HP", 21, 24))
        self.assertEqual(self.snapshot(), before)


class RecordTests(RsBase):
    def test_history_and_revert_through_the_panel(self):
        """Invariant 4: one resource event per changed field under the player; the Keeper's History shows it with the
        player's mention; Revert restores the old value, and is refused when the value changed since."""
        from apps.discord_bot.keeper_views import render_history
        from apps.discord_bot.views import Ctx
        self.adjust(hp="-3", san="-2", reason="Bite")
        embed, view = self.arun(NothingLostTests._make(
            lambda: render_history(Ctx(self.db, KEEPER, GUILD), self.cid, self.ada_id)))
        hp_line = next(line for line in embed.description.split("\n") if "HP 24 → 21" in line)
        self.assertIn(f"<@{ALICE}>", hp_line)
        self.assertIn("_Bite_", hp_line)
        option = next(o.value for o in view.revert_select.options if "HP 24 → 21" in o.label)
        view.revert_select._values = [option]
        click = self.it(KEEPER, TABLE)
        self.arun(view.revert_select.callback(click))
        confirm = self.it(KEEPER, TABLE)
        self.arun(click.response.calls[0][2]["view"].confirm_button.callback(confirm))
        self.assertEqual(self.values()[0], 24)
        # SAN changed again since: its revert is refused, nothing written
        self.adjust(san="-1")
        embed, view = self.arun(NothingLostTests._make(
            lambda: render_history(Ctx(self.db, KEEPER, GUILD), self.cid, self.ada_id)))
        option = next(o.value for o in view.revert_select.options if "SAN 45 → 43" in o.label)
        view.revert_select._values = [option]
        click = self.it(KEEPER, TABLE)
        self.arun(view.revert_select.callback(click))
        before = self.snapshot()
        confirm = self.it(KEEPER, TABLE)
        self.arun(click.response.calls[0][2]["view"].confirm_button.callback(confirm))
        self.assertEqual(confirm.response.calls[0][1][0],
                         "⚠️ SAN changed again since (now 42, that change set 43); adjust it directly instead.")
        self.assertEqual(self.snapshot(), before)


class LineTests(RsBase):
    def wound_words(self, hp, damage):
        """What /pulp wound says about this hit, its outcome line (the source of the words, D2)."""
        self.put(hp=hp)
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), damage)
        return play.text_of(call).split("\n")[1]

    def test_the_wound_line(self):
        """Invariant 5: each outcome for Ada (HP max 24), by hand; the words are /pulp wound's for the same hit."""
        cases = [(24, "-24", "**Dead.**"), (5, "-30", "**Dead.**"), (10, "-12", "**Dying.**"),
                 (5, "-6", "**Unconscious.**"), (24, "-12", "**CON roll to stay conscious.**"),
                 (24, "-11", "**Just hurt.**")]
        for hp, typed, start in cases:
            words = self.wound_words(hp, int(typed[1:]))
            self.put(hp=hp)
            lines = play.text_of(self.adjust(hp=typed)).split("\n")
            with self.subTest(hp=hp, typed=typed):
                self.assertTrue(words.startswith(start), words)
                self.assertEqual(lines[2], words)
                self.assertEqual(len(lines), 3)
        for typed in ("+3", "5"):                                   # a gain, a set value: no line
            self.put(hp=10)
            self.assertEqual(len(play.text_of(self.adjust(hp=typed)).split("\n")), 2, typed)
        self.put(hp=10)
        self.assertEqual(len(play.text_of(self.kadjust(hp="5")).split("\n")), 2)
        # a standard 7e investigator (Bob in Lamp): no line
        text = play.text_of(self.adjust(BOB, LAMP_CH, hp="-6"))
        self.assertEqual(text, "📝 **Bob** (Lamp):\n• HP 12 → 6 of 12 (-6)")

    def test_the_wound_line_follows_the_test_pulp_wound_makes(self):
        """Dispatcher's R4 ruling: the wound line appears exactly when /pulp wound answers for that investigator in that
        campaign, which is when the campaign plays Pulp (/pulp wound reads the hero's rules from the campaign). By hand:
        Fred, a standard 7e investigator (HP 12) in "Mix", a Pulp campaign that allows other rulesets: -6 is half of 12,
        so a CON roll, the same line as /pulp wound's; Erin, a Pulp hero (HP 24) in Lamp, a 7e campaign made to allow
        other rulesets: /pulp wound refuses (it needs Pulp) and /adjust shows no line."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        FRED, MIX = 777777777777777777, 700000000000000066
        with self.conn() as c:
            svc, inv = CampaignService(c), InvestigatorService(c)
            fred = inv.create(FRED, "Fred", ruleset="coc7e")
            inv.set_characteristics(FRED, fred.id, play.FULL)
            fred_id = inv.finalize(FRED, fred.id).id
            mix = svc.create(KEEPER, "Mix", channel_id=MIX, guild_id=GUILD)
            svc.set_rules(KEEPER, mix.id, ruleset="pulp", allow_other_ruleset=True)
            svc.invite(KEEPER, mix.id, FRED)
            svc.join(FRED, mix.id, fred_id)
            svc.set_rules(KEEPER, self.lamp, allow_other_ruleset=True)
            svc.invite(KEEPER, self.lamp, ERIN)
            svc.join(ERIN, self.lamp, self.erin_id)
        words = play.text_of(self.pulp_cmd("wound", play.it(FRED, MIX), 6)).split("\n")[1]
        self.assertTrue(words.startswith("**CON roll to stay conscious.**"), words)
        self.assertEqual(play.text_of(self.adjust(FRED, MIX, hp="-6")),
                         "📝 **Fred** (Mix):\n• HP 12 → 6 of 12 (-6)\n" + words)
        self.assertEqual(play.text_of(self.kadjust(str(fred_id), KEEPER, MIX, hp="-1")).split("\n")[2:],
                         [play.text_of(self.pulp_cmd("wound", play.it(FRED, MIX), 1)).split("\n")[1]])
        self.assertEqual(play.text_of(self.pulp_cmd("wound", play.it(ERIN, LAMP_CH), 12)),
                         "**Lamp** plays by standard Call of Cthulhu 7e rules and this is a Pulp Cthulhu rule, so nothing "
                         "was done. The Keeper can switch the ruleset with `/keeper rules`.")
        self.assertEqual(play.text_of(self.adjust(ERIN, LAMP_CH, hp="-12")), "📝 **Erin** (Lamp):\n• HP 24 → 12 of 24 (-12)")

    def test_the_sanity_line(self):
        """Invariant 5: present at a loss of 5, 6 and a loss stopped at 0 that applied 5; absent at 4, a gain, a set
        value, and a larger loss of which fewer than 5 points were left; in both rulesets."""
        present = [(40, "-5", 5), (40, "-6", 6), (5, "-8", 5)]
        absent = [(40, "-4"), (40, "+6"), (40, "30"), (3, "-8")]
        for (iid, cid, uid, ch) in ((self.ada_id, self.cid, ALICE, TABLE), (self.bob_id, self.lamp, BOB, LAMP_CH)):
            for san, typed, n in present:
                self.put(iid=iid, cid=cid, san=san)
                lines = play.text_of(self.adjust(uid, ch, san=typed)).split("\n")
                with self.subTest(who=uid, san=san, typed=typed):
                    self.assertEqual(lines[2:], [SAN_LINE.format(n=n)])
            for san, typed in absent:
                self.put(iid=iid, cid=cid, san=san)
                text = play.text_of(self.adjust(uid, ch, san=typed))
                with self.subTest(who=uid, san=san, typed=typed):
                    self.assertNotIn("🧠", text)
                    self.assertEqual(len(text.split("\n")), 2)


class CatalogTests(unittest.TestCase):
    KEYS = ("qa_head", "qa_line", "qa_stopped", "qa_san_insanity", "qa_nothing", "qa_no_campaign", "qa_use_keeper",
            "qa_not_participant", "qa_no_such_investigator", "sheet_campaign_text")

    def test_every_new_message_in_each_language_once(self):
        """Invariant 6: English carries no Chinese, Chinese does, both carries each once; placeholders match."""
        import string
        from cocbot.i18n import CATALOG, render
        for k in self.KEYS:
            en, zh = CATALOG[k]
            fields = {f for _, f, _, _ in string.Formatter().parse(en) if f}
            with self.subTest(key=k):
                self.assertEqual(fields, {f for _, f, _, _ in string.Formatter().parse(zh) if f})
                params = {f: "X" for f in fields}
                e, z, b = (render(k, lang, **params) for lang in ("en", "zh", "both"))
                self.assertIsNone(CJK.search(e))
                self.assertNotEqual(e, z)
                if k != "qa_head":                          # the head is a name and punctuation only
                    self.assertTrue(CJK.search(z))
                self.assertEqual((b.count(e), b.count(z)), (1, 1))


class WordTests(RsBase):

    def test_the_longest_result_and_every_refusal_fit_discord(self):
        """Invariant 6: longest names (64-character hero, 80-character campaign) and reason, every field stopped at 0
        (the longest wound line, Dead, and the Sanity line), in each language: within 2000 characters; the refusals too;
        and the Chinese result reads in Chinese."""
        from cocbot.preferences import set_language
        with self.conn() as c:
            c.execute("UPDATE investigators SET name=? WHERE investigator_id=?", ("N" * 64, self.ada_id))
            c.execute("UPDATE campaigns SET name=? WHERE campaign_id=?", ("C" * 80, self.cid))
            c.commit()
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            self.put(hp=24, mp=9, san=99, luck=99)
            text = play.text_of(self.adjust(hp="-999", mp="-999", san="-999", luck="-999", reason="r" * 200))
            with self.subTest(lang=lang):
                self.assertLessEqual(len(text), 2000)
                self.assertEqual(text.count("⚠️"), 8 if lang == "both" else 4)      # every field reaches 0
                self.assertIn("🧠", text)
                if lang != "en":
                    self.assertIn("上限", text)
            for call in (self.adjust(KEEPER, TABLE, hp="-1"), self.adjust(BOB, TABLE, hp="-1"),
                         self.adjust(ALICE, LOUNGE, hp="-1"), self.adjust(hp="abc"), self.adjust()):
                self.assertLessEqual(len(play.text_of(call)), 2000)

    def test_both_commands_are_registered_within_discords_limits(self):
        cmd = self.bot.tree.get_command("adjust")
        self.assertEqual([p.name for p in cmd.parameters], ["hp", "mp", "san", "luck", "reason"])
        self.assertTrue(all(not p.required for p in cmd.parameters))
        keeper = self.keeper_cog.app_command.get_command("adjust")
        self.assertEqual([p.name for p in keeper.parameters],
                         ["investigator", "hp", "mp", "san", "luck", "reason", "quiet", "campaign"])
        for c in (cmd, keeper):
            self.assertLessEqual(len(c.description), 100)
            for p in c.parameters:
                self.assertLessEqual(len(p.description), 100)
                self.assertIsNone(CJK.search(p.description + c.description))
        # the sheet editor's disabled button in a campaign's channel says where the values are changed now
        from apps.discord_bot.views import Ctx, EditorView
        view = self.arun(NothingLostTests._make(lambda: EditorView(Ctx(self.db, ALICE, GUILD), self.inv(),
                                                                   in_campaign=True)))
        self.assertTrue(view.resources_button.disabled)
        self.assertEqual(view.resources_button.label, "Use /adjust here")


if __name__ == "__main__":
    unittest.main()
