"""A talent asks for what it needs when it is taken (docs/PULP.md "Talent choices"). Mocked interactions
against a real temporary database, with the helpers of tests/test_pulp_discord_play.py. Skipped without discord.py."""
import unittest

from tests import test_pulp_discord_play as play
from tests import test_talent_roll_options as t4
from tests.fakes import HAVE_DISCORD, check_controls
from tests.test_pulp_discord_play import ALICE, choice, it


class _Base(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "give", "pulp_cmd"):
    setattr(_Base, _name, getattr(play.PulpDiscordTests, _name))
for _name in ("skill", "roll", "desc"):
    setattr(_Base, _name, getattr(t4.CommandTests, _name))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TalentChoiceTests(_Base):
    def test_choice_asked_on_add_stored_and_shown(self):
        i = it(ALICE)
        self.pulp_cmd("talent_add", i, "psychic_power", choice("pulp"))
        (_, kw), (line, _) = i.followup.calls
        self.assertIn("Psychic Power — → yes", line[0])
        menu = kw["view"].children[0]
        self.assertEqual([o.value for o in menu.options],
                         ["clairvoyance", "divination", "medium", "psychometry", "telekinesis"])
        menu._values = ["telekinesis"]
        self.arun(menu.callback(it(ALICE)))
        self.assertEqual([(k, k.note) for k in self.inv().talents], [("psychic_power", "telekinesis")])
        listing = it(ALICE)
        self.pulp_cmd("talents", listing)
        self.assertIn("**Psychic Power: Telekinesis**", listing.response.calls[0][1][0])

    def test_funded_power_cannot_be_renamed(self):
        from cocbot.pulp.service import PulpService
        from engine.errors import InvalidState
        self.give("psychic_power")
        with self.conn() as conn:
            pulp = PulpService(conn)
            pulp.set_talent_choice(ALICE, self.inv().id, "psychic_power", "telekinesis")
            self.skill("Telekinesis", 61)
            with self.assertRaises(InvalidState):
                pulp.set_talent_choice(ALICE, self.inv().id, "psychic_power", "divination")
        self.assertEqual(self.inv().talents[0].note, "telekinesis")

    def test_fast_load_line_only_on_the_chosen_firearm(self):
        self.give("fast_load")
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            PulpService(c).set_talent_choice(ALICE, self.ada_id, "fast_load", "handgun")
        self.assertIn("Fast Load: Handgun", self.desc(self.roll("handgun", (5, 3, 3))))
        self.assertNotIn("Fast Load", self.desc(self.roll("rifle_shotgun", (5, 3, 3))))


from tests import test_pulp_discord_creation as creation      # noqa: E402


class _CreationBase(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "build", "ctx", "svc", "step", "pulp_hero"):
    setattr(_CreationBase, _name, getattr(creation.PulpDiscordTests, _name))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TalentsStepChoiceTests(_CreationBase):
    """Answering the choice the Talents step asked for leaves that step usable."""

    def press(self, callback, *args):
        from tests.fakes import as_discord, fake_interaction
        i = fake_interaction(ALICE)
        i.edits = []

        async def edit_original_response(**kw):  # the step's own message, which the press edited
            check_controls(kw.get("view"), sent=kw)
            i.edits.append(kw)
        i.edit_original_response = edit_original_response
        self.arun(as_discord(callback, i, *args))
        return i

    def test_answer_a_choice_then_pick_another_talent(self):
        from apps.discord_bot.creation.pulp_steps import creation_talents
        inv_id = self.pulp_hero()
        _, view = self.step(inv_id, "talents")
        picked = self.press(view.save_table, "combat", ["fast_load"])
        (_, prompt), = picked.followup.calls                    # the private prompt for Fast Load's firearm
        menu = prompt["view"].children[0]
        menu._values = ["handgun"]
        self.press(menu.callback)
        (redrawn,) = picked.edits                               # the step drawn again, the choice shown
        self.assertIn("Fast Load: Handgun", redrawn["embed"].description)
        choices = next(c for c in redrawn["view"].children if getattr(c, "label", None) == "Talent choices…")
        second = self.press(redrawn["view"].save_table, "physical", ["keen_vision"])
        kind, _, kw = second.response.calls[0]
        self.assertEqual(kind, "edit_message", kw)              # not refused as out of date
        self.assertIn("Fast Load: Handgun", kw["embed"].description)
        with self.svc() as conn:
            self.assertEqual(creation_talents(conn, inv_id), ["fast_load", "keen_vision"])
        # the step's "Talent choices…" menu: an answer there redraws the step the same way
        opened = self.press(choices.callback)
        (_, menu_kw), = opened.followup.calls
        self.assertIn("Now: Handgun", menu_kw["view"].pick.options[0].description)


if __name__ == "__main__":
    unittest.main()
