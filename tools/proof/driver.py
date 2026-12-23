"""The script resolver is used only by record. Playback enters at perform()."""
import asyncio
import base64
from contextlib import closing, nullcontext
from copy import copy
import datetime as dt
import importlib
import inspect
import itertools
import json
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

import discord

import balances
import facts_coc
import inventory
import screens


class Setup:
    """Intercept the three direct fixture writes in the reference scripts."""
    def __init__(self, game, db):
        self.game, self.db = game, db

    def __getattr__(self, key):
        return getattr(self.db, key)

    def execute(self, sql, args=()):
        if sql.startswith(("UPDATE investigators SET hp_current=?", "UPDATE coc_sheets SET hp_current=?")):
            self.game.setup.append(["hp", args[0]])
        elif sql.startswith("INSERT INTO investigator_talents(") and "'psychic_power'" in sql:
            self.game.setup.append(["power", sql.split("'")[-2]])
        elif sql.startswith("INSERT INTO investigator_weapons "):
            self.game.setup.append(["weapon", "Heavy pistol", "Handgun", "3D10"])
        return self.db.execute(sql, args)


def prepare(g, instructions):
    r = g.r
    for op, *args in instructions:
        if op == "hp":
            r.fixture_hp(g.db, args[0], g.iid[r.P])
            g.db.commit()
        elif op == "power":
            g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                         "VALUES (?, 'psychic_power','pulp','award',?)", (g.iid[r.P], args[0]))
            g.db.commit()
        elif op == "weapon":
            r.SheetRestService(g.db).add_weapon(g.uid(r.E), g.iid[r.E], name=args[0], skill=args[1], damage=args[2])
        elif op in ("talent", "skill"):
            getattr(r.Game, op)(g, *args)
        else:
            raise ValueError(f"unknown fixture {op}")


def pack(g, key, arg):
    if isinstance(arg, g.r.Attachment):
        return dict(pdf=arg.value, data=base64.b64encode(arg.data).decode())
    if isinstance(arg, SimpleNamespace):
        return {"user": arg.id} if hasattr(arg, "id") else {"choice": arg.value}
    if arg is not None and key in ("roll", "campaign") and str(arg).isdigit():
        return dict(handle=g.reader.ids.get(key, arg), string=isinstance(arg, str))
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
        return channel
    if "pdf" in arg:
        return g.r.Attachment(arg["pdf"][:-4], base64.b64decode(arg["data"]))
    if "user" in arg:
        return SimpleNamespace(id=arg["user"], bot=False)
    if "choice" in arg:
        return g.r.play.choice(arg["choice"])
    value = g.reader.ids.raw[arg["handle"]]
    return str(value) if arg["string"] else value


def suggestion(ids, option, choice):
    label, value = choice.name, choice.value
    group = {"investigator": "hero", "campaign": "campaign", "occupation": "occupation"}.get(option)
    if group and str(value).isdecimal():
        label = re.sub(r"\(#(\d+)\)$", lambda m: f"(#⟨{ids.get(group, m[1])}⟩)", label)
        value = ids.get(group, value)
    elif option == "weapon" and re.fullmatch(r"w\d+", str(value)):
        value = ids.get("weapon", value[1:])
    return dict(label=label, value=value)


def command(g, name):
    cmd = g.bot.tree
    for part in name.split():
        cmd = cmd.get_command(part)
        if cmd is None:
            raise LookupError("command " + name)
    return cmd


async def interrupted(*args, **kw):
    pass


