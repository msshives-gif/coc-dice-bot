"""Exercise merged and unchanged declarations through the real gateway parser."""
import asyncio
from copy import deepcopy
from functools import partial, wraps
from pathlib import Path
import sys
from unittest.mock import patch


async def routes(c):
    from engine import launch
    from engine.discord import routing
    from engine.storage.bot_store import Published
    from tests import test_launch_universal as base
    from tools.proof import wire

    first, second, third = (c.started[k] for k in ("coc", "im", "mosh"))
    c.server_games["81"] = {"coc", "im", "mosh"}
    c.channel_games.update({"82": "im", "83": "mosh", "84": "coc"})
    before = base._snapshot(c)
    await partial_numbers(c, base)

    async def send(path, channel, expected_game=None, *, focus=None, shared=True, **values):
        data = wire.command(path, [dict(name=n, type={bool: 5, int: 4, str: 3}[type(v)], value=v, focused=n == focus)
                                   for n, v in values.items()])
        return await base._request(c, expected_game, name=data["name"], options=data["options"], channel=channel,
                                   kind=4 if focus else 2, shared=shared)

    async def received(*args, **params):
        it = args[-1]
        assert it.command.qualified_name == expected
        await it.response.send_message((vars(it.namespace), params), ephemeral=True)

    def observe(game, path):
        nonlocal expected
        expected = path
        name, *subs = path.split()
        root = c.game_commands[game.key].roots[name]
        return patch.object(root.get_command(subs[0]) if subs else root, "_callback", received)

    expected = None
    for game, room in ((second, 82), (third, 83)):
        message = await send("roll", room, expr="1d6", hidden=True)
        assert "hidden" in message and game.title in message
    with observe(second, "test"):
        ns, params = await send("test", 82, second, subject="x", no_spend=False, advantage=3)
        assert ns == dict(subject="x", no_spend=False, advantage=3)
        assert all(params[k] == v for k, v in ns.items())
    with observe(third, "test"):
        ns, params = await send("test", 83, third, subject="x", advantage=1, disadvantage=0)
        assert ns["advantage"] is params["advantage"] is True
        assert ns["disadvantage"] is params["disadvantage"] is False
    assert "advantage is 0 or 1" in await send("test", 83, subject="x", advantage=2)
    for name, value in (("no_spend", False), ("added", 0)):
        line = await send("test", 83, subject="x", **{name: value})
        assert name in line and second.title in line and third.title in line
    assert second.title + " needs target" in await send("attack", 82, weapon=1)
    assert third.title + " needs distance" in await send("attack", 83, weapon=1)
    values = ["Elbow", "Garden", "Hill", "Horizon"]
    for query, wanted in (("", values), ("hI", ["Hill"])):
        choices = await send("attack", 82, focus="distance", distance=query)
        assert [choice.value for choice in choices] == wanted
    line = await send("attack", 82, weapon=1, target=2, distance="wrong")
    assert "distance" in line and all(v in line for v in values)
    assert await send("attack", 83, third, focus="distance", distance="", target=1)
    assert await send("attack", 83, focus="target", target="") == []
    assert not c.publisher.signals
    with observe(first, "rolls"):
        for values in (dict(number=3), dict(roll=3, number=3)):
            ns, params = await send("rolls", 84, first, **values)
            assert ns == {"roll": 3} and params["roll"] == 3
    for room, game in ((84, first), (82, second), (83, third)):
        with observe(game, "rolls"):
            ns, params = await send("rolls", room, game, code=" #A3F91C ")
            assert ns == {"code": " #A3F91C "} and params == dict(ns, roll=None)
    line = await send("rolls", 84, roll=3, number=4)
    assert "roll" in line and "number" in line
    fourth = c.started["eote"]
    c.channel_games["85"] = "eote"
    for channel, game, own in ((84, first, "investigator"), (82, second, "sheet"), (83, third, "sheet"),
                               (85, fourth, "sheet")):
        c.server_games["81"].add(game.key)
        join = c.game_commands[game.key].roots["campaign"].get_command("join")
        param = join._params[own]
        callback = param.autocomplete
        calls = []

        @wraps(callback)
        async def complete(*args):
            choices = await callback(*args)
            calls.append((launch.current(), args[-1], choices))
            return choices

        with observe(game, "campaign join"), patch.object(param, "autocomplete", complete):
            ns, params = await send("campaign join", channel, game, character="3", campaign="1")
            assert ns == params == {own: "3", "campaign": "1"}
            choices = await send("campaign join", channel, game, focus="character", character="Demo")
            assert calls == [(game, "Demo", choices)]
            with patch.dict(c.server_games, {"81": {game.key}}):
                ns, params = await send("campaign join", channel, game, **{own: "3"})
                assert ns == {own: "3"} and params[own] == "3"
            with patch.dict(c.server_games, {"81": {game.key, "eote" if game is not fourth else "im"}}):
                ns, params = await send("campaign join", channel, game, character="3")
                assert ns == {own: "3"} and params[own] == "3"
        assert "needs character" in await send("campaign join", channel)
        for wrong in (3, "", False):
            assert "Check character" in await send("campaign join", channel, character=wrong)
        assert "character" in await send("campaign join", channel, game, character="999", campaign="1")
        for old in ("investigator", "sheet"):
            line = await send("campaign join", channel, **{old: "3"})
            assert line == f"Leave out {old}. It is not available for /campaign join here."
            assert await send("campaign join", channel, focus=old, **{old: ""}) == []
    c.server_games["81"].remove("eote")
    assert await send("campaign join", 84, first, focus="campaign", campaign="") == []
    with observe(third, "campaign required"):
        assert await send("campaign required", 83, third) == ({}, {})
        assert "has no /campaign required" in await send("campaign required", 84)
        assert "No game is chosen" in await send("campaign required", 89)
    with patch.dict(c.server_games, {"81": {"coc", "im"}}):
        assert "off on this server" in await send("campaign required", 84, shared=False)
        line = await send("help", 89)
        assert all(w in line for w in (first.title, second.title, "/bot channel", "/help", "Manage Channels"))
    assert "has no /test" in await send("test", 84, subject="x")
    with patch.dict(c.server_games, {"81": {"mosh", "eote"}}), patch.dict(c.channel_games, {"85": "eote"}):
        assert "at most 60 characters" in await send("test", 85, subject="x" * 61)
        with observe(fourth, "sheet"):
            ns, params = await send("sheet", 85, fourth, name="Leaf", guided=True)
            assert ns == dict(name="Leaf", guided=True) and params["guided"] is True
    with patch.dict(c.server_games, {"81": {"im", "eote"}}), patch.dict(c.channel_games, {"85": "eote"}):
        assert "has no /cast damage" in await send("cast damage", 85, sheet=1, amount=2)
        assert "has no /cast encounter" in await send("cast encounter", 82)
        with observe(second, "cast damage"):
            ns, params = await send("cast damage", 82, second, sheet=1, amount=2)
            assert ns == dict(sheet=1, amount=2) and params["sheet"] == 1 and params["amount"] == 2
        for path, options in (("gm test", dict(subject="Cloud", adjustments="1 boo")),
                              ("test", dict(subject="Wind", adjustments="2 set")),
                              ("gm session", {}), ("cast encounter", {}), ("campaign info", {})):
            with observe(fourth, path):
                ns, params = await send(path, 85, fourth, **options)
                assert ns == options and all(params[k] == v for k, v in options.items())
        assert "adjustments" in await send("gm test", 82, sheet=1, subject="Cloud", adjustments="1 boo")
        assert "modifier" in await send("gm test", 85, subject="Cloud", modifier=1)
    # A packet from the previous layout must not silently lose a field on any shared root.
    with patch.dict(c.server_games, {"81": {"coc"}}):
        assert "target_or_skill" in await send("check", 84)
        assert c.publisher.signals.pop("81")
    for key, path, name, value in (
        ("coc", "help", "removed", 0), ("coc", "rolls", "number", 3), ("im", "rolls", "roll", 3),
        ("coc", "campaign join", "sheet", ""), ("mosh", "campaign join", "investigator", ""),
        ("coc", "campaign join", "character", "3"), ("im", "campaign join", "character", "3"),
        ("eote", "sheet", "removed", False), ("mosh", "test", "no_spend", False),
        ("mosh", "attack", "target", 0), ("im", "campaign create", "game", "coc"),
    ):
        with patch.dict(c.server_games, {"81": {key}}):
            line = await send(path, 89, **{name: value})
            assert name in line.replace(r"\_", "_"), (key, path, line)
            assert c.publisher.signals.pop("81")
            assert await send(path, 89, focus=name, **{name: value}) == []
            assert c.publisher.signals.pop("81")
    # From a different pair, including a retired selector value.
    with patch.dict(c.server_games, {"81": {"mosh", "eote"}}):
        assert r"no\_spend" in await send("test", 83, subject="x", no_spend=False)
        assert await send("test", 83, focus="no_spend", no_spend=False) == []
    with patch.dict(c.server_games, {"81": {"coc", "mosh"}}):
        for focus in (None, "game"):
            data = wire.command("campaign create", [dict(name="game", type=3, value="im", focused=bool(focus))])
            answer = await base._request(c, None, channel=84, name="campaign", kind=4 if focus else 2,
                                         options=data["options"])
            assert answer == [] if focus else "game" in answer

    # A pre-merge switch still fits its own boolean game. Tags cannot coerce invalid values.
    with observe(third, "test"):
        ns, params = await send("test", 83, third, subject="x", advantage=True)
        assert ns["advantage"] is params["advantage"] is True
        # A selected suggestion may still carry its string subclass in offline playback.
        class Suggestion(str):
            pass

        options = [dict(name="subject", type=3, value=Suggestion("x"))]
        ns, params = await base._request(c, third, name="test", channel=83, options=options)
        assert ns["subject"] == params["subject"] == "x"
    for channel, tag, value in ((83, 5, 2), (82, 4, True), (82, 4, 1.5), (82, 5, True)):
        options = [dict(name="subject", type=3, value="x"), dict(name="advantage", type=tag, value=value)]
        assert "advantage" in await base._request(c, None, name="test", channel=channel, options=options)
        options[0].update(value="", focused=True)
        await base._request(c, third if channel == 83 else second, kind=4, name="test", channel=channel, options=options)
    assert not c.publisher.signals
    await busy_lookup(c, base)
    row = Published("confirmed", {"test": ["im", "mosh"], "patron": "im"}, "", "", 0)
    with patch.dict(c.published, {"81": row}), patch.dict(c.server_games, {"81": set(c.started)}):
        assert "being updated" in await send("test", 82, shared=False, subject="x")
        assert "81" in c.publisher.signals
        with observe(second, "patron"):
            await send("patron", 82, second)

    packet = base._payload(None, 2, name="rolls", channel=84, options=[dict(name="roll", type=4, value=3)])
    original = deepcopy(packet["data"])
    seen = []

    async def same(it, roll, code):
        assert code is None
        seen.append((it.data is packet["data"], roll, launch.current()))

    with patch.dict(c.server_games, {"81": {"coc"}}), patch.object(routing, "fit") as fit, \
            patch.object(c.game_commands["coc"].roots["rolls"], "_callback", same), base._responses(c):
        c._connection.parse_interaction_create(packet)
        await base._drain()
        fit.assert_not_called()
    assert seen == [(True, 3, first)] and packet["data"] == original
    assert base._snapshot(c) == before
    await shared_loop(c, base)
    await legacy(c, base)
    await campaign_save(c, base)
    await single_owners(c, base, wire)
    with patch.dict(c.server_games, {"81": {"coc", "im"}}):
        await standing_posts(c, base, wire)
    await failed_upgrade(c, base, send, observe)


