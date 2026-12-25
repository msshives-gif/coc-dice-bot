"""Rearranging rolled characteristics (cocbot.mechanics.arrangement, InvestigatorService.arrange_characteristics,
apps/discord_bot/creation/arrange_views.py; docs/PULP.md, "Rearranging rolled characteristics").

The rule is the owner's: the eight rolls may be placed freely, except that a roll made on stronger dice
may not go to a characteristic rolled on weaker dice in place of a lower roll. Dice, weakest first:
3D6 (STR CON DEX APP POW), 2D6+6 (SIZ INT EDU), and for a Pulp hero the core dice 1D6+13 (one
characteristic). The verdict expected in each case below is worked out by hand from that sentence and
written beside the case. The sentence speaks of two pools and of one swap; two things in these tests are
the fork's reading of it (docs/PULP.md says so): the groups are judged and not single slots, and the Pulp
core dice are a third rank treated the same way. Free placement of the eight rolls is the optional method
on Keeper Rulebook p. 48 (checked in the owner's copy).
"""
import asyncio
import json
import unittest
from unittest.mock import patch

from tests.helpers import SeqRandom, fresh_db
from tests.fakes import HAVE_DISCORD, visible_reply, as_discord, fake_interaction
from tests.test_pulp_discord_creation import check_embed_limits, check_view_limits

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001
KEYS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
LOW, HIGH = ("STR", "CON", "DEX", "APP", "POW"), ("SIZ", "INT", "EDU")
# What the queued dice below give: 3D6 x5 for STR CON DEX APP POW, (2D6+6) x5 for SIZ INT EDU.
ROLLS = {"STR": 45, "CON": 60, "SIZ": 55, "DEX": 80, "APP": 30, "INT": 70, "POW": 50, "EDU": 65}
DICE_7E = [3, 3, 3,  4, 4, 4,  2, 3,  6, 5, 5,  2, 2, 2,  4, 4,  3, 3, 4,  3, 4,  3, 3, 3]     # ... Luck 45
# A Pulp hero with core DEX: DEX is (1D6+13) x5 = 75, APP 85, Luck (2D6+6) x5 = 60; the rest as above.
PULP_ROLLS = {"STR": 45, "CON": 60, "SIZ": 55, "DEX": 75, "APP": 85, "INT": 70, "POW": 50, "EDU": 65}
DICE_PULP = [3, 3, 3,  4, 4, 4,  2, 3,  2,  6, 6, 5,  4, 4,  3, 3, 4,  3, 4,  3, 3]


def traded(rolls, *pairs):
    """``rolls`` after trading the numbers of each pair of characteristics, in order."""
    out = dict(rolls)
    for a, b in pairs:
        out[a], out[b] = out[b], out[a]
    return out


def placed(rolls, **values):
    out = dict(rolls)
    out.update(values)
    assert sorted(out.values()) == sorted(rolls.values()), "a test arrangement must hold the rolled numbers"
    return out


