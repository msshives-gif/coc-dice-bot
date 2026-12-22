"""A Keeper's change to a participant's sheet, self-help in the development phase, the sheet PDF's Sanity
numbers and ticks, and ending a campaign. A real temporary database."""
import random
import unittest

from tests.helpers import SeqRandom, fresh_db

ALICE, BOB, KEEPER, GUILD, TABLE = 111111111111111111, 222222222222222222, 300000000000000001, 900000000000000001, \
    700000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class KeeperSheetChangesTests(unittest.TestCase):
    def setUp(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        self.conn = fresh_db()
        svc = InvestigatorService(self.conn)
        ada = svc.create(ALICE, "Ada", ruleset="coc7e")
        svc.set_characteristics(ALICE, ada.id, FULL)
        self.ada = svc.finalize(ALICE, ada.id).id
        self.camps = CampaignService(self.conn)
        self.camp = self.camps.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD).id
        self.camps.invite(KEEPER, self.camp, ALICE)
        self.camps.join(ALICE, self.camp, self.ada)

    def tearDown(self):
        from cocbot.mechanics import dice
        dice.set_rng(random.Random())
        self.conn.close()

    def inv(self):
        from cocbot.db import repo_investigators as repo
        return repo.get(self.conn, self.ada)

    def test_keeper_change_follows_the_players_writers_and_refuses_outside_the_range(self):
        from cocbot.campaigns.keeper_sheet import keeper_change
        from cocbot.errors import CharacterError
        res = keeper_change(self.conn, KEEPER, self.camp, self.ada, "Cthulhu Mythos", "+60", "the Necronomicon")
        self.assertEqual((res.old, res.new), (0, 60))
        self.assertIn(("san_max", 99, 39), res.follows)
        self.assertIn(("san", 45, 39), res.follows)              # current Sanity above the new maximum goes with it
        self.assertEqual((self.inv().san, self.inv().derived().san_max), (39, 39))
        keeper_change(self.conn, KEEPER, self.camp, self.ada, "CON", "-25")
        self.assertEqual(self.inv().derived().hp_max, 9)           # (30 + 65) / 10, as the player's edit gives it
        for what, value in (("Cthulhu Mythos", "+40"), ("Occult", "250"), ("Luck", "+5")):
            with self.assertRaises(CharacterError):
                keeper_change(self.conn, KEEPER, self.camp, self.ada, what, value)
        with self.assertRaises(CharacterError):                     # a player is not a Keeper
            keeper_change(self.conn, ALICE, self.camp, self.ada, "Occult", "+5")
        line = self.camps.history(KEEPER, self.camp, self.ada, limit=5)
        keeper = [e for e in line if e.kind in ("keeper_characteristic", "keeper_skill")]
        self.assertEqual([(e.kind, e.actor_user_id, e.reason) for e in keeper],
                         [("keeper_characteristic", str(KEEPER), None),
                          ("keeper_skill", str(KEEPER), "the Necronomicon")])
        self.assertFalse(any(e.revertible for e in keeper))
        # what the change lowered is a line of its own, revertible; SAN's counts toward no day
        self.assertEqual([(e.kind, e.field, e.old_value, e.new_value, e.revertible) for e in line
                          if e.field in ("hp", "san")],
                         [("resource", "hp", "12", "9", True), ("san_outside_day", "san", "45", "39", True)])

    def test_upgrade_does_not_reopen_self_help(self):
        from cocbot.campaigns.self_help import self_help
        from cocbot.errors import InvalidState
        from tests.test_event_kinds import upgrade_event
        for result in ("self_help_succeeded", "self_help_failed", "self_help_skipped"):
            self.camps._log(self.camp, KEEPER, "development_phase")
            upgrade_event(self.conn, self.camp, self.ada, result)
            with self.assertRaisesRegex(InvalidState, "already had self-help"):
                self_help(self.conn, ALICE, self.camp, self.ada, False)

    def test_self_help_once_a_phase_with_the_rulesets_die_and_the_key_connection(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.sanity_used import development_phase
        from cocbot.campaigns.self_help import self_help
        from cocbot.errors import CharacterError
        from cocbot.mechanics import dice
        from cocbot.campaigns.sanity_day import assess
        loss = keeper_adjust(self.conn, KEEPER, self.camp, self.ada, {"san": "-10"})     # 10 of 45: indefinitely
        assess(self.conn, KEEPER, self.camp, self.ada, loss.san_event, "en")             # insane, as the post finds
        self.assertTrue(any(c.bot_key == "indefinite" for c in self.camps.conditions(self.camp, self.ada)))
        with self.assertRaises(CharacterError):                     # no phase opened yet
            self_help(self.conn, ALICE, self.camp, self.ada, True)
        development_phase(self.conn, KEEPER, self.camp, [self.ada])
        dice.set_rng(SeqRandom([5, 9, 2, 6]))                       # units 5, tens 9 and 2: the bonus die keeps 25
        res = self_help(self.conn, ALICE, self.camp, self.ada, True)
        self.assertEqual((res.roll, res.success, res.die, res.gained, res.san_after), (25, True, 6, 6, 41))
        self.assertTrue(res.insanity_ended)
        self.assertFalse(any(c.bot_key == "indefinite" for c in self.camps.conditions(self.camp, self.ada)))
        with self.assertRaises(CharacterError):                     # once a phase
            self_help(self.conn, KEEPER, self.camp, self.ada, False)
        self.camps.set_rules(KEEPER, self.camp, ruleset="pulp", allow_other_ruleset=True)
        from cocbot.campaigns.sanity_used import DEVELOPMENT_PHASE
        self.camps._log(self.camp, KEEPER, DEVELOPMENT_PHASE)       # the next phase (development_phase waits 12 hours)
        self.conn.commit()
        from cocbot.campaigns.sanity_day import day_state
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.characters.sheet_values import load
        rest = SheetRestService(self.conn)                          # a key connection marked
        rest.set_backstory(ALICE, self.ada, {"people": "My best friend"})
        rest.set_key_connection(ALICE, self.ada, "people")
        lost = day_state(self.conn, self.camp, self.ada).lost
        dice.set_rng(SeqRandom([9, 9, 9]))                          # 99: failure, 1 lost
        res = self_help(self.conn, ALICE, self.camp, self.ada, True)
        self.assertEqual((res.success, res.die, res.san_before, res.san_after), (False, 10, 41, 40))
        self.assertEqual((res.key_box, res.key_cleared, load(self.conn, self.ada).key_connection),
                         ("people", True, None))                    # the failure clears the mark
        self.assertEqual(day_state(self.conn, self.camp, self.ada).lost, lost)      # downtime, no day counts it

    def test_the_pdf_keeps_starting_sanity_prints_base_ticks_and_the_bots_insanity_number(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.characters.service import InvestigatorService
        from cocbot.export.sheet_pdf import sheet_values
        from cocbot.rolls.improvement import set_tick
        InvestigatorService(self.conn).set_characteristics(ALICE, self.ada, {"POW": 85})
        set_tick(self.conn, ALICE, self.ada, "Anthropology", True)           # at its base value
        keeper_adjust(self.conn, KEEPER, self.camp, self.ada, {"san": "-6"})  # the day began at 45
        v = sheet_values(self.conn, self.inv(), ["anthropology"])
        self.assertEqual(v.text["attribute_sanity_starting"], "45")          # not 85: kept at Finish
        self.assertEqual(v.text["attribute_sanity_insane"], "9")             # a fifth of 45, rounded up
        self.assertIn("anthropology", v.slots)
        self.assertIn(f"skill_{v.slots['anthropology']}_check", v.checks)
        # a draft made for a low-pulp campaign: the PDF holds the hit points its sheet shows
        from cocbot.pulp.service import PulpService
        svc = InvestigatorService(self.conn)
        self.camps.set_rules(KEEPER, self.camp, ruleset="pulp", pulp_low_hp=True, allow_other_ruleset=True)
        dee = svc.create(ALICE, "Dee", ruleset="pulp")
        PulpService(self.conn).set_archetype(ALICE, dee.id, "beefcake")
        svc.set_characteristics(ALICE, dee.id, FULL)
        self.camps.set_creation_campaign(ALICE, dee.id, self.camp)
        v = sheet_values(self.conn, svc.get(ALICE, dee.id))
        self.assertEqual((v.text["attribute_hit_point_max"], v.text["attribute_hit_point_current"]), ("12", "12"))

    def test_ending_a_campaign_releases_its_investigators_and_its_channels(self):
        from cocbot.campaigns.lifecycle import end
        from cocbot.errors import CharacterError
        with self.assertRaises(CharacterError):
            end(self.conn, ALICE, self.camp)                        # the primary Keeper only
        _, names, channels = end(self.conn, KEEPER, self.camp)
        self.assertEqual((names, channels), (["Ada"], [str(TABLE)]))
        other = self.camps.create(BOB, "Next", channel_id=TABLE, guild_id=GUILD).id     # the channel is free
        self.camps.invite(BOB, other, ALICE)
        self.camps.join(ALICE, other, self.ada)                     # one campaign at a time: the ended one is not
        with self.assertRaises(CharacterError):
            end(self.conn, KEEPER, self.camp)
        # the ended campaign is closed; its old Keeper reaches no hero and writes nowhere
        from cocbot.campaigns.keeper_sheet import keeper_change
        lines = self.conn.execute("SELECT COUNT(*) FROM campaign_events").fetchone()[0]
        for write in (lambda: keeper_change(self.conn, KEEPER, self.camp, self.ada, "Cthulhu Mythos", "+20"),
                      lambda: self.camps._log(self.camp, KEEPER, "sanity_bout"),          # an old button's writer
                      lambda: self.camps.link_channel(KEEPER, self.camp, TABLE + 1, GUILD)):
            with self.assertRaises(CharacterError) as caught:
                write()
            self.assertIn("has ended", str(caught.exception.args[0]))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM campaign_events").fetchone()[0], lines)
        self.assertEqual(self.conn.execute("SELECT status FROM campaign_investigators WHERE campaign_id=?",
                                           (self.camp,)).fetchone()[0], "left")
        self.assertTrue(self.camps.history(KEEPER, self.camp))     # its history stays readable

    def test_a_revert_above_0_takes_the_permanent_mark_its_line_set(self):
        from cocbot.campaigns.keeper_sheet import keeper_change
        from cocbot.campaigns.sanity_day import INSANITY

        def marks():
            return (len([c for c in self.camps.conditions(self.camp, self.ada) if c.bot_key == "permanent"]),
                    self.conn.execute("SELECT COUNT(*) FROM campaign_events WHERE kind=? AND field='permanent'",
                                      (INSANITY,)).fetchone()[0])
        self.conn.execute("UPDATE investigators SET san_current=1 WHERE investigator_id=?", (self.ada,))
        self.conn.commit()
        keeper_change(self.conn, KEEPER, self.camp, self.ada, "Cthulhu Mythos", "99")      # maximum 0: SAN 1 -> 0
        line = self.conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE field='san'").fetchone()[0]
        self.assertEqual(marks(), (1, 1))
        keeper_change(self.conn, KEEPER, self.camp, self.ada, "Cthulhu Mythos", "0")      # the maximum corrected
        self.camps.revert(KEEPER, self.camp, line)          # SAN back to 1: the mark that line set goes
        self.assertEqual((self.inv().san, marks()), (1, (0, 1)))
        self.assertEqual([w.key for w in self.camps.last_withdrawn.withdrawn], ["permanent"])

    def test_cs_p_the_players_own_edit_is_followed_as_the_keepers_change(self):
        """The player's writers lowered Sanity to 0 with no line and no permanent
        insanity, left a trained Dodge below its base, and CON 0 left the hero alive."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.states import DEAD, held
        svc = InvestigatorService(self.conn)
        svc.set_skill(ALICE, self.ada, "Cthulhu Mythos", 99)               # maximum 0: SAN 45 -> 0
        self.assertEqual((svc.sheet_follow.lowered[0][:3], svc.sheet_follow.permanent), (("san", 45, 0), True))
        self.assertTrue(any(c.bot_key == "permanent" for c in self.camps.conditions(self.camp, self.ada)))
        svc.set_skill(ALICE, self.ada, "Dodge", 39)
        svc.set_characteristics(ALICE, self.ada, {"DEX": 90, "CON": 0})
        self.assertEqual((self.inv().skills["dodge"], svc.sheet_follow.raised), (45, (("dodge", 39, 45),)))
        self.assertTrue(svc.sheet_follow.dead_set and DEAD in held(self.conn, self.camp, self.ada))
        lines = [(e.kind, e.field) for e in self.camps.history(KEEPER, self.camp, self.ada, limit=20)]
        self.assertIn(("san_outside_day", "san"), lines)
        self.assertIn(("resource", "hp"), lines)                       # CON 0: maximum HP lower, a line of its own

    def test_cs_p_an_old_self_help_button_refuses_another_key_connection(self):
        """The button named one box and spent time with (and on failure removed) another."""
        from cocbot.campaigns.sanity_used import development_phase
        from cocbot.campaigns.self_help import self_help
        from cocbot.errors import CharacterError
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.characters.sheet_values import load
        rest = SheetRestService(self.conn)
        rest.set_backstory(ALICE, self.ada, {"people": "Anna", "locations": "Arkham"})
        rest.set_key_connection(ALICE, self.ada, "locations")
        development_phase(self.conn, KEEPER, self.camp, [self.ada])
        with self.assertRaises(CharacterError):
            self_help(self.conn, ALICE, self.camp, self.ada, True, offered_box="people")
        self.assertEqual(load(self.conn, self.ada).key_connection, "locations")
        rest.set_backstory(ALICE, self.ada, {"locations": "Dunwich"})       # new text in the same box
        with self.assertRaises(CharacterError):
            self_help(self.conn, ALICE, self.camp, self.ada, True, offered_box="locations", offered_text="Arkham")
        self.assertEqual(load(self.conn, self.ada).key_connection, "locations")
        rest.set_backstory(ALICE, self.ada, {"locations": ""})              # emptying the box clears the mark
        rest.set_backstory(ALICE, self.ada, {"locations": "Kingsport"})
        self.assertIsNone(load(self.conn, self.ada).key_connection)


if __name__ == "__main__":
    unittest.main()