async def failed_upgrade(c, base, send, observe):
    """A failed neighbour's last published 25-child group predates the shared PDF leaf."""
    from engine.discord import merged
    from engine.storage.bot_store import Published

    saved = merged.snapshot(c, "im")
    gm = next(root for root in saved["roots"] if root["name"] == "gm")
    # Cast changes used to share the GM group with two awards and no GM export.
    cast = next(root for root in saved["roots"] if root["name"] == "cast")
    saved["roots"].remove(cast)
    gm["options"].extend(cast["options"])
    award = next(o for o in gm["options"] if o["name"] == "award")
    group = dict(award, name="award-all", options=[o for o in award["options"] if o["name"] in
                                                  ("amount", "reason", "campaign")])
    award["options"] = [o for o in award["options"] if o["name"] != "everyone"]
    next(o for o in award["options"] if o["name"] == "sheet")["required"] = True
    gm["options"] = [group if o["name"] == "pdf" else o for o in gm["options"]]
    before = deepcopy(saved)
    assert len(gm["options"]) == 25
    fourth = c.started["eote"]
    base._campaign(c, "eote", "Harbor", 398)
    row = Published("previous", {"gm": ["eote", "im"]}, "", "", 0)
    with (patch.dict(c.server_games, {"81": {"im", "eote"}}), patch.dict(c.published, {"81": row}),
          patch.dict(c.started), patch.dict(c.failed, {"im": "offline"}), patch.dict(c.known_roots)):
        del c.started["im"]
        for declaration in (saved, saved["roots"]):
            c.known_roots["im"] = declaration
            projection = c.publisher._project("81")
            assert projection, c.publisher.states
            payload, owners, included, _ = projection
            assert owners["gm"] == ["eote", "im"] and included == ("eote",)
            published = next(root for root in payload if root["name"] == "gm")
            names = {o["name"] for o in published["options"]}
            assert names == {o["name"] for o in gm["options"]} - {"award-all"} | {"pdf"}
            with observe(fourth, "gm session"):
                assert await send("gm session", 398, fourth) == ({}, {})
            assert saved == before