class RuleTests(unittest.TestCase):
    def verdict(self, rolls, values, core=None):
        from cocbot.mechanics import arrangement
        return not arrangement.problems(rolls, values, core)

    def test_two_pools_by_hand(self):
        cases = [
            ("as rolled", ROLLS, True),
            ("two 3D6 rolls trade places", traded(ROLLS, ("STR", "DEX")), True),
            ("two 2D6+6 rolls trade places", traded(ROLLS, ("SIZ", "INT")), True),
            # DEX's 80 goes up to SIZ; SIZ's 55 comes down in place of the higher 80
            ("a 3D6 roll goes up, a lower 2D6+6 roll comes down", traded(ROLLS, ("DEX", "SIZ")), True),
            # SIZ's 55 would come down in place of APP's 30
            ("a 2D6+6 roll replaces a lower 3D6 roll", traded(ROLLS, ("APP", "SIZ")), False),
            # EDU's 65 would come down in place of CON's 60
            ("a 2D6+6 roll replaces a slightly lower 3D6 roll", traded(ROLLS, ("CON", "EDU")), False),
            # the reading: DEX's 80 went up for SIZ's 55, and the 55 sits on APP (rolled 30), not on DEX.
            # The five 3D6 characteristics together gave an 80 for it, so it is allowed
            ("the number that comes down lands on another 3D6 characteristic than the one that gave",
             placed(ROLLS, SIZ=80, APP=55, DEX=30), True),
            # 80 and 50 go up, 70 and 55 come down: 70 for the 80 is fine, which leaves 55 for the 50
            ("two exchanges, the second a higher number for a lower one",
             placed(ROLLS, DEX=70, INT=80, POW=55, SIZ=50), False),
            # 80 and 60 go up, 70 and 55 come down: 70 for the 80, 55 for the 60. CON, which rolled 60,
            # holds the 70: the group is judged, not the slot
            ("two up, two down, each for a roll at least as high",
             placed(ROLLS, DEX=55, SIZ=80, CON=70, INT=60), True),
            # 80 up, 55 and 70 both cannot come down for one roll: 70 for 80 is fine but 65 for 60 is not
            ("two up, two down, one of them in place of a lower roll",
             placed(ROLLS, DEX=70, INT=80, CON=65, EDU=60), False),
            ("everything reversed within each kind of dice",
             placed(ROLLS, STR=30, APP=45, CON=50, POW=60, SIZ=70, INT=55), True),
        ]
        for name, values, expected in cases:
            with self.subTest(name):
                self.assertEqual(self.verdict(ROLLS, values), expected)

    def test_refused_although_the_group_total_goes_down(self):
        """STR's 90 goes up and CON's 30 goes up; 60 and 40 come down. Pairing 60 with the 90 leaves 40 for
        the 30; pairing 40 with the 90 leaves 60 for the 30: refused either way, though the 3D6 total
        falls from 270 to 250. The reason shown must not claim the numbers are better overall."""
        from cocbot.catalogue import CATALOG
        from cocbot.mechanics import arrangement
        rolls = {"STR": 90, "CON": 30, "SIZ": 40, "DEX": 50, "APP": 50, "INT": 60, "POW": 50, "EDU": 60}
        (p,) = arrangement.problems(rolls, placed(rolls, STR=60, CON=40, SIZ=90, INT=30))
        self.assertEqual((p.rolled, p.now), ((90, 50, 50, 50, 30), (60, 50, 50, 50, 40)))
        self.assertLess(sum(p.now), sum(p.rolled))
        for code in ("arr_intro", "arr_bad_low", "arr_refused"):
            self.assertNotIn("better", CATALOG[code][0], code)


    def test_three_trades_cannot_walk_around_the_rule(self):
        """APP 30 and DEX 80 are 3D6 rolls, SIZ 55 a 2D6+6 roll. Wanted: APP 55, DEX 80, SIZ 30, which is
        SIZ's 55 in place of APP's 30 and so refused. Judged one trade at a time against whatever sits in
        the slot at that moment, three trades get there: DEX and SIZ (55 for 80), then APP and SIZ (two 3D6
        rolls), then APP and DEX (55 for 80 again). The check therefore judges the finished arrangement."""
        from cocbot.mechanics.arrangement import pool
        origin = {k: k for k in KEYS}                             # which roll sits in each characteristic
        values = dict(ROLLS)

        def naive_trade(a, b):
            for src, dst in ((a, b), (b, a)):                     # the roll in src moves to dst
                lower_slot = pool(origin[src]) > pool(dst)
                self.assertFalse(lower_slot and values[src] > values[dst], "the naive rule refused a step")
            origin[a], origin[b] = origin[b], origin[a]
            values[a], values[b] = values[b], values[a]

        for a, b in (("DEX", "SIZ"), ("APP", "SIZ"), ("APP", "DEX")):
            naive_trade(a, b)
        self.assertEqual((values["APP"], values["DEX"], values["SIZ"]), (55, 80, 30))
        self.assertFalse(self.verdict(ROLLS, values))


    def test_pulp_core_by_hand(self):
        """Core DEX rolled 75 on the core dice; APP rolled 85 on 3D6; INT 70 and SIZ 55 on 2D6+6."""
        from cocbot.mechanics import arrangement
        R = PULP_ROLLS
        cases = [
            ("as rolled", R, True, ()),
            # APP's 85 goes up to the core; the core's 75 comes down in place of the higher 85
            ("a higher 3D6 roll becomes the core", traded(R, ("DEX", "APP")), True, ()),
            # the core's 75 would come down in place of INT's 70
            ("the core roll replaces a lower 2D6+6 roll", traded(R, ("DEX", "INT")), False,
             (arrangement.POOL_HIGH,)),
            # the core's 75 would come down in place of STR's 45: better numbers for the 3D6 group and
            # for everything below the core dice
            ("the core roll replaces a lower 3D6 roll", traded(R, ("DEX", "STR")), False,
             (arrangement.POOL_LOW, arrangement.POOL_HIGH)),
            # 75 to APP (in place of 85), 85 to INT, INT's 70 to the core: the seven characteristics below
            # the core dice would hold 75 where they rolled 70
            ("the core roll moves down and a lower roll becomes the core",
             placed(R, DEX=70, APP=75, INT=85), False, (arrangement.POOL_HIGH,)),
            # 85 up to the core, the core's 75 to INT, INT's 70 to APP: 75 sits below the core dice where
            # an 85 was, and the 3D6 group holds 70 where it rolled 85
            ("the core roll moves down in place of a higher roll, by way of a third characteristic",
             placed(R, DEX=85, INT=75, APP=70), True, ()),
            ("a 2D6+6 roll replaces a lower 3D6 roll, core untouched", traded(R, ("SIZ", "STR")), False,
             (arrangement.POOL_LOW,)),
        ]
        for name, values, expected, pools in cases:
            with self.subTest(name):
                found = arrangement.problems(R, values, "DEX")
                self.assertEqual(not found, expected)
                self.assertEqual(tuple(p.pool for p in found), pools)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)
        self.inv = self.svc.create(ALICE, "Ada", "coc7e")
        self.rolled = self.svc.roll_characteristics(ALICE, self.inv.id, SeqRandom(DICE_7E))

    def tearDown(self):
        self.conn.close()

    def live(self, inv):
        from cocbot.mechanics import arrangement
        return arrangement.live_rolls(inv)

    def chars(self, inv_id=None, user=ALICE):
        return dict(self.svc.get(user, inv_id or self.inv.id).characteristics)

    def test_approval_basis(self):
        from cocbot.campaigns.service import CampaignService
        from engine.errors import CharacterError, StaleScreen
        from engine.text.i18n import decode_msgs

        wanted = traded(ROLLS, ("APP", "SIZ"))
        cid = CampaignService(self.conn).create(BOB, "Night", channel_id=10, guild_id=GUILD).id
        sheet = CampaignService(self.conn).set_creation_campaign(ALICE, self.inv.id, cid, GUILD)

        def approve(actor, campaign, record):
            self.svc.approve_arrangement(ALICE, sheet.id, wanted, revision=sheet.rev, record=record,
                                         campaign=campaign, approver=actor)

        for actor, campaign, record in ((ALICE, None, sheet.char_rolls), (ALICE, cid, sheet.char_rolls),
                                        (BOB, cid, self.rolled.char_rolls + " ")):
            with self.assertRaises(CharacterError):
                approve(actor, campaign, record)
        self.assertEqual(self.chars(), ROLLS)
        approve(BOB, cid, sheet.char_rolls)
        with self.assertRaises(StaleScreen):
            approve(BOB, cid, sheet.char_rolls)
        done = self.svc.finalize(ALICE, sheet.id)
        self.assertEqual(done.characteristics, wanted)
        self.assertIn("arr_keeper_note", [m.code for m in decode_msgs(done.creation_notes)])

    def test_approval_ends_when_numbers_change_even_if_restored(self):
        wanted = traded(ROLLS, ("STR", "SIZ"))
        self.svc.approve_arrangement(ALICE, self.inv.id, wanted, revision=self.rolled.rev,
                                     record=self.rolled.char_rolls, campaign=None, approver=ALICE)
        self.svc.set_characteristics(ALICE, self.inv.id, {"APP": 35})
        back = self.svc.set_characteristics(ALICE, self.inv.id, {"APP": 30})
        self.assertNotIn("arr_player_note", back.creation_notes or "")

    def test_roll_is_recorded(self):
        self.assertIsNone(self.inv.char_rolls)
        self.assertEqual(dict(self.rolled.characteristics), ROLLS)             # the dice above, by hand
        self.assertEqual(self.rolled.luck, 45)
        self.assertEqual(json.loads(self.rolled.char_rolls), {"ruleset": "coc7e", "core": None, "rolls": ROLLS})
        self.assertEqual(self.live(self.rolled), ROLLS)

    def test_allowed_arrangement_is_written_and_can_be_changed_again(self):
        after = self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("DEX", "SIZ")))
        self.assertEqual(dict(after.characteristics), dict(ROLLS, DEX=55, SIZ=80))
        self.assertEqual(after.luck, 45)                                       # Luck is not part of it
        self.assertEqual(self.live(after), ROLLS)                              # still judged against the dice
        # from here, STR 45 and SIZ 80 cannot trade back-to-front into a better 3D6 group than was rolled:
        from engine.errors import ValidationError
        with self.assertRaises(ValidationError) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, placed(ROLLS, DEX=55, SIZ=45, STR=80, APP=30))
        self.assertEqual(cm.exception.args[0].code, "arr_refused")
        back = self.svc.arrange_characteristics(ALICE, self.inv.id, ROLLS)
        self.assertEqual(dict(back.characteristics), ROLLS)

    def test_refused_arrangement_changes_nothing(self):
        from engine.errors import ValidationError
        before = self.conn.execute("SELECT * FROM investigators").fetchall()
        with self.assertRaises(ValidationError) as cm:
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("APP", "SIZ")))
        self.assertEqual(cm.exception.args[0].code, "arr_refused")
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM investigators")],
                         [tuple(r) for r in before])


    def test_stored_hit_points_follow_a_lower_maximum(self):
        self.svc.set_resources(ALICE, self.inv.id, hp=11, luck=45)             # max (60+55)//10 = 11
        after = self.svc.arrange_characteristics(ALICE, self.inv.id, traded(ROLLS, ("CON", "APP")))
        self.assertEqual((after.characteristics["CON"], after.hp_current), (30, 8))    # (30+55)//10 = 8


class PulpServiceTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)
        self.pulp = PulpService(self.conn)
        self.inv = self.svc.create(ALICE, "Ada", "pulp")
        self.pulp.set_archetype(ALICE, self.inv.id, "adventurer", "DEX")       # Adventurer: core DEX or APP
        self.rolled = self.svc.roll_characteristics(ALICE, self.inv.id, SeqRandom(DICE_PULP))

    def tearDown(self):
        self.conn.close()

    def test_reporter_swap_keeps_points_but_not_a_typed_copy_of_edu(self):
        from cocbot.characters.check_target import resolve_check_target
        from cocbot.occupations.service import CreationService
        iid = self.inv.id
        dice = DICE_PULP[:12] + [3, 4] + DICE_PULP[14:17] + [6, 6, 3, 3]  # INT 65, EDU 90
        rolled = self.svc.roll_characteristics(ALICE, iid, SeqRandom(dice))
        self.svc.set_skill(ALICE, iid, "Language (Own) (English)", 90)
        creation = CreationService(self.conn)
        creation.set_occupation(ALICE, iid, "pulp_reporter")
        creation.allocate(ALICE, iid, "dodge", interest_points=10)
        self.svc.select(ALICE, iid, GUILD)
        swapped = traded(rolled.characteristics, ("EDU", "INT"), ("DEX", "APP"))
        after = self.svc.arrange_characteristics(ALICE, iid, swapped)
        self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, "English").value, 65)
        self.assertEqual(after.skills["dodge"], 52)  # 85 DEX and the same 10 points
        check = creation.check_for(after)
        self.assertEqual((check.occupation_budget.total, check.interest_budget.total), (260, 180))


    def test_moving_the_core_ends_rearranging(self):
        from engine.errors import InvalidState
        from cocbot.mechanics import arrangement
        self.pulp.set_archetype(ALICE, self.inv.id, "adventurer", "APP")
        moved = self.svc.get(ALICE, self.inv.id)
        self.assertIsNone(arrangement.live_rolls(moved))
        with self.assertRaises(InvalidState):
            self.svc.arrange_characteristics(ALICE, self.inv.id, traded(PULP_ROLLS, ("STR", "CON")))
        rerolled = self.svc.reroll_core(ALICE, self.inv.id, SeqRandom([6, 1, 1, 1]), previous_core="DEX")
        self.assertIsNone(rerolled.char_rolls)                                 # a partial re-roll drops the record


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            self.inv_id = svc.create(ALICE, "Ada", "coc7e").id
            svc.roll_characteristics(ALICE, self.inv_id, SeqRandom(DICE_7E))
        self.loop = asyncio.new_event_loop()

    def tearDown(self):
        self.loop.close()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def ctx(self, lang="en", user=ALICE):
        from apps.discord_bot.posts.panels import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def service(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def chars(self, inv_id=None):
        from cocbot.characters.service import InvestigatorService
        with self.service() as conn:
            return dict(InvestigatorService(conn).get(ALICE, inv_id or self.inv_id).characteristics)

    def panel(self, lang="en", inv_id=None):
        from apps.discord_bot.sheet.editor import render_panel

        async def make():
            return render_panel(self.ctx(lang), inv_id or self.inv_id)
        return self.arun(make())[1]

    def click(self, callback, user=ALICE):
        it = fake_interaction(user)
        self.arun(as_discord(callback, it))
        return visible_reply(it)

    def open(self, lang="en", inv_id=None):
        kind, _, kw = self.click(self.panel(lang, inv_id).arrange_button.callback)
        self.assertEqual(kind, "edit_message")
        return kw

    def pick(self, view, *keys):
        view.pick._values = list(keys)
        return self.click(view.pick.callback)[2]

    def expired(self, button, lang="en"):
        from apps.discord_bot.recovery.screen_recovery import recover
        from engine.discord.controls import bare

        async def press():
            return recover(self.db, fake_interaction(ALICE), bare(button.custom_id).split(":"), lang)
        return self.arun(press())

    def test_approval_basis_on_review_sheet_and_join(self):
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.keeper.roster_views import render_request
        from apps.discord_bot.sheet.sheet_view import creation_notes_field
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService

        async def check():
            iid, note = self.inv_id, "approved by the player outside the rearrange rule"
            with self.service() as conn:
                svc = InvestigatorService(conn)
                draft = svc.get(ALICE, iid)
                svc.approve_arrangement(ALICE, iid, traded(ROLLS, ("STR", "SIZ")), revision=draft.rev,
                                        record=draft.char_rolls, campaign=None, approver=ALICE)
                creation = CreationService(conn)
                creation.set_occupation(ALICE, iid, "accountant")
                creation.set_pick(ALICE, iid, 6, 0, "psychology")
                creation.set_pick(ALICE, iid, 6, 1, "charm")
                creation.allocate(ALICE, iid, "credit_rating", occupation_points=40)
            review, _ = render_step(self.ctx(), iid, "review")
            self.assertIn(note, str(review.to_dict()))
            with self.service() as conn:
                sheet = InvestigatorService(conn).finalize(ALICE, iid, confirm_unspent=True)
                self.assertIn(note, str(creation_notes_field(conn, sheet, "en")))
                campaigns = CampaignService(conn)
                cid = campaigns.create(BOB, "Night", channel_id=10, guild_id=GUILD).id
                campaigns.join(ALICE, cid, iid)
            request, _ = render_request(self.ctx(user=BOB), cid, str(ALICE))
            self.assertIn(note, request.description)
            self.assertIn("STR 55, CON 60, SIZ 45", request.description)

        self.arun(check())

    def test_another_campaign_does_not_inherit_the_keepers_approval(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.sheet.sheet_view import keeper_sheet
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService

        async def check():
            iid = self.inv_id
            with self.service() as conn:
                cs = CampaignService(conn)
                night = cs.create(BOB, "Night", channel_id=10, guild_id=GUILD).id
                lamp = cs.create(333, "Lamp", channel_id=11, guild_id=GUILD).id
                inv = cs.set_creation_campaign(ALICE, iid, night, GUILD)
                svc = InvestigatorService(conn)
                svc.approve_arrangement(ALICE, iid, traded(ROLLS, ("STR", "SIZ")), revision=inv.rev,
                                        record=inv.char_rolls, campaign=night, approver=BOB)
                svc.finalize(ALICE, iid)
                cs.join(ALICE, lamp, iid)
                cs.approve(333, lamp, ALICE)
                sheet = keeper_sheet(conn, 333, lamp, iid, "en")
            detail, _ = render_detail(self.ctx(user=333), lamp, iid)
            self.assertNotIn("approved by the Keeper", str(detail.to_dict()) + str(sheet))

        self.arun(check())

    def test_pulp_edu_on_back_can_be_saved_or_discarded(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.service() as conn:
            svc = InvestigatorService(conn)
            hero = svc.create(ALICE, "Hero", "pulp").id
            PulpService(conn).set_archetype(ALICE, hero, "adventurer", "DEX")
            dice = DICE_PULP[:12] + [3, 4] + DICE_PULP[14:17] + [6, 6, 3, 3]
            svc.roll_characteristics(ALICE, hero, SeqRandom(dice))

        for action in ("discard", "save"):
            preview = self.pick(self.open(inv_id=hero)["view"], "EDU", "INT")
            self.assertIn("Not saved yet", preview["embed"].description)
            ask = self.click(preview["view"].back_button.callback)[2]
            self.assertIn("EDU 65", ask["content"])
            self.assertIn("INT 90", ask["content"])
            self.assertEqual(self.chars(hero)["EDU"], 90)
            if action == "discard":
                result = self.click(ask["view"].discard_button.callback)[2]
                self.assertIn("Nothing was saved", result["content"])
                self.assertEqual(self.chars(hero)["EDU"], 90)
            else:
                result = self.click(ask["view"].save_button.callback)[2]
                self.assertIn("EDU 90 → 65", result["content"])
                self.assertEqual(self.chars(hero)["EDU"], 65)

    def test_one_pick_blocks_even_an_earlier_swap_until_completed_or_cancelled(self):
        swap = self.pick(self.open("both")["view"], "DEX", "SIZ")["view"]
        half = self.pick(swap, "EDU")
        self.assertIn("Pick a second", half["embed"].description)
        view = half["view"]
        self.assertTrue(view.save_button.disabled)
        self.assertIn("Not saved", self.click(view.save_button.callback)[1][0])
        question = self.click(view.back_button.callback)[2]
        self.assertIn("Save before leaving?", question["content"])
        self.assertIn("离开前要保存吗？", question["content"])
        self.assertEqual(question["content"].count("DEX 55"), 1)
        self.assertIn("EDU", question["content"])
        ask = question["view"]
        self.assertTrue(ask.save_button.disabled)
        kept = self.click(ask.keep_button.callback)[2]["view"]
        complete = self.pick(kept, "INT")["view"]
        reset = self.click(complete.reset_button.callback)[2]
        self.assertIn("Nothing was saved", reset["content"])
        again = self.click(reset["view"].undo_button.callback)[2]["view"]
        self.assertEqual(self.chars(), ROLLS)
        cancelled = self.click(self.pick(again, "APP")["view"].cancel_button.callback)[2]["view"]
        self.click(cancelled.save_button.callback)
        self.assertEqual(self.chars(), dict(ROLLS, INT=65, EDU=70, DEX=55, SIZ=80))

    def test_expiry_reopens_only_a_matching_preview_and_never_writes(self):
        pending = self.pick(self.open()["view"], "EDU", "INT")["view"]
        text, restored = self.expired(pending.save_button)
        self.assertIn("saved nothing", text)
        self.assertIn("**EDU** 70", restored["embed"].description)
        half = self.pick(pending, "STR")["view"]
        ask = self.click(half.back_button.callback)[2]["view"]
        self.assertIn("saved nothing", self.expired(half.pick)[0])
        # A restart dispatches the exit prompt through the older sheet routes first.
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from apps.discord_bot.recovery import dead_buttons
        from engine.discord.controls import bare
        from tests.fakes import on_private_button
        it = on_private_button(fake_interaction(ALICE), ask.discard_button)
        it.data["custom_id"] = bare(ask.discard_button.custom_id)
        it.message.created_at = datetime.now(timezone.utc)
        it.channel_id = 900
        it.client = SimpleNamespace(db_path=self.db, started_at=datetime.now(timezone.utc))
        self.arun(dead_buttons.reply(it.client, it))
        self.assertIn("saved nothing", it.followup.calls[0][0][0])
        self.assertEqual(self.chars(), ROLLS)
        other = self.pick(self.open()["view"], "STR", "CON")["view"]
        self.click(other.save_button.callback)
        text, current = self.expired(pending.save_button)
        self.assertIn("saved nothing", text)
        self.assertTrue(current["view"].save_button.disabled)
        stale = self.click(pending.save_button.callback)[2]
        self.assertIn("EDU 70", stale["content"])
        retry = self.click(stale["view"].review_button.callback)[2]
        self.assertIn("STR 60", retry["content"])
        self.assertIn("**EDU** 70", retry["embed"].description)
        self.assertEqual(self.chars(), dict(ROLLS, STR=60, CON=45))

    def test_expired_undo_shows_saved_trade_instead_of_a_saveable_reset(self):
        trade = self.pick(self.open()["view"], "STR", "CON")["view"]
        self.click(trade.save_button.callback)
        preview = self.pick(self.open()["view"], "INT", "EDU")["view"]
        reset = self.click(preview.reset_button.callback)[2]["view"]
        self.assertEqual(self.click(reset.undo_button.callback)[2]["view"].pending, preview.pending)
        text, reply = self.expired(reset.undo_button)
        self.assertIn("saved nothing", text)
        self.assertEqual(type(reply["view"]).__name__, "EditorView")
        self.assertIn("**STR** 60", reply["embed"].fields[0].value)
        self.assertEqual(self.chars(), dict(ROLLS, STR=60, CON=45))
        self.assertEqual(self.expired(reset.save_button)[1]["view"].pending, ROLLS)

    def test_stale_reset_reports_the_trade_before_reset(self):
        from cocbot.characters.service import InvestigatorService
        old = self.pick(self.open()["view"], "INT", "EDU")["view"]
        with self.service() as conn:
            InvestigatorService(conn).roll_characteristics(ALICE, self.inv_id, SeqRandom([1] * len(DICE_7E)))
        text = self.click(old.reset_button.callback)[2]["content"]
        self.assertIn("INT 65", text)
        self.assertIn("EDU 70", text)
        self.assertEqual(self.chars()["EDU"], 40)

    def test_private_preview_answers_before_lookup(self):
        from engine.discord import announcer
        from tests.fakes import on_private_button

        preview = self.pick(self.open()["view"], "STR", "CON")["view"]
        def question():
            trade = self.pick(self.open()["view"], "STR", "CON")["view"]
            return self.click(trade.back_button.callback)[2]["view"]

        keep, discard, save = question(), question(), question()
        refused = self.pick(preview, "APP", "EDU")["view"]
        resolve = announcer.channel_scope

        async def lookup(it):
            # Observe the press inside a possible network wait, before it can return.
            self.assertTrue(it.response.is_done(), "channel lookup preceded the acknowledgement")
            return await resolve(it)

        with patch.object(announcer, "channel_scope", lookup):
            saved = None
            for button, expected in (
                (self.panel().arrange_button, None),
                (preview.back_button, "Save before leaving?"),
                (keep.keep_button, None),
                (refused.revert_button, None),
                (refused.approval_button, None),
                (discard.discard_button, "Changes discarded"),
                (save.save_button, "STR 45 → 60"),
                (save.save_button, "CON 60 → 45"),
            ):
                with self.subTest(button=button.label, expected=expected):
                    it = on_private_button(fake_interaction(ALICE), button)
                    self.assertTrue(self.arun(button.view.interaction_check(it)))
                    self.arun(button.callback(it))
                    result, = it.edited
                    if expected:
                        self.assertIn(expected, result["content"])
                    if button is keep.keep_button:
                        self.assertEqual(result["view"].pending, preview.pending)
                    if button is discard.discard_button:
                        self.assertEqual(self.chars(), ROLLS)
                    if button is save.save_button:
                        self.assertEqual(self.chars(), dict(ROLLS, STR=60, CON=45))
                        receipt = result["content"], result["view"].rev
                        if saved is not None:
                            self.assertEqual(receipt, saved)
                        saved = receipt

    def test_opposite_press_while_the_winning_edit_is_in_flight(self):
        from tests.fakes import on_private_button

        async def overlap(first, second):
            a, b = (on_private_button(fake_interaction(ALICE), button) for button in (first, second))
            editing, finish = asyncio.Event(), asyncio.Event()
            edit = a.edit_original_response

            async def hold(**fields):
                editing.set()
                await finish.wait()
                return await edit(**fields)

            a.edit_original_response = hold
            task = asyncio.create_task(first.callback(a))
            try:
                await asyncio.wait_for(editing.wait(), 2)
                await second.callback(b)
            finally:
                finish.set()
                await task
            _, args, fields = visible_reply(b)
            return a.edited[0]["content"], args[0] if args else fields["content"]

        for saving in (True, False):
            with self.subTest(saving=saving):
                before = self.chars()
                trade = self.pick(self.open()["view"], "STR", "CON")["view"]
                ask = self.click(trade.back_button.callback)[2]["view"]
                buttons = ask.save_button, ask.discard_button
                first, second = self.arun(overlap(*(buttons if saving else buttons[::-1])))
                if saving:
                    self.assertIn("STR 45 → 60", first)
                    self.assertEqual(second, first)
                    self.assertEqual(self.chars()["STR"], 60)
                else:
                    self.assertIn("already discarded", second)
                    self.assertEqual(self.chars(), before)

    def test_second_save_of_same_trade_reports_no_change(self):
        def leave():
            trade = self.pick(self.open()["view"], "INT", "EDU")["view"]
            return self.click(trade.back_button.callback)[2]["view"]

        a, b = leave(), leave()
        self.click(a.save_button.callback)
        rev = self.open()["view"].rev
        text = self.click(b.save_button.callback)[2]["content"]
        self.assertIn("already", text)
        self.assertIn("changed nothing", text)
        self.assertNotIn("unsaved", text)
        self.assertNotIn("again", text)
        self.assertEqual(self.open()["view"].rev, rev)
        self.assertEqual(self.chars(), dict(ROLLS, INT=65, EDU=70))

    def test_cancel_and_undo_stay_visible_and_undo_restores_a_saved_trade(self):
        start = self.open()["view"]
        self.assertTrue(start.cancel_button.disabled)
        self.assertTrue(start.undo_button.disabled)
        first = self.pick(start, "EDU")["view"]
        self.assertFalse(first.cancel_button.disabled)
        self.assertTrue(first.undo_button.disabled)
        trade = self.pick(first, "INT")["view"]
        self.click(trade.save_button.callback)
        reset = self.click(self.open()["view"].reset_button.callback)[2]["view"]
        self.assertTrue(reset.cancel_button.disabled)
        self.assertFalse(reset.undo_button.disabled)
        restored = self.click(reset.undo_button.callback)[2]["view"]
        self.assertEqual(restored.pending, dict(ROLLS, INT=65, EDU=70))
        self.assertTrue(restored.undo_button.disabled)

    def test_new_roll_cannot_silently_replace_a_preview_on_the_next_pick(self):
        from cocbot.characters.service import InvestigatorService
        old = self.pick(self.open()["view"], "EDU", "INT")["view"]
        with self.service() as conn:
            InvestigatorService(conn).roll_characteristics(ALICE, self.inv_id, SeqRandom([1] * len(DICE_7E)))
        reply = self.pick(old, "APP", "DEX")
        self.assertIn("Nothing was saved", reply["content"])
        self.assertIn("EDU 70", reply["content"])
        self.assertEqual(self.chars()["EDU"], 40)

    def test_button_is_offered_only_when_there_are_rolls_to_rearrange(self):
        from cocbot.characters.service import InvestigatorService
        panel = self.panel()
        self.assertIn(panel.arrange_button, panel.children)
        self.assertEqual(panel.arrange_button.label, "Rearrange")                # short for a phone
        check_view_limits(self, panel)
        with self.service() as conn:
            svc = InvestigatorService(conn)
            typed = svc.create(ALICE, "Bea", "coc7e")
            svc.set_characteristics(ALICE, typed.id, dict(ROLLS, LUCK=45))
            empty = svc.create(ALICE, "Cy", "coc7e")
        for inv_id in (typed.id, empty.id):
            panel = self.panel(inv_id=inv_id)
            self.assertFalse(hasattr(panel, "arrange_button"))
        with self.service() as conn:
            InvestigatorService(conn).finalize(ALICE, self.inv_id)
        panel = self.panel()
        self.assertFalse(hasattr(panel, "arrange_button"))                 # finished: the Keeper's call


    def test_screen_shows_the_dice_and_saves_nothing_until_save(self):
        from apps.discord_bot.creation.arrange_views import ArrangeView
        kw = self.open()
        view, text = kw["view"], kw["embed"].description
        self.assertIsInstance(view, ArrangeView)
        self.assertIn("**DEX** 80 · 3D6×5", text)
        self.assertIn("**SIZ** 55 · (2D6+6)×5", text)
        self.assertIn("3D6×5, (2D6+6)×5", text)                                # the dice, weakest first
        self.assertIn("as they were rolled", text)
        self.assertNotIn("Luck** ", text)
        self.assertEqual([o.label for o in view.pick.options][:3], ["STR — 45", "CON — 60", "SIZ — 55"])
        self.assertEqual((view.pick.min_values, view.pick.max_values), (1, 2))
        self.assertTrue(view.save_button.disabled)
        self.assertTrue(view.reset_button.disabled)
        check_view_limits(self, view)
        check_embed_limits(self, kw["embed"])
        # trade DEX (3D6, 80) and SIZ (2D6+6, 55): allowed, shown, not saved
        kw = self.pick(view, "DEX", "SIZ")
        view, text = kw["view"], kw["embed"].description
        self.assertIn("**DEX** 55 · 3D6×5 (rolled 80)", text)
        self.assertIn("**SIZ** 80 · (2D6+6)×5 (rolled 55)", text)
        self.assertIn("✅ Allowed", text)
        self.assertFalse(view.save_button.disabled)
        self.assertFalse(view.reset_button.disabled)
        self.assertEqual(view.pick.options[3].description, "3D6×5 · rolled 80")
        self.assertEqual(self.chars(), ROLLS)
        save = fake_interaction(ALICE)
        self.arun(view.save_button.callback(save))
        self.assertEqual(save.response.calls[0][0], "defer")
        kw = save.edited[-1]
        self.assertEqual(self.chars(), dict(ROLLS, DEX=55, SIZ=80))
        self.assertEqual(kw["content"], "🔀 Characteristics rearranged: SIZ 55 → 80, DEX 80 → 55.")
        self.assertIn(kw["view"].arrange_button, kw["view"].children)          # back on the sheet, still offered
        # reopened: the saved arrangement, with the dice still shown
        kw = self.open()
        self.assertIn("on the sheet now", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        kw = self.click(kw["view"].reset_button.callback)[2]
        self.assertIn("✅ Allowed", kw["embed"].description)
        self.click(kw["view"].save_button.callback)
        self.assertEqual(self.chars(), ROLLS)

    def test_refused_arrangement_says_why_and_cannot_be_saved(self):
        kw = self.pick(self.open()["view"], "APP", "SIZ")                      # 55 in place of 30
        view, text = kw["view"], kw["embed"].description
        self.assertIn("❌ Not allowed: STR, CON, DEX, APP, POW are rolled on 3D6×5 and rolled 80, 60, 50, 45, 30; "
                      "here they would hold 80, 60, 55, 50, 45. Lined up highest first, one of these is above "
                      "the roll beside it.", text)
        self.assertTrue(view.save_button.disabled)
        # a press that reaches the callback anyway is refused by the service and writes nothing
        leave = self.click(view.back_button.callback)[2]
        self.assertTrue(leave["view"].save_button.disabled)
        self.assertIn("Not allowed", leave["embed"].description)
        it = fake_interaction(ALICE)
        self.arun(leave["view"].save_button.callback(it))
        kind, args, kw2 = visible_reply(it)
        self.assertEqual(kind, "send_message")
        self.assertIn("not allowed", args[0])
        self.assertTrue(kw2["ephemeral"])
        self.assertEqual(self.chars(), ROLLS)
        # trading back makes it the dice again
        kw = self.pick(view, "SIZ", "APP")
        self.assertIn("as they were rolled", kw["embed"].description)


    def test_old_screen_after_the_sheet_changed(self):
        from cocbot.characters.service import InvestigatorService
        view = self.pick(self.open()["view"], "DEX", "SIZ")["view"]
        with self.service() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, self.inv_id, {"STR": 90})
        it = fake_interaction(ALICE)
        self.arun(as_discord(view.save_button.callback, it))
        # the revision is compared first; the screen is out of date, nothing is saved, and the
        # current screen is drawn (the sheet: the rolls are no longer on it, so there is nothing to rearrange)
        kind, _, kw = visible_reply(it)
        self.assertEqual(kind, "edit_message")
        self.assertIn("out of date", kw["content"])
        self.assertIn("Nothing was saved", kw["content"])
        self.assertIn("DEX 55", kw["content"])
        self.assertEqual(type(kw["view"]).__name__, "EditorView")
        self.assertEqual(self.chars(), dict(ROLLS, STR=90))
        it = fake_interaction(ALICE)
        self.arun(view.reset_button.callback(it))
        self.assertEqual(it.response.calls[0][0], "send_message")
        self.assertIn("nothing to rearrange", it.response.calls[0][1][0])
        self.assertIn("DEX 55", it.response.calls[0][1][0])

    def test_pulp_screen_names_the_core_and_explains_a_core_refusal(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.service() as conn:
            svc = InvestigatorService(conn)
            hero = svc.create(ALICE, "Hero", "pulp").id
            PulpService(conn).set_archetype(ALICE, hero, "adventurer", "DEX")
            svc.roll_characteristics(ALICE, hero, SeqRandom(DICE_PULP))
        kw = self.open(inv_id=hero)
        text = kw["embed"].description
        self.assertIn("**DEX** 75 · (1D6+13)×5 (core)", text)
        self.assertIn("3D6×5, (2D6+6)×5, (1D6+13)×5 (core)", text)
        kw = self.pick(kw["view"], "DEX", "INT")                               # the core's 75 for INT's 70
        self.assertIn("❌ Not allowed: DEX, the core characteristic, rolled 75 and would hold 70.",
                      kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        ask = self.click(kw["view"].back_button.callback)[2]["view"]
        self.assertTrue(ask.save_button.disabled)
        kw = self.click(ask.keep_button.callback)[2]
        kw = self.pick(kw["view"], "DEX", "INT")
        kw = self.pick(kw["view"], "DEX", "APP")                               # APP's 85 becomes the core
        self.assertIn("✅ Allowed", kw["embed"].description)
        self.click(kw["view"].save_button.callback)
        self.assertEqual((self.chars(hero)["DEX"], self.chars(hero)["APP"]), (85, 75))


if __name__ == "__main__":
    unittest.main()
