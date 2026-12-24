"""Damage posts and weapon rules (apps/discord_bot/play/combat/combat_views.py,
apps/discord_bot/play/combat/apply_views.py, apps/discord_bot/play/combat/combat_result.py,
apps/discord_bot/play/combat/damage_text.py, apps/discord_bot/play/combat/damage_views.py, cocbot/combat.py).

Three behaviours later work is likely to break: a Keeper finishing a participant's roll, a reverted hit freed on
its post, a chainsaw judged at its malfunction number below its doubled fumble range (in an
opposed roll too). Dice as in
tests/test_weapon_combat.py (units, then tens).
"""
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests import test_weapon_combat as cb
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE


class WeaponDamagePostsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")

    check, damage = cb.CombatTests.check, cb.CombatTests.damage         # weapon combat helpers only

    def test_a_keeper_rolls_a_participants_damage_and_others_are_refused(self):
        roll = self.check("Brawl", 1, 4, weapon="Club")
        self.assertIn("Only the person who rolled", play.text_of(self.damage(roll, "Club", uid=ERIN).response.calls[0]))
        post = self.damage(roll, "Club", 3, 2, uid=KEEPER)
        self.assertIn("1D6 [3] + DB 1D4 [2] = **5**", play.text_of(post.response.calls[0]))
        with self.conn() as c:      # the damage stays the player's
            self.assertEqual(c.execute("SELECT user_id FROM combat_damage").fetchone()[0], str(ALICE))
        # The Apply chooser's armour line keeps both languages, the name shortened in each.
        from apps.discord_bot.play.combat.apply_views import _armour_option
        both = _armour_option("Alexandra Josephine Montgomery", 2, "both")
        self.assertEqual(both, "Alexandra Josephine…: own armour 2 also comes off\n"     # a whole word (fit)
                               "Alexandra Josephine…：自身护甲 2 也会减去")
        from apps.discord_bot.play.combat.apply_views import _armour_options          # two in one menu stay apart
        pair = _armour_options([("Professor Archibald Montgomery", 2), ("Professor Archibald Montague", 2)], "both")
        self.assertEqual(len(set(pair)), 2, pair)

    def test_a_hit_whose_line_is_reverted_can_be_applied_again_from_its_post(self):
        from cocbot.campaigns.service import CampaignService
        roll = self.check("Brawl", 1, 4, weapon="Club")
        view = self.damage(roll, "Club", 3, 2).response.calls[0][2]["view"]

        def apply():
            press = play.it(KEEPER, TABLE, message=Message())
            self.arun(view.apply_button.callback(press))
            return press
        chooser = apply().response.calls[0][2]["view"]
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        self.assertIn("already applied", play.text_of(apply().response.calls[0]))
        with self.conn() as c:
            line = c.execute("SELECT event_id FROM campaign_events WHERE investigator_id=? AND field='hp'",
                             (self.erin_id,)).fetchone()[0]
            CampaignService(c).revert(KEEPER, self.cid, line)
        from unittest.mock import AsyncMock
        from apps.discord_bot.play.combat.combat_views import damage_posts, show_revert
        view.message = Message()
        view.message.edit = AsyncMock(side_effect=OSError())
        damage_posts[self.db, line] = view
        keeper = play.it(KEEPER, TABLE)
        self.arun(show_revert(self.db, line, keeper))
        _, args, flags = keeper.response.calls[0]
        self.assertTrue(flags["ephemeral"])
        self.assertIn("/rolls roll:", args[0])
        chooser = apply().response.calls[0][2]["view"]       # the same post's Apply opens the chooser again
        chooser.select._values = [str(self.erin_id)]
        self.arun(chooser.select.callback(play.it(KEEPER, TABLE)))
        with self.conn() as c:
            lines = [tuple(r) for r in c.execute(
                "SELECT old_value, new_value, reverted_by_event_id IS NULL FROM campaign_events "
                "WHERE investigator_id=? AND field='hp' AND kind='resource' ORDER BY event_id", (self.erin_id,))]
        self.assertEqual(lines, [("24", "19", 0), ("24", "19", 1)])

    def test_a_chainsaw_malfunctions_at_its_number_and_fumbles_above(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Chainsaw", 96)
        roll = self.check("Chainsaw", 5, 9, weapon="list:chainsaw")         # 95: its malfunction number
        text = play.text_of(roll.response.calls[0])
        self.assertIn("Chainsaw malfunction", text)
        self.assertEqual(roll.response.calls[0][2]["view"].damage_buttons, [])
        roll = self.check("Chainsaw", 9, 9, weapon="list:chainsaw")         # 99: the doubled fumble range
        self.assertIn("Fumble with the Chainsaw", play.text_of(roll.response.calls[0]))
        from tests.test_opposed_rolls import OpposedRollsTests      # the comparison read the raw level
        play.feed(5, 9)                                 # 95 starting an opposed roll; a failed Dodge answers
        start = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(start, "Chainsaw", weapon="list:chainsaw", opposed=True))
        kw, _ = OpposedRollsTests.against(self, start.response.calls[0][2]["view"], ERIN, "Dodge", 88, TABLE)
        self.assertIn("no one is hit", kw["content"])