async def standing_posts(c, base, wire):
    """Two tables share a server. The GM acts outside both linked rooms."""
    from types import SimpleNamespace
    from engine import launch

    public = []

    async def send(room, text, *, allowed_mentions, **kw):
        public.append((launch.current(), room, text, allowed_mentions.to_dict()))

    def channel(room):
        return SimpleNamespace(id=room, send=partial(send, room))

    for key, role, param, side, room in (("coc", "keeper", "user", 84, 391), ("im", "gm", "player", 82, 392)):
        cid = base._campaign(c, key, "Blue " + key, room)
        game = c.started[key]
        for action, enabled, who in (("assistant", True, 27), ("assistant", False, 27), ("invite", None, 29)):
            target = dict(id=str(who), username="guest", discriminator="0", avatar=None)
            options = [dict(name=param, type=6, value=str(who)), dict(name="campaign", type=3, value=str(cid))]
            if enabled is not None:
                options.append(dict(name="enabled", type=5, value=enabled))
            data = wire.command(role + " " + action, options, {"users": {str(who): target}})
            packet = base._payload(None, 2, name=role, channel=side, options=data["options"])
            packet["data"]["resolved"] = data["resolved"]
            with base._responses(c) as calls, patch.object(c, "get_channel", channel):
                c._connection.parse_interaction_create(packet)
                await base._drain()
            (owner, line, private), = calls
            assert owner is game and private and f"<@{who}>" in line, line
            (source, destination, text, mentions), = public
            assert source is game and destination == room and f"<@{who}>" in text
            assert mentions == {"parse": [], "users": [who]}
            public.clear()


