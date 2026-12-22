"""The rest of character creation. Guards: the weapon form's packed box keeps the tables' notation (1/2
attacks, 00 malfunction); an experience package changed or dropped gives back a hand-entered Cthulhu Mythos and never
leaves Sanity above POW; a starting Sanity of 0 stops Finish and a hero joining at 0 is marked permanently insane; a
typed occupation title survives choosing a catalogue occupation and is shown with the occupation checked;
one own language whatever it is called; low-pulp hit points keep the damage taken."""
import random
import unittest

from cocbot.characters import sheet_edit
from cocbot.characters.experience import ExperienceService
from cocbot.characters.service import InvestigatorService
from cocbot.errors import InvalidState
from cocbot.mechanics import dice
from cocbot.occupations.service import CreationService
from tests.helpers import fresh_db

ALICE, KEEPER = "1001", "2002"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 85, "LUCK": 50}


class CharacterCreationRulesTests(unittest.TestCase):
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
        self.assertEqual(sheet_edit.split_weapon_tail4("1/2 / 1 / 96"), ("1/2", "1", "96", None))
        self.assertEqual(sheet_edit.split_weapon_tail4("1 or Full auto ; 20/30 ; 00"), ("1 or Full auto", "20/30", "00", None))
        self.assertEqual(sheet_edit.split_weapon_tail4("1 / 6 / 100 / yes"), ("1", "6", "100", "yes"))
        self.assertEqual(sheet_edit._malfunction("00"), 100)
        self.assertEqual(sheet_edit.split_weapon_tail4(sheet_edit.tail_text("1/2", "1", 96, None)), ("1/2", "1", "96", None))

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
        j = self.draft("Bea", POW=0)                                  # the starting Sanity stored, not the typed one
        self.inv.set_resources(ALICE, j, san="10")
        with self.assertRaises(InvalidState) as cm:
            self.inv.finalize(ALICE, j)
        self.assertEqual(cm.exception.args[0].params["errors"][0].code, "sw_p_san_zero")

    def test_the_own_language_is_one_skill_by_any_name(self):
        """"Language (English)" for an English speaker rolls, ticks and develops Language (Own), never a
        second entry."""
        from cocbot import specializations as specs
        from cocbot.characters.check_target import resolve_check_target
        from cocbot.rolls.improvement import holding_refusal, set_tick, ticks
        i = self.draft()
        self.inv.set_skill(ALICE, i, "Language (Own) (English)", 50)
        hero = self.inv.finalize(ALICE, i)
        for text in ("English", "Language (English)", "外语（English）"):
            t = resolve_check_target(self.conn, ALICE, None, text, investigator=hero)
            self.assertEqual((t.key, t.value), (specs.OWN_LANGUAGE, 50), text)
        set_tick(self.conn, ALICE, i, "Language (English)", True)
        self.assertEqual(list(ticks(self.conn, i)), [specs.OWN_LANGUAGE])
        twin = specs.ensure(self.conn, "language_foreign", "English")
        self.assertIsNotNone(holding_refusal(self.conn, hero, twin))

    def test_low_pulp_hit_points_keep_the_damage_taken(self):
        """/keeper low_hp keeps the damage across the change and logs the hit points as a resource change."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.low_hp import keeper_set_low_hp
        i = self.inv.create(ALICE, "Ada", "pulp").id
        self.inv.set_characteristics(ALICE, i, FULL)
        self.inv.finalize(ALICE, i)
        camps = CampaignService(self.conn)
        c = camps.create(KEEPER, "Lamp")
        camps.set_rules(KEEPER, c.id, ruleset="pulp")
        camps.invite(KEEPER, c.id, ALICE)
        camps.join(ALICE, c.id, i)
        self.conn.execute("UPDATE investigators SET hp_current=20 WHERE investigator_id=?", (i,))
        self.conn.commit()
        on = keeper_set_low_hp(self.conn, KEEPER, c.id, i, True)
        self.assertEqual((on.max_before, on.hp_before, on.max_after, on.hp_after), (24, 20, 12, 8))
        off = keeper_set_low_hp(self.conn, KEEPER, c.id, i, False)
        self.assertEqual((off.max_after, off.hp_after), (24, 20))
        lines = self.conn.execute("SELECT old_value, new_value FROM campaign_events WHERE kind='resource' AND "
                                  "field='hp' AND investigator_id=? ORDER BY event_id", (i,)).fetchall()
        self.assertEqual([tuple(r) for r in lines], [("20", "8"), ("8", "20")])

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
