"""Sweep K: a Keeper's change to a participant's sheet, self-help in the development phase, the sheet PDF's Sanity
numbers and ticks, and ending a campaign. A real temporary database."""
import random
import unittest

from tests.helpers import SeqRandom, fresh_db

ALICE, BOB, KEEPER, GUILD, TABLE = 111111111111111111, 222222222222222222, 300000000000000001, 900000000000000001, \
    700000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class SweepKTests(unittest.TestCase):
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
        from cocbot.characters.service import CharacterError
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
        self.assertEqual([(e.kind, e.actor_user_id, e.reason) for e in line[:2]],
                         [("sw_k_keeper_char", str(KEEPER), None),
                          ("sw_k_keeper_skill", str(KEEPER), "the Necronomicon")])
        self.assertFalse(any(e.revertible for e in line[:2]))

    def test_self_help_once_a_phase_with_the_rulesets_die_and_the_key_connection(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.sanity_used import development_phase
        from cocbot.campaigns.self_help import self_help
        from cocbot.characters.service import CharacterError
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
        dice.set_rng(SeqRandom([9, 9]))                             # 99: failure, 1 lost
        res = self_help(self.conn, ALICE, self.camp, self.ada, False)
        self.assertEqual((res.success, res.die, res.san_before, res.san_after), (False, 10, 41, 40))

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

    def test_ending_a_campaign_releases_its_investigators_and_its_channels(self):
        from cocbot.campaigns.lifecycle import end
        from cocbot.characters.service import CharacterError
        with self.assertRaises(CharacterError):
            end(self.conn, ALICE, self.camp)                        # the primary Keeper only
        _, names, channels = end(self.conn, KEEPER, self.camp)
        self.assertEqual((names, channels), (["Ada"], [str(TABLE)]))
        other = self.camps.create(BOB, "Next", channel_id=TABLE, guild_id=GUILD).id     # the channel is free
        self.camps.invite(BOB, other, ALICE)
        self.camps.join(ALICE, other, self.ada)                     # one campaign at a time: the ended one is not
        with self.assertRaises(CharacterError):
            end(self.conn, KEEPER, self.camp)


if __name__ == "__main__":
    unittest.main()
