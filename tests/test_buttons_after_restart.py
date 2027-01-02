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
        self.post = roll.response.calls[0][2]["view"]
        self.embed = roll.response.calls[0][2]["embed"]
        self.old = self.post.damage_buttons[0].custom_id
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
            calls.append(("send", content, kw.get("ephemeral")))
            resp._response_type = discord.InteractionResponseType.channel_message

        async def follow(hook, content=None, **kw):
            calls.append(("followup", content, kw.get("ephemeral")))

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
            public = calls[:]
            calls.clear()
            payload = _press(self.old, 5)
            payload["message"]["flags"] = 64
            self.bot._connection.parse_interaction_create(payload)
            await asyncio.sleep(0.2)
            return live_calls, public

        with mock.patch.object(discord.InteractionResponse, "edit_message", edit), \
                mock.patch.object(discord.InteractionResponse, "send_message", send), \
                mock.patch.object(discord.Webhook, "send", follow):
            with self.assertLogs("engine.discord.response_watch", level="WARNING") as timing:
                live_calls, public = self.t.arun(run())
        self.assertEqual(len(timing.records), 1)
        self.assertIn("screen:occupation", timing.output[0])
        self.assertNotIn("Private Job", timing.output[0])
        self.assertEqual([("send", "live", None)], live_calls)                       # one answer, the view's own
        self.assertEqual(public, [("send", calls[1][1], True)])
        self.assertEqual("edit", calls[0][0])
        self.retired(calls[0][1])
        self.assertEqual(("followup", True), (calls[1][0], calls[1][2]))
        self.assertIn("restart", calls[1][1])
        # The post shows no roll footer (a random id, no embed): no roll is known, so neither a number nor
        # "don't reroll" is given, only where to look.
        self.assertNotIn("/rolls", calls[1][1])
        self.assertIn("original command", calls[1][1])
        self.assertNotIn("/check", calls[1][1])
        self.assertIn("Nothing was saved by this press.", calls[1][1])
        self.assertNotIn("/keeper", calls[1][1])
        self.assertEqual(2, len(calls))

    def test_keeper_expiry_warning_precedes_console_pointer(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        form = play.it(KEEPER, TABLE)
        form.type = discord.InteractionType.modal_submit
        form.data = {"custom_id": "old-form"}
        self.t.arun(reply(self.bot, form))
        warning, direction, pointer = play.text_of(form.response.calls[0]).splitlines()
        self.assertIn("Nothing was saved by this press.", warning)
        self.assertIn("Reopen the form", direction)
        self.assertIn("/keeper panel", pointer)

        old = SimpleNamespace(created_at=utcnow() - datetime.timedelta(minutes=5), embeds=[])
        for action in ("set", "cancel"):
            press = play.it(CAROL, TABLE, message=old)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": f"tr3_adjust:1:{action}"}
            self.t.arun(reply(self.bot, press))
            warning, direction, pointer = play.text_of(press.response.calls[0]).splitlines()
            self.assertIn("Nothing was saved by this press.", warning)
            self.assertIn("/adjust", direction)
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
        message = SimpleNamespace(created_at=utcnow(), embeds=[], flags=SimpleNamespace(ephemeral=True))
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
            (kind, _, options), = press.response.calls
            self.assertEqual(kind, "send_message")
            self.assertTrue(options["ephemeral"])
            self.assertFalse(press.followup.calls)
            message.edit.assert_not_awaited()
            return options.get("view")

        dead(ERIN, post.set_luck_button)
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

        # After restart only a partial address survives. The edit response
        # supplies the visibility for the Keeper decision on the redrawn card.
        from apps.discord_bot.play.rolls import luck_offers
        from apps.discord_bot.posts.questions import QuestionView
        from cocbot.campaigns import questions
        from cocbot.rolls.service import RollService
        full = SimpleNamespace(id=9012, channel=SimpleNamespace(id=TABLE),
                               flags=SimpleNamespace(ephemeral=False), edit=mock.AsyncMock())
        address = SimpleNamespace(id=full.id, channel=full.channel, edit=mock.AsyncMock(return_value=full))
        menu = SimpleNamespace(db_path=self.t.db, display_name="Ada", lang="en", extra_lines=())
        card = QuestionView()
        card.add_item(discord.ui.Button(label="Keeper"))
        card.ask(self.t.db, "loss", "keeper", campaign=self.t.cid, roll=self.roll_id, channel=TABLE)
        roll = RollService(self.t.reader)._get(self.roll_id)
        with mock.patch.object(luck_offers, "public_target", return_value=address), mock.patch(
                "apps.discord_bot.play.rolls.roll_actions.current_card", return_value=(discord.Embed(), card)):
            self.t.arun(luck_offers.update_public(menu, play.it(ALICE, TABLE), roll, None))
        saved = questions.get(self.t.reader, card.question_id)
        self.assertEqual(dict(channel=str(TABLE), message=str(full.id), visibility="public", recipient=None),
                         saved["snapshot"]["delivery"])

    def retired(self, options):
        self.assertEqual(set(options), {"view"})  # No write of stale content or embeds.
        status, = options["view"].children
        self.assertTrue(status.disabled)
        self.assertEqual(status.label, "Out of date. Continue below.")

    def test_expired_editor_reopens_the_named_draft_and_checks_ownership(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.characters.service import InvestigatorService
        with self.t.conn() as c:
            draft = InvestigatorService(c).create(ALICE, "Morgan")
        _, panel = render_panel(Ctx(self.t.db, ALICE, GUILD, "en", TABLE), draft.id)

        def restart(uid, *, reader=ALICE, direct=False, group=False, legacy=False):
            old = SimpleNamespace(created_at=utcnow(), embeds=[], flags=SimpleNamespace(ephemeral=not direct),
                                  interaction_metadata=SimpleNamespace(user=SimpleNamespace(id=reader)))
            if direct or group:
                old.channel = SimpleNamespace(type=discord.ChannelType.group if group else discord.ChannelType.private)
            if legacy:
                old.interaction, old.interaction_metadata = old.interaction_metadata, SimpleNamespace(user=None)
            press = play.it(uid, TABLE, message=old)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": bare(panel.bio_button.custom_id)}
            self.t.arun(reply(self.bot, press))
            (kind, args, options), = press.response.calls
            if group or (reader is not None and uid != reader):
                self.assertEqual("send_message", kind)
                self.assertTrue(options["ephemeral"])
                self.assertFalse(press.followup.calls)
                return args, options
            self.assertEqual("edit_message", kind)
            if direct:
                self.assertEqual(options, {"view": None})
            else:
                self.retired(options)
            result, = press.followup.calls
            return result

        self.assertNotIn("embed", restart(ERIN)[1])
        self.assertNotIn("embed", restart(ERIN, direct=True)[1])
        self.assertNotIn("embed", restart(ERIN, legacy=True)[1])
        restart(ALICE, direct=True, group=True)
        for reader, direct in ((None, True), (None, False), (ALICE, True)):
            self.assertIn("Morgan", restart(ALICE, reader=reader, direct=direct)[1]["embed"].title)
        args, restored = restart(ALICE)
        self.assertIn("/character edit", args[0])
        self.assertIn("Morgan", restored["embed"].title)
        press = play.it(ALICE, TABLE)
        self.t.arun(restored["view"].bio_button.callback(press))
        bio = press.response.calls[0][1][0]
        self.assertEqual("Morgan", bio.name_input.default)

        # A legacy form has no trustworthy sheet address. Return only the
        # sender's text, never the active sheet or another person's draft.
        lost = play.it(ERIN, TABLE)
        lost.client = self.bot
        lost.type = discord.InteractionType.modal_submit
        lost.data = {"custom_id": "a" * 32, "components": [
            {"components": [{"type": 4, "value": "Norwegian"}]},
            {"component": {"type": 3, "values": ["obsolete"]}}]}
        self.t.arun(reply(self.bot, lost))
        (kind, args, options), = lost.response.calls
        self.assertEqual("send_message", kind)
        self.assertTrue(options["ephemeral"])
        self.assertFalse(options.get("view") or options.get("embed"))
        self.assertIn("Nothing was saved by this press.\n"
                      "Enter it again using the directions below.\n> Norwegian\n", args[0])
        for command in ("/pulp talents", "/character edit", "/character create"):
            self.assertIn(command, args[0])
        self.assertNotIn("obsolete", args[0])
        source = SimpleNamespace(components=[SimpleNamespace(children=[SimpleNamespace(label="Type it…")])])
        award = play.it(ERIN, TABLE, message=source)
        award.client, award.type, award.data = self.bot, lost.type, lost.data
        self.t.arun(reply(self.bot, award))
        (kind, args, options), = award.response.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("> Norwegian\nUse `/pulp talents`", args[0])
        self.assertNotIn("/character edit", args[0])

        # The queued naming path runs before discord.py checks a form.
        from apps.discord_bot.creation.specialization_views import SpecNameModal
        parent = SimpleNamespace(ctx=Ctx(self.t.db, ALICE, GUILD, "en", TABLE), private_recipient=ALICE,
                                 family="language_foreign", defer_name=True, edition=mock.Mock())
        queued = SpecNameModal(parent)
        peer = play.it(ERIN, TABLE)
        self.t.arun(queued._scheduled_task(peer))
        parent.edition.claim.assert_not_called()
        (kind, args, options), = peer.response.calls
        self.assertEqual("send_message", kind)
        self.assertTrue(options["ephemeral"])

        # An old warning still belongs to the account it was delivered to,
        # even if the draft is now owned by the other account.
        custom = f"screen:share:{TABLE}:{draft.id}:editor.{ALICE}:" + "a" * 22
        old = SimpleNamespace(created_at=utcnow(), embeds=[], flags=SimpleNamespace(ephemeral=True),
                              components=[SimpleNamespace(children=[SimpleNamespace(custom_id=custom)])])

        def warning(uid, *, reader=ALICE, allowed=False):
            press = play.it(uid, TABLE, message=old)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": custom}
            self.t.arun(reply(self.bot, press))
            (kind, args, options), = press.response.calls
            if uid == reader:
                self.assertEqual("edit_message", kind)
                self.retired(options)
                (args, options), = press.followup.calls
            else:
                self.assertEqual([], press.followup.calls)
                self.assertEqual("send_message", kind)
            self.assertTrue(options["ephemeral"])
            if allowed:
                self.assertEqual(["Open build here", "Cancel"], [b.label for b in options["view"].children])
            else:
                self.assertFalse(options.get("view"))
                self.assertTrue(args[0])

        warning(ERIN)
        warning(ALICE, allowed=True)
        with self.t.conn() as c:
            c.execute("UPDATE characters SET owner=? WHERE character_id=?", (str(ERIN), draft.id))
            c.commit()
        warning(ERIN)
        warning(ALICE)
        old.components[0].children[0].label = "Cancel"
        warning(ALICE)  # The transferred sheet cannot replace the matching reader's old warning.
        warning(ERIN)
        old.components[0].children[0].label = "Open build here"
        from engine.discord import sheet_open
        for key in (bare(bio.custom_id), f"screen:jrows:{TABLE}:{draft.id}:{ALICE}.1.0.0:abc"):
            submit = play.it(ALICE, TABLE)
            submit.client, submit.type = self.bot, discord.InteractionType.modal_submit
            submit.data = {"custom_id": key, "components": [{"component": {"type": 4, "value": word}}
                                                            for word in ("Cedar", "Rain")]}
            with mock.patch("engine.discord.sheets.draw", side_effect=AssertionError("transferred sheet")):
                self.t.arun(sheet_open.restore(submit, key))
            (method, args, reply_options), = submit.response.calls
            self.assertEqual(method, "send_message")
            self.assertTrue(reply_options["ephemeral"])
            self.assertFalse(reply_options.get("view") or reply_options.get("embed"))
            self.assertIn("> Cedar\n> Rain", args[0])
            self.assertNotIn("Morgan", args[0])
        custom = f"screen:share:{TABLE}:{draft.id}:editor.{ERIN}:" + "b" * 22
        old.components[0].children[0].custom_id = custom
        warning(ERIN, reader=ERIN, allowed=True)

        # Two offers shared one private receipt. Ending one campaign
        # must neither revive that Join nor close the other one.
        from apps.discord_bot.campaigns.join_views import JoinOfferView
        from cocbot.campaigns.service import CampaignService
        from engine.table.lifecycle import end
        from engine.text.i18n import render
        with self.t.conn() as c:
            svc = CampaignService(c)
            closed = svc.create(KEEPER, "Old", guild_id=GUILD)
            active = svc.create(KEEPER, "New", guild_id=GUILD)
            named = svc.create(KEEPER, str(closed.id), guild_id=GUILD)
            svc.invite(KEEPER, named.id, ALICE)
        menu = JoinOfferView(Ctx(self.t.db, ALICE, GUILD, "en", TABLE), self.t.ada_id, [closed, active])
        old.components = [SimpleNamespace(children=list(menu.children))]
        with self.t.conn() as c:
            end(c, KEEPER, closed.id)
        from apps.discord_bot.sheet.editor import CreateModal
        for destination in (closed.id, None):
            create = CreateModal(Ctx(self.t.db, ALICE, GUILD, "en", TABLE), campaign_id=destination)
            submit = play.it(ALICE, TABLE)
            submit.client, submit.type = self.bot, discord.InteractionType.modal_submit
            submit.data = {"custom_id": bare(create.custom_id), "components": [{"component": {
                "custom_id": create.name_input.custom_id, "type": 4, "value": "Cedar"}}]}
            self.t.arun(reply(self.bot, submit))
            (kind, args, options), = submit.response.calls
            self.assertTrue(options["ephemeral"])
            self.assertIn("> Cedar", args[0])
            retry = play.it(ALICE, TABLE)
            retry.client = self.bot
            self.t.arun(options["view"].children[0].callback(retry))
            (kind, args, options), = retry.response.calls
            if destination:
                self.assertTrue(options["ephemeral"])
                self.assertIn("Choose a campaign again", args[0])
            else:
                self.assertEqual(kind, "send_modal")
                self.assertIsNone(args[0].campaign_id)
        press = play.it(ALICE, TABLE, message=old)
        press.type = discord.InteractionType.component
        press.client = self.bot
        press.data = {"custom_id": bare(menu.join_button.custom_id), "component_type": 2}
        self.t.arun(reply(self.bot, press))
        (kind, args, options), = press.response.calls
        self.assertEqual("edit_message", kind)
        (answer, sent), = press.followup.calls
        self.assertTrue(sent["ephemeral"])
        self.assertEqual(render("fxcc_ended", "en"), answer[0])
        self.assertEqual(["Join New"], [b.label for b in options["view"].children
                                        if getattr(b, "label", "").startswith("Join ")])

        # With only the stored address, leave this post alone and give the owner a usable private offer.
        old.components = []
        retry = play.it(ALICE, TABLE, message=old)
        retry.type, retry.client = discord.InteractionType.component, self.bot
        retry.data = {"custom_id": bare(menu.children[1].custom_id), "component_type": 2}
        self.t.arun(reply(self.bot, retry))
        (kind, args, options), = retry.response.calls
        self.assertEqual("send_message", kind)
        self.assertTrue(options["ephemeral"])
        self.assertIn("haven’t joined yet", args[0])
        offer = options["view"].join_button
        self.assertEqual("Join New", offer.label)
        self.assertFalse(offer.disabled)
        self.assertEqual(bare(menu.children[1].custom_id).split(":")[:2], bare(offer.custom_id).split(":")[:2])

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

    def test_dead_press_never_changes_a_post_others_can_see(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        from engine.text.i18n import label, render

        button = self.post.damage_buttons[0]
        message = SimpleNamespace(created_at=utcnow(), embeds=[self.embed], edit=mock.AsyncMock(),
                                  content="Ada hit", flags=SimpleNamespace(ephemeral=False),
                                  components=[SimpleNamespace(children=[button])])

        def press(actor, item):
            it = play.it(actor, TABLE, message=message)
            it.type = discord.InteractionType.component
            it.data = {"custom_id": bare(item.custom_id), "component_type": 2}
            self.t.arun(reply(self.bot, it))
            (kind, args, options), = it.response.calls
            self.assertEqual(kind, "send_message")
            self.assertTrue(options["ephemeral"])
            self.assertFalse(it.followup.calls)
            message.edit.assert_not_awaited()
            self.assertEqual(message.content, "Ada hit")
            return args[0], options.get("view")

        for actor in (ERIN, KEEPER, ALICE):
            with self.subTest(actor=actor):
                text, view = press(actor, button)
                if actor == ERIN:
                    self.assertEqual(text, "⚠️ " + render("refuse_actor", "en"))
                    self.assertIsNone(view)
                elif actor == ALICE:
                    self.assertIn("Ignore the old button still on the post.", text)
                    damage, = view.children
                    self.assertEqual(damage.label, button.label)
                    self.assertFalse(damage.disabled)
                else:
                    self.assertIn("/keeper panel", text)
                    self.assertIsNone(view)
        with self.subTest(action="understanding"):
            use = SimpleNamespace(label=label("fx18w_use", "en", 80), custom_id="a" * 32)
            message.components[0].children = [use]
            self.assertIn("/pulp talents", press(ERIN, use)[0])
        self.assertIn(self.post.tick_button, self.post.children)
        self.assertIn(self.post.luck_button, self.post.children)
        message.components = [discord.ActionRow(row) for row in self.post.to_components()]
        self.assertEqual(press(ERIN, button), ("⚠️ " + render("refuse_actor", "en"), None))
        with mock.patch("engine.discord.replies.language", return_value="zh"):
            self.assertEqual(press(ERIN, button), ("⚠️ 此项属于其他人。", None))
            self.assertIn("请忽略原帖上保留的旧按钮。", press(ALICE, button)[0])
        damage, = press(ALICE, button)[1].children
        self.assertEqual(damage.label, button.label)
        self.assertFalse(damage.disabled)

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
        from apps.discord_bot.recovery.dead_buttons import reply
        message = SimpleNamespace(created_at=utcnow(), embeds=[self.embed], flags=SimpleNamespace(ephemeral=False),
                                  components=[discord.ActionRow(row) for row in self.post.to_components()])
        for actor in (KEEPER, ALICE, ERIN):
            press = play.it(actor, TABLE, message=message)
            press.type = discord.InteractionType.component
            press.data = {"custom_id": bare(self.old), "component_type": 2}
            self.t.arun(reply(self.bot, press))
            (kind, args, options), = press.response.calls
            self.assertTrue(options["ephemeral"])
            self.assertEqual("1D10 [7] = **7**" in args[0], actor != ERIN)
            self.assertFalse(press.followup.calls)
        self.assertEqual([("5",)], [tuple(r) for r in self.t.reader.execute(
            "SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'")])  # no second round
        i = play.it(ALICE, TABLE)
        self.t.arun(self.bot.tree.get_command("rolls").callback(i, self.roll_id))
        self.assertFalse(i.response.calls[0][2]["view"].damage_buttons)  # the tick can still be answered


if __name__ == "__main__":
    unittest.main()