async def single_owners(c, base, wire):
    """R9. Native packets, including old global commands, must respect campaign links."""
    from itertools import combinations
    from engine.discord import merged, resolver

    rooms = {k: i for i, k in enumerate(c.started, 301)}
    for k, room in rooms.items():
        base._campaign(c, k, "Table " + k, room)
    # The links stay fixed throughout the matrix. Read each room once from the real files.
    links = {str(i): resolver.active_links(c, None, str(i), None) for i in (*rooms.values(), 399)}

    def lookup(client, it, here, parent):
        assert client is c and str(it.channel_id) == here and parent is None
        return links[here]

    async def unexpected(it):
        raise AssertionError("A refused command entered a handler")

    before = base._snapshot(c)
    for size in (2, 3):
        for keys in combinations(c.started, size):
            with patch.dict(c.server_games, {"81": set(keys)}), patch.object(resolver, "active_links", lookup):
                for name, group in merged.declarations(c, keys).items():
                    if len(group) != 1:
                        continue
                    owner, = group
                    node = group[owner][1]
                    path = name
                    while children := [o for o in node.get("options", ()) if o["type"] in (1, 2)]:
                        node = children[0]
                        path += " " + node["name"]
                    for key, channel in (*rooms.items(), (None, 399)):
                        if key == owner:
                            continue
                        option = next(iter(node.get("options", ())), None)
                        args = [dict(name=option["name"], type=option["type"], value="x")] if option else []
                        for kind in (2, 4):
                            if kind == 4 and args:
                                args[0]["focused"] = True
                            packet = wire.command(path, args)
                            data = base._payload(None, kind, name=name, options=packet["options"], channel=channel)
                            del data["data"]["guild_id"]
                            start = len(base._opens)
                            with base._responses(c) as calls, patch.object(c.tree, "_call", unexpected):
                                c._connection.parse_interaction_create(data)
                                await base._drain()
                            assert all(p.endswith("?mode=ro") for p in base._opens[start:])
                            (game, line, private), = calls
                            assert game is None
                            if kind == 4:
                                assert line == []
                                continue
                            assert private
                            if key is None:
                                assert "No game is chosen" in line and "/bot channel" in line
                            elif key not in keys:
                                assert c.titles[key] + " is off on this server" in line
                                assert "a Imperium" not in line
                            else:
                                assert f"{c.titles[key]} has no /{path} command." in line
                                assert line.endswith(f"Try a channel playing {c.titles[owner]}.")
                                if key == "coc" and name in ("test", "sheet"):
                                    other = {"test": "check", "sheet": "character"}[name]
                                    assert f"Use /{other} here." in line
    assert base._snapshot(c) == before


