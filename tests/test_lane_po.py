"""Lane Po: opposed rolls (docs/ROLLS.md, "Opposed rolls"). Mocked interactions, a real temporary database.

Ada (ALICE): STR 60, Spot Hidden at its base 25. Bob (BOB): the same characteristics but DEX 70. By hand: 10 on
Spot Hidden 25 is a Hard success (12 or less); 40 on DEX 70 a Regular one (hard is 35 or less); 50 on STR 60 and on
DEX 70 Regular; 45 on STR 60 Regular.
"""
import unittest

from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests import test_roll_discord as base
from tests.test_roll_discord import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, FakeMessage, d100, it


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LanePoTests(unittest.TestCase):
    tearDown = base.RollDiscordTests.tearDown
    arun = base.RollDiscordTests.arun
    conn = base.RollDiscordTests.conn

    def setUp(self):
        base.RollDiscordTests.setUp(self)
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            svc = InvestigatorService(c)
            bob = svc.create(BOB, "Bob")
            svc.set_characteristics(BOB, bob.id, dict(FULL, DEX=70))
            svc.select(BOB, svc.finalize(BOB, bob.id).id, GUILD)

    def start(self, uid, text, natural, channel=LOUNGE, weapon=None):
        d100(natural)
        interaction = it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, opposed=True,
                                                              **({"weapon": weapon} if weapon else {})))
        return interaction.response.calls[0][2]

    def against(self, view, uid, subject, natural, channel=LOUNGE, dice="0", weapon="unarmed"):
        """Press Roll against, fill the form, submit it with the dice given; (the reply's kwargs, the first message).
        Batch 15, lane W: a weapon skill asks its weapon first, answered with ``weapon`` (a select value); the
        comparison is then that answer's first follow-up (``self.submitted``: the follow-ups after it)."""
        msg = FakeMessage()
        press = it(uid, channel, message=msg)
        self.arun(view.against_button.callback(press))
        kind, (modal,), _ = press.response.calls[0]
        self.assertEqual(kind, "send_modal")
        set_input(modal.subject, subject)
        set_input(modal.dice, dice)
        d100(natural)
        submit = it(uid, channel)
        self.arun(modal.on_submit(submit))
        self.submitted = submit
        from apps.discord_bot.weapon_pick_views import PickView
        pick = submit.response.calls[0][2].get("view")
        if isinstance(pick, PickView):
            pick.select._values = [weapon]
            answer = it(uid, channel)
            self.arun(pick.select.callback(answer))
            (a, k), rest = answer.followup.calls[0], answer.followup.calls[1:]
            from types import SimpleNamespace
            self.submitted = SimpleNamespace(followup=SimpleNamespace(calls=rest))
            return dict(k, content=a[0]), msg
        return submit.response.calls[0][2], msg

    def rows(self):
        with self.conn() as c:
            return [tuple(r) for r in c.execute("SELECT roll_id, opposed_of FROM rolls ORDER BY roll_id")]

    def test_skill_against_characteristic_the_better_level_wins_once(self):
        kw = self.start(ALICE, "Spot Hidden", 10)
        view = kw["view"]
        self.assertIn("Roll against", kw["embed"].description)
        self.assertIn("Each side's player may spend Luck on their own roll", kw["embed"].description)
        self.assertFalse(hasattr(view, "push_button"))
        self.assertIsNotNone(view.luck_button)                       # batch 15, lane L: the starter's, before the answer
        own = it(ALICE)
        self.arun(view.against_button.callback(own))
        self.assertIn("You started this opposed roll", own.response.calls[0][1][0])
        reply, first_msg = self.against(view, BOB, "DEX", 40)
        text = reply["content"]
        self.assertIn("Opposed roll #1 against roll #2", text)
        self.assertIn("**Ada · User**: Spot Hidden (base) 25, rolled 10 → **Hard success**", text)
        self.assertIn("**Bob · User**: DEX (characteristic) 70, rolled 40 → **Regular success**", text)
        self.assertIn("🏆 **Ada · User** wins: Hard success beats Regular success.", text)
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])
        self.assertIsNone(first_msg.edits[-1]["view"])
        self.assertIn("Answered by roll #2", first_msg.edits[-1]["embed"].description)
        again = it(KEEPER)                                            # a second answer: the stored result
        self.arun(view.against_button.callback(again))
        self.assertIn("already been answered", again.response.calls[0][1][0])
        self.assertIn("wins: Hard success beats Regular success", again.response.calls[0][1][0])
        self.assertEqual(len(self.rows()), 2)
        from apps.discord_bot.roll_views import recent_embed
        self.assertIn("opposed, answered by #2", recent_embed(self.db, ALICE, "en").description)
        self.assertIn("opposes #1", recent_embed(self.db, BOB, "en").description)
        # batch 15, lane L (Keeper Rulebook p. 99, Pulp Cthulhu p. 60): Bob buys his 40 up to Extreme (14) for 26 Luck
        # on the comparison: judged again and posted again, the old comparison's buttons gone
        side = next(b for b in reply["view"].side_luck_buttons if "Bob" in b.label)
        opened = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(side.callback(opened))
        spend = it(BOB, LOUNGE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[-1].callback(spend))
        again = "\n".join(k.get("content") or "" for _, k in spend.followup.calls)
        self.assertIn("**Bob** spent 26 Luck on roll #2: 40 → 14, now Extreme success", again)
        self.assertIn("**Bob · User**: DEX (characteristic) 70, rolled 40 → 14 🍀26 → **Extreme success**", again)
        self.assertIn("🏆 **Bob · User** wins: Extreme success beats Hard success.", again)
        self.assertIsNone(opened.message.edits[-1]["view"])

    def test_same_level_higher_value_wins_equal_value_is_an_impasse(self):
        view = self.start(ALICE, "STR", 50)["view"]
        text = self.against(view, BOB, "DEX", 50)[0]["content"]
        self.assertIn("🏆 **Bob · User** wins: both Regular success, and the higher value wins (70 against 60).", text)
        view = self.start(ALICE, "STR", 50)["view"]
        text = self.against(view, BOB, "STR", 45)[0]["content"]
        self.assertIn("Impasse: both Regular success with the same value (60)", text)

    def test_a_fumble_against_a_failure_names_each_side_s_level(self):
        view = self.start(ALICE, "Spot Hidden", 100)["view"]           # 100 on 25: a fumble
        text = self.against(view, BOB, "DEX", 80)[0]["content"]        # 80 on 70: a failure
        outcome = text.splitlines()[-1]
        self.assertIn("**Bob · User** wins: Failure and Fumble count alike, and the higher value wins (70 against 25).",
                      outcome)
        self.assertNotIn("both", outcome)

    def test_keeper_answers_with_a_number_for_a_non_player_character(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        view = self.start(ALICE, "STR", 70, TABLE)["view"]
        text = self.against(view, KEEPER, "50", 20, TABLE)[0]["content"]
        self.assertIn("**User (non-player character)**: Value 50, rolled 20 → **Hard success**", text)
        self.assertIn("🏆 **User (non-player character)** wins: Hard success beats Failure.", text)
        with self.conn() as c:
            self.assertEqual([tuple(r) for r in c.execute("SELECT campaign_id, opposed_of FROM rolls")],
                             [(camp.id, 1), (camp.id, 1)])

    def test_the_winner_of_an_opposed_combat_roll_gets_damage_buttons(self):
        """Fix Z: the comparison gave `/roll` text without the damage bonus, one a `/roll` could not read, and left out a
        fourth weapon; it now carries the Roll damage button of an ordinary success, below it when a Tick is there
        (batch 15, lane W: the one weapon picked before the roll)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        from tests import test_pulp_discord_play as play
        with self.conn() as c:
            iid = c.execute("SELECT investigator_id FROM investigators WHERE owner_user_id=? ORDER BY investigator_id",
                            (str(ALICE),)).fetchone()[0]
            InvestigatorService(c).set_skill(ALICE, iid, "Brawl", 60)
            for name, damage in (("Club", "1D6+DB"), ("Scatter", "2D6/1D6/1D3"), ("Half", "1D6+DB/2"), ("Odd", "x")):
                SheetRestService(c).add_weapon(ALICE, iid, name=name, skill="Brawl", damage=damage)
        kw = self.start(ALICE, "Brawl", 41, weapon="Club")
        msg = FakeMessage()
        press = it(BOB, LOUNGE, message=msg)
        self.arun(kw["view"].against_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.subject, "Dodge")
        set_input(modal.dice, "0")
        d100(80)
        submit = it(BOB, LOUNGE)
        self.arun(modal.on_submit(submit))
        (_, below), = submit.followup.calls                           # the comparison carries the Tick
        view = below["view"]
        self.assertEqual([b.label for b in view.damage_buttons], ["Roll damage: Club"])
        other = it(BOB, LOUNGE)
        self.arun(view.damage_buttons[0].callback(other))
        self.assertIn("Only the person who rolled", other.response.calls[0][1][0])
        play.feed(3, 2)
        mine = it(ALICE, LOUNGE)
        self.arun(view.damage_buttons[0].callback(mine))
        self.assertIn("1D6 [3] + DB", play.text_of(mine.response.calls[0]))
        other = it(ALICE, LOUNGE)                                     # sweep C: one damage per comparison
        self.arun(view.damage_buttons[0].callback(other))
        self.assertIn("already rolled", play.text_of(other.response.calls[0]))

    def test_an_attack_is_judged_by_the_dodge_and_fight_back_tie_rules(self):
        """Sweep C: an attack against a Dodge went to the higher skill on a tie, and two failures named a winner, who
        then got damage buttons (Keeper Rulebook p. 103: a dodge wins a tie, the attacker wins a tie against fighting
        back, two failures hit no one)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")

        def run(subject, first, second):
            reply, _ = self.against(self.start(ALICE, "Brawl", first, weapon="Club")["view"], BOB, subject, second)
            view = reply.get("view")
            outcome = [x for x in reply["content"].splitlines()
                       if not x.startswith("_Assumed") and "Improvement check" not in x][-1]   # fix run FX12B
            return outcome, getattr(view, "damage_buttons", None)
        # 42 on Brawl 60 against 28 on Dodge 35: both Regular, the dodge wins; no damage
        line, buttons = run("Dodge", 42, 28)
        self.assertIn("**Bob · User** dodges", line)
        self.assertIsNone(buttons)
        # 42 on Brawl 60 against 20 on Brawl 25 (fighting back): both Regular, the attacker hits
        line, _ = run("Brawl", 42, 20)
        self.assertIn("**Ada · User** hits", line)
        # 90 against 80: both fail, no one is hit and nothing to roll
        line, buttons = run("Brawl", 90, 80)
        self.assertIn("no one is hit", line)
        self.assertIsNone(buttons)

    def test_a_typed_dodge_beats_a_throw_of_the_same_level(self):
        # Throw 20 against 15, both Regular. The higher skill used to win before the defence was known.
        start = self.start(ALICE, "Throw", 15, weapon="Rock")
        reply, _ = self.against(start["view"], KEEPER, "15", 11)
        press = it(KEEPER, message=FakeMessage())
        dodge = next(b for b in reply["view"].children if b.label == "Dodged")
        self.arun(dodge.callback(press))
        self.assertIn("dodges", press.response.calls[0][2]["content"])
        self.assertFalse(press.followup.calls)

    def test_a_shot_is_not_opposed_and_a_keeper_can_swap_the_attacker(self):
        """Fix run FX12B: Handgun against Dodge was judged as an ordinary opposed roll (the higher value "won", damage on
        a tie), and Fighting against Fighting always took the starter as the attacker, unsaid and uncorrectable."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_rest import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name=".38", skill="Handgun", damage="1D10")
        # fix run FX15W, W-1: a firearm is refused at the door, starting or answering: nothing rolled, no round taken
        d100(10)
        shot = it(ALICE, LOUNGE)
        self.arun(self.bot.tree.get_command("check").callback(shot, "Handgun", 0, None, opposed=True, weapon=".38"))
        self.assertIn("never one side of an opposed roll", shot.response.calls[0][1][0])
        self.against(self.start(ALICE, "Brawl", 42, weapon="Club")["view"], BOB, "Handgun", 10)
        self.assertIn("never one side of an opposed roll", self.submitted.response.calls[0][1][0])
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM rolls").fetchone()[0], 1)    # the Brawl start only
        # 42 on Brawl 60 against 20 on Brawl 25: both Regular; Ada assumed the attacker, then Bob
        reply, _ = self.against(self.start(ALICE, "Brawl", 42, weapon="Club")["view"], BOB, "Brawl", 20)
        self.assertIn("Assumed: **Ada · User** attacks", reply["content"])
        swap, ada_damage = reply["view"].swap_button, self.submitted.followup.calls[0][1]["view"].damage_buttons[0]
        (tick,) = reply["view"].buttons.values()                       # fix run FX12C: Tick keeps the swap
        ticked = it(ALICE, LOUNGE)
        self.arun(tick.callback(ticked))
        self.assertIn(swap, ticked.response.calls[0][2]["view"].children)
        press = it(KEEPER, LOUNGE, message=FakeMessage())             # outside a campaign: only the two rollers
        self.arun(swap.callback(press))
        self.assertIn("Only a Keeper", press.response.calls[0][1][0])
        press = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(swap.callback(press))
        text = press.response.calls[0][2]["content"]
        self.assertIn("🏆 **Bob · User** hits", text)
        self.assertIn("the other side attacked: **Bob · User** attacks", text)
        self.assertIsNone(press.message.edits[-1]["view"])             # the old judgement's buttons are gone
        late = it(ALICE, LOUNGE)                                       # fix run FX12C: a press already on its way
        self.arun(ada_damage.callback(late))
        self.assertIn("no longer wins the opposed roll", late.response.calls[0][1][0])


if __name__ == "__main__":
    unittest.main()
