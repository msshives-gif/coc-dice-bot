"""The script resolver is used only by record. Playback enters at perform(). The game adapter supplies the rest."""
import asyncio
import base64
from contextlib import closing, nullcontext
from copy import copy
import datetime as dt
import functools
import importlib
import inspect
import json
import random
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

import discord

import inventory
import screens


def _section(value):
    """The section a screen, place or spot names (a Spot holds its Place), if any."""
    value = getattr(value, "place", value)
    section = getattr(value, "section", None)
    return section if isinstance(section, str) else None


def _context(values, found):
    """What a control's bound values say about what it does: its key, form, section, place (private or channel), a
    roll control's kind of custom id (public 'jr:c' or private 'jr:p'), and for a confirmation the kind of action it
    confirms and the screen that asked."""
    for k, v in values.items():
        if isinstance(v, functools.partial):     # a bound follow-up, such as a prompt's redraw of its section
            _context(v.keywords, found)
        elif k in ("key", "form_key") and isinstance(v, str):
            found.setdefault(k, v)
        elif k in ("screen", "place", "spot") and _section(v):
            found.setdefault("section", _section(v))
        elif k == "place" and isinstance(v, str):
            found.setdefault("place", v)
        elif k == "custom" and isinstance(v, str) and v.count(":") >= 2:
            found.setdefault("custom", ":".join(v.split(":")[:3 if v.startswith("jr:n:") else 2]))
        elif k in ("action", "confirm", "button") and isinstance(getattr(v, "kind", None), str):
            # a prompt's Confirm and Cancel: the kind of action they confirm, and for an action its section
            found.setdefault("kind", v.kind)
            data = getattr(v, "data", None)
            section = data.get("section") if isinstance(data, dict) else None
            if isinstance(section, str):
                found.setdefault("section", section)
        elif k == "ask" and isinstance(getattr(v, "asker", None), str):
            # a confirmation's Confirm and Cancel: the screen that asked, and for a section change its section
            found.setdefault("asker", v.asker)
            change = v.terms.get("change") if isinstance(v.terms, dict) else None
            section = change.get("data", {}).get("section") if isinstance(change, dict) else None
            if isinstance(section, str):
                found.setdefault("section", section)


def _unwrap(callback):
    for _ in range(10):
        if isinstance(callback, functools.partial):
            break
        inner = getattr(callback, "__wrapped__", None) or getattr(callback, "callback", None)
        if inner is None or inner is callback:
            break
        callback = inner
    return callback


def _resolve(callback, found, depth=0):
    """The function a callback ends in. A partial gives its keywords; a local closure (a menu's 'picked', a lambda)
    is followed into the callables and places it holds, so every menu is not one control."""
    callback = _unwrap(callback)
    while isinstance(callback, functools.partial):
        _context(callback.keywords, found)
        callback = _unwrap(callback.func)
    callback = getattr(callback, "__func__", callback)
    name = f"{getattr(callback, '__module__', '?')}.{getattr(callback, '__qualname__', type(callback).__name__)}"
    if "<locals>" not in name or depth > 5:
        return name
    held = []
    for cell in getattr(callback, "__closure__", None) or ():
        try:
            held.append(cell.cell_contents)
        except ValueError:      # a cell not yet filled
            continue
    for value in held:
        if _section(value):
            found.setdefault("section", _section(value))
    inner = [v for v in held if callable(v) and not isinstance(v, (type, discord.ui.Item))]
    resolved = [_resolve(v, found, depth + 1) for v in inner]
    return next((r for r in resolved if "<locals>" not in r), resolved[0] if resolved else name)


def action_of(view, item, db):
    """What a control does, apart from its caption: the function its callback ends in (or the form's class) with
    what its bound values say (key, form, section, private or channel). The one identity the recorder gives a
    control when it is shown and when it is attempted, so the five ways are counted per control."""
    found = {}
    if isinstance(item, discord.ui.Modal):
        _context(vars(item), found)
        name = type(item).__module__ + "." + type(item).__qualname__
    else:
        name = _resolve(getattr(item, "callback", None), found)
    if found.get("custom", "").startswith("jd:"):
        # A decision's address is a row number. Count each stored kind separately across fresh copies.
        key = int(found["custom"].split(":")[1])
        kind, = db.execute("SELECT kind FROM question_records WHERE question_id=?", (key,)).fetchone()
        found["custom"] = "jd:" + kind
    if isinstance(getattr(view, "asks", None), dict):
        found["question"] = question(view.asks)    # a question's identity, the same on both its buttons
    return name + "".join(f",{k}={v}" for k, v in sorted(found.items()))


