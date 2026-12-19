"""Lane Hc: a talent asks for what it needs when it is taken (docs/PULP.md "Talent choices"). Mocked interactions
against a real temporary database, with the helpers of tests/test_pulp_discord_play.py. Skipped without discord.py."""
import unittest

from tests import test_pulp_discord_play as play
from tests import test_pulp_talents_t4 as t4
from tests.test_discord_layer import HAVE_DISCORD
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
        (_, kw), = i.followup.calls                           # the prompt, private, after the receipt
        menu = kw["view"].children[0]
        self.assertEqual([o.value for o in menu.options],
                         ["clairvoyance", "divination", "medium", "psychometry", "telekinesis"])
        menu._values = ["telekinesis"]
        self.arun(menu.callback(it(ALICE)))
        self.assertEqual([(k, k.note) for k in self.inv().talents], [("psychic_power", "telekinesis")])
        listing = it(ALICE)
        self.pulp_cmd("talents", listing)
        self.assertIn("**Psychic Power: Telekinesis**", listing.response.calls[0][1][0])

    def test_fast_load_line_only_on_the_chosen_firearm(self):
        self.give("fast_load")
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            PulpService(c).set_talent_choice(ALICE, self.ada_id, "fast_load", "handgun")
        self.assertIn("Fast Load: Handgun", self.desc(self.roll("handgun", (5, 3, 3))))
        self.assertNotIn("Fast Load", self.desc(self.roll("rifle_shotgun", (5, 3, 3))))


if __name__ == "__main__":
    unittest.main()