class Actions(screens.Screens):
    def channel(self, cid, kind="text", parent=None, guild=None):
        return dict(id=cid, channel_type=kind, parent=parent, guild=guild or self.r.play.GUILD)

    def at(self, cid, kind="text", parent=None):
        self.ch = cid
        self.place = self.channel(cid, kind, parent)

    def permissions(self, who, **flags):
        self.grants[self.uid(who)] = discord.Permissions(**flags).value

    async def again(self, who, feed=()):
        """Another actor answers the last offered control, even after an edit."""
        action = {k: self.action[k] for k in ("press", "choose", "submit", "fields") if k in self.action}
        if not action:
            raise ValueError("again needs a preceding press or submission")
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
        action = dict(autocomplete=command_name, option=option, current=current,
                      options={k: pack(self, k, v) for k, v in options.items()})
        await self.perform(who, action)
        return [dict(suggestion=self.n, index=i) for i in range(len(self.suggestions[self.n]))]

    async def characters(self):
        await super().characters()

        def channel(cid):
            async def send(*args, **kw):
                return self.r.Message(self, channel=cid).record("channel", args, kw)
            target = self.channels.get(cid, SimpleNamespace(id=cid))
            target.send = send
            return target
        self.bot.get_channel = channel

    def talent(self, key):
        self.setup.append(["talent", key])
        super().talent(key)

    def skill(self, name, value):
        self.setup.append(["skill", name, value])
        super().skill(name, value)

    async def cmd(self, command_name, *args, who="hero", feed=(), busy=False, **kw):
        cmd = command(self, command_name)
        params = list(inspect.signature(cmd.callback).parameters)[1 + bool(cmd.binding):]
        options = {**dict(zip(params[:len(args)], args, strict=True)), **kw}
        names = {p.name: p.display_name for p in cmd.parameters}
        action = dict(command=command_name, options={names.get(k, k): pack(self, k, v)
                                                    for k, v in options.items()})
        if busy:
            action["busy"] = True
        if not self.added and command_name == "adjust" and kw.get("mp") == "2":
            action["confirm"] = None
        if self.r.announcer.deliver != self.deliver:
            action["interrupt"] = True
        return await self.perform(who, action, feed)

    async def click(self, button, key, who, value=None, feed=()):
        view, msg, item = button
        action = dict(press=self.address(view, msg, item))
        if value is not None:
            action["choose"] = screens.choices(item, value)
        return await self.perform(who, self.reader.ids.text(action), feed)

    async def submit(self, posts, who="hero", feed=(), **fields):
        form, msg = posts.form()
        action = dict(submit=self.address(form, msg, form), fields=screens.form_inputs(form, fields))
        return await self.perform(who, self.reader.ids.text(action), feed)

    async def dead(self, posts, key, who, restart, *, fresh=False):
        if key == "form":
            item, msg = posts.form()
            view = item
        else:
            view, msg, item = posts.get(key)
        action = dict(dead=self.address(view, msg, item), old=restart, ready=fresh and self.r.restart_case,
                      replace=self.bot is not self.previous)
        return await self.perform(who, self.reader.ids.text(action))

    async def act(self, who, label, callback, *args, **kwargs):
        if label != "restart":
            raise ValueError("unexpected scripted input " + label)
        return await self.perform(who, dict(restart=True))

    async def perform(self, who, action, feed=()):
        r = self.r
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

        if "autocomplete" in action:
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
                        suggestion(self.reader.ids, option, c) for c in self.suggestions[self.n]]))

                i.type = discord.InteractionType.autocomplete
                i.command = cmd
                i.response.autocomplete = respond
                values = {k: unpack(self, v) for k, v in action["options"].items()}
                values[option] = action["current"]
                if values.keys() - {p.display_name for p in cmd.parameters}:
                    raise LookupError(f"unknown option on {cmd.qualified_name}")
                i.namespace = SimpleNamespace(**values)
                await cmd._invoke_autocomplete(i, option, i.namespace)
                self.hits.add(("queried", self.last_target))
        elif "command" in action:
            cmd = command(self, action["command"])
            params = {p.display_name: p.name for p in cmd.parameters}
            options = {params[k]: unpack(self, v) for k, v in action["options"].items()}
            self.last_target = "command:" + action["command"]
            self.hits.add(("invoked", self.last_target))
            for k, val in action["options"].items():
                if val is not None:
                    self.hits.add(("supplied", "option:" + action["command"] + "." + k))

            async def invoke(i):
                bound = [cmd.binding] if cmd.binding else []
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
                # Preserve replay's compound interaction and its request numbering.
                ids, original = self.ids, i.id
                self.ids, i.id = itertools.count(99000000), original + 90000000
                try:
                    await cmd.callback(*bound, i, **options)
                finally:
                    self.ids = ids
                if self.recording:
                    self.action["confirm"] = normalize(self.address(*self.posts.get("confirm_button")))
                view, post, button = self.locate(self.action["confirm"], normalize)
                self.identify(button, "pressed")
                click = r.play.it(i.user.id, self.ch, original, post)
                click.response, click.followup = r.Response(self, click), r.Followup(self)
                if await view.interaction_check(click):
                    await r.as_discord(button.callback, click)
        elif action.get("restart"):
            async def invoke(i):
                await self.bot.on_ready()
                self.hits.add(("called", "listener:" + self.bot.on_ready.__module__ + ".on_ready"))
        else:
            mode = next(k for k in ("press", "submit", "dead") if k in action)
            view, msg, item = self.locate(action[mode], normalize)
            self.last_target = self.identify(item, {"press": "pressed", "submit": "submitted", "dead": "retried"}[mode])
            if mode == "submit":
                for _, field in screens.children(view):
                    if hasattr(field, "options"):
                        self.identify(field, "submitted")

            async def invoke(i):
                if r.wire:
                    address = action[mode]
                    custom = self.posted_ids[address["post"], address["edition"], address.get("index")]
                    if custom != item.custom_id and mode != "dead":
                        raise ValueError("live dispatch key changed since publication")
                    i.data = {"custom_id": custom}
                    if mode != "dead" and not r.recovery.admit(i, gateway=False):
                        raise ValueError("published control refused by admission")
                if mode == "dead":
                    if action["ready"]:
                        await self.bot.on_ready()
                    modal = isinstance(item, discord.ui.Modal)
                    i.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
                    i.data = {"custom_id": custom if r.wire else item.custom_id,
                              "component_type": item.type.value if r.restart_case and not modal else 2}
                    if msg:
                        msg.created_at = self.bot.started_at + dt.timedelta(seconds=-1 if action["old"] else 1)
                    if r.wire:
                        self.bot.dispatch("interaction", i)
                        await asyncio.gather(*r.dead_buttons._TASKS, *r.recovery._TASKS)
                    elif r.dead_buttons.answered(self.bot, i) is False:
                        await r.dead_buttons.reply(self.bot, i)
                    return
                if mode == "submit":
                    screens.fill(view, action["fields"], normalize)
                elif "choose" in action:
                    item._values = screens.select(item, action["choose"], normalize)
                if await view.interaction_check(i):
                    await r.as_discord(view.on_submit if mode == "submit" else item.callback, i)

        async def dispatch(i):
            if self.added:
                i.permissions = i.user.guild_permissions = discord.Permissions(action["permissions"])
                i.channel = unpack(self, action.get("place", self.channel(self.ch)))
            if action.get("busy"):
                # Acquire the write lock without changing any row. Closing
                # this connection releases it before the step is projected.
                with closing(r.connect(self.bot.db_path)) as writer:
                    writer.execute("BEGIN IMMEDIATE")
                    await invoke(i)
            else:
                await invoke(i)

        with patch.object(r.announcer, "deliver", interrupted) if action.get("interrupt") else nullcontext():
            return await r.Game.act(self, who, "interaction", dispatch, feed, msg)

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
    def __init__(self, r, sites=None):
        self.r, self.sites = r, sites
        self.recording = sites is not None
        self.deliver = r.announcer.deliver
        self.classes = [type("Offline", (Actions, base), {}) for base in (r.Game, r.SheetGame)]
        screens.install(r, sites)
        self.seed = None
        self.audits = {}
        self.current = None
        r.instant = r.epoch
        with r.prepared_db(r.seed, in_memory=True) as (uri, _), facts_coc.readonly(uri, r) as query:
            self.layout = facts_coc.schema(query)
        r.wire = None
        if "control_generation" in self.layout:
            r.wire = importlib.import_module("engine.discord.controls")
            r.recovery = importlib.import_module("engine.discord.recovery")
            generation = importlib.import_module("engine.storage.generation")
            r.wire_count = r.wire_longest = 0
            original = r.offline_bot

            async def stamped_bot(uri):
                with facts_coc.readonly(uri, r) as query:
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
                    cls.__module__.startswith(("engine.", "cocbot.", "apps.discord_bot.")):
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
                facts_coc.readonly(uri, r) as query:
            r.dirty.clear()
            g = self.classes[spec["sheets"]]()
            g.added = spec.get("added", False)
            g.channels, g.suggestions, g.grants, g.place = {}, {}, {}, None
            g.r, g.sites, g.recording, g.deliver = r, self.sites, self.recording, self.deliver
            g.scenario, g.emit, g.setup = spec["scenario"], emit, []
            r.Game.__init__(g, await r.offline_bot(uri), db, fixtures, spec["standard"], spec["language"] == "zh", g.finish)
            g.previous = g.bot
            g.projecting = True
            self.current = g
            try:
                if spec["sheets"]:
                    await g.characters()
                reader = g.reader = facts_coc.Reader(query, r, g, self.layout)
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
                    if reader.read():
                        raise ValueError("inconsistent seed " + key)
                else:
                    seed = reader.read()
                    self.audits[key] = balances.Balances(seed)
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
                rng = SimpleNamespace(Random=r.game_dice.current_rng)
                with patch.object(r.generation, "random", rng), patch.object(r.age, "random", rng), \
                        patch.object(r.pulp_views, "make_rng", r.game_dice.current_rng):
                    if self.recording:
                        g.db = Setup(g, db)
                    await steps(g)
            except Exception as e:
                e.add_note(f"{g.scenario} step {g.n} {getattr(g, 'action', None)}")
                raise
            finally:
                self.current = None
                g.live.clear()
                await g.bot.close()
