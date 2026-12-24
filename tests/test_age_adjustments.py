"""A standard 7e investigator's Age step (cocbot.characters.age; docs/ROLLS.md "Age at creation"). Mocked
interactions against a real temporary database (the helpers of tests.test_pulp_discord_creation)."""
import unittest
from unittest import mock

from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, set_input
from tests import test_pulp_discord_creation as base     # the module, so its tests are not collected here too
from tests.test_pulp_discord_creation import ALICE, FULL, check_embed_limits, check_view_limits


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class AgeStepTests(unittest.TestCase):
    setUp, tearDown, arun, build, ctx, svc, click, step, inv = (
        base.PulpDiscordTests.setUp, base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun,
        base.PulpDiscordTests.build, base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc,
        base.PulpDiscordTests.click, base.PulpDiscordTests.step, base.PulpDiscordTests.inv)

    def draft(self, age):
        """Characteristics as the bot rolled them (FULL's numbers), so the step offers no skip."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.mechanics import arrangement
        with self.svc() as conn:
            s = InvestigatorService(conn)
            inv = s.create(ALICE, "Edna", "coc7e", age=age)
            s.set_characteristics(ALICE, inv.id, FULL)
            chars = {k: v for k, v in FULL.items() if k != "LUCK"}
            conn.execute("UPDATE coc_sheets SET char_rolls=? WHERE investigator_id=?",
                         (arrangement.dump("coc7e", None, chars), inv.id))
            conn.commit()
        return inv.id

    def test_a_52_year_old_splits_previews_and_saves_once(self):
        # Keeper Rulebook p. 32, 50-59: 10 off STR/CON/DEX split by the player, APP -10, 3 EDU checks, MOV -2
        from apps.discord_bot.creation.review_views import resume
        inv_id = self.draft(52)
        step, state, _ = resume(self.ctx(), inv_id)
        self.assertEqual(step, "age")                            # before the occupation: its points come from EDU
        embed, view = self.step(inv_id, step, **state)
        _, (modal,), _ = self.click(view.age_buttons["ag_btn_split"].callback)
        self.assertEqual({k: ti.default for k, ti in modal.inputs.items()}, {"STR": "4", "CON": "3", "DEX": "3"})
        set_input(modal.inputs["STR"], "5")                      # 12: refused, nothing saved
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("add up to 11", kw["content"])
        self.assertEqual(self.inv(inv_id).characteristics["STR"], 60)
        _, (modal,), _ = self.click(kw["view"].age_buttons["ag_btn_split"].callback)
        set_input(modal.inputs["STR"], "4")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("STR 60 → 56 (−4)", kw["embed"].description)          # the preview, before the save
        self.assertIsNone(self.inv(inv_id).age_band)
        # EDU 75: 90 is over it (+1D10 = 7 -> 82); 50 is not; 99 is over 82 (+10 -> 92)
        with mock.patch("cocbot.characters.age.random.Random", lambda: SeqRandom([90, 7, 50, 99, 10])):
            _, _, kw = self.click(kw["view"].age_buttons["ag_btn_save"].callback)
        check_embed_limits(self, kw["embed"])
        check_view_limits(self, kw["view"])
        inv = self.inv(inv_id)
        self.assertEqual({k: inv.characteristics[k] for k in ("STR", "CON", "DEX", "APP", "EDU")},
                         {"STR": 56, "CON": 52, "DEX": 47, "APP": 40, "EDU": 92})
        self.assertEqual(inv.derived().mov, 5)                   # 7 for these numbers, 2 less for age
        self.assertIn("EDU check 2: rolled 50 against 82: no gain", kw["embed"].description)
        self.assertNotIn("ag_btn_save", kw["view"].age_buttons)
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, inv_id, "accountant")
        embed, _ = self.step(inv_id, "review")
        self.assertIn("Age 52: −10 from STR/CON/DEX, APP −10, 3 EDU checks: applied", embed.description)

    def test_applied_once_and_an_age_change_to_another_band_asks_then_undoes(self):
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        from engine.errors import InvalidState
        inv_id = self.draft(35)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))           # EDU 75 -> 81
            with self.assertRaises(InvalidState):
                s.apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))
            s.update_bio(ALICE, inv_id, age=39)                              # the same band: nothing asked
        modal = self.build(lambda: editor_form(self.ctx(), self.inv(inv_id), "bio"))
        set_input(modal.age_input, "61")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("EDU 81 → 75", kw["content"])                          # what is undone ...
        self.assertIn("60-69 is done again", kw["content"])                  # ... and what is done again
        self.assertEqual(self.inv(inv_id).age, 39)                           # asked first: nothing saved yet
        _, _, kw = self.click(kw["view"].children[0].callback)               # Undo and change the age
        inv = self.inv(inv_id)
        self.assertEqual((inv.age, inv.characteristics["EDU"], inv.age_band), (61, 75, None))
        self.assertIn("60-69", kw["embed"].description)                      # the step again, for the new band

    def test_typed_characteristics_after_the_step_ask_for_it_again(self):
        """A new set typed after age 52 was applied left it "applied", and an age change then undid the old
        band onto the typed numbers."""
        from cocbot.characters import age as age_rules
        from cocbot.characters.service import InvestigatorService
        inv_id = self.draft(52)
        typed = {"STR": 40, "CON": 45, "SIZ": 50, "DEX": 55, "APP": 45, "INT": 60, "POW": 50, "EDU": 70}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, inv_id, {"STR": 4, "CON": 3, "DEX": 3}, rng=SeqRandom([10, 10, 10]))
            s.set_characteristics(ALICE, inv_id, typed)
            inv = s.get(ALICE, inv_id)
            self.assertEqual((age_rules.status(conn, inv), age_rules.change_question(inv, 30)),
                             (age_rules.PENDING, None))
            self.assertEqual(age_rules.review_note(conn, inv).code, "ag_line_stale")
            s.update_bio(ALICE, inv_id, age=30)
        self.assertEqual(self.inv(inv_id).characteristics, typed)


if __name__ == "__main__":
    unittest.main()