def question(asks):
    """A question's identity (engine/discord/confirm.py::identity): asker, action, offer, the game's reasons, an
    invitation's answer or an ordinary start, and what the asker says it is about."""
    return "/".join(str(asks.get(k, "")) for k in ("asker", "kind", "offer", "reasons", "invitation", "what"))


class Options(SimpleNamespace):
    """An autocomplete's options as Discord's namespace gives them: an option left empty reads as None."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


class Stored:
    """A stored number a person types into a form, such as a row number: g.submit(form, row=Stored("spec", n))."""
    def __init__(self, group, number):
        self.group, self.number = group, number


def pack(g, key, arg):
    if isinstance(arg, g.r.Attachment):
        return dict(pdf=arg.value, data=base64.b64encode(arg.data).decode())
    if isinstance(arg, SimpleNamespace):
        return {"user": arg.id} if hasattr(arg, "id") else {"choice": arg.value}
    if key in ("roll", "number", "code") and (handle := g.reader.ids.numbers.get("shown", {}).get(str(arg))):
        return dict(handle=handle, string=isinstance(arg, str))
    group = g.game.HANDLES.get(key)
    if arg is not None and group and str(arg).isdigit():
        # A number the scenario has not seen and that names no row is kept as typed, and checked still absent. A
        # number that named a row earlier (since deleted) keeps that row's handle, so it follows the row when renumbered.
        if int(arg) not in g.reader.ids.numbers.get(group, {}) and g.game.absent(g, group, int(arg)):
            return dict(absent=int(arg), group=group, string=isinstance(arg, str))
        return dict(handle=g.reader.ids.get(group, arg), string=isinstance(arg, str))
    return arg


def unpack(g, arg):
    if not isinstance(arg, dict):
        return arg
    if "suggestion" in arg:
        return g.suggestions[arg["suggestion"]][arg["index"]].value
    if "channel_type" in arg:
        channel = SimpleNamespace(id=arg["id"], type=discord.ChannelType[arg["channel_type"]],
                                  guild_id=arg["guild"], parent_id=arg["parent"])
        g.channels[channel.id] = channel
        return g.furnish(channel)
    if "pdf" in arg:
        return g.r.Attachment(arg["pdf"][:-4], base64.b64decode(arg["data"]))
    if "user" in arg:
        return SimpleNamespace(id=arg["user"], bot=False)
    if "choice" in arg:
        return g.r.play.choice(arg["choice"])
    if "absent" in arg:
        if not g.game.absent(g, arg["group"], arg["absent"]):
            raise LookupError(f"{arg['absent']} now names a {arg['group']} row; the case meant a number that names none")
        return str(arg["absent"]) if arg.get("string") else arg["absent"]
    value = g.reader.ids.raw[arg["handle"]]
    if arg["handle"].startswith("shown-") and not arg["string"]:
        return int(value)
    return str(value) if arg["string"] else value


def command(g, name):
    if host := getattr(g.r, "host", None):
        return host.command(g, name)
    cmd = g.bot.tree
    for part in name.split():
        cmd = cmd.get_command(part)
        if cmd is None:
            raise LookupError("command " + name)
    return cmd


async def interrupted(*args, **kw):
    pass


class Actions(screens.Screens):
    def shown(self, test_id):
        """Keyword arguments for typing an existing roll into /rolls."""
        if shown := sys.modules.get("engine.table.shown_ids"):
            value = shown.shown(self.db, test_id)
            return {"roll": int(value)} if value.isdecimal() else {"code": value}
        return {"roll": test_id}

    def channel(self, cid, kind="text", parent=None, guild=None):
        return dict(id=cid, channel_type=kind, parent=parent, guild=guild or self.r.play.GUILD)

    def at(self, cid, kind="text", parent=None):
        self.ch = cid
        self.place = self.channel(cid, kind, parent)

    def permissions(self, who, **flags):
        self.grants[self.uid(who)] = discord.Permissions(**flags).value

    async def again(self, who, feed=(), *, same=False):
        """Another actor answers the last offered control, even after an edit. same=True delivers the last
        interaction itself a second time (its id unchanged), as Discord can when a reply is slow."""
        action = {k: self.action[k] for k in ("press", "choose", "submit", "fields") if k in self.action}
        if not action:
            raise ValueError("again needs a preceding press or submission")
        if same:
            action["redeliver"] = True
        return await self.perform(who, action, feed)

    async def option(self, posts, key, index=0, who="hero", feed=()):
        item = posts.get(key)[2]
        if isinstance(index, tuple):
            value = tuple(item.options[i].value for i in index)
        else:
            value = item.options[index].value
        return await self.press(posts, key, who, value, feed)

    def form_choice(self, posts, field, index):
        form, _ = posts.form()
        item = form.inputs[field]
        if isinstance(item, tuple):
            item = item[0]
        return item.options[index].value

    async def autocomplete(self, command_name, option, current="", *, who="hero", **options):
        if isinstance(current, Stored):     # a stored number typed as the filter: the tape keeps its handle
            current = dict(handle=self.reader.ids.get(current.group, current.number), string=True)
        action = dict(autocomplete=command_name, option=option, current=current,
                      options={k: pack(self, k, v) for k, v in options.items()})
        await self.perform(who, action)
        return [dict(suggestion=self.n, index=i) for i in range(len(self.suggestions[self.n]))]

    def stored(self, group, number):
        """A stored number to type into a form field (the tape keeps its handle)."""
        return Stored(group, number)

    def furnish(self, channel):
        """A game whose posts are sent and edited through the channel gives a located channel those (Mixin)."""
        return channel

    def tracks_actions(self, view):
        """Even tapes without general callback coverage identify the shared confirmation buttons."""
        return self.recording and (self.game.ACTIONS or isinstance(getattr(view, "asks", None), dict))

    def offered(self, view, msg, post, edition, modal):
        """Each control as it is shown, when the game names what its controls do: its address, its identity (the one
        action_of gives its attempts), its caption, and the person it is for. Coverage counts the five ways from
        these, so shown, attempted and the ways share one identity. A disabled control is recorded as greyed."""
        if not self.tracks_actions(view):
            return
        if modal:
            controls = [(None, view, view.title, self.line["actor"])]        # a form is for the person it opened to
        else:
            controls = [(index, item, screens.caption(item), self.person(item, msg))
                        for index, item in enumerate(view.children)]
        for index, item, label, person in controls:
            # A disabled (greyed) control is shown but cannot be attempted on this copy: coverage keeps it apart.
            self.hits.add(("greyed" if getattr(item, "disabled", False) else "offered", "control:" + json.dumps(
                [post, edition, index, action_of(view, item, self.db), self.reader.ids.text(label), person],
                ensure_ascii=False)))

    def person(self, item, msg):
        """Who a shown control is for: a private post's person; on a public post, whoever's step made the post. A game
        overrides this for a public control meant for anyone but the poster ('!hero')."""
        code = getattr(item, "custom_id", "") or ""
        if "jd:" in code and code.endswith((":accept", ":decline", ":withdraw")):
            row = self.db.execute("SELECT user_id,json_extract(snapshot,'$.owner') FROM question_records "
                                  "WHERE kind='sheet.give' AND question_id=?", (int(code.split(":")[-2]),)).fetchone()
            if row:
                uid = row[int(code.endswith(":withdraw"))]
                return next((who for who, ids in self.players.items() if str(ids[0]) == uid), uid)
        if msg is None:
            return self.line["actor"]
        return msg.to if msg.flags.ephemeral else msg.poster

    def typed(self, i, mode):
        """A game whose live presses and forms carry Discord's interaction type sets it here (adapter Mixin)."""

    def compound(self, command_name, kw, action):
        """A game whose command confirms inside one recorded interaction marks it here (game adapter Mixin)."""

    async def confirm_inside(self, i, cmd, bound, options, action, normalize):
        raise ValueError("this game records no confirmation inside a command")

    async def cmd(self, command_name, *args, who="hero", feed=(), busy=False, **kw):
        cmd = command(self, command_name)
        params = list(inspect.signature(cmd.callback).parameters)[1 + bool(cmd.binding):]
        options = {**dict(zip(params[:len(args)], args, strict=True)), **kw}
        names = {p.name: p.display_name for p in cmd.parameters}
        action = dict(command=command_name, options={names.get(k, k): pack(self, k, v)
                                                    for k, v in options.items()})
        if busy:
            action["busy"] = True
        self.compound(command_name, kw, action)
        if self.r.announcer.deliver != self.deliver:
            action["interrupt"] = True
        return await self.perform(who, action, feed)

    async def live_press(self, posts, key, index=None, who="hero", feed=()):
        """Press a control, or pick entry `index` of a menu, the way a live client's press reaches the bot: through
        the gateway route (perform: gateway_press), not by calling the callback. Under the client model (README,
        gateway_press), a menu pick that repeats the entry this person last picked on a menu whose ID is unchanged
        since raises: the model assumes no event would reach the bot, which a given Discord client may not bear
        out."""
        view, msg, item = posts.get(key)
        if getattr(item, "disabled", False):
            raise LookupError(f"control {key} disabled")
        value = None if index is None else item.options[index].value
        return await self.click((view, msg, item), key, who, value, feed, gateway=True)

    async def click(self, button, key, who, value=None, feed=(), *, elapsed=0, fail_edit=False, expire_group=False,
                    fail_card=False, gateway=False):
        view, msg, item = button
        action = dict(press=self.address(view, msg, item))
        if gateway:
            action["gateway"] = True
        if fail_card:
            action["fail_card"] = True
        if fail_edit:
            action["fail_edit"] = True
        if expire_group:
            action["expire_group"] = True
        if elapsed:
            action["elapsed"] = elapsed
        if value is not None:
            action["choose"] = screens.choices(item, value)
        return await self.perform(who, self.reader.ids.text(action), feed)

    async def submit(self, posts, who="hero", feed=(), *, fail_public=False, **fields):
        form, msg = posts.form()
        typed = {k: str(v.number) if isinstance(v, Stored) else v for k, v in fields.items()}
        entries = screens.form_inputs(form, typed)
        for entry, value in zip(entries, fields.values()):
            if isinstance(value, Stored):     # a stored number a person types: the tape keeps its handle
                entry["handle"] = self.reader.ids.get(value.group, entry.pop("value"))
        action = dict(submit=self.address(form, msg, form), fields=entries)
        if fail_public:
            action["fail_public"] = True
        return await self.perform(who, self.reader.ids.text(action), feed)

    async def dead(self, posts, key, who, restart, *, fresh=False, value=None, fields=None, legacy=None,
                   components=False, feed=(), elapsed=0):
        """Press a control after a restart or expiry. `legacy` selects an older ID shape from the game's LEGACY.
        Set `components` to include the message's control IDs and styles for readers of older posts."""
        if key == "form":
            item, msg = posts.form()
            view = item
        else:
            view, msg, item = posts.get(key)
        action = dict(dead=self.address(view, msg, item), old=restart, ready=fresh and self.r.restart_case,
                      replace=self.bot is not self.previous)
        if legacy is not None:
            action["legacy"] = legacy
        if value is not None:                 # a menu pressed after a restart carries its choice
            action["choose"] = screens.choices(item, value)
        if components:
            action["components"] = True
        if fields is not None:                # a form submitted after a restart carries what was typed
            typed = {k: str(v.number) if isinstance(v, Stored) else v for k, v in fields.items()}
            entries = screens.form_inputs(item, typed)
            for entry, given in zip(entries, fields.values()):
                if isinstance(given, Stored):
                    entry["handle"] = self.reader.ids.get(given.group, entry.pop("value"))
            action["fields"] = entries
        if elapsed:
            action["elapsed"] = elapsed
        return await self.perform(who, self.reader.ids.text(action), feed)

    async def act(self, who, label, callback, *args, **kwargs):
        if label != "restart":
            raise ValueError("unexpected scripted input " + label)
        return await self.perform(who, dict(restart=True))

    def input_address(self, address):
        target = self.input_addresses.get((address["post"], address["edition"]))
        return dict(address, post=target[0], edition=target[1]) if target else address

    async def perform(self, who, action, feed=()):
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
                self.hits.add(("attempted", "action:" + action_of(view, item, self.db)))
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
                if mode == "dead":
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
                    if failure in ("lost_reply", "accepted_503"):
                        await original_send(*args, **kw)
                        if failure == "accepted_503":
                            raise discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "After posting")
                        raise TimeoutError("Reply lost after posting")
                    if host:
                        host.sending()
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
                    tasks = []

                    async def click_during_edit(**kw):
                        async def delivered():
                            pass

                        tasks.append(asyncio.create_task(overlapping(delivered)))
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

                with patch.object(r.announcer, "announce", stop):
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

    async def gateway_press(self, i, view, msg, item, custom, choices, normalize, address):
        """Deliver a press as engine/discord/bot.py::_State.parse_interaction_create hands a gateway event to the bot:
        GameBot.dispatch admits it (gateway=True) and recovery.dispatch_control routes it through discord.py's view
        store, which runs the item's checks and callback in its own task after the bot has rewritten the data. The
        data carries the stamped ID published on the post and the component type, as Discord sends them.

        The offline client keeps no view store of its own, so before the press the store is given the post's view
        under its message ID, as discord.py holds it after any send or edit with a view. The message carries the
        rows of the edition pressed as they were serialized when it was published (screens: published), as an
        interaction's message does; the post's own components come back afterwards. A private post edited by ID
        (Webhook.edit_message) is recorded as an edit of that post and stored again, as discord.py does.

        The client model (README, live_press): a second pick of the same entry on the same post by the same person,
        while the menu's ID is unchanged since that person's last pick there, raises. It checks that the bot gives a
        menu it wants picked again a fresh ID; it makes no claim about what a given Discord client sends."""
        r = self.r
        if msg is None or msg.view is not view:
            raise ValueError("a live client presses only the copy its post shows")
        store = self.bot._connection._view_store
        if not view.is_finished():
            store.add_view(view, msg.id)
        i.type = discord.InteractionType.component
        i.data = {"custom_id": custom, "component_type": item.type.value}
        if choices:
            values = i.data["values"] = screens.select(item, choices, normalize)
            if self.client_picks.get((msg.id, self.actor, custom)) == values:
                raise ValueError("the client shows this entry picked: picking it again sends no event")
            self.client_picks[msg.id, self.actor, custom] = values
        self.typed(i, "press")

        async def edit_message(message_id, **kw):
            post = self.deliveries.get(str(message_id))
            if post is None:
                raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")
            sent = await post.edit(**kw)
            if kw.get("view") is not None and not kw["view"].is_finished():
                store.add_view(kw["view"], post.id)
            return sent

        i.followup.edit_message = edit_message
        kept = msg.__dict__.get("components", None), "components" in msg.__dict__
        supplied = msg.components = [discord.ActionRow(row)
                                     for row in self.published[address["post"], address["edition"]]]
        try:
            self.bot.dispatch("interaction", i, _gateway=True)
            while pending := [t for t in (*store._ViewStore__tasks, *r.recovery._TASKS, *r.dead_buttons._TASKS)
                              if not t.done()]:
                await asyncio.gather(*pending)
        finally:
            # An edit during the press may have installed the next edition's own rows (screens: Post.record).
            if msg.__dict__.get("components") is supplied:
                if kept[1]:
                    msg.components = kept[0]
                else:
                    del msg.components

    def finish(self, line):
        if hasattr(self, "invalid_post"):
            raise self.invalid_post
        hits = self.hits
        self.projecting = True
        try:
            facts = self.reader.read()
        finally:
            self.projecting = False
        hits.update(self.reader.hits)
        lang = self.lang
        if self.added and self.actor != "bot":
            lang = self.r.preferences.get_language(self.reader.db, self.actor)
        row = dict(scenario=self.scenario, step=line["step"], actor=line["actor"], language=lang,
                   input=self.action, dice=line["dice"], messages=self.reader.ids.text(line["messages"]),
                   facts=facts)
        if project := getattr(self.reader, "project_dice", None):
            project(row)
        if "exception" in line:
            row["exception"] = line["exception"]
        if line.get("check_failed"):
            row["check_failed"] = True
        if self.recording:
            if "dead" in self.action and any(how == "shown" for how, _ in hits):
                hits.add(("recovered", self.last_target))
            if any(how == "raised" for how, _ in hits) and self.last_target:
                hits.add(("raised", self.last_target))
            row["coverage"] = sorted(hits)
        if self.recording:
            self.audit.check(row)
        self.emit(row)


