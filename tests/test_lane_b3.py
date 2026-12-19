"""Lane B3: improvement ticks and the development phase (docs/ROLLS.md "Improvement"). A real temporary database."""
import random
import unittest

from tests.helpers import SeqRandom, fresh_db

ALICE, KEEPER, GUILD, TABLE = 111111111111111111, 300000000000000001, 900000000000000001, 700000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class LaneB3Tests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        self.conn = fresh_db()
        svc = InvestigatorService(self.conn)
        ada = svc.create(ALICE, "Ada")
        svc.set_characteristics(ALICE, ada.id, FULL)
        self.ada = svc.finalize(ALICE, ada.id).id
        svc.select(ALICE, self.ada, GUILD)
        svc.set_skill(ALICE, self.ada, "Library Use", 85)
        svc.set_skill(ALICE, self.ada, "Stealth", 60)

    def tearDown(self):
        from cocbot.mechanics import dice
        dice.set_rng(random.Random())
        self.conn.close()

    def test_development_improves_over_the_value_gives_sanity_at_90_and_clears_ticks(self):
        from cocbot.rolls.improvement import develop, set_tick, ticked
        for skill in ("Library Use", "Stealth", "Spot Hidden"):
            set_tick(self.conn, ALICE, self.ada, skill, True)
        # sorted by key: library_use 85 rolls 97 (over: +8 → 93, reaches 90: 2D6 3+4), spot_hidden 25 rolls 10
        # (not over: no gain), stealth 60 rolls 96 (over 95: +2 → 62)
        dev = develop(self.conn, ALICE, self.ada, SeqRandom([97, 8, 3, 4, 10, 96, 2]))
        self.assertEqual([(g.skill, g.old, g.new) for g in dev.gains],
                         [("library_use", 85, 93), ("spot_hidden", 25, 25), ("stealth", 60, 62)])
        self.assertEqual((dev.san_before, dev.san_after), (45, 52))
        self.assertEqual(ticked(self.conn, self.ada), {})
        self.assertEqual(develop(self.conn, ALICE, self.ada, SeqRandom([])).gains, ())

    def test_house_rule_offers_the_tick_on_a_failed_skill_roll_and_not_on_a_success(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.campaigns.service import CampaignService
        from cocbot.mechanics import dice
        from cocbot.rolls.improvement import offer
        from cocbot.rolls.service import RollService
        svc = CampaignService(self.conn)
        camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
        svc.invite(KEEPER, camp.id, ALICE)
        svc.join(ALICE, camp.id, self.ada)
        rolls = RollService(self.conn)

        def roll(natural):
            dice.set_rng(SeqRandom([natural % 10, natural // 10]))
            return rolls.roll_check(plan_check(self.conn, ALICE, GUILD, TABLE, "Stealth"), ALICE, guild_id=GUILD,
                                    channel_id=TABLE)
        self.assertTrue(offer(self.conn, roll(30)))           # the book: a success offers it
        self.assertFalse(offer(self.conn, roll(80)))
        svc.set_rules(KEEPER, camp.id, improvement_on="failure")
        self.assertTrue(offer(self.conn, roll(80)))           # the house rule: a failure offers it
        self.assertFalse(offer(self.conn, roll(30)))


if __name__ == "__main__":
    unittest.main()
