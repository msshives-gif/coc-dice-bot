"""Lane U3: the Choices step's form. Mocked interactions against a real temporary database (the helpers of
tests.test_pulp_discord_creation)."""
import unittest
from unittest import mock

from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests import test_pulp_discord_creation as base     # the module, so its tests are not collected here too
from tests.test_pulp_discord_creation import ALICE, FULL


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ChoicesFormTests(unittest.TestCase):
    setUp, tearDown, arun, build, ctx, svc, click, step = (
        base.PulpDiscordTests.setUp, base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun,
        base.PulpDiscordTests.build, base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc,
        base.PulpDiscordTests.click, base.PulpDiscordTests.step)

    def antiquarian(self):
        """Three groups in one form (an Art and Craft list, a language to name, a social skill), "any one" apart."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            inv = InvestigatorService(conn).create(ALICE, "Alma", "coc7e")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            CreationService(conn).set_occupation(ALICE, inv.id, "antiquarian")
        return inv.id

    def form(self, inv_id):
        _, view = self.step(inv_id, "choices")
        _, (modal,), _ = self.click(view.form_buttons[0].callback)
        self.assertEqual([p.kind for p in modal.parts], ["radio", "name", "radio"])
        return modal

    def fill(self, modal, art, language, social):
        crafts, name, people = modal.inputs
        crafts._value, people._value = art, social
        set_input(name, language)

    def picks(self, inv_id):
        from cocbot.occupations.service import load_picks
        with self.svc() as conn:
            return load_picks(conn, inv_id)

    def test_a_form_saves_every_group_or_none(self):
        from cocbot.characters.service import ValidationError
        from cocbot.occupations.service import CreationService
        inv_id = self.antiquarian()
        modal = self.form(inv_id)
        self.fill(modal, "acting", "French", "charm")
        real, calls = CreationService.set_slot_picks, []

        def second_refused(svc, *args, **kwargs):
            calls.append(args[2])
            if len(calls) == 2:
                raise ValidationError("refused")
            return real(svc, *args, **kwargs)
        with mock.patch.object(CreationService, "set_slot_picks", second_refused):
            _, _, kw = self.click(modal.on_submit)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.picks(inv_id), {})                # the first group's write went back too
        self.assertIn("Nothing was saved", kw["content"])
        with self.svc() as conn:                                # nor was the language named
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'language_foreign__french'").fetchone())
        _, (modal,), _ = self.click(kw["view"].form_buttons[0].callback)    # sent again: all saved
        self.fill(modal, "acting", "French", "charm")
        _, _, kw = self.click(modal.on_submit)
        self.assertEqual(self.picks(inv_id), {(1, 0): "acting", (4, 0): "language_foreign__french", (5, 0): "charm"})

    def test_the_form_opens_again_with_what_is_saved_or_was_sent(self):
        inv_id = self.antiquarian()
        modal = self.form(inv_id)
        self.fill(modal, "acting", "French", "charm")
        self.click(modal.on_submit)
        crafts, name, people = self.form(inv_id).inputs
        self.assertEqual([o.value for o in crafts.options if o.default], ["acting"])
        self.assertEqual(name.default, "French")
        self.assertEqual([o.value for o in people.options if o.default], ["charm"])
        # a refused name: nothing saved, and the form opens again with the answers sent
        modal = self.form(inv_id)
        self.fill(modal, "forgery", "!!!", "persuade")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("**!!!** was not accepted", kw["content"])
        self.assertEqual(self.picks(inv_id)[(5, 0)], "charm")
        _, (modal,), _ = self.click(kw["view"].form_buttons[0].callback)
        crafts, name, people = modal.inputs
        self.assertEqual(([o.value for o in crafts.options if o.default], name.default,
                          [o.value for o in people.options if o.default]), (["forgery"], "!!!", ["persuade"]))

    def test_confirm_keeps_a_ticked_family_and_asks_its_name(self):
        """Confirm after "this returns N points" saved only the changed groups and dropped a family ticked in the same
        send, with no naming screen."""
        from cocbot import specializations as specs
        from cocbot.occupations.service import CreationService
        inv_id = self.antiquarian()
        modal = self.form(inv_id)
        self.fill(modal, "acting", "French", "charm")
        self.click(modal.on_submit)
        with self.svc() as conn:
            CreationService(conn).allocate(ALICE, inv_id, "charm", 20)
        modal = self.form(inv_id)
        family = next(o.value for o in modal.inputs[0].options if specs.is_family(o.value))
        self.fill(modal, family, "French", "persuade")
        _, _, kw = self.click(modal.on_submit)                  # returns Charm's points: asked first
        _, _, kw = self.click(kw["view"]._confirm)
        self.assertEqual(self.picks(inv_id)[(5, 0)], "persuade")
        self.assertIn("needs naming", kw["content"])
        self.assertEqual(type(kw["view"]).__name__, "ChoiceSpecView")

    def test_two_groups_ticking_a_family_each_name_both(self):
        """Fix Z: Criminal (Gangster), Charm's points to return, Fighting and Firearms ticked in one send: Confirm
        named Fighting only, declared the choices complete and left the old Bow saved."""
        from cocbot import specializations as specs
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            inv = InvestigatorService(conn).create(ALICE, "Gus", "coc7e")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv.id, "criminal_gangster")
            for slot, key in ((1, "charm"), (2, "brawl"), (3, "bow")):
                svc.set_slot_picks(ALICE, inv.id, slot, [key])
            svc.allocate(ALICE, inv.id, "charm", 20)
        _, view = self.step(inv.id, "choices")
        _, (modal,), _ = self.click(view.form_buttons[0].callback)
        for part, item in zip(modal.parts, modal.inputs):
            if part.slot == 1:
                item._value = "fast_talk"
            else:
                item._values = [next(k for k in part.options if specs.is_family(k))]
        _, _, kw = self.click(modal.on_submit)                  # returns Charm's points: asked first
        _, _, kw = self.click(kw["view"]._confirm)
        asked = []
        while type(kw["view"]).__name__ == "ChoiceSpecView":
            asked.append(kw["view"].family)
            _, _, kw = self.click(kw["view"].named, {"fighting": "Sword", "firearms": "Rifle/Shotgun"}[asked[-1]])
        self.assertEqual(asked, ["fighting", "firearms"])
        self.assertEqual(self.picks(inv.id), {(1, 0): "fast_talk", (2, 0): "sword", (3, 0): "rifle_shotgun"})
        self.assertIn("All occupation skills chosen", kw["content"])

    def test_naming_a_family_with_the_saved_pick_still_moves_the_queue_on(self):
        """Fix FX2: Fighting named as the Sword already saved changed nothing, so the bot never asked for Firearms and
        Save answered "Nothing changed"; settling a group, changed or not, moves on to the next family."""
        from cocbot import specializations as specs
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            inv = InvestigatorService(conn).create(ALICE, "Gus", "coc7e")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv.id, "criminal_gangster")
            for slot, key in ((1, "charm"), (2, "sword"), (3, "bow")):
                svc.set_slot_picks(ALICE, inv.id, slot, [key])
        _, view = self.step(inv.id, "choices")
        _, (modal,), _ = self.click(view.form_buttons[0].callback)
        for part, item in zip(modal.parts, modal.inputs):
            if part.slot in (2, 3):
                item._values = [next(k for k in part.options if specs.is_family(k))]
        _, _, kw = self.click(modal.on_submit)
        asked = []
        while type(kw["view"]).__name__ == "ChoiceSpecView":
            asked.append(kw["view"].family)
            _, _, kw = self.click(kw["view"].named, {"fighting": "Sword", "firearms": "Bow"}[asked[-1]])
        self.assertEqual(asked, ["fighting", "firearms"])
        self.assertEqual(self.picks(inv.id), {(1, 0): "charm", (2, 0): "sword", (3, 0): "bow"})
        self.assertIn("All occupation skills chosen", kw["content"])

    def test_soldier_weapon_specializations_share_a_group_but_take_points_separately(self):
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            svc = CreationService(conn)
            i = svc.investigators.create(ALICE, "Sam").id
            svc.investigators.set_characteristics(ALICE, i, FULL)
            svc.set_occupation(ALICE, i, "soldiers_marines")
            missing = svc.check(ALICE, i).picks_missing
        _, view = self.step(i, "choices")
        _, (modal,), _ = self.click(view.form_buttons[0].callback)
        for part, item in zip(modal.parts, modal.inputs):
            if part.slot in (2, 3):
                self.assertGreaterEqual(item.max_values, 2)
                item._values = ["brawl", "sword"] if part.slot == 2 else ["handgun", "rifle_shotgun"]
        self.click(modal.on_submit)
        with self.svc() as conn:
            svc = CreationService(conn)
            svc.allocate_batch(ALICE, i, {"sword": (10, None), "rifle_shotgun": (5, None)})
            check = svc.check(ALICE, i)
            self.assertEqual((check.picks_missing, check.occupation_spent), (missing - 2, 15))


if __name__ == "__main__":
    unittest.main()
