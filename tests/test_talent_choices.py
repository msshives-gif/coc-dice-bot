"""A talent asks for what it needs when it is taken (docs/PULP.md "Talent choices"). Mocked interactions
against a real temporary database, with the helpers of tests/test_pulp_discord_play.py. Skipped without discord.py."""
import unittest

from tests import test_pulp_discord_play as play
from tests import test_talent_roll_options as t4
from tests.fakes import HAVE_DISCORD, fake_interaction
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

        # A typed choice can look like a skill. A second copy changes
        # it between recovery and submit, requiring review before replacing it.
        from apps.discord_bot.creation.pulp_talent_choice import restore_award
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.pulp.service import PulpService
        self.give("gadget")
        ctx = Ctx(self.db, ALICE, i.guild_id, "en", i.channel_id)
        with self.conn() as conn:
            svc = PulpService(conn)
            svc.set_talent_choice(ALICE, self.ada_id, "gadget", "bow")
            line, controls = restore_award(ctx, self.ada_id, "gadget", None)
            self.assertIn("**Gadget**: bow", line)
            svc.set_talent_choice(ALICE, self.ada_id, "gadget", "Bow")
        changed = it(ALICE)
        self.arun(controls["view"].choose(changed, "Cable"))
        (_, args, options), = changed.response.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("**Gadget**: Bow", args[0])
        self.assertIn("Unsaved replacement: Cable", args[0])
        self.assertEqual("Bow", next(k.note for k in self.inv().talents if k == "gadget"))
        self.arun(options["view"].choose(it(ALICE), "Cable"))
        self.assertEqual("Cable", next(k.note for k in self.inv().talents if k == "gadget"))
        self.pulp_cmd("talent_remove", it(ALICE), "gadget")
        line, controls = restore_award(ctx, self.ada_id, "gadget", None)
        self.assertEqual("This screen timed out or the bot restarted. Nothing was saved by this press.\nThe hero does not have Gadget.", line)
        self.assertEqual({}, controls)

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
        from tests.fakes import as_discord
        i = fake_interaction(ALICE)
        self.arun(as_discord(callback, i, *args))
        return i

    def test_answer_a_choice_then_pick_another_talent(self):
        from cocbot.pulp.hero_creation import creation_talents
        inv_id = self.pulp_hero()
        _, view = self.step(inv_id, "talents")
        from tests.fakes import visible_reply

        def page(control, *keys):
            if keys:
                control._values = list(keys)
            return visible_reply(self.press(control.callback))[2]

        staged = page(view.table_selects["combat"], "e:fast_load")["view"]
        prompt = page(staged.take_button)["view"]
        with self.svc() as conn:
            self.assertEqual(creation_talents(conn, inv_id), [])
        redrawn = page(prompt.children[0], "handgun")
        self.assertIn("Fast Load: Handgun", redrawn["embed"].description)
        staged = page(redrawn["view"].table_selects["physical"], "e:keen_vision")["view"]
        kw = page(staged.take_button)
        choices = next(c for c in kw["view"].children if getattr(c, "label", None) == "Talent choices…")
        self.assertIn("Fast Load: Handgun", kw["embed"].description)
        with self.svc() as conn:
            self.assertEqual(creation_talents(conn, inv_id), ["fast_load", "keen_vision"])
        # the step's "Talent choices…" menu: an answer there redraws the step the same way
        opened = self.press(choices.callback)
        (_, menu_kw), = opened.followup.calls
        self.assertIn("Now: Handgun", menu_kw["view"].pick.options[0].description)


if __name__ == "__main__":
    unittest.main()
