"""Buttons that died with a restart (apps/discord_bot/recovery/dead_buttons.py).

Presses go in through discord.py's own ConnectionState.parse_interaction_create, as the gateway delivers them; only the
HTTP calls are replaced by recorders."""
from __future__ import annotations

from tests.fakes import press_offer, submit_offer
import asyncio
import datetime
import unittest
from unittest import mock
from types import SimpleNamespace

import discord
from discord.utils import snowflake_time, time_snowflake, utcnow

from tests import test_pulp_discord_play as play
from tests import test_weapon_combat as cb          # the module, so its tests are not collected again here
from tests.fakes import set_input
from tests.test_keeper_adjust import ALICE, CAROL, ERIN, GUILD, KEEPER, TABLE
from engine.discord.bot import GameBot, register_commands
from engine.discord.controls import bare, stamped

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
        self.bot = GameBot(db_path=self.t.db)                                  # the process after the restart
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
            button = discord.ui.Button(label="live", custom_id=stamped("screen:occupation:123:4:Private Job:abc"))

            async def answer(interaction):
                live.stop()                     # leaves the store before its first await, as many views do
                await interaction.response.send_message("live")
            button.callback = answer
            live.add_item(button)
            payload = _press(button.custom_id, 0)
            # Simulate a late interaction, independent of the post's age. This callback
            # bypasses announcer.View, so only a working gateway observer can see it.
            payload["id"] = str(time_snowflake(utcnow() - datetime.timedelta(seconds=5)))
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
            with self.assertLogs("engine.discord.response_watch", level="WARNING") as timing:
                live_calls = self.t.arun(run())
        self.assertEqual(len(timing.records), 1)
        self.assertIn("screen:occupation", timing.output[0])
        self.assertNotIn("Private Job", timing.output[0])
        self.assertEqual([("send", "live")], live_calls)                       # one answer, the view's own
        self.assertEqual(("edit", {"view": None}), calls[0])                    # the dead buttons go
        self.assertEqual("followup", calls[1][0])
        self.assertIn("restart", calls[1][1])
        # The post shows no roll footer (a random id, no embed): no roll is known, so neither a number nor
        # "don't reroll" is given, only where to look.
        self.assertIn("look in `/rolls`", calls[1][1])
        self.assertNotIn("/check", calls[1][1])
        self.assertIn("no longer works", calls[1][1])
        self.assertNotIn("/keeper", calls[1][1])
        self.assertEqual(2, len(calls))

    def test_keeper_expiry_warning_precedes_console_pointer(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        form = play.it(KEEPER, TABLE)
        form.type = discord.InteractionType.modal_submit
        form.data = {"custom_id": "old-form"}
        self.t.arun(reply(self.bot, form))
        warning, pointer = play.text_of(form.response.calls[0]).splitlines()
        self.assertIn("without saving", warning)
        self.assertIn("/keeper panel", pointer)

        old = SimpleNamespace(created_at=utcnow() - datetime.timedelta(minutes=5), embeds=[])
        for action in ("set", "cancel"):
            press = play.it(CAROL, TABLE, message=old)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": f"tr3_adjust:1:{action}"}
            self.t.arun(reply(self.bot, press))
            warning, pointer = press.followup.calls[0][0][0].splitlines()
            self.assertIn("confirmation expired", warning)
            self.assertIn("/keeper panel", pointer)

    def test_concealed_post_survives_restart_but_only_one_copy_can_publish(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.keeper.sheet_and_check import check_command
        from apps.discord_bot.keeper.roster_views import render_roster
        from apps.discord_bot.posts.panels import Ctx

        play.feed(7, 2)
        original = play.it(KEEPER, TABLE)
        self.t.arun(check_command(self.t.db, original, "Ada", "Handgun", "regular", 0, 0, None))
        old = original.response.calls[0][2]["view"]
        ctx = Ctx(self.t.db, KEEPER, GUILD, "en", TABLE)
        self.assertNotIn("Post it", render_roster(ctx, self.t.cid)[0].description)
        message = SimpleNamespace(created_at=utcnow(), embeds=[])
        dead = play.it(KEEPER, TABLE, message=message)
        dead.type = discord.InteractionType.component
        dead.data = {"custom_id": bare(old.post_button.custom_id)}
        self.t.arun(reply(self.bot, dead))
        code = self.t.reader.execute("SELECT shown_id FROM tests WHERE test_id=?", (old.roll_id,)).fetchone()[0]
        self.assertIn(f"/rolls code:{code}", dead.followup.calls[0][0][0])
        restored = dead.followup.calls[0][1]["view"]

        def detail(actor, channel):
            i = play.it(actor, channel)
            self.t.arun(self.bot.tree.get_command("rolls").callback(i, code=code))
            return i.response.calls[0][2]

        hidden = detail(ALICE, TABLE)
        self.assertNotIn("embed", hidden)
        self.assertNotIn("view", hidden)
        self.assertNotIn("view", detail(KEEPER, TABLE + 1))
        copy = detail(KEEPER, TABLE)["view"]
        press = play.it(KEEPER, TABLE)
        press.edit_original_response = mock.AsyncMock()
        self.t.arun(restored.post_button.callback(press))
        self.assertIn("27", press.followup.calls[0][1]["embed"].description)
        again = play.it(KEEPER, TABLE)
        self.t.arun(copy.post_button.callback(again))
        self.assertIn("already been posted", play.text_of(again.response.calls[0]))
        self.assertFalse(again.followup.calls)

    def test_split_shots_finish_after_restart(self):
        with self.t.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 (3)' WHERE name='.38 revolver'")
            c.commit()
        shot = self.t.check("Handgun", 1, 2, 0, 5, 5, 0, 3, 7, shots=2, weapon=".38 revolver")
        post = shot.response.calls[0][2]["view"]
        rid = self.t.reader.execute("SELECT roll_id FROM combat_damage WHERE damage_id=?", (post.damage_id,)).fetchone()[0]

        # An old shooter's picker must not take the Keeper's buttons off the damage post.
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.posts.questions import posted
        post.set_luck_button.custom_id = "old-picker"
        message = SimpleNamespace(id=861, created_at=utcnow(), embeds=[], edit=mock.AsyncMock(),
                                  components=[discord.ActionRow(row) for row in post.to_components()])
        posted(post, message)

        def dead(actor, button):
            press = play.it(actor, TABLE, message=message)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": bare(button.custom_id), "component_type": 2}
            if button is post.apply_button:
                from engine.discord import decisions
                press.client = self.bot
                self.t.arun(decisions.restore(press, press.data["custom_id"]))
            else:
                self.t.arun(reply(self.bot, press))
            self.assertEqual(press.response.calls[0][0], "send_message")
            return press.response.calls[0][2].get("view")

        dead(ALICE, post.set_luck_button)
        recovered = dead(KEEPER, post.apply_button)

        def pick(view, iid):
            press = play.it(KEEPER, TABLE)
            self.t.arun(press_offer(view.apply_button, press))
            menu = press.response.calls[0][2]["view"]
            menu.select._values = [str(iid)]
            who = play.it(KEEPER, TABLE)
            self.t.arun(menu.select.callback(who))
            return who.response.calls[0][2].get("view")

        def reopen():
            i = play.it(KEEPER, TABLE)
            self.t.arun(self.bot.tree.get_command("rolls").callback(i, rid))
            return i.response.calls[0]

        recovered.select._values = [str(self.t.ada_id)]
        target = play.it(KEEPER, TABLE)
        self.t.arun(recovered.select.callback(target))
        hits = target.response.calls[0][2]["view"]
        hits.select._values = ["1"]
        self.t.arun(hits.select.callback(play.it(KEEPER, TABLE)))
        with self.t.reader as conn:
            conn.execute("UPDATE question_records SET asked_at=datetime('now','-3 hours') WHERE object_id=?", (post.damage_id,))
        panel = self.t.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertEqual(panel.count("hits left to apply"), 1)
        with self.t.reader as conn:
            conn.execute("UPDATE question_records SET asked_at=datetime('now','-25 hours') "
                         "WHERE object_id=? AND kind='damage.post'", (post.damage_id,))
        panel = self.t.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertNotIn("hits left to apply", panel)
        recovered = reopen()[2]["view"]
        press = play.it(KEEPER, TABLE)
        self.t.arun(press_offer(recovered.armour_button, press))
        form = press.response.calls[0][1][0]
        self.t.arun(submit_offer(form, play.it(KEEPER, TABLE), points="2"))
        pick(recovered, self.t.erin_id)
        self.assertEqual(self.t.values(self.t.erin_id)[0], 19)  # 7 less 2
        finished = reopen()
        self.assertNotIn("view", finished[2])
        self.assertIn("Ada", play.text_of(finished))
        self.assertIn("Erin", play.text_of(finished))

    def test_shooter_recovers_luck_on_the_second_shot_and_updates_the_post_once(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.posts.questions import posted
        with self.t.conn() as c:
            c.execute("UPDATE investigator_weapons SET attacks='1 (3)' WHERE name='.38 revolver'")
            c.commit()
        shots = self.t.check("Handgun", 1, 4, 3, 5, 1, 4, 3, 7, shots=2, weapon=".38 revolver")
        view = shots.response.calls[0][2]["view"]
        post = cb.Message()
        post.id, post.created_at = 10001, utcnow()
        posted(view, post)
        view.stop()
        dead = play.it(ALICE, TABLE, message=post)
        dead.type = discord.InteractionType.component
        dead.data = {"custom_id": bare(view.set_luck_button.custom_id)}
        self.t.arun(reply(self.bot, dead))
        detail = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(detail, self.roll_id + 2))
        menus = []
        for source in (dead, detail):
            click = play.it(ALICE, TABLE)
            self.t.arun(source.response.calls[0][2]["view"].set_luck_button.callback(click))
            picker = click.response.calls[0][2]["view"]
            picker.select._values = [str(self.roll_id + 2)]
            chosen = play.it(ALICE, TABLE)
            self.t.arun(picker.select.callback(chosen))
            menus.append(chosen.response.calls[0][2]["view"])
        for menu in menus:
            self.t.arun(menu.option_buttons[0].callback(play.it(ALICE, TABLE)))
        self.assertIn("41 → 30 🍀11", post.edits[-1]["content"])
        self.assertEqual(self.t.values()[3], 39)

    def test_expired_editor_reopens_the_named_draft_and_checks_ownership(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.characters.service import InvestigatorService
        with self.t.conn() as c:
            draft = InvestigatorService(c).create(ALICE, "Morgan")
        _, panel = render_panel(Ctx(self.t.db, ALICE, GUILD, "en", TABLE), draft.id)

        def restart(uid):
            old = SimpleNamespace(created_at=utcnow(), embeds=[])
            press = play.it(uid, TABLE, message=old)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": bare(panel.bio_button.custom_id)}
            self.t.arun(reply(self.bot, press))
            return press.followup.calls[0]

        self.assertNotIn("embed", restart(ERIN)[1])
        args, restored = restart(ALICE)
        self.assertIn("/character edit", args[0])
        self.assertIn("Morgan", restored["embed"].title)
        press = play.it(ALICE, TABLE)
        self.t.arun(restored["view"].bio_button.callback(press))
        self.assertEqual("Morgan", press.response.calls[0][1][0].name_input.default)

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
        spend = play.it(ALICE, TABLE, message=private)
        before = self.t.values()[3]
        self.t.arun(menu.option_buttons[0].callback(spend))
        self.assertEqual(before - 5, self.t.values()[3])
        (warning, flags), (args, options), (change, _) = spend.followup.calls
        self.assertTrue(flags["ephemeral"])
        self.assertIn(f"/rolls roll:{rid}", warning[0])
        self.assertIn("(-5)", change[0])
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
        from tests.fakes import set_input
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
        submit = play.it(ALICE, TABLE, message=private)
        self.t.arun(modal.on_submit(submit))
        post = submit.followup.calls[0][1]
        self.assertFalse(post.get("ephemeral"))
        self.assertIn(f"pushes roll #{rid}", post["content"])
        self.assertIn("SUCCESS", post["embed"].title)
        self.assertIsNotNone(post["view"].heal_button)
        private.edit.assert_not_awaited()
        self.assertEqual(submit.response.calls[0][0], "edit_message")
        self.assertIn(str(rid + 1), submit.response.calls[0][2]["embed"].description)
        self.assertTrue(submit.followup.calls[-1][1]["ephemeral"])  # no address for the public post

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
