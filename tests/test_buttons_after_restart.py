"""Buttons that died with a restart (apps/discord_bot/dead_buttons.py).

Presses go in through discord.py's own ConnectionState.parse_interaction_create, as the gateway delivers them; only the
HTTP calls are replaced by recorders."""
from __future__ import annotations

import asyncio
import datetime
import unittest
from unittest import mock
from types import SimpleNamespace

import discord
from discord.utils import snowflake_time, time_snowflake, utcnow

from tests import test_pulp_discord_play as play
from tests import test_weapon_combat as cb          # the module, so its tests are not collected again here
from tests.test_keeper_adjust import ALICE, CAROL, ERIN, GUILD, KEEPER, TABLE

BOT = {"id": "42", "username": "bot", "discriminator": "0", "avatar": None, "bot": True}


def _press(custom_id: str, minutes_ago: float) -> dict:
    mid = time_snowflake(utcnow() - datetime.timedelta(minutes=minutes_ago))
    user = {"id": str(ALICE), "username": "a", "discriminator": "0", "avatar": None}
    return {"id": str(time_snowflake(utcnow())), "application_id": "42", "type": 3, "token": "t", "version": 1,
            "channel_id": str(TABLE), "guild_id": str(GUILD), "locale": "en-US", "attachment_size_limit": 8388608,
            "member": {"user": user, "roles": [], "joined_at": utcnow().isoformat(), "deaf": False, "mute": False,
                       "flags": 0, "permissions": "0"},
            "data": {"custom_id": custom_id, "component_type": 2},
            "message": {"id": str(mid), "channel_id": str(TABLE), "author": BOT, "content": "",
                        "timestamp": snowflake_time(mid).isoformat(), "edited_timestamp": None, "tts": False,
                        "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [],
                        "embeds": [], "pinned": False, "type": 0, "flags": 0,
                        "components": [{"type": 1, "components": [{"type": 2, "style": 1, "label": "x",
                                                                   "custom_id": custom_id}]}]}}


