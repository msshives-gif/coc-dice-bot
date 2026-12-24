"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"). Mocked interactions, a real temporary database.

Ada (ALICE): STR 60, Spot Hidden at its base 25. Bob (BOB): the same characteristics but DEX 70. By hand: 10 on
Spot Hidden 25 is a Hard success (12 or less); 40 on DEX 70 a Regular one (hard is 35 or less); 50 on STR 60 and on
DEX 70 Regular; 45 on STR 60 Regular.
"""
import unittest

from tests.fakes import HAVE_DISCORD, set_input
from tests import test_roll_discord as base
from tests.test_roll_discord import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, FakeMessage, d100, it
from engine.discord.controls import bare

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands


def _opponents(conn):
    from cocbot.characters.service import InvestigatorService
    ada_id = base._ada(conn)
    svc = InvestigatorService(conn)
    bob = svc.create(BOB, "Bob")
    svc.set_characteristics(BOB, bob.id, dict(FULL, DEX=70))
    svc.select(BOB, svc.finalize(BOB, bob.id).id, GUILD)
    return ada_id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class OpposedRollsTests(unittest.TestCase):
    tearDown = base.RollDiscordTests.tearDown
    arun = base.RollDiscordTests.arun
    conn = base.RollDiscordTests.conn

    def setUp(self):
        # A real file for the restart tests: they must still meet SQLite's file locks (a read left open while
        # another connection commits fails on a file and passes on the named in-memory copy). The rest drive
        # commands one after another and take the in-memory copy (tests/helpers.py::prepared_db).
        restart = self._testMethodName.startswith("test_restart_")
        base.RollDiscordTests.setUp(self, in_memory=not restart, seed=_opponents)

    def start(self, uid, text, natural, channel=LOUNGE, weapon=None):
        d100(natural)
        interaction = it(uid, channel)
        interaction.client = self.bot
        post = FakeMessage()
        post.id = 845

        async def original():
            return post
        interaction.original_response = original
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, opposed=True,
                                                              **({"weapon": weapon} if weapon else {})))
        return interaction.response.calls[0][2]

    def against(self, view, uid, subject, natural, channel=LOUNGE, dice="0", weapon="unarmed"):
        """Press Roll against, fill the form, submit it with the dice given; (the reply's kwargs, the first message).
        A weapon skill asks its weapon first, answered with ``weapon`` (a select value); the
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
        from apps.discord_bot.play.combat.weapon_pick_views import PickView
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

    def restart(self):
        self.arun(self.bot.close())
        self.bot = GameBot(db_path=self.db)
        register_commands(self.bot)

    def detail(self, uid, number, channel=LOUNGE):
        request = it(uid, channel)
        self.arun(self.bot.tree.get_command("rolls").callback(request, number))
        return request.response.calls[0][2].get("view")

    def dead(self, uid, item, message=None):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        press = it(uid, message=message)
        press.type = (discord.InteractionType.modal_submit if isinstance(item, discord.ui.Modal)
                      else discord.InteractionType.component)
        press.data = {"custom_id": bare(item.custom_id)}
        self.arun(reply(self.bot, press))
        return press.response.calls[0][2]["view"]

    def test_restart_with_answer_form_open_and_another_responder(self):
        first = self.start(ALICE, "STR", 41)["view"]
        press = it(BOB)
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        self.restart()
        self.assertIsNone(self.detail(BOB, 1, TABLE))
        other = self.detail(KEEPER, 1)
        reopened = self.dead(BOB, form)
        result, _ = self.against(reopened, BOB, "DEX", 21)
        self.assertIn("rolled 41", result["content"])
        self.assertIn("rolled 21", result["content"])
        late = it(KEEPER)
        self.arun(other.against_button.callback(late))
        self.assertIn("already been answered", late.response.calls[0][1][0])
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])

    def test_restart_on_comparison_each_player_can_spend_only_on_their_own_side(self):
        from discord.utils import utcnow
        first = self.start(ALICE, "Spot Hidden", 10)["view"]
        result, _ = self.against(first, BOB, "DEX", 40)
        comparison = FakeMessage()
        comparison.created_at = utcnow()
        self.restart()
        self.assertIsNotNone(self.detail(ALICE, 1).luck_button)
        self.assertIsNone(self.detail(BOB, 1))
        live = self.dead(BOB, result["view"].side_luck_buttons[1], comparison)
        opened = it(BOB)
        self.arun(live.luck_button.callback(opened))
        menu = opened.response.calls[0][2]["view"]
        self.arun(menu.option_buttons[-1].callback(it(BOB)))
        self.assertIn("wins: Extreme success beats Hard success", comparison.edits[-1]["content"])
        self.assertFalse(getattr(self.detail(BOB, 2), "luck_button", None))
        self.start(ALICE, "STR", 31)
        self.assertFalse(getattr(self.detail(ALICE, 1), "luck_button", None))

    def test_restart_after_luck_turns_a_dodge_into_a_hit(self):
        from discord.utils import utcnow
        from apps.discord_bot.posts.questions import posted
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from tests import test_pulp_discord_play as play
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
        first = self.start(ALICE, "Brawl", 34, weapon="Club")["view"]
        self.assertIsNone(self.detail(ALICE, 1))
        result, _ = self.against(first, BOB, "Dodge", 15)
        post = FakeMessage()
        post.id, post.created_at, post.content = 846, utcnow(), result["content"]
        posted(result["view"], post)
        self.restart()
        luck = self.dead(ALICE, result["view"].side_luck_buttons[0], post)
        opened = it(ALICE)
        self.arun(luck.luck_button.callback(opened))
        self.arun(opened.response.calls[0][2]["view"].option_buttons[-1].callback(it(ALICE)))
        change = post.edits[-1]
        self.assertIn("hits", change["content"])
        self.restart()
        button = change["view"].damage_buttons[0]
        first, other = (self.dead(ALICE, button, post) for _ in range(2))
        play.feed(3, 2)
        hit, repeat = it(ALICE), it(ALICE)
        self.arun(first.damage_buttons[0].callback(hit))
        self.arun(other.damage_buttons[0].callback(repeat))
        self.assertIn("Club", play.text_of(hit.response.calls[0]))
        self.assertIn("already rolled", play.text_of(repeat.response.calls[0]))

    def test_restart_after_opening_luck_reverses_public_winner_and_withdraws_tick(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock
        import discord
        from apps.discord_bot.posts.questions import posted
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            for uid in (ALICE, BOB):
                svc.set_skill(uid, svc.active(uid, GUILD).id, "Spot Hidden", 60)
        first = self.start(ALICE, "Spot Hidden", 41)["view"]
        result, _ = self.against(first, BOB, "Spot Hidden", 21)
        view = result["view"]
        posted(view, SimpleNamespace(id=846))
        self.arun(view.buttons[2].callback(it(BOB, message=FakeMessage())))
        opened = it(ALICE, message=FakeMessage())
        self.arun(view.side_luck_buttons[0].callback(opened))
        option = opened.response.calls[0][2]["view"].option_buttons[-1]
        self.restart()
        menu = self.dead(ALICE, option)
        spend = it(ALICE)
        # The comparison was deleted while the menu was open. Try the saved
        # public post, then send the new verdict exactly once in this channel.
        gone = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
        missing = SimpleNamespace(edit=AsyncMock(side_effect=gone))
        spend.channel = SimpleNamespace(get_partial_message=Mock(return_value=missing))
        self.arun(menu.option_buttons[-1].callback(spend))
        spend.channel.get_partial_message.assert_called_once_with(846)
        missing.edit.assert_awaited_once()
        (notice, private), (_, correction) = spend.followup.calls
        self.assertTrue(private["ephemeral"])
        self.assertIn("/rolls roll:1", notice[0])
        self.assertFalse(correction.get("ephemeral"))
        self.assertIn("41 → 12", correction["content"])
        self.assertIn("🏆 **Ada", correction["content"])
        self.assertIn("wins: Extreme success beats Hard success", correction["content"])
        duplicate = it(ALICE, interaction_id=spend.id)
        self.arun(menu.option_buttons[-1].callback(duplicate))
        self.assertFalse(duplicate.followup.calls)
        self.assertTrue(duplicate.response.calls[0][2]["ephemeral"])
        with self.conn() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM investigator_ticks").fetchone())
            self.assertEqual(21, conn.execute("SELECT luck FROM investigators WHERE investigator_id=?",
                                              (self.ada_id,)).fetchone()[0])

    def test_skill_against_characteristic_the_better_level_wins_once(self):
        kw = self.start(ALICE, "Spot Hidden", 10)
        view = kw["view"]
        self.assertIn("Roll against", kw["embed"].description)
        self.assertIn("Each player can spend Luck on their own roll", kw["embed"].description)
        self.assertFalse(hasattr(view, "push_button"))
        self.assertIsNotNone(view.luck_button)                       # the starter's, before the answer
        own = it(ALICE)
        self.arun(view.against_button.callback(own))
        self.assertIn("You started this. Someone else must answer it.", own.response.calls[0][1][0])
        reply, first_msg = self.against(view, BOB, "DEX", 40)
        text = reply["content"]
        self.assertIn("Opposed roll #1 against roll #2", text)
        self.assertIn("**Ada · User**: Spot Hidden (base) 25, rolled 10 → **Hard success**", text)
        self.assertIn("**Bob · User**: DEX (characteristic) 70, rolled 40 → **Regular success**", text)
        self.assertIn("🏆 **Ada · User** wins: Hard success beats Regular success.", text)
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])
        self.assertIsNone(first_msg.edits[-1]["view"])
        self.assertIn("See the latest comparison with #2", first_msg.edits[-1]["embed"].title)
        again = it(KEEPER)                                            # a second answer: the stored result
        self.arun(view.against_button.callback(again))
        self.assertIn("already been answered", again.response.calls[0][1][0])
        self.assertIn("wins: Hard success beats Regular success", again.response.calls[0][1][0])
        self.assertEqual(len(self.rows()), 2)
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        self.assertIn("opposed, answered by #2", cards.draw(roll_history.recent(self.db, ALICE, "en"), "en").description)
        self.assertIn("opposes #1", cards.draw(roll_history.recent(self.db, BOB, "en"), "en").description)
        # (Keeper Rulebook p. 99, Pulp Cthulhu p. 60): Bob buys his 40 up to Extreme (14) for 26 Luck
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

    def test_tick_keeps_the_no_weapon_line(self):
        from tests.helpers import posted
        start = it(ALICE)
        d100(3)
        self.arun(self.bot.tree.get_command("check").callback(start, "Brawl", 0, None, opposed=True))
        view = posted(self.arun, start, lambda: it(ALICE))[2]["view"]
        reply, _ = self.against(view, BOB, "Dodge", 80)
        self.assertIn("no damage is offered", reply["content"])
        tick = it(ALICE, message=FakeMessage())
        self.arun(reply["view"].buttons[1].callback(tick))
        self.assertIn(reply["content"], tick.response.calls[0][2]["content"])

    def test_tick_keeps_the_other_players_luck_receipt(self):
        first = self.start(ALICE, "Spot Hidden", 3)["view"]
        reply, _ = self.against(first, BOB, "DEX", 80)
        side = next(b for b in reply["view"].side_luck_buttons if "Bob" in b.label)
        opened = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(side.callback(opened))
        spend = it(BOB, LOUNGE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spend))
        posted = next(k for _, k in spend.followup.calls if getattr(k.get("view"), "buttons", None))
        self.assertIn("**Bob** · Luck 50 → 40", posted["content"])
        tick = it(ALICE, LOUNGE, message=FakeMessage())
        self.arun(posted["view"].buttons[1].callback(tick))
        self.assertIn("**Bob** · Luck 50 → 40", tick.response.calls[0][2]["content"])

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
        outcome = next(line for line in text.splitlines() if "🏆" in line)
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
        self.assertIn("**NPC**: Value 50, rolled 20 → **Hard success**", text)
        self.assertIn("🏆 **NPC** wins: Hard success beats Failure.", text)
        with self.conn() as c:
            self.assertEqual([tuple(r) for r in c.execute("SELECT campaign_id, opposed_of FROM rolls")],
                             [(camp.id, 1), (camp.id, 1)])

    def test_the_winner_of_an_opposed_combat_roll_gets_damage_buttons(self):
        """The comparison gave `/roll` text without the damage bonus, one a `/roll` could not read, and left out a
        fourth weapon; it now carries the Roll damage button of an ordinary success, below it when a Tick is there
        (the one weapon picked before the roll)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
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
        other = it(ALICE, LOUNGE)                                     # one damage per comparison
        self.arun(view.damage_buttons[0].callback(other))
        self.assertIn("already rolled", play.text_of(other.response.calls[0]))

    def test_an_attack_is_judged_by_the_dodge_and_fight_back_tie_rules(self):
        """An attack against a Dodge went to the higher skill on a tie, and two failures named a winner, who
        then got damage buttons (Keeper Rulebook p. 103: a dodge wins a tie, the attacker wins a tie against fighting
        back, two failures hit no one)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")

        def run(subject, first, second):
            reply, _ = self.against(self.start(ALICE, "Brawl", first, weapon="Club")["view"], BOB, subject, second)
            view = reply.get("view")
            return reply["content"], getattr(view, "damage_buttons", None)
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
        """Handgun against Dodge was judged as an ordinary opposed roll (the higher value "won", damage on
        a tie), and Fighting against Fighting always took the starter as the attacker, unsaid and uncorrectable."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name=".38", skill="Handgun", damage="1D10")
        # a firearm is refused at the door, starting or answering: nothing rolled, no round taken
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
        self.assertIn("Either roller, if **Ada · User** was defending", reply["content"])
        swap, ada_damage = reply["view"].swap_button, self.submitted.followup.calls[0][1]["view"].damage_buttons[0]
        (tick,) = reply["view"].buttons.values()                       # Tick keeps the swap
        ticked = it(ALICE, LOUNGE)
        self.arun(tick.callback(ticked))
        self.assertIn(swap, ticked.response.calls[0][2]["view"].children)
        press = it(KEEPER, LOUNGE, message=FakeMessage())             # outside a campaign: only the two rollers
        self.arun(swap.callback(press))
        self.assertIn("Only the two sides of this contest", press.response.calls[0][1][0])
        press = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(swap.callback(press))
        text = press.response.calls[0][2]["content"]
        self.assertIn("🏆 **Bob · User** hits", text)
        self.assertIn("Attacker corrected to **Bob · User**", text)
        self.assertIsNone(press.message.edits[-1]["view"])             # the old judgement's buttons are gone
        late = it(ALICE, LOUNGE)                                       # a press already on its way
        self.arun(ada_damage.callback(late))
        self.assertIn("no longer wins the opposed roll", late.response.calls[0][1][0])


if __name__ == "__main__":
    unittest.main()
