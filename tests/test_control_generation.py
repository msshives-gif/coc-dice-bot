"""Old controls on a new database, through the gateway and actual recovery."""
import asyncio
from unittest import mock

import discord

from apps.discord_bot.recovery import dead_buttons
from engine.discord import announcer, bot, controls, recovery
from engine.storage.generation import BARE_LIMIT, STAMP_WIDTH, raise_generation, read_generation
from engine.storage.one_tx import one_tx
from engine.text.i18n import render
from tests import test_buttons_after_restart as gateway, test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import FakeResponse, all_rows, check_controls


def incoming(custom, kind, actor, age=5):
    payload = gateway._press(custom, age)
    payload["member"]["user"]["id"] = str(actor)
    if kind == "form":
        payload.pop("message")
        payload["type"] = 5
        payload["data"] = dict(custom_id=custom, components=[])
    elif kind == "menu":
        payload["data"].update(component_type=3, values=["1"])
        payload["message"]["components"][0]["components"] = [dict(type=3, custom_id=custom, options=[])]
    return payload


class ControlGeneration(rs.KeeperAdjustBase):
    def test_gateway_faults_do_not_escape_or_dispatch_twice(self):
        state = self.bot._connection
        state.user = discord.ClientUser(state=state, data=gateway.BOT)
        store = state._view_store
        # The parser and live lookup deliberately depend on these discord.py internals.
        self.assertEqual(state.parsers["INTERACTION_CREATE"], state.parse_interaction_create)
        for index in (store._views, store._modals, store._dynamic_items):
            self.assertIsInstance(index, dict)
        self.assertTrue(callable(store.dispatch_view) and callable(store.dispatch_modal))
        custom = controls.stamped("live")
        send = self.enterContext(mock.patch.object(discord.InteractionResponse, "send_message"))
        dead = self.enterContext(mock.patch.object(self.bot, "dead_press"))
        view = self.enterContext(mock.patch.object(store, "dispatch_view"))
        form = self.enterContext(mock.patch.object(store, "dispatch_modal"))

        async def deliver(payload, expected):
            send.reset_mock()
            state.parse_interaction_create(payload)
            await asyncio.gather(*recovery._TASKS)
            if expected:
                send.assert_awaited_once()
                self.assertEqual(send.await_args.args[0], render(expected, "en"))
                self.assertTrue(send.await_args.kwargs["ephemeral"])
            else:
                send.assert_not_called()

        for kind in ("button", "form"):
            for value in (None, "", "unmarked", "!zzold"):
                self.arun(deliver(incoming(value, kind, rs.ALICE), "control_expired"))
            for missing in ("custom_id", "data"):
                payload = incoming(custom, kind, rs.ALICE)
                (payload if missing == "data" else payload["data"]).pop(missing)
                self.arun(deliver(payload, "control_expired"))
            bad = incoming(custom, kind, rs.ALICE)
            bad["data"].pop("components" if kind == "form" else "component_type")
            with self.assertLogs("cocbot", "ERROR"):
                self.arun(deliver(bad, "control_failed"))
        payload = incoming(custom, "button", rs.ALICE)
        with self.assertLogs("cocbot", "WARNING"):
            self.arun(deliver(dict(payload, type=77), None))
        with self.assertLogs("cocbot", "ERROR"), mock.patch.object(bot, "recovery", wraps=recovery) as boundary:
            boundary.admit.side_effect = RuntimeError
            self.arun(deliver(payload, "control_failed"))
            boundary.admit.assert_called_once()
            boundary.dispatch_control.assert_not_called()
        view.assert_not_called()
        form.assert_not_called()
        for kind, dispatch in (("button", view), ("form", form)):
            dispatch.side_effect = RuntimeError
            with self.assertLogs("cocbot", "ERROR"):
                self.arun(deliver(incoming(custom, kind, rs.ALICE), None))
            dispatch.assert_called_once()
        dead.assert_not_called()

    def test_raise_belongs_to_caller_and_never_wraps(self):
        old = read_generation(self.reader)
        self.assertEqual(old.stamp, "!00")
        self.assertEqual(raise_generation(self.reader).stamp, "!01")
        self.reader.rollback()
        self.assertEqual(read_generation(self.reader), old)
        with self.reader:
            advanced = raise_generation(self.reader, abandoned=35)
        self.assertEqual(advanced.stamp, "!10")
        self.assertEqual(advanced.lineage, old.lineage)
        with self.conn() as reopened:
            self.assertEqual(read_generation(reopened), advanced)
            with one_tx(reopened) as tx:
                self.assertEqual(raise_generation(tx, abandoned=1294).stamp, "!zz")
            with self.assertRaisesRegex(RuntimeError, "exhausted"), one_tx(reopened) as tx:
                raise_generation(tx)
            self.assertEqual(read_generation(reopened).number, 1295)

    def test_wire_boundary_and_live_form_without_message(self):
        async def run():
            view = announcer.View()
            button = discord.ui.Button(custom_id="v" * BARE_LIMIT)
            view.add_item(button)
            check_controls(view)
            self.assertEqual(len(view.to_components()[0]["components"][0]["custom_id"]), BARE_LIMIT + STAMP_WIDTH)
            button.custom_id = "v" * (BARE_LIMIT + 1)
            with self.assertRaises(ValueError):
                view.to_components()
            with self.assertRaisesRegex(AssertionError, "unstamped"):
                await FakeResponse().send_message(view=discord.ui.View().add_item(discord.ui.Button()))

            form = announcer.Modal(title="Name", custom_id="a" * 32)
            field = form.add_text("Name")
            await FakeResponse().send_modal(form)
            state = self.bot._connection
            state.user = discord.ClientUser(state=state, data=gateway.BOT)
            state.store_view(form)
            done = asyncio.Event()

            async def submit(it):
                seen.append((it.data["custom_id"], field.value))
                done.set()

            seen = []
            form.on_submit = submit
            payload = incoming(form.custom_id, "form", rs.ALICE)
            payload["data"]["components"] = [{"type": 1, "components": [
                {"type": 4, "custom_id": field.custom_id, "value": "Ada"}]}]
            state.parse_interaction_create(payload)
            await asyncio.wait_for(done.wait(), timeout=2)
            self.assertEqual(seen, [("a" * 32, "Ada")])
        self.arun(run())

    def test_old_numbers_exist_but_only_current_controls_reach_recovery(self):
        self.adjust(hp="-1")
        play.feed(0, 8)
        roll = self.it(rs.ALICE, rs.TABLE)
        self.arun(self.bot.tree.get_command("check").callback(roll, "STR"))
        press = self.it(rs.ALICE, rs.TABLE)
        self.arun(roll.response.calls[0][2]["view"].push_button.callback(press))
        question = controls.bare(press.response.calls[0][1][0].custom_id)
        self.assertEqual(self.q("SELECT status FROM questions WHERE question_id=?", question.split(":")[1]),
                         [("open",)])
        rid, = self.q("SELECT roll_id FROM rolls ORDER BY roll_id DESC LIMIT 1")[0]
        event, = self.q("SELECT event_id FROM campaign_events WHERE kind='resource' LIMIT 1")[0]
        token = "af" * 16
        screen = f"screen:edit:{rs.TABLE}:{self.ada_id}::{token}"
        controls_by_kind = {
            "button": (token, question, f"roll:{rid}:{token}", f"against:{rid}:{token}",
                       f"opposed_luck:{rid}:{token}", f"opposed_damage:{rid}:{token}",
                       f"fight_back:{rid}:{token}", f"concealed:{rid}", f"set.luck:{rid}",
                       f"san.reduce:{rid}:{event}", f"san.talent:{event}:{rid}", screen,
                       f"tr3_adjust:{roll.id}:set", f"tr3_adjust:{roll.id}:cancel"),
            "menu": (token, question, f"fight_back:{rid}:{token}", f"set.luck:{rid}", screen),
            "form": (token, question, f"against:{rid}:{token}", f"fight_back:{rid}:{token}",
                     f"san.resilient:{rid}:{event}:{token}", screen),
        }
        old = read_generation(self.reader)
        with self.reader:
            current = raise_generation(self.reader)
        self.enterContext(mock.patch.object(controls, "active", current))
        state = self.bot._connection
        state.user = discord.ClientUser(state=state, data=gateway.BOT)
        calls = []

        async def send(response, content=None, **kw):
            check_controls(kw.get("view"))
            calls.append((content, kw.get("ephemeral")))

        async def edit(response, **kw):
            edits.append(kw)
            response._response_type = discord.InteractionResponseType.message_update

        edits = []
        for obj, method, callback in ((discord.InteractionResponse, "edit_message", edit),
                                      (discord.InteractionResponse, "send_message", send),
                                      (discord.Webhook, "send", send)):
            self.enterContext(mock.patch.object(obj, method, callback))

        async def deliver(payload):
            calls.clear()
            state.parse_interaction_create(payload)
            await asyncio.gather(*recovery._TASKS, *dead_buttons._TASKS)

        async def exercise(prefix):
            for actor in (rs.ALICE, rs.KEEPER, 555000):
                for kind, ids in controls_by_kind.items():
                    for custom in ids:
                        await deliver(incoming(prefix + custom, kind, actor))
                        if prefix != current.stamp:
                            self.assertEqual(calls, [(render("control_expired", "en"), True)])
                        else:
                            self.assertEqual(len(calls), 1, (actor, kind, custom))
                            self.assertTrue(calls[0][1])
                            self.assertNotEqual(calls[0][0], render("control_expired", "en"))
                            self.assertEqual(route.call_args.args[1].data["custom_id"], custom)

        before = all_rows(self.reader)
        with mock.patch.object(state._view_store, "dispatch_view") as view, \
                mock.patch.object(state._view_store, "dispatch_modal") as form, \
                mock.patch.object(self.bot, "dead_press") as dead:
            for prefix in ("", old.stamp):
                self.arun(exercise(prefix))
                self.assertEqual(all_rows(self.reader), before)
            recent = incoming(question, "button", rs.KEEPER, age=-1)
            recent["locale"] = "zh-CN"
            with self.assertLogs("engine.discord.recovery", "ERROR"):
                self.arun(deliver(recent))
            self.assertEqual(calls, [(render("control_expired", "zh"), True)])
            self.assertEqual(all_rows(self.reader), before)
            view.assert_not_called()
            form.assert_not_called()
            dead.assert_not_called()
            self.assertFalse(edits)
        with mock.patch.object(self.bot, "dead_press", wraps=self.bot.dead_press) as route:
            self.arun(exercise(current.stamp))
            # The journal's roll prefix must not divert a dead button away from this game.
            self.arun(deliver(incoming(current.stamp + "jr:unknown", "button", rs.ALICE)))
            self.assertEqual(calls, [("Use `/rolls roll:<number>` in the original channel. If the action is missing, "
                                      "ask the Keeper to settle it.\nThe bot restarted. Keep the original result, "
                                      "don’t reroll.", True)])
