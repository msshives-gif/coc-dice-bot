"""Batch 16, lane C1: the weapon question and ammunition (docs/ROLLS.md section 13, "The weapon, picked before the
roll" and "Ammunition"). Each test is a defect a sweep found at the table."""
from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_lane_rs import ALICE, ERIN, GUILD, KEEPER, TABLE


class WeaponQuestionTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Handgun", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name=".38 revolver", skill="Handgun", damage="1D10",
                                           ammo="0", ammo_capacity=6)

    def press(self, item, uid=ALICE, value=None, *dice):
        if value is not None:
            item._values = [value]
        play.feed(*dice)
        i = play.it(uid, TABLE)
        self.arun(item.callback(i))
        return i

    def ask(self, skill, *dice, uid=ALICE):
        play.feed(*dice)
        i = play.it(uid, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill))
        return i.response.calls[0][2]["view"]

    def test_the_question_finishes_its_own_roll_and_its_offer(self):
        """A6: answered after the player left the campaign, the question rolled a personal roll (a round spent). A11: a
        roll made while it was open lost the add-to-sheet offer. A24: Add after a shot stored a full magazine. FX16 A, FA-3: two
        open offers for one list gun made two guns."""
        from cocbot.campaigns.service import CampaignService
        pick = self.ask("Handgun")
        self.press(pick.select, value="list")
        with self.conn() as c:
            CampaignService(c).leave(ALICE, self.cid)
        gone = self.press(pick.list_select, ALICE, "revolver_45", 4, 2)
        self.assertIn("nothing was rolled", play.text_of(gone.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])
        pick = self.ask("Handgun")
        play.feed(2, 3)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "Spot Hidden"))
        self.press(pick.select, value="list")
        shot = self.press(pick.list_select, ALICE, "revolver_45", 4, 2)
        offer = shot.followup.calls[-1][1]["view"]
        play.feed(2, 4)                                 # fix run FX16 A, FA-3: a second shot, its offer open too
        again = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(again, "Handgun", weapon="list:revolver_45"))
        second = again.followup.calls[-1][1]["view"]
        added = self.press(offer.yes_button)
        self.assertIn("5 of 6", play.text_of(added.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.45 revolver'"), [("5",)])
        twice = self.press(second.yes_button)           # no second gun: this shot's round off the one added
        self.assertIn("already on", play.text_of(twice.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.45 revolver'"), [("4",)])

    def test_the_weapon_question_keeps_a_sheet_gun_with_a_modern_alias(self):
        from cocbot.characters.sheet_rest import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="M3", skill="Rifle/Shotgun",
                                                 damage="1D10", ammo="5", ammo_capacity=5)
        pick = self.ask("Rifle/Shotgun")
        gun = next(o for o in pick.select.options if o.label == "M3")
        self.press(pick.select, ALICE, gun.value, 1, 1)
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='M3'"), [("4",)])

    def test_modern_shotguns_have_their_own_slug_loads(self):
        from cocbot import weapon_list as wl
        from cocbot.campaigns.service import CampaignService
        guns = wl.available(wl.of_kind("shotgun"), True, "pulp")
        ids = {w["id"] for w in guns}
        for gun in ("modern_g12_pump", "modern_g12_semi", "benelli_m3", "spas"):
            self.assertIn(gun + "_slug", ids)
        self.assertEqual(wl.get("modern_chainsaw")["kind"], "melee")
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=True)
        pick = self.ask("Rifle/Shotgun")
        self.press(pick.select, value="list")
        self.assertNotIn("g12_pump_slug", [o.value for o in pick.list_select.options])
        from tests.test_lane_cb import CombatTests
        CombatTests.check(self, "Rifle/Shotgun", 2, 2, weapon="list:g12_pump_slug")
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

    def test_a_hand_typed_gun_can_take_two_loose_rounds(self):
        from tests.test_lane_cb import CombatTests
        self.reader.execute("UPDATE investigator_weapons SET name='Webley Mk VI'")
        self.reader.commit()
        empty = CombatTests.check(self, "Handgun", weapon="Webley Mk VI").response.calls[0][2]["view"]
        choices = self.press(empty.reload_button).response.calls[0][2]["view"]
        self.press(next(b for b in choices.children if b.label == "+2"))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("2",)])

    def test_one_round_reminds_only_on_the_next_shot_with_that_gun(self):
        from tests.test_lane_cb import CombatTests

        def shoot(**opts):
            return CombatTests.check(self, "Handgun", 4, 2, weapon=".38 revolver", **opts).response.calls[0]
        self.reader.execute("UPDATE investigator_weapons SET ammo='1', attacks='1 (3)'")
        self.reader.commit()
        choices = self.press(shoot(shots=2)[2]["view"].reload_button).response.calls[0][2]["view"]
        loaded = self.press(next(b for b in choices.children if b.label == "+1"))
        self.assertIn("one penalty die", play.text_of(loaded.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("2",)])
        self.assertIn("one penalty die on this shot", play.text_of(shoot()))
        self.assertNotIn("penalty die", play.text_of(shoot()))

    def test_a_former_keeper_cannot_reload(self):
        """A7: the Keeper's Reload (and Add, the same check) wrote to an investigator who had left for another Keeper's campaign."""
        from cocbot.campaigns.service import CampaignService
        cog = self.keeper_cog
        party = cog.app_command.get_command("party").callback
        r = play.it(KEEPER, TABLE)
        self.arun(party(cog, r, "Handgun"))
        readout = r.response.calls[0][2]["view"]
        readout.picked = [self.ada_id]
        prompt = self.press(readout.picked_button, KEEPER).response.calls[0][2]["view"]
        empty = self.press(prompt.roll_button, KEEPER).response.calls[0][2]["view"]
        reload_view = self.press(empty.select, KEEPER, empty.select.options[0].value).followup.calls[-1][1]["view"]
        with self.conn() as c:
            svc = CampaignService(c)
            svc.leave(ALICE, self.cid)
            south = svc.create(ERIN, "South", channel_id=TABLE + 122, guild_id=GUILD)
            svc.set_rules(ERIN, south.id, ruleset="pulp")
            svc.invite(ERIN, south.id, ALICE)
            svc.join(ALICE, south.id, self.ada_id)
        refused = self.press(reload_view.reload_button, KEEPER)
        self.assertIn("changes nothing", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'"), [("0",)])
