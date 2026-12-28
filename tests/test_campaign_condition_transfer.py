"""Wound and insanity marks travel with the investigator (docs/PULP.md "Marks that travel")."""
import unittest

from cocbot.event_kinds import SANITY_INSANITY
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
        with self.svc.transaction():
            ev = self.svc.log_event(self.std, KEEPER, "game_day", new="1")
            sanity_day._set(self.svc, KEEPER, self.std, self.ada, "indefinite", "Indefinitely insane", ev, True)
        self.svc.leave(ALICE, self.std)
        self.assertEqual(self.marks(self.std), [])
        self.assertEqual(len(carried.held(self.conn, self.ada)), 3)
        self.seat(KEEPER2, self.pulp)           # Pulp has no Major Wound: named, not set
        self.assertEqual(self.marks(self.pulp), ["Fear of birds", "Indefinitely insane"])
        note = str(next(n for n in self.svc.join_warnings(self.pulp, self.svc.investigators.get(ALICE, self.ada))
                        if n.code == "b14m_join_note"))
        self.assertIn("Major Wound", note.split("no such mark")[1])
        # a mark the ruleset does not use stays carried, for the next campaign that uses it
        self.assertEqual([m.state_key for m in carried.held(self.conn, self.ada)], ["major_wound"])
        # the insanity came through the day's writer: a later loss sees it held (an INSANITY line ties it to the join)
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND "
                                               "field='indefinite'", (self.pulp, SANITY_INSANITY)).fetchone())
        self.svc.leave(ALICE, self.pulp)
        self.seat(KEEPER2, self.pulp)           # rejoining the same campaign: once, not twice
        self.assertEqual(self.marks(self.pulp), ["Fear of birds", "Indefinitely insane"])
        self.svc.leave(ALICE, self.pulp)
        self.seat(KEEPER, self.std)             # back in 7e: the Major Wound carried through Pulp is set
        self.assertEqual(self.marks(self.std), ["Fear of birds", "Indefinitely insane", "Major Wound"])
        self.assertEqual(carried.held(self.conn, self.ada), [])

    def test_a_carried_mark_arrives_as_it_was(self):
        """The join does not reconcile an arrived mark away, a Major Wound whose CON roll was
        made owes none, and an arrived insanity is not one of today's (a revert keeps it; once lifted, today's
        threshold sets a new one)."""
        from cocbot.pulp import judged as J
        from cocbot.pulp.states_std import major_con_owed
        self.seat(KEEPER, self.std)
        self.svc.adjust(KEEPER, self.std, self.ada, {"hp": 6}, confirmed=True)          # a hit of 6 of 12: Major Wound
        with self.svc.transaction():
            self.svc.log_event(self.std, ALICE, J.JUDGED, self.ada, J.MAJOR_CON, None, "met")  # its CON roll made
            ev = self.svc.log_event(self.std, KEEPER, "game_day", new="1")
            sanity_day._set(self.svc, KEEPER, self.std, self.ada, "indefinite", "Indefinitely insane", ev, True)
        self.svc.leave(ALICE, self.std)
        self.seat(KEEPER, self.std)             # at 6 of 12, half the maximum: the Major Wound still arrives
        self.assertEqual(self.marks(self.std), ["Indefinitely insane", "Major Wound"])
        self.assertIsNone(major_con_owed(self.conn, self.std, self.ada))
        self.svc.adjust(KEEPER, self.std, self.ada, {"san": 44}, confirmed=True)
        loss = sanity_day.latest_san_event(self.conn, self.std, self.ada)
        self.svc.revert(KEEPER, self.std, loss)
        self.assertIn("Indefinitely insane", self.marks(self.std))
        cond = next(c for c in self.svc.conditions(self.std, self.ada) if c.bot_key == "indefinite")
        self.svc.remove_condition(KEEPER, self.std, cond.id)
        self.svc.adjust(KEEPER, self.std, self.ada, {"san": 36}, confirmed=True)          # 9 of 45: today's fifth
        news = sanity_day.assess(self.conn, KEEPER, self.std, self.ada,
                                 sanity_day.latest_san_event(self.conn, self.std, self.ada), "en")
        self.assertTrue(news.new_insanity)

    def test_pulp_dying_arrives_in_7e_with_a_major_wound_and_dead_stays(self):
        self.seat(KEEPER2, self.pulp)
        self.svc.adjust(KEEPER2, self.pulp, self.ada, {"hp": 6}, confirmed=True)
        self.svc.adjust(KEEPER2, self.pulp, self.ada, {"hp": 0}, confirmed=True)       # a hit of half to 0: Dying
        self.svc.leave(ALICE, self.pulp)
        self.seat(KEEPER, self.std)
        self.assertEqual(self.marks(self.std), ["Dying", "Major Wound", "Unconscious"])
        self.svc.adjust(KEEPER, self.std, self.ada, {"hp": 12}, confirmed=True)        # the 7e writer clears them
        self.assertEqual(self.marks(self.std), [])
        with self.svc.transaction():
            from cocbot.pulp import states_std
            states_std.con_zero_dead(self.svc, self.std, self.ada, KEEPER)             # Dead
        from cocbot.campaigns import lifecycle
        lifecycle.end(self.conn, KEEPER, self.std)
        self.seat(KEEPER2, self.pulp)
        self.assertIn("Dead", self.marks(self.pulp))
        self.assertTrue(self.svc.last_arrival.dead)


if __name__ == "__main__":
    unittest.main()