async def busy_lookup(c, base):
    import sqlite3
    from unittest import TestCase
    from apps.im_bot import extended as commands
    from engine.table import shown_ids
    from imbot import extended
    from tools.proof import wire

    async def check(key, path, **values):
        values = [dict(name=n, type=4 if isinstance(v, int) else 3, value=v) for n, v in values.items()]
        packet = wire.command(path, values)
        error = sqlite3.OperationalError("database is locked")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with patch.dict(c.server_games, {"81": {key}}), TestCase().assertNoLogs(level="ERROR"), \
                patch.object(shown_ids, "resolve", side_effect=error) as lookup:
            text = await base._request(c, c.started[key], name=packet["name"], options=packet["options"], channel=89)
            lookup.assert_called_once()
            if path == "report":
                assert "NOT saved" in text and text.endswith("\nExample")
            else:
                assert text == "The database is busy. Please try again in a moment."

    before = base._snapshot(c)
    for key, game in c.started.items():
        await check(key, "rolls", code="abc123")
        await check(key, "rolls", **{game.commands.roll_number: 17})
        await check(key, "report", text="Example", code="abc123")
        await check(key, "report", text="Example", roll=17)
    with patch.object(extended, "read") as task, patch.object(extended, "available", return_value=True):
        task.return_value.id = 1
        task.return_value.character = 1
        await check("im", "extended edit", task=1, action="exclude", code="abc123")

        async def confirm(it, **kwargs):
            from engine.storage.connection import get_conn

            # Saving a question needs the write lock even when no roll was selected.
            with get_conn(it.client.db_path) as db:
                db.execute("BEGIN EXCLUSIVE")
                db.rollback()
            await it.response.send_message("Confirm", ephemeral=True)

        def pending(tx, task):
            return tx.execute("SELECT 1, name FROM sqlite_master LIMIT 1")

        with patch.dict(c.server_games, {"81": {"im"}}), patch.object(commands, "submit", confirm), \
                patch.object(extended, "pending_rolls", pending):
            args = [dict(name="task", type=4, value=1), dict(name="action", type=3, value="close")]
            options = wire.command("extended edit", args)["options"]
            line = await base._request(c, c.started["im"], name="extended", options=options)
            assert line == "Confirm", line
    assert base._snapshot(c) == before


