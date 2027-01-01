"""Run a single recorded interaction, including interleaved presses and transport failures."""
import asyncio
from contextlib import closing, nullcontext
from contextvars import copy_context
import datetime as dt
import functools
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

import discord

import screens


class Dispatch:
    async def perform(self, who, action, feed=()):
        from driver import Options, command, interrupted, unpack

        r = self.r
        host = getattr(r, "host", None)
        # The universal client alternates scenarios in one interpreter. Restore
        # this scenario's stream before dispatch, including after a restart.
        if host and (shown := sys.modules.get("engine.table.shown_ids")):
            shown.set_code_source(self.code_source)
        self.actor = self.uid(who)
        if self.added and self.recording:
            action["permissions"] = self.grants.get(self.actor, 0)
            if self.place:
                action["place"] = self.place
        self.action = dict(action, feed=list(feed), channel=self.ch, guild=r.play.GUILD, setup=self.setup)
        self.setup = []
        self.send_faults = []
        self.hits.clear()
        self.last_target = None
        self.reader.hits.clear()
        self.previous = self.bot
        msg = None
        normalize = self.reader.ids.text

        if "delete_post" in action:
            async def invoke(i):
                view, post, _ = self.locate(action["delete_post"], normalize)
                event = "on_raw_bulk_message_delete" if action["bulk"] else "on_raw_message_delete"
                payload = (SimpleNamespace(message_ids={post.id, 999999}) if action["bulk"]
                           else SimpleNamespace(message_id=post.id))
                if view.is_finished():
                    raise ValueError("receiver already stopped")
                if host:
                    await host.delete(self, i, post, action["bulk"])
                for callback in () if host else self.bot.extra_events[event]:
                    await callback(payload)
                    self.hits.add(("called", "listener:" + callback.__module__ + "." + callback.__name__ + "." + event))
                if not view.is_finished():
                    raise ValueError("deletion left a live receiver")
                await post.delete()
        elif "join_posts" in action:
            async def invoke(i):
                from engine.discord.post_views import JoinedView
                parts = [self.locate(entry, normalize)[0] for entry in action["join_posts"]]
                await i.response.send_message(view=JoinedView(parts, compact=True), ephemeral=True)
        elif "legacy_prompt" in action:
            async def invoke(i):
                await self.legacy_prompt(i, **action["legacy_prompt"])
        elif "autocomplete" in action:
            cmd = command(self, action["autocomplete"])
            option = action["option"]
            self.last_target = "autocomplete:" + action["autocomplete"] + "." + option

            async def invoke(i):
                async def respond(choices):
                    self.suggestions[self.n] = list(choices)
                    if len(self.suggestions[self.n]) > 25 or any(
                            len(c.name) > 100 or len(str(c.value)) > 100 for c in self.suggestions[self.n]):
                        raise ValueError("autocomplete exceeds Discord limits")
                    self.record(dict(kind="autocomplete", private=True, choices=[
                        self.game.suggestion(self.reader.ids, option, c) for c in self.suggestions[self.n]]))

                i.type = discord.InteractionType.autocomplete
                if not host:
                    i.command = cmd
                i.response.autocomplete = respond
                values = {k: unpack(self, v) for k, v in action["options"].items()}
                values[option] = unpack(self, action["current"])
                if values.keys() - {p.display_name for p in cmd.parameters}:
                    raise LookupError(f"unknown option on {cmd.qualified_name}")
                if host:
                    return await host.slash(self, i, cmd, values, option)
                i.namespace = Options(**values)
                await cmd._invoke_autocomplete(i, option, i.namespace)
                self.hits.add(("queried", self.last_target))
        elif "command" in action:
            cmd = command(self, action["command"])
            params = {p.display_name: p.name for p in cmd.parameters}
            options = {params[k]: unpack(self, v) for k, v in action["options"].items()}
            # On an older tape the roll handle identifies the row the player asked for.
            # Keep that recorded input intact, typing its current reference at the command boundary.
            if action["command"] == "rolls" and "code" in params:
                for key, arg in action["options"].items():
                    if isinstance(arg, dict) and re.fullmatch(r"r[0-9]+", arg.get("handle", "")):
                        options.update(self.shown(options.pop(params[key])))
            self.last_target = "command:" + action["command"]
            self.hits.add(("invoked", self.last_target))
            for k, val in action["options"].items():
                if val is not None:
                    self.hits.add(("supplied", "option:" + action["command"] + "." + k))

            async def invoke(i):
                bound = [cmd.binding] if cmd.binding else []
                if host:
                    if "confirm" in action:
                        return await self.confirm_inside(i, cmd, bound, options, action, normalize)
                    return await host.slash(self, i, cmd, options)
                i.command = cmd
                try:
                    allowed = await self.bot.tree.interaction_check(i) and await cmd._check_can_run(i)
                except discord.app_commands.CheckFailure:
                    allowed = False
                if not allowed:
                    self.hits.add(("refused", self.last_target))
                    self.line["check_failed"] = True
                    return
                if "confirm" not in action:
                    return await cmd.callback(*bound, i, **options)
                await self.confirm_inside(i, cmd, bound, options, action, normalize)
        elif action.get("restart"):
            async def invoke(i):
                if host:
                    return await host.ready()
                await self.bot.on_ready()
                self.hits.add(("called", "listener:" + self.bot.on_ready.__module__ + ".on_ready"))
        else:
            mode = next(k for k in ("press", "submit", "dead", "stop_before_post") if k in action)
            address = action[mode]
            if mode == "stop_before_post":
                mode = "press"
            source = address["post"], address["edition"]
            # Only an exact, already accepted change to this option on this
            # edition can rename the choice. Keep the recorded input intact.
            choices = action.get("choose", ())
            if choices and self.option_labels:
                menu = (self.scenario, *source, address["index"])
                choices = [dict(c, label=self.option_labels.get((*menu, c["index"], c["label"]), c["label"]))
                           for c in choices]
            address = self.input_address(address)
            view, msg, item = self.locate(address, normalize)
            self.last_target = self.identify(item, {"press": "pressed", "submit": "submitted", "dead": "retried"}[mode])
            if self.tracks_actions(view):
                self.hits.add(("attempted", "action:" + self.control_action(view, item)))
            if mode == "submit":
                for _, field in screens.children(view):
                    if hasattr(field, "options"):
                        self.identify(field, "submitted")

            async def invoke(i):
                if r.wire:
                    custom = self.posted_ids[address["post"], address["edition"], address.get("index")]
                    if not host and custom != item.custom_id and mode != "dead":
                        raise ValueError("live dispatch key changed since publication")
                    i.data = {"custom_id": custom}
                    if not host and mode != "dead" and not r.recovery.admit(i, gateway=False):
                        raise ValueError("published control refused by admission")
                # A wire-only edit has no live callback. Deliver the stamped
                # press to the router even before another client replacement.
                if mode == "dead" or action.get("unbound"):
                    if action["ready"]:
                        if host:
                            await host.ready()
                        else:
                            await self.bot.on_ready()
                    modal = isinstance(item, discord.ui.Modal)
                    i.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
                    i.data = {"custom_id": custom if r.wire else item.custom_id,
                              "component_type": item.type.value if r.restart_case and not modal else 2}
                    if "legacy" in action:
                        i.data["custom_id"] = self.game.LEGACY[action["legacy"]](i.data["custom_id"], view)
                    if "choose" in action:
                        i.data["values"] = screens.select(item, choices, normalize)
                    if modal and "fields" in action:     # the answers typed into the old form travel with it
                        i.data["components"] = screens.submitted(item, [
                            dict(e, value=str(self.reader.ids.raw[e.pop("handle")])) if "handle" in e else e
                            for e in map(dict, action["fields"])], normalize)
                        if action.get("legacy") == "damage":
                            i.data["components"][0]["component"]["custom_id"] = "ab" * 16
                    if msg:
                        msg.created_at = self.bot.started_at + dt.timedelta(seconds=-1 if action["old"] else 1)
                    supplied = None
                    previous = getattr(msg, "components", None)
                    if msg is not None and action.get("components"):
                        supplied = msg.components = [discord.ActionRow(row) for row in msg.view.to_components()] if (
                            msg.view is not None) else []
                        if "legacy" in action:
                            for row in supplied:
                                for child in row.children:
                                    if action["legacy"] == "table" and "jd:" in (child.custom_id or ""):
                                        child.custom_id = self.game.LEGACY["table"](child.custom_id, view)
                                    elif getattr(child, "custom_id", None) == custom:
                                        child.custom_id = i.data["custom_id"]
                                        labels = getattr(self.game, "LEGACY_LABELS", {})
                                        if action["legacy"] in labels:
                                            child.label = labels[action["legacy"]]
                    try:
                        if host:
                            return await host.control(self, i, address, view, item, action, choices, dead=True)
                        if r.wire:
                            self.bot.dispatch("interaction", i)
                            await asyncio.gather(*r.dead_buttons._TASKS, *r.recovery._TASKS)
                        elif r.dead_buttons.answered(self.bot, i) is False:
                            await r.dead_buttons.reply(self.bot, i)
                    finally:
                        # An edit may have installed the next question's own controls during dispatch.
                        if supplied is not None and msg.components is supplied:
                            if previous is None:
                                del msg.components
                            else:
                                msg.components = previous
                    return
                if host:
                    return await host.control(self, i, address, view, item, action, choices)
                if action.get("gateway"):
                    if mode != "press" or not r.wire:
                        raise ValueError("a gateway press is a press of a stamped control")
                    return await self.gateway_press(i, view, msg, item, custom, choices, normalize, address)
                self.typed(i, mode)
                if mode == "press" and isinstance(item, discord.ui.Button) and "jd:" in item.custom_id:
                    i.type = discord.InteractionType.component
                    i.data = {"custom_id": item.custom_id, "component_type": item.type.value}
                if mode == "submit":
                    fields = [dict(e, value=str(self.reader.ids.raw[e.pop("handle")])) if "handle" in e
                              else e for e in map(dict, action["fields"])]
                    screens.fill(view, fields, normalize)
                    if "jd:" in view.custom_id:
                        i.type = discord.InteractionType.modal_submit
                        i.data = dict(custom_id=view.custom_id, components=screens.submitted(view, fields, normalize))
                elif "choose" in action:
                    item._values = screens.select(item, choices, normalize)
                    if isinstance(item, discord.ui.UserSelect):
                        item._values = [screens.selected_user(uid, i.guild_id) for uid in item._values]
                if action.get("expire_group"):
                    await view.expire(view.offers)
                if await view.interaction_check(i):
                    await r.as_discord(view.on_submit if mode == "submit" else item.callback, i)

        async def dispatch(i):
            if "housekeeping." in self.scenario:
                i.user.guild = SimpleNamespace(id=i.guild_id)
                async def dm(*args, **kw):
                    if host:
                        host.sending()
                    message = self.r.Message(self, private=True)
                    message.to = "hero"
                    return message.record("dm", args, kw)
            if not hasattr(i, "client"):
                i.client = self.bot
            # The replay clock normally advances one second per step. Keep an explicit wait across restarts.
            self.elapsed = getattr(self, "elapsed", 0) + action.get("elapsed", 0)
            if self.elapsed:
                r.instant += r.dt.timedelta(seconds=self.elapsed)
            if action.get("redeliver"):
                i.id = self.delivered
            self.delivered = i.id
            if refusal := action.get("refuse_once"):
                target, method = (i.followup, "send") if refusal == "followup" else (i.response, "send_message")
                if refusal == "defer":
                    method = "defer"
                first = getattr(target, method)

                async def refuse_once(*args, **kwargs):
                    setattr(target, method, first)
                    self.send_faults.append("private" if kwargs.get("ephemeral") else refusal)
                    raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Post refused")

                setattr(target, method, refuse_once)
            if action.get("fail_card"):
                async def lost_card(**kw):
                    raise discord.NotFound(SimpleNamespace(status=404, reason="Gone"), "Private card gone")
                i.response.edit_message = lost_card
            if action.get("fail_edit"):
                async def fail(**kw):
                    if host:
                        host.sending()
                    if action["fail_edit"] == "forbidden":
                        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Edit refused")
                    raise discord.NotFound(SimpleNamespace(status=404, reason="Gone"), "Post gone")
                # Fail the card edit even if a newer, standalone notice followed the card.
                public = [m for m in self.deliveries.values() if m.to == "everyone" and m.view is not None]
                with patch.object(public[-1], "edit", fail):
                    return await invoke(i)
            if action.get("fail_public"):
                original = i.response.send_message

                async def refused(*args, **kwargs):
                    if not kwargs.get("ephemeral"):
                        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Post refused")
                    return await original(*args, **kwargs)

                i.response.send_message = refused
            self.interactions.setdefault(str(i.id), "i" + str(len(self.interactions) + 1))
            if self.added:
                i.permissions = i.user.guild_permissions = discord.Permissions(action["permissions"])
                i.channel = unpack(self, action.get("place", self.channel(self.ch)))
            if "cannot_view" in action:
                import wire
                wire.restrict(i.channel, action["cannot_view"])
            if "housekeeping." in self.scenario and hasattr(i, "channel") and not hasattr(i.channel, "send"):
                i.channel.send = i.followup.send
            if failure := action.get("channel_failure"):
                original_send = i.channel.send

                async def failed_send(*args, **kw):
                    if failure in ("id_only", "empty", "lost_reply", "accepted_503"):
                        post = await original_send(*args, **kw)
                        self.send_faults.append(failure)
                        if failure == "id_only":
                            return SimpleNamespace(id=post.id)
                        if failure == "empty":
                            return None
                        if failure == "accepted_503":
                            raise discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "After posting")
                        raise TimeoutError("Reply lost after posting")
                    if host:
                        host.sending()
                    self.send_faults.append("refused")
                    raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Post refused")

                i.channel.send = failed_send
            if "overlap" in action:
                # Dispatch the other interaction while Discord has not accepted the first public response.
                other = action["overlap"]
                # A private option edits its question first. Interleave at the public send
                # on either transport, keeping the actual sender and its recorded kind.
                followup = action.get("overlap_followup")
                sent = False

                async def overlapping(pending, *args, **kw):
                    nonlocal sent
                    if sent or kw.get("ephemeral"):
                        return await pending(*args, **kw)
                    sent = True
                    form = "submit" in other
                    target = self.input_address(other["submit" if form else "press"])
                    view, post, item = self.locate(target, normalize)
                    who = other["actor"]
                    click = r.play.it(self.uid(who), self.ch, next(self.ids), post)
                    click.client, click.channel = self.bot, i.channel
                    if action.get("overlap_dm"):
                        click.user.guild = i.user.guild

                        async def private_edit(**kw):
                            assert click.reserved_private
                            return r.Message(self, True).record("edit_original", (), kw)

                        click.edit_original_response = private_edit
                    click.response, click.followup = r.Response(self, click), r.Followup(self)
                    click.data = {"custom_id": item.custom_id, "component_type": 2}
                    if "choose" in other:
                        item._values = screens.select(item, other["choose"], normalize)
                        click.data.update(component_type=item.type.value, values=item.values)
                    self.typed(click, "submit" if form else "press")
                    if form:
                        screens.fill(view, other["fields"], normalize)
                    self.interactions[str(click.id)] = "i" + str(len(self.interactions) + 1)
                    with patch.dict(self.line, actor=who):
                        if host:
                            await host.control(self, click, other["submit" if form else "press"], view,
                                               item, other, other.get("choose", ()))
                        elif await view.interaction_check(click):
                            await r.as_discord(view.on_submit if form else item.callback, click)
                    return await pending(*args, **kw)

                if action.get("overlap_edit"):
                    # Let the second presser queue behind the edit, as on two gateway tasks.
                    incoming = copy_context()  # A new interaction does not inherit the first card's press.
                    tasks = []

                    async def click_during_edit(**kw):
                        async def delivered():
                            pass

                        tasks.append(incoming.run(asyncio.create_task, overlapping(delivered)))
                        await asyncio.sleep(0)
                        if host:
                            await asyncio.sleep(0)  # The parser schedules the other view's callback.
                        return await edit(**kw)

                    edit = i.message.edit
                    with patch.object(i.message, "edit", click_during_edit):
                        await invoke(i)
                    await asyncio.gather(*tasks)
                elif action.get("overlap_dm"):
                    send = functools.partial(overlapping, dm)
                    with patch.object(self.bot, "get_user", lambda uid: SimpleNamespace(id=uid, send=send)):
                        await invoke(i)
                elif followup:
                    i.followup.send = functools.partial(overlapping, i.followup.send)
                    channel = i.channel if action.get("overlap_channel") else self.bot.get_channel(i.channel_id)
                    with patch.object(channel, "send", functools.partial(overlapping, channel.send)):
                        await invoke(i)
                else:
                    i.response.send_message = functools.partial(overlapping, i.response.send_message)
                    await invoke(i)
                if not sent:
                    raise ValueError("no public response to overlap")
                return
            if "stop_before_post" in action and not host:
                # Simulate shutdown at the boundary before Discord delivery. No normal press
                # is excused from answering, and this step must actually reach the boundary.
                class Stopped(BaseException):
                    pass

                async def stop(*args, **kwargs):
                    raise Stopped

                boundary = (i.response, "send_message") if action.get("stop_response") else (r.announcer, "announce")
                with patch.object(*boundary, stop):
                    try:
                        await invoke(i)
                    except Stopped:
                        return
                raise ValueError("did not reach the public send")
            if "housekeeping." in self.scenario:
                with patch.object(self.bot, "get_user", lambda uid: SimpleNamespace(id=uid, send=dm)):
                    return await invoke(i)
            if action.get("busy"):
                # Acquire the write lock without changing any row. Closing
                # this connection releases it before the step is projected.
                with closing(r.connect(host.path(self) if host else self.bot.db_path)) as writer:
                    writer.execute("BEGIN IMMEDIATE")
                    await invoke(i)
            else:
                await invoke(i)

        with patch.object(r.announcer, "deliver", interrupted) if not host and action.get("interrupt") else nullcontext():
            return await r.Game.act(self, who, "interaction", dispatch, feed, msg)