class DeadButtonTests(unittest.TestCase):
    def setUp(self):
        self.t = cb.CombatTests()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        with self.t.conn() as c:
            c.execute("UPDATE investigator_weapons SET ammo='6', ammo_capacity=6 WHERE name='.38 revolver'")
            c.commit()
        roll = self.t.check("Handgun", 3, 1, weapon=".38 revolver")          # a hit, its round spent
        self.old = roll.response.calls[0][2]["view"].damage_buttons[0].custom_id
        self.roll_id = self.t.reader.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
        from apps.discord_bot.main import CocBot, register_commands
        self.bot = CocBot(db_path=self.t.db)                                  # the process after the restart
        self.bot._connection.user = discord.ClientUser(state=self.bot._connection, data=BOT)
        register_commands(self.bot)

    def tearDown(self):
        self.t.arun(self.bot.close())
        self.t.tearDown()

    def test_a_dead_press_is_told_and_a_live_one_is_left_alone(self):
        calls = []

        async def edit(resp, **kw):
            calls.append(("edit", kw)); resp._response_type = discord.InteractionResponseType.message_update

        async def send(resp, content=None, **kw):
            calls.append(("send", content)); resp._response_type = discord.InteractionResponseType.channel_message

        async def follow(hook, content=None, **kw):
            calls.append(("followup", content))

        async def run():
            live = discord.ui.View(timeout=60)
            button = discord.ui.Button(label="live")

            async def answer(interaction):
                live.stop()                     # leaves the store before its first await, as many views do
                await interaction.response.send_message("live")
            button.callback = answer
            live.add_item(button)
            payload = _press(button.custom_id, 0)
            self.bot._connection.store_view(live, int(payload["message"]["id"]))
            self.bot._connection.parse_interaction_create(payload)
            await asyncio.sleep(0.2)
            live_calls = list(calls)
            del calls[:]
            self.bot._connection.parse_interaction_create(_press(self.old, 5))
            await asyncio.sleep(0.2)
            return live_calls

        with mock.patch.object(discord.InteractionResponse, "edit_message", edit), \
                mock.patch.object(discord.InteractionResponse, "send_message", send), \
                mock.patch.object(discord.Webhook, "send", follow):
            live_calls = self.t.arun(run())
        self.assertEqual([("send", "live")], live_calls)                       # one answer, the view's own
        self.assertEqual(("edit", {"view": None}), calls[0])                    # the dead buttons go
        self.assertEqual("followup", calls[1][0])
        self.assertIn("restart", calls[1][1])
        self.assertIn("/rolls roll:", calls[1][1])
        self.assertNotIn("/check", calls[1][1])
        self.assertIn("don’t reroll", calls[1][1])
        self.assertNotIn("/keeper", calls[1][1])
        self.assertEqual(2, len(calls))

    def test_keeper_expiry_warning_precedes_console_pointer(self):
        from apps.discord_bot.dead_buttons import reply
        form = play.it(KEEPER, TABLE)
        form.type = discord.InteractionType.modal_submit
        form.data = {"custom_id": "old-form"}
        self.t.arun(reply(self.bot, form))
        warning, pointer = play.text_of(form.response.calls[0]).splitlines()
        self.assertIn("without saving", warning)
        self.assertIn("/keeper panel", pointer)

        old = SimpleNamespace(created_at=utcnow() - datetime.timedelta(minutes=5), embeds=[])
        press = play.it(CAROL, TABLE, message=old)
        press.type = discord.InteractionType.component
        press.data = {"custom_id": "tr3_adjust:1"}
        self.t.arun(reply(self.bot, press))
        warning, pointer = press.followup.calls[0][0][0].splitlines()
        self.assertIn("confirmation expired", warning)
        self.assertIn("/keeper panel", pointer)

    def test_reopen_failure_restores_rollers_push_and_luck_in_original_channel(self):
        self.t.put(iid=self.t.erin_id, hp=12)
        self.t.adjust(uid=ERIN, hp="-12")
        self.t.check("First Aid", 5, 3)
        rid = self.t.reader.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
        def reopen(channel):
            i = play.it(ALICE, channel)
            self.t.arun(self.bot.tree.get_command("rolls").callback(i, rid))
            return i.response.calls[0][2].get("view")

        self.assertIsNone(reopen(TABLE + 1))
        view = reopen(TABLE)
        press = play.it(ALICE, TABLE)
        self.t.arun(view.push_button.callback(press))
        self.assertEqual("send_modal", press.response.calls[0][0])
        private = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), edit=mock.AsyncMock())
        press = play.it(ALICE, TABLE, message=private)
        self.t.arun(view.luck_button.callback(press))
        menu = press.response.calls[0][2]["view"]
        self.assertTrue(menu.option_buttons)
        spend = play.it(ALICE, TABLE)
        before = self.t.values()[3]
        self.t.arun(menu.option_buttons[0].callback(spend))
        self.assertEqual(before - 5, self.t.values()[3])
        (args, options), = spend.followup.calls
        self.assertFalse(options.get("ephemeral"))
        self.assertIn(f"roll #{rid}", args[0])
        self.assertIn("Regular success", args[0])
        self.assertIsNotNone(options["view"].heal_button)
        private.edit.assert_not_awaited()

        # Lose the correction's controls too. Rebuild from the stored success.
        settled = reopen(TABLE)
        self.assertFalse(getattr(settled, "push_button", None))
        self.assertFalse(getattr(settled, "luck_button", None))
        pick = play.it(ALICE, TABLE)
        self.t.arun(settled.heal_button.callback(pick))
        select = pick.response.calls[0][2]["view"].select
        select._values = [str(self.t.erin_id)]
        play.feed(2)
        answer = play.it(ALICE, TABLE)
        self.t.arun(select.callback(answer))
        self.assertIn("stabilised", answer.followup.calls[0][0][0])
        self.assertFalse(getattr(reopen(TABLE), "heal_button", None))

    def test_reopened_push_posts_new_roll_with_heal(self):
        from tests.test_discord_layer import set_input
        self.t.put(iid=self.t.erin_id, hp=10)
        self.t.check("First Aid", 5, 3)
        rid = self.t.reader.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
        detail = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(detail, rid))
        private = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), edit=mock.AsyncMock())
        press = play.it(ALICE, TABLE, message=private)
        self.t.arun(detail.response.calls[0][2]["view"].push_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.line, "Try a tourniquet")
        play.feed(4, 2)
        submit = play.it(ALICE, TABLE)
        self.t.arun(modal.on_submit(submit))
        post = submit.response.calls[0][2]
        self.assertFalse(post.get("ephemeral"))
        self.assertIn(f"pushes roll #{rid}", post["content"])
        self.assertIn("SUCCESS", post["embed"].title)
        self.assertIsNotNone(post["view"].heal_button)
        private.edit.assert_not_awaited()

    def test_tick_on_private_reopened_roll_announces_only_the_change(self):
        i = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(i, self.roll_id))
        reply = i.response.calls[0][2]
        message = SimpleNamespace(flags=SimpleNamespace(ephemeral=reply["ephemeral"]))
        press = play.it(ALICE, TABLE, message=message)
        self.t.arun(reply["view"].tick_button.callback(press))
        ((line,), options), = press.followup.calls
        self.assertFalse(options.get("ephemeral"))
        self.assertIn("tick no → yes", line)
        self.assertNotIn("1D10", line)

    def test_rolls_gives_a_stored_attack_its_damage_again(self):
        i = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(i, self.roll_id))
        view = i.response.calls[0][2]["view"]
        self.assertIn(view.tick_button, view.children)
        play.feed(7)
        p = play.it(ALICE, TABLE)
        self.t.arun(view.damage_buttons[0].callback(p))
        self.assertIn("1D10 [7] = **7**", play.text_of(p.response.calls[0]))
        self.assertIsNotNone(p.response.calls[0][2]["view"].apply_button)     # the damage post's Apply follows
        self.assertEqual([("5",)], [tuple(r) for r in self.t.reader.execute(
            "SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'")])  # no second round
        i = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(i, self.roll_id))
        self.assertFalse(i.response.calls[0][2]["view"].damage_buttons)  # the tick can still be answered


if __name__ == "__main__":
    unittest.main()