async def shared_loop(c, base):
    from contextlib import closing
    import sqlite3
    from threading import Event
    from unittest import TestCase
    from engine import launch
    from engine.discord import response_watch as watch, routing

    first, second = c.started["coc"], c.started["im"]
    before = base._snapshot(c)
    with patch.dict(c.server_games, {"81": {"im"}}), closing(sqlite3.connect(c.database_paths["im"])) as db:
        db.execute("BEGIN EXCLUSIVE")
        from engine.discord import help
        from tests import conftest
        import discord

        # This reader is locked before any game can see the command. No handler may run.
        draft = "@everyone https://example.invalid/ " + "z" * 1000
        options = [dict(name="text", type=3, value=draft)]
        with patch.object(sqlite3, "connect", conftest._real_connect), \
                patch.object(discord.InteractionResponse, "send_message") as send, \
                patch.object(c.tree, "_call") as handler, TestCase().assertLogs(level="WARNING") as logged:
            c._connection.parse_interaction_create(base._payload(None, 2, name="report", options=options))
            await base._drain()
        handler.assert_not_called()
        send.assert_awaited_once()
        line, = send.await_args.args
        args = send.await_args.kwargs
        assert "NOT saved" in line and line.endswith("\n" + draft[:1000])
        assert args["ephemeral"] and args["suppress_embeds"] and not args["allowed_mentions"].to_dict()["parse"]
        assert all("@everyone" not in log for log in logged.output)
        assert db.execute("SELECT count(*) FROM bug_reports").fetchone() == (0,)

        draw = help.draw
        menus = []

        def capture(declared, lang, start, *args):
            result = draw(declared, lang, start, *args)
            menus.append((start.card, len(result[1].menu.options)))
            return result

        # Avoid the fixture's extra synchronous pragma on the exclusively locked file.
        with patch.object(sqlite3, "connect", conftest._real_connect), patch.object(help, "draw", capture), \
                patch.object(routing.resolver, "active_links", return_value={}):
            assert await base._request(c, second, shared=False) == second.title
        assert menus[0][0] == "help_busy" and menus[0][1] > 0
        db.rollback()
        db.execute("BEGIN IMMEDIATE")
        options = [dict(name="subject", type=3, value="demo"), dict(name="value", type=4, value=50)]
        with TestCase().assertNoLogs(level="ERROR"):
            line = await base._request(c, second, name="test", options=options)
        assert line == "The database is busy. Please try again in a moment."
        assert db.execute("SELECT count(*) FROM tests").fetchone() == (0,)

    from apps.universal import main
    values = dict(BOT_AUTOCOMPLETE_TYPES="1")
    with TestCase().assertLogs(main.log, "WARNING") as warnings:
        assert main.autocomplete_limit(values, test=False) == 0
        assert len(warnings.output) == 1 and "only available on the test application" in warnings.output[0]
    c.autocomplete_left = main.autocomplete_limit(values, test=True)
    options = [dict(name="subject", type=3, focused=True, value="private"), dict(name="sheet", type=4, value="9123")]
    with TestCase().assertLogs(level="INFO") as captured:
        await base._request(c, second, name="test", channel=82, kind=4, options=options)
        for _ in range(20):
            routing._autocomplete_types(c, dict(name="test", options=options))
    records = [r.getMessage() for r in captured.records if r.getMessage().startswith("Autocomplete /")]
    assert records == ["Autocomplete /test focused=subject options=subject=3/str sheet=4/str"] * 20

    loop = asyncio.get_running_loop()
    held = Event()
    started = asyncio.Queue()

    def slow():
        loop.call_soon_threadsafe(started.put_nowait, launch.current())
        held.wait()
        return launch.current()

    with launch.using(first):
        jobs = [asyncio.create_task(launch.blocking(slow)) for _ in range(3)]
    try:
        assert await started.get() is first and await started.get() is first
        with launch.using(second):
            assert await launch.blocking(launch.current) is second
        heard = asyncio.Event()
        watch.background_log(loop.call_soon_threadsafe, heard.set)
        await heard.wait()
        assert started.empty()
        from engine.discord import announcer
        ran = []

        async def queued(it):
            await launch.blocking(ran.append, True)

        # Advance just the queue timer. No wall-clock assumptions about worker startup.
        later = loop.call_later

        def fire(seconds, callback, *args, **kwargs):
            if seconds == launch.WORKER_WAIT and callback.__name__ == "expire":
                return loop.call_soon(callback)
            return later(seconds, callback, *args, **kwargs)

        with patch.dict(c.server_games, {"81": {"coc"}}), patch.object(loop, "call_later", fire), \
                patch.object(c.game_commands["coc"].roots["help"], "_callback", announcer._entry(queued, 0)):
            line = await base._request(c, first, channel=84)
        assert line == "All workers for this game are busy. Please try again in a moment."
    finally:
        held.set()
        await asyncio.gather(*jobs)
    assert not ran

    # Even when the channel and its send are immediately available, another
    # task should get a turn between successive pending posts.
    with launch.using(first):
        from apps.discord_bot.play.rolls import push_delivery
        order = []

        async def complete(path, number, **kwargs):
            order.append(number)
            loop.call_soon(order.append, "peer")

        with patch.object(push_delivery, "pending", return_value=[(1, "82"), (2, "82")]), \
                patch.object(push_delivery, "complete", complete), patch.object(c, "get_channel"):
            await push_delivery.sweep(c)
        assert order == [1, "peer", 2]

    # Simulate a single blocking turn, then a different game running before the delayed tick.
    alarms = []
    with patch.object(loop, "call_at", lambda when, fn, due: alarms.append((fn, due))), \
            patch.object(loop, "time", return_value=10) as now, patch.object(watch, "_background_warning") as warning:
        watch.watch_loop(lambda: False)
        with launch.using(first), watch.running("/help"):
            now.return_value = 11
        with launch.using(second), watch.running("control"):
            now.return_value = 11.1
        tick, due = alarms.pop()
        tick(due)
        assert warning.call_count == 1
        fmt, *args = warning.call_args.args
        assert fmt % tuple(args) == "Event loop wake-up delayed 1.000s (game coc, entry /help)"
        tick, due = alarms.pop()
        now.return_value = due - 0.001
        with launch.using(first), watch.running("/help"):
            now.return_value = due + 0.001
        with launch.using(second), watch.running("/test"):
            now.return_value = due + 1.001
        tick(due)
        fmt, *args = warning.call_args.args
        assert fmt % tuple(args) == "Event loop wake-up delayed 1.001s (game im, entry /test)"
    assert base._snapshot(c) == before


