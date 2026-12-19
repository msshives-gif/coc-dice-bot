"""Sweep P: the rest of character creation. Guards: the weapon form's packed box keeps the tables' notation (1/2
attacks, 00 malfunction); an experience package changed or dropped gives back a hand-entered Cthulhu Mythos and never
leaves Sanity above POW; a starting Sanity of 0 stops Finish and a hero joining at 0 is marked permanently insane; a
typed occupation title survives choosing a catalogue occupation and is shown with the occupation checked."""
import random
import unittest

from cocbot.characters import sheet_rest as sr
from cocbot.characters.experience import ExperienceService
from cocbot.characters.service import InvalidState, InvestigatorService
from cocbot.mechanics import dice
from cocbot.occupations.service import CreationService
from tests.helpers import fresh_db

ALICE, KEEPER = "1001", "2002"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 85, "LUCK": 50}


class SweepPTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.addCleanup(dice.set_rng, dice.current_rng())
        dice.set_rng(random.Random(3))
        self.inv = InvestigatorService(self.conn)

    def draft(self, name="Ada", **chars):
        i = self.inv.create(ALICE, name).id
        self.inv.set_characteristics(ALICE, i, {**FULL, **chars})
        self.inv.update_bio(ALICE, i, age=30)
        return i

    def test_the_weapon_box_keeps_the_tables_notation(self):
        self.assertEqual(sr.split_weapon_tail4("1/2 / 1 / 96"), ("1/2", "1", "96", None))
        self.assertEqual(sr.split_weapon_tail4("1 or Full auto ; 20/30 ; 00"), ("1 or Full auto", "20/30", "00", None))
        self.assertEqual(sr.split_weapon_tail4("1 / 6 / 100 / yes"), ("1", "6", "100", "yes"))
        self.assertEqual(sr._malfunction("00"), 100)
        self.assertEqual(sr.split_weapon_tail4(sr.tail_text("1/2", "1", 96, None)), ("1/2", "1", "96", None))

    def test_a_package_change_gives_back_typed_mythos_and_stops_sanity_at_pow(self):
        i = self.draft()
        self.inv.set_skill(ALICE, i, "Cthulhu Mythos", 5)
        CreationService(self.conn).set_occupation(ALICE, i, "accountant")
        xp = ExperienceService(self.conn)
        self.assertEqual(xp.take_mythos(ALICE, i, "12", True).san, 33)
        self.inv.set_resources(ALICE, i, san="40")             # typed while the package takes 12
        roll = int(xp.take(ALICE, i, "police").experience_san)
        self.assertEqual(self.inv.get(ALICE, i).san, 45 - roll)
        hero = xp.drop(ALICE, i)
        self.assertEqual((hero.san, hero.skills.get("cthulhu_mythos")), (45, 5))

    def test_sanity_zero_stops_finish_and_a_join_at_zero_is_permanent(self):
        from cocbot.campaigns.service import CampaignService
        i = self.draft(POW=50)
        self.inv.set_resources(ALICE, i, san="0")
        with self.assertRaises(InvalidState) as cm:
            self.inv.finalize(ALICE, i)
        self.assertEqual(cm.exception.args[0].params["errors"][0].code, "sw_p_san_zero")
        self.inv.set_resources(ALICE, i, san="")
        self.inv.finalize(ALICE, i)
        self.inv.set_resources(ALICE, i, san="0")              # a finished hero brought to 0 on its own sheet
        camps = CampaignService(self.conn)
        c = camps.create(KEEPER, "Lamp")
        camps.invite(KEEPER, c.id, ALICE)
        camps.join(ALICE, c.id, i)
        keys = [r[0] for r in self.conn.execute("SELECT bot_key FROM campaign_conditions WHERE investigator_id=? "
                                                "AND removed_at IS NULL", (i,))]
        self.assertEqual(keys, ["permanent"])

    def test_a_typed_title_stays_and_is_shown_with_the_occupation_checked(self):
        from cocbot.ui.creation_text import occupation_title
        i = self.draft()
        self.inv.update_bio(ALICE, i, occupation="Private eye")
        occ = CreationService(self.conn)
        hero = occ.set_occupation(ALICE, i, "antiquarian")
        self.assertEqual((hero.occupation, occ.kept_title), ("Private eye", "Private eye"))
        self.assertEqual(occupation_title(self.conn, hero, "en"), "Private eye (rules: Antiquarian)")
        self.inv.update_bio(ALICE, i, occupation="")
        shown = occupation_title(self.conn, self.inv.get(ALICE, i), "zh")      # blank title: the reader's language
        self.assertNotIn("Antiquarian", shown)
        self.assertNotIn("规则", shown)


if __name__ == "__main__":
    unittest.main()
