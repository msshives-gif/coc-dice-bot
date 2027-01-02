"""Low-pulp campaign join warnings, exact-name occupation lookups and /campaign leave's
refusals in a player's words. A real temporary database."""
import unittest

from tests.helpers import fresh_db

ALICE, BOB, KEEPER, GUILD, TABLE, LOUNGE = 111111111111111111, 222222222222222222, 300000000000000001, \
    900000000000000001, 700000000000000001, 700000000000000099
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class CampaignJoinLeaveTests(unittest.TestCase):
    def setUp(self):
        from cocbot.campaigns.service import CampaignService
        self.conn = fresh_db()
        self.camps = CampaignService(self.conn)

    def tearDown(self):
        self.conn.close()

    def hero(self, owner, name, ruleset):
        from cocbot.characters.service import InvestigatorService
        svc = InvestigatorService(self.conn)
        inv = svc.create(owner, name, ruleset=ruleset)
        svc.set_characteristics(owner, inv.id, FULL)
        return svc.finalize(owner, inv.id, confirm_unspent=True)

    def test_a_hero_joining_a_low_pulp_campaign_is_told_and_keeps_its_hit_points(self):
        camp = self.camps.create(KEEPER, "Pulp Run", channel_id=TABLE, guild_id=GUILD).id
        self.camps.set_rules(KEEPER, camp, ruleset="pulp")
        ada = self.hero(ALICE, "Ada", "pulp")
        self.assertNotIn("cs_k_join_low_hp", [n.code for n in self.camps.join_warnings(camp, ada)])
        self.camps.set_rules(KEEPER, camp, pulp_low_hp=True)
        self.camps.invite(KEEPER, camp, ALICE)
        self.camps.join(ALICE, camp, ada.id)
        from engine.discord.campaign_screen import screen
        from engine.errors import NotFound
        def join_id(user, text):
            return screen().join_id(self.camps, user, text, str)
        self.assertEqual(join_id(ALICE, "pulp run"), camp)
        self.assertEqual(join_id(BOB, f" Pulp Run (#{camp}) "), join_id(BOB, str(camp)))
        with self.assertRaises(NotFound) as wrong:
            join_id(BOB, f"Another (#{camp})")
        with self.assertRaises(NotFound) as missing:
            join_id(BOB, "Pulp Run (#999999)")
        self.assertEqual(str(wrong.exception), str(missing.exception))
        with self.assertRaises(NotFound) as unknown:
            join_id(BOB, "Pulp Run")
        self.assertEqual(str(wrong.exception), str(unknown.exception))
        from engine.text.i18n import localize
        for lang, required in (("en", "need the campaign number"), ("zh", "需要团号")):
            answer = localize(unknown.exception.args[0], lang)
            self.assertIn(required, answer)
            self.assertIn("/keeper panel", answer)
        other = self.camps.create(KEEPER, f"Pulp Run (#{camp})").id
        self.camps.invite(KEEPER, other, ALICE)
        with self.assertRaises(NotFound):
            join_id(ALICE, f"Pulp Run (#{camp})")
        self.assertEqual(join_id(ALICE, str(camp)), camp)
        # The Keeper also plays elsewhere. An ambiguous player choice still
        # needs the invited campaigns' numbers, even if this table shares the name.
        first = self.camps.create(ALICE, "Pulp Run").id
        second = self.camps.create(BOB, "Pulp Run").id
        self.camps.invite(ALICE, first, KEEPER)
        self.assertEqual(join_id(KEEPER, "Pulp Run"), first)
        self.camps.invite(BOB, second, KEEPER)
        with self.assertRaises(NotFound) as choices:
            join_id(KEEPER, "Pulp Run")
        for number in (first, second):
            self.assertIn(f"(#{number})", str(choices.exception))
        notes = [n for n in self.camps.join_warnings(camp, ada) if n.code == "cs_k_join_low_hp"]
        self.assertEqual(len(notes), 1)
        self.assertIn("/keeper low_hp", notes[0])
        from cocbot.db import repo_investigators as repo
        self.assertEqual(repo.get(self.conn, ada.id).derived().hp_max, 24)     # nothing changed automatically

    def test_an_occupation_name_two_entries_share_is_asked_and_a_part_of_a_name_is_found(self):
        from engine.errors import NotFound
        from cocbot.occupations import catalogue
        with self.assertRaises(NotFound) as asked:
            catalogue.find(self.conn, ALICE, "Sailor", ruleset="coc7e")
        self.assertEqual(asked.exception.args[0].code, "cs_k_occ_which")
        self.assertEqual(catalogue.find(self.conn, ALICE, "Explorer", ruleset="coc7e").key, "explorer_classic")
        with self.assertRaisesRegex(NotFound, "Sailor.*Naval"):
            catalogue.find(self.conn, ALICE, "Sailor", ruleset="pulp")
        with self.assertRaisesRegex(NotFound, "Photographer.*Photojournalist"):
            catalogue.find(self.conn, ALICE, "Photographer")
        self.assertEqual(catalogue.find(self.conn, ALICE, "Photojournalist").key, "photojournalist")

    def test_leave_refuses_in_a_players_words_before_asking(self):
        from engine.discord.campaign_commands import campaign_to_leave
        from engine.errors import CharacterError
        camp = self.camps.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
        for user, channel, code in ((BOB, LOUNGE, "cs_k_leave_none"), (BOB, TABLE, "cs_k_leave_not_member"),
                                    (KEEPER, TABLE, "primary_cannot_leave")):
            with self.assertRaises(CharacterError) as refused:
                campaign_to_leave(self.camps, user, channel, None)
            self.assertEqual(refused.exception.args[0].code, code)
        ada = self.hero(ALICE, "Ada", "coc7e")
        self.camps.invite(KEEPER, camp.id, ALICE)
        self.camps.join(ALICE, camp.id, ada.id)
        self.assertEqual(campaign_to_leave(self.camps, ALICE, LOUNGE, None).id, camp.id)


if __name__ == "__main__":
    unittest.main()