async def campaign_save(c, base):
    from contextlib import closing
    import sqlite3
    from engine import launch
    from engine.table.roster import CampaignRoster, roster
    from tools.proof import wire

    first = c.started["coc"]
    options = wire.command("campaign create", [dict(name="name", type=3, value="Demo"),
                                               dict(name="ruleset", type=3, value="pulp")])["options"]

    async def create():
        with base._responses(c) as calls:
            c._connection.parse_interaction_create(base._payload(None, 2, name="campaign", channel=84, options=options))
            await base._drain()
        (game, line, private), = [call for call in calls if call[2]]
        create.notices = [call for call in calls if not call[2]]
        assert game is first and all(sender is first for sender, _, _ in create.notices)
        return line

    before = base._snapshot(c)
    with patch.dict(c.server_games, {"81": {"coc"}}):
        with patch.object(CampaignRoster, "set_rules", side_effect=sqlite3.OperationalError("database is locked")) as save:
            assert await create() == "The database is busy. Please try again in a moment."
            save.assert_called_once()
            assert not create.notices  # A refused creation posts nothing in the channel.
        assert base._snapshot(c) == before
        assert "Demo" in await create()
        # The public link notice is a channel message of its own, never a followup to this
        # private receipt (its delivery is checked in tests/test_campaign_threads.py).
        assert not create.notices

        from engine.discord import announcer
        from engine.storage.connection import get_conn
        from engine.storage.one_tx import one_tx

        async def later(it):
            with get_conn(it.client.db_path) as db, one_tx(db) as tx:
                tx.execute("UPDATE campaign_records SET name='Saved' WHERE name='Demo'")
            raise sqlite3.OperationalError("database is locked")

        with patch.object(c.game_commands["coc"].roots["help"], "_callback", announcer._entry(later, 0)):
            line = await base._request(c, first, channel=84)
        assert line == ("A change was saved before the database became busy. "
                        "Check the result before repeating this action.")
    with launch.using(first), closing(sqlite3.connect(c.database_paths["coc"])) as db:
        assert db.execute("SELECT name FROM campaign_records").fetchall() == [("Saved",)]
        assert db.execute("SELECT channel_id FROM campaign_links").fetchall() == [("84",)]
        assert roster(db)._rules(1)[1].ruleset == "pulp"