class World:
    def __init__(self, r, game, sites=None):
        self.r, self.game, self.sites = r, game, sites
        self.recording = sites is not None
        self.deliver = r.announcer.deliver
        self.classes = [type("Offline", (game.Mixin, Actions, base), {}) for base in game.classes(r)]
        screens.install(r, sites, game.UI)
        self.seed = None
        self.audits = {}
        self.current = None
        r.instant = r.epoch
        with r.prepared_db(r.seed, in_memory=True) as (uri, _), game.facts.readonly(uri, r) as query:
            self.layout = game.facts.schema(query)
        r.wire = None
        if "control_generation" in self.layout:
            r.wire = importlib.import_module("engine.discord.controls")
            r.recovery = importlib.import_module("engine.discord.recovery")
            generation = importlib.import_module("engine.storage.generation")
            r.wire_count = r.wire_longest = 0
            if getattr(r, "host", None):
                return
            original = r.offline_bot

            async def stamped_bot(uri):
                with game.facts.readonly(uri, r) as query:
                    r.wire.active = generation.read_generation(query)
                return await original(uri)

            r.offline_bot = stamped_bot

    def instrument(self):
        base = self.r.i18n._render_one

        def render(code, lang, params, names):
            if self.current and not self.current.projecting:
                mode = "rendered" if inventory.has_text(self.r, code) else "missing text"
                self.current.hits.add((mode, "text:" + code))
            return base(code, lang, params, names)

        def raised(code, offset, exc):
            cls = type(exc)
            if self.current and not self.current.projecting and not cls.__name__.startswith("_") and \
                    cls.__module__.startswith(self.game.PACKAGES):
                self.current.hits.add(("raised", "refusal:" + cls.__module__.split(".")[-1] + "." + cls.__name__))

        self.r.i18n._render_one = render
        sys.monitoring.use_tool_id(4, "proof")
        sys.monitoring.register_callback(4, sys.monitoring.events.RAISE, raised)
        sys.monitoring.set_events(4, sys.monitoring.events.RAISE)

    async def scenario(self, spec, emit, steps=None):
        r = self.r
        r.restart_case = spec["recovery"]
        r.instant = r.epoch
        with r.prepared_db(r.seed, in_memory=True) as (uri, fixtures), closing(r.connect(uri)) as db, \
                self.game.facts.readonly(uri, r) as query:
            r.dirty.clear()
            g = self.classes[spec["sheets"]]()
            g.added = spec.get("added", False)
            g.channels, g.suggestions, g.grants, g.place = {}, {}, {}, None
            g.r, g.game, g.sites, g.recording, g.deliver = r, self.game, self.sites, self.recording, self.deliver
            g.interactions = {}
            g.client_picks = {}
            g.input_addresses = {}
            g.option_labels = {}
            g.scenario, g.emit, g.setup = spec["scenario"], emit, []
            if shown := sys.modules.get("engine.table.shown_ids"):  # old checkouts have no codes
                codes = random.Random(g.scenario)
                g.code_source = lambda: f"{codes.getrandbits(24):06x}"
                shown.set_code_source(g.code_source)
            r.Game.__init__(g, await r.offline_bot(uri), db, fixtures, spec["standard"], spec["language"] == "zh", g.finish)
            g.previous = g.bot
            g.projecting = True
            self.current = g
            try:
                if spec["sheets"]:
                    await g.characters()
                reader = g.reader = self.game.facts.Reader(query, r, g, self.layout)
                if hasattr(reader.ids, "recording"):
                    reader.ids.recording = self.recording     # journal_facts: a reference never holds an unknown post
                if self.seed is None:
                    self.seed = {}
                key = spec["fixture"]
                if key in self.seed:
                    initial = self.seed[key]
                    reader.rows = initial.rows.copy()
                    reader.output = initial.output.copy()
                    reader.computed = initial.computed.copy()
                    reader.history = initial.history.copy()
                    reader.ids.numbers = {k: v.copy() for k, v in initial.ids.numbers.items()}
                    reader.ids.raw = initial.ids.raw.copy()
                    if getattr(r, "host", None):
                        r.dirty.update(initial.rows)
                    if reader.read():
                        if getattr(r, "host", None):
                            print("starting facts differ", self.game.NAME, g.scenario, 0)
                        raise ValueError("inconsistent seed " + key)
                else:
                    seed = reader.read()
                    self.audits[key] = self.game.Balances(seed)
                    emit(dict(seed=key, facts=seed))
                    initial = copy(reader)
                    initial.rows, initial.output, initial.computed = reader.rows.copy(), reader.output.copy(), reader.computed.copy()
                    initial.history = reader.history.copy()
                    initial.ids = copy(reader.ids)
                    initial.ids.numbers = {k: v.copy() for k, v in reader.ids.numbers.items()}
                    initial.ids.raw = reader.ids.raw.copy()
                    self.seed[key] = initial
                g.audit = copy(self.audits[key])
                g.audit.state = g.audit.state.copy()
                g.audit.receipts = set()
                g.projecting = False
                emit(spec)
                r.game_dice.set_rng(r.SeqRandom([]))
                with self.game.randomness(r):
                    if self.recording:
                        g.db = self.game.Setup(g, db)
                    await steps(g)
            except Exception as e:
                e.add_note(f"{g.scenario} step {g.n} {getattr(g, 'action', None)}")
                raise
            finally:
                self.current = None
                g.live.clear()
                if not getattr(r, "host", None):
                    await g.bot.close()
