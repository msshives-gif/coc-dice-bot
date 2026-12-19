"""Batch 14, lane M: wound and insanity marks travel with the investigator (docs/PULP.md "Marks that travel")."""
import unittest

from cocbot.campaigns import carried, sanity_day
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from tests.helpers import fresh_db, store_rules

KEEPER, KEEPER2, ALICE = "100", "300", "1001"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}   # HP 12


class MarksTravelTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        inv = InvestigatorService(self.conn)
        ada = inv.create(ALICE, "Ada")
        inv.set_characteristics(ALICE, ada.id, FULL)
        self.ada = inv.finalize(ALICE, ada.id).id
        self.svc = CampaignService(self.conn)
        self.std = self.svc.create(KEEPER, "Masks", channel_id=1, guild_id=9).id
        self.pulp = self.svc.create(KEEPER2, "Pulp", channel_id=2, guild_id=9).id
        store_rules(self.conn, self.pulp, KEEPER2, ruleset="pulp", allow_other_ruleset=True)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def seat(self, keeper, cid):
        self.svc.invite(keeper, cid, ALICE)
        self.assertEqual(self.svc.join(ALICE, cid, self.ada), "active")

    def marks(self, cid):
        return sorted(c.shown("en") for c in self.svc.conditions(cid, self.ada))

    def test_marks_leave_arrive_through_the_writers_and_never_double(self):
        self.seat(KEEPER, self.std)
        self.svc.adjust(KEEPER, self.std, self.ada, {"hp": 5}, confirmed=True)          # a hit of 7 of 12: Major Wound
        self.svc.add_condition(KEEPER, self.std, self.ada, "Fear of birds")
        with self.svc._tx():
            ev = self.svc._log(self.std, KEEPER, "game_day", new="1")
            sanity_day._set(self.svc, KEEPER, self.std, self.ada, "indefinite", "Indefinitely insane", ev, True)
        self.svc.leave(ALICE, self.std)
        self.assertEqual(self.marks(self.std), [])
        self.assertEqual(len(carried.held(self.conn, self.ada)), 3)
        self.seat(KEEPER2, self.pulp)           # Pulp has no Major Wound: named, not set
        self.assertEqual(self.marks(self.pulp), ["Fear of birds", "Indefinitely insane"])
        note = str(next(n for n in self.svc.join_warnings(self.pulp, self.svc.investigators.get(ALICE, self.ada))
                        if n.code == "b14m_join_note"))
        self.assertIn("Major Wound", note.split("no such mark")[1])
        self.assertEqual(carried.held(self.conn, self.ada), [])
        # the insanity came through the day's writer: a later loss sees it held (an INSANITY line ties it to the join)
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND "
                                               "field='indefinite'", (self.pulp, sanity_day.INSANITY)).fetchone())
        self.svc.leave(ALICE, self.pulp)
        self.seat(KEEPER2, self.pulp)           # rejoining the same campaign: once, not twice
        self.assertEqual(self.marks(self.pulp), ["Fear of birds", "Indefinitely insane"])

    def test_pulp_dying_arrives_in_7e_with_a_major_wound_and_dead_stays(self):
        self.seat(KEEPER2, self.pulp)
        self.svc.adjust(KEEPER2, self.pulp, self.ada, {"hp": 6}, confirmed=True)
        self.svc.adjust(KEEPER2, self.pulp, self.ada, {"hp": 0}, confirmed=True)       # a hit of half to 0: Dying
        self.svc.leave(ALICE, self.pulp)
        self.seat(KEEPER, self.std)
        self.assertEqual(self.marks(self.std), ["Dying", "Major Wound", "Unconscious"])
        self.svc.adjust(KEEPER, self.std, self.ada, {"hp": 12}, confirmed=True)        # the 7e writer clears them
        self.assertEqual(self.marks(self.std), [])
        with self.svc._tx():
            from cocbot.pulp import states_std
            states_std.con_zero_dead(self.svc, self.std, self.ada, KEEPER)             # Dead
        from cocbot.campaigns import lifecycle
        lifecycle.end(self.conn, KEEPER, self.std)
        self.seat(KEEPER2, self.pulp)
        self.assertIn("Dead", self.marks(self.pulp))
        self.assertTrue(self.svc.last_arrival.dead)


if __name__ == "__main__":
    unittest.main()