async def legacy(c, base):
    from contextlib import closing
    import sqlite3
    from unittest import TestCase
    from engine import config, launch
    from engine.discord import controls

    before = base._snapshot(c)
    with patch.dict(config._universal_values, {"BOT_LEGACY_GAME": "mosh"}):
        c._legacy(None)
    with launch.using(c.started["mosh"]):
        custom = controls.stamped("screen:jhelp:s")
        lineage = controls.active.lineage
    assert custom.startswith("!")
    with patch.dict(c.server_games, {"81": {"mosh"}}):
        assert "Mothership" in await base._press(c, custom, c.started["mosh"])
        old = "!99" + custom[3:]
        assert "predates an update" in await base._press(c, old, c.started["mosh"])
    # An old marker carries no game identity. A shared control of the
    # same generation is indistinguishable until the mapping is disabled.
    with launch.using(c.started["im"]):
        foreign = "!" + controls.stamped("screen:jhelp:s")[1:]
    assert foreign == custom
    with patch.dict(c.markers), patch.dict(config._universal_values, {"BOT_LEGACY_GAME": "im"}):
        del c.markers["!"]
        with TestCase().assertLogs(level="WARNING") as logs:
            c._legacy(("mosh", lineage))
        assert "!" not in c.markers and "differs" in logs.output[0]
        assert await base._press(c, foreign, None) == (
            "This control is from an earlier version. Please open a new screen.")
    with closing(sqlite3.connect(c.store.path)) as db:
        assert db.execute("SELECT game, lineage FROM legacy").fetchall() == [("mosh", lineage)]
    assert base._snapshot(c) == before

    from tests import roll_lookups
    await roll_lookups.check(c)


async def partial_numbers(c, base):
    for keys, channel, name, focus, number in (
        ({"coc"}, 84, "check", "target_or_skill", "bullets"),
        ({"im"}, 82, "test", "subject", "sheet"),
        ({"mosh"}, 83, "test", "subject", "sheet"),
        ({"im", "mosh"}, 82, "test", "subject", "sheet"),
    ):
        key = c.channel_games[str(channel)]
        param = c.game_commands[key].roots[name]._params[focus]
        request = partial(base._request, c, name=name, channel=channel)
        callback = param.autocomplete
        completed = []

        @wraps(callback)
        async def record(*args):
            choices = await callback(*args)
            completed.append(choices)
            return choices

        with patch.dict(c.server_games, {"81": keys}), patch.object(param, "autocomplete", record):
            for value in (1, "1", "", 0):
                options = [dict(name=focus, type=3, value="", focused=True), dict(name=number, type=4, value=value)]
                assert await request(c.started[key], kind=4, options=options) == completed.pop()
            assert number in await request(None, options=[dict(name=focus, type=3, value="x"),
                                                         dict(name=number, type=4, value="1")])
    assert not c.publisher.signals


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    from engine import launch
    launch.universal()
    from tests.test_universal_merge import run
    asyncio.run(run(Path(sys.argv[1]), routes))
else:
    from tests import early
    from tests.test_universal_merge import _start

    @early.ahead(partial(_start, __file__, timeout=90))
    def test_routes():
        _start(__file__, timeout=90).result()
