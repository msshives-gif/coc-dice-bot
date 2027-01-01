"""Server changes, kept declarations and cross-game link checks on invented databases."""
import asyncio
from contextlib import closing
from functools import partial
import json
from pathlib import Path
import sqlite3
import sys
from unittest import TestCase
from unittest.mock import AsyncMock, patch


async def publication(c):
    from engine import launch
    from engine.discord import publication, resolver
    from tests import test_launch_universal as base, test_universal_servers as servers
    from tools.proof import wire

    servers.base, servers.launch = base, launch
    ask, restart = servers._ask, servers._restart
    reads = ["coc", "im", "mosh", "eote"]
    original = base._snapshot(c)
    uploads = []

    async def accept(app, guild, payload):
        servers._validate(payload)
        uploads.append({r["name"]: r for r in payload})

    c.http.bulk_upsert_guild_commands = accept
    for key in ("coc", "im"):
        message = await ask(c, "enable", key, write=True)
        assert "is on" in message and "81" in c.publisher.queue
    assert all(n in message for n in ("/campaign", "/help", "/rolls", "/bot status"))
    await c.publisher._turn("81")
    row = c.published["81"]
    shared = {"help", "roll", "rolls", "campaign", "report"}
    assert {n for n, v in row.owners.items() if v == ["coc", "im"]} == shared
    assert row.created == len(uploads[0]) and row.owners["patron"] == "im"
    for key in ("coc", "im"):
        own = c.projection([key]).payload
        assert c.known_roots[key]["roots"] == own
        for root in own:
            if root["name"] not in shared:
                assert uploads[0][root["name"]] == root
    create = next(s for s in uploads[0]["campaign"]["options"] if s["name"] == "create")
    assert [o["name"] for o in create["options"]] == ["name", "link_channel", "ruleset", "game"]
    assert [ch["value"] for ch in create["options"][-1]["choices"]] == ["coc", "im"]
    assert "/campaign, /help, /report, /roll, /rolls" in await ask(c, "status", reads=reads)

    for failed in (False, True):
        new = restart(c, failure=failed)
        new.http.bulk_upsert_guild_commands = AsyncMock()
        new.publisher.changed("81", games=True)
        await new.publisher._turn("81")
        new.http.bulk_upsert_guild_commands.assert_not_called()
        assert new.publisher.status("81") == "up to date." and new.published["81"] == row
        if failed:
            assert "start-up failed" in await base._request(new, None, name="help")
            new.titles = dict(c.titles)
            del new.titles["im"]
            new._admin_keys = c._admin_keys
            new._load_store()
            assert new.titles["im"] == c.titles["im"]
            assert new.publisher._project("81") is None and new.publisher.status("81") == "up to date."
        await new.close()

    _, yes, _ = await ask(c, "disable", "im", preview=True, reads=["im"])
    await ask(c, None, custom=yes, write=True, reads=["im"])
    assert "being updated" in await base._request(c, None, shared=False, name="campaign",
                                                 options=wire.command("campaign info")["options"])
    await c.publisher._turn("81")
    assert len(uploads) == 2 and c.published["81"].created == row.created
    assert [r for n, r in uploads[-1].items() if n != "bot"] == c.projection(["coc"]).payload
    old_packet = wire.command("campaign create", [dict(name="name", type=3, value="Late"),
                              dict(name="game", type=3, value="im"), dict(name="link_channel", type=5, value=True)])
    line = await base._request(c, None, name="campaign", channel=86, options=old_packet["options"])
    assert "game" in line and base._snapshot(c) == original
    # A real stage-11 payload is just the list, with string owners.
    roots = c.known_roots["coc"]["roots"]
    with closing(sqlite3.connect(c.store.path)) as db, db:
        db.execute("UPDATE known_roots SET payload=?, digest=? WHERE game='coc'",
                   (json.dumps(roots), publication.digest(roots)))
    old = restart(c)
    old.http.bulk_upsert_guild_commands = AsyncMock()
    old.publisher.changed("81", games=True)
    await old.publisher._turn("81")
    old.http.bulk_upsert_guild_commands.assert_not_called()
    assert old.known_roots["coc"] == roots and old.published == c.published
    await old.close()
    c._load_store()
    await ask(c, "enable", "im", guild=91, write=True)
    line = await ask(c, "enable", "eote", guild=91, write=True)
    assert "is on" in line and c.server_games["91"] == {"im", "eote"}
    await c.publisher._turn("91")
    for name in ("campaign", "gm", "cast", "test"):
        assert c.published["91"].owners[name] == ["eote", "im"]
    assert len(uploads[-1]["test"]["options"]) == 23
    assert len(uploads[-1]["gm"]["options"]) == 16
    assert len(uploads[-1]["cast"]["options"]) == 13
    restored = restart(c)
    assert restored.published["91"] == c.published["91"]
    await restored.close()
    await old_commands(c, servers)
    host_commands()
    c._load_store()
    for game in ("im", "mosh"):
        await ask(c, "enable", game, write=True)
    await c.publisher._turn("81")
    assert base._snapshot(c) == original
    await option_limit(c, ask)
    base._campaign(c, "coc", "*Private*", 87)
    await links(c, base, wire)
    await menu(c, base)
    base._campaign(c, "im", "Hidden", 87)
    with TestCase().assertLogs(resolver.__name__, "ERROR") as logs:
        resolver.scan_links(c)
    line, = logs.output
    assert all(s in line for s in ("87", "coc", "im")) and "Private" not in line and "Hidden" not in line
    await ownership(c, base, servers, wire)


async def old_commands(original, servers):
    from engine.discord import bot, publication, tasks
    from tests.limited_http import global_limit

    async with global_limit() as http:
        with TestCase().assertRaises(asyncio.TimeoutError):
            await tasks.bounded(http.get_global_commands(432), 0.02)
    old = [{"name": "roll"}, {"name": "help"}]
    for result in (old, [], RuntimeError("private detail"), "", {}, [{}]):
        client = servers._restart(original)
        client._connection.application_id = 432
        servers._guilds(client, 81, 91)
        client.http.bulk_upsert_guild_commands = AsyncMock()
        remote = client.http.get_guild_commands = AsyncMock()
        get = client.http.get_global_commands = AsyncMock(return_value=result)
        if isinstance(result, Exception):
            get.side_effect = result
        before = await servers._status(client)
        warnings = TestCase().assertLogs if result != [] else TestCase().assertNoLogs
        with patch.object(bot, "after_ready", AsyncMock()), \
                warnings(publication.__name__, "WARNING") as logs:
            await client.on_ready()
            await client.on_ready()
            await client.publisher.global_check
            await asyncio.gather(*client.ready_tasks.values())
        get.assert_awaited_once_with(432)
        remote.assert_not_called()
        text = await servers._status(client)
        if result == []:
            assert text == before
        elif result == old:
            warning, = logs.output
            assert all(word in warning for word in ("WARNING", "2", "roll", "help"))
            assert all(word in text for word in ("2 old commands", "twice", "options", "scripts/global_commands.py"))
        else:
            warning, = logs.output
            assert "private detail" not in warning and "could not check" in text
        await client.close()


def host_commands():
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO
    import os

    from unittest.mock import Mock

    from scripts import global_commands as host

    token = "NDMy.invented.example"
    settings = dict(BOT_APPLICATION_ID="432", DISCORD_TOKEN=token)
    old = [dict(name="private", type=2)]
    slash = [dict(name="bot", type=1)]
    calls = []
    lists = iter(())
    guild_reads = iter(())
    readbacks = iter(())

    def sleep(delay):
        calls.append(("sleep", delay))

    def request(credential, method, route):
        assert credential == token
        calls.append((method, route.split("?")[0]))
        if route.startswith("/users/@me/guilds?"):
            reply = next(lists, (200, servers))
            if isinstance(reply, Exception):
                raise reply
            return reply
        if "/guilds/81/" in route:
            return next(guild_reads, (200, slash))
        if "/guilds/91/" in route:
            return 200, second
        return (put_status, []) if method == "PUT" else next(readbacks, (200, remaining))

    def invoke(action, expected, message, *, target="live", env=None):
        calls.clear()
        output = StringIO()
        read = Mock(return_value=settings)
        with (
            patch.dict(os.environ, env or {host.kit.TEST_ID: "432"}, clear=True),
            patch.object(host.kit, "shared_token", return_value=token) as shared,
            patch.object(host.switch_commands, "request", request),
            patch.object(host.switch_commands, "Registration", partial(host.switch_commands.Registration, sleep=sleep)),
            redirect_stderr(output), redirect_stdout(output)
        ):
            code = host.main([action, "--installation", target], read_settings=read)
        text = output.getvalue()
        assert code == expected and message in text, text
        assert token not in text and "private" not in text
        assert text.count("Waiting ") == sum(verb == "sleep" for verb, _ in calls)
        if target == "test":
            shared.assert_called_once()
            assert read.call_args.args[0].name == "bot.test.settings" and read.call_args.kwargs["test_token"] == token
        else:
            shared.assert_not_called()
        return [route for verb, route in calls if verb == "PUT"]

    root = "/applications/432/commands"
    remaining, put_status = old, 200
    servers = []
    invoke("count", 0, "Global commands 1", target="test")
    assert calls == [("GET", root)]
    assert not invoke("clear", 1, "No servers found. Nothing cleared.")
    servers = [dict(id="81"), dict(id="91")]
    for second in ([], [dict(name="bot", type=2)], [dict(name="bot")], [dict(name="bot", type=True)], {},
                   slash * 2, [dict(slash[0], guild_id="81")], slash + [dict(old[0], application_id="777")]):
        assert not invoke("clear", 1, "Server 91")
    second = [dict(slash[0], guild_id="91", application_id="432"), dict(name="bot", type=2)]
    for remaining, code, message in (([], 0, "0 left"), (old, 1, "1 left"), ({}, 1, "unknown"), ([{}], 1, "unknown")):
        assert invoke("clear", code, message) == [root]
        assert calls[-2:] == [("PUT", root), ("GET", root)]
        assert ("GET", "/applications/432/guilds/81/commands") in calls

    remaining = []
    listed = ("GET", "/users/@me/guilds")
    pause = ("sleep", 5)
    checks = [listed, pause, ("GET", "/applications/432/guilds/81/commands"),
              ("GET", "/applications/432/guilds/91/commands"), listed]

    def limited(delay):
        return 429, {"retry_after": delay}

    for bad in (False, True, "2.5", None, -1, float("inf"), float("nan")):
        lists = iter([(200, servers), limited(bad)])
        assert not invoke("clear", 1, "Server list unknown. Nothing cleared.")
        assert calls == checks
    lists = iter([RuntimeError(token)])
    assert not invoke("clear", 1, "Server list unknown. Nothing cleared.")
    assert calls == [listed]

    interrupted = [(200, servers), limited(2.5), (200, servers)]
    lists = iter(interrupted)
    assert invoke("clear", 0, "0 left") == [root]
    longer = ("sleep", 8.5)
    assert calls == (checks + [("sleep", 3.5), listed, longer, listed, longer] + checks[2:]
                     + [("PUT", root), ("GET", root)])
    lists = iter([(200, servers), limited(0), (200, servers)] * 4)
    assert not invoke("clear", 1, "Server checks were rate limited. Nothing cleared.")
    assert calls.count(checks[3]) == 4 and calls[-1] == listed
    for delay, minutes in ((0, 1), (86400, 1440)):
        lists = iter([limited(0)] * 15 + [limited(delay)])
        assert not invoke("clear", 1, f"Nothing cleared. Try again in about {minutes} minute")
        assert calls.count(listed) == 16 and calls[-1] == listed
    for before_change in (interrupted[:2], interrupted):
        lists = iter(before_change + [(200, servers[:1])])
        assert not invoke("clear", 1, "Server membership changed for 91. Nothing cleared.")

    lists = iter([limited(121)])
    assert not invoke("clear", 1, "Nothing cleared. Try again in about 3 minutes.")
    assert calls == [listed]
    guild_reads = iter([limited(20)] * 3)
    assert not invoke("clear", 1, "Nothing cleared. Try again in about 1 minute.")
    assert calls == checks[:3] + [("sleep", 20), checks[2]] * 2
    # Verification spends 55 seconds, leaving exactly five for the read-back.
    guild_reads = iter([limited(40)])
    readbacks = iter([limited(5), limited(0.5)])
    assert invoke("clear", 1, "Global command count unknown. Run count in about 1 minute.") == [root]
    assert calls[-4:] == [("PUT", root), ("GET", root), pause, ("GET", root)]
    readbacks = iter([limited(86400)])
    assert invoke("clear", 1, "Global command count unknown. Run count in about 1440 minutes.") == [root]
    assert calls == checks + [("PUT", root), ("GET", root)]

    remaining, put_status = old, 429
    assert invoke("clear", 1, "1 left") == [root]
    invoke("clear", 1, "Remove DISCORD_TOKEN", env={"DISCORD_TOKEN": token})
    assert not calls
    for invalid in ("invalid", "NDMz.invented.example"):
        settings["DISCORD_TOKEN"] = invalid
        invoke("clear", 1, "application ID")
        assert not calls


async def option_limit(c, ask):
    from dataclasses import replace
    from engine.discord import merged

    # One additional option takes /test from 25 to 26. Removing a non-owner cannot help.
    root = c.game_commands["eote"].roots["test"]
    extras = {"one": replace(root._params["subject"], name="one", _rename="one")}
    with patch.dict(root._params, extras):
        with TestCase().assertLogs(merged.__name__, "DEBUG") as logs:
            merged.preflight(c)
        assert any("Cannot share" in line for line in logs.output)
        assert all(record.levelname == "DEBUG" for record in logs.records)
        line = await ask(c, "enable", "eote", write=True)
        assert "26 options" in line and "/bot disable" in line
        assert line.endswith(f"Switch off {c.titles['im']} or {c.titles['mosh']}.")
        assert "eote" not in c.server_games["81"]


async def ownership(c, base, servers, wire):
    from engine.discord import resolver
    from engine.table import roster

    async def submit(client, channel, path, options, perms=0, parent=None, resolved=None, key="coc"):
        data = wire.command(path, options, resolved)
        packet = base._payload(None, 2, channel=channel, parent=parent, name=data["name"], options=data["options"])
        packet["member"]["permissions"] = str(perms)
        packet["data"]["resolved"] = data["resolved"]
        with base._responses(client) as calls:
            client._connection.parse_interaction_create(packet)
            await base._drain()
        # Creating a linked campaign also posts one public link notice from the same game.
        (game, line, private), = [call for call in calls if call[2]]
        notices = [call for call in calls if not call[2]]
        assert game is (client.started[key] if key else None)
        assert len(notices) <= 1 and all(sender is game for sender, _, _ in notices)
        return line

    async def create(client, channel, *, perms=0, link=True, parent=None, refused=False):
        options = [dict(name="name", type=3, value=f"Table{channel}"),
                   dict(name="link_channel", type=5, value=link), dict(name="game", type=3, value="coc")]
        return await submit(client, channel, "campaign create", options, perms, parent, key=None if refused else "coc")

    def linked(channel):
        with closing(sqlite3.connect(c.database_paths["coc"])) as db:
            return bool(db.execute("SELECT 1 FROM campaign_links WHERE channel_id=?", (str(channel),)).fetchone())

    options = [dict(name="name", type=3, value="Rehearsal")]
    line = await submit(c, 113, "campaign create", options, key=None)
    options.append(dict(name="ruleset", type=3, value="pulp"))
    created = await submit(c, 113, "campaign create", options, perms=16)
    assert "Rehearsal" in created and linked(113)
    assert "/campaign create" in line and "game" in line and "/bot channel" in line

    ask = servers._ask
    base._campaign(c, "im", "Earlier", 95)
    await ask(c, "default", "mosh", write=True)
    before = base._snapshot(c)
    for link in (True, False):
        line = await create(c, 91, link=link, perms=16, refused=True)
        assert "Leave out game" in line and c.titles["mosh"] in line
    assert base._snapshot(c) == before
    reads = ["coc", "im", "mosh", "eote"]
    for channel in (91, 92, 93, 98, 100):
        await ask(c, "channel", "coc", perms=16, channel=channel, reads=reads, write=True)
    assert "Table91" in await create(c, 91, link=False) and not linked(91)
    for channel, permissions in ((92, 16), (93, 8)):
        await create(c, channel, perms=permissions)
        assert linked(channel)
    # An inherited link in the same game already outranks the default.
    await create(c, 94, parent=92)
    assert linked(94)
    # A different target has its own permissions, independent of the command channel.
    for here, there in ((16, 0), (0, 16)):
        target = dict(wire.place(96), permissions=str(there))
        options = [dict(name="link", type=5, value=True), dict(name="target", type=7, value="96")]
        line = await submit(c, 92, "keeper channel", options, here, resolved={"channels": {"96": target}})
        assert linked(96) == bool(there), line
        if not there:
            assert "Manage Channels" in line and "use a channel" in line
            assert "link_channel" not in line and "create" not in line.lower()

    # A later parent link beats a preference but not the thread's own link.
    await create(c, 98, perms=16, parent=99)
    options = [dict(name="name", type=3, value="Parent"), dict(name="game", type=3, value="mosh")]
    await submit(c, 99, "campaign create", options, key="mosh")
    assert "Parent" in await ask(c, "status", reads=reads, channel=99)
    assert "Table98" in await ask(c, "status", reads=reads, channel=98, parent=99)
    await ask(c, "channel", "mosh", perms=16, channel=101, parent=100, reads=reads, write=True)
    await create(c, 100, perms=16)
    for place in (dict(channel=100), dict(channel=101, parent=100), dict(channel=104, parent=100)):
        text = await ask(c, "status", reads=reads, **place)
        assert "Table100" in text
        if place["channel"] == 101:
            assert f"This channel's /bot channel setting ({c.titles['mosh']}) is ignored" in text
            assert "parent channel's /bot channel setting" not in text
            assert "linked campaign Table100 takes precedence" in text
        else:
            assert "is ignored" not in text
    assert c.channel_games["101"] == "mosh"

    failed = servers._restart(c, failure=True)
    line = await ask(failed, "channel", "coc", perms=16, channel=97, write=True, reads=["coc", "mosh", "eote"])
    assert "saved" in line and c.titles["im"] in line and "cannot play" in line
    assert failed.channel_games["97"] == "coc"
    assert "start-up failed" in await base._request(failed, None, channel=97)
    assert "cannot play" in await ask(failed, "status", channel=97, reads=["coc", "mosh", "eote"])
    await failed.close()
    c._load_store()
    _, yes, _ = await ask(c, "disable", "im", preview=True, reads=["im"])
    await ask(c, None, custom=yes, write=True, reads=["im"])
    await c.publisher._turn("81")
    before = base._snapshot(c)
    line = await ask(c, "status", channel=95, reads=["coc", "im", "mosh", "eote"])
    assert "This channel plays" not in line
    message = await base._request(c, None, channel=95)
    assert "Earlier" in message and "Manage Server" in message and message in line
    assert all(s in message for s in ("switch it on", "unlink or end", "switch it off again"))
    assert message in await create(c, 95, perms=16, refused=True)
    failed = servers._restart(c, failure=True)
    with patch.object(roster, "link_guard", partial(resolver.guard_link, failed)):
        with patch.dict(failed.channel_games, {"95": "coc"}):
            line = await create(failed, 95, perms=16)
        assert all(w in line for w in (c.titles["im"], "start-up failed", "person who runs"))
        assert "try again" not in line.lower()
    assert base._snapshot(c) == before and not linked(95)
    await failed.close()

    # A failed campaign game cannot safely be ruled out as the owner of a link.
    await ask(c, "enable", "eote", write=True)
    await c.publisher._turn("81")
    assert c.published["81"].owners["campaign"] == ["coc", "eote", "mosh"]
    with patch.dict(c.server_default, {"81": "eote"}), \
            patch.dict(c.started), patch.dict(c.failed, {"eote": "failed"}):
        del c.started["eote"]
        line = await create(c, 102, perms=16, refused=True)
        assert c.titles["eote"] in line and "start-up failed" in line, line
        assert base._snapshot(c) == before and not linked(102)
        # Model an installation without campaign support separately.
        with patch.object(c, "without_campaigns", {"eote"}), patch.dict(c.channel_games, {"103": "coc"}):
            assert "Table103" in await create(c, 103)
            assert linked(103)


async def links(c, base, wire):
    from engine import launch

    async def create(channel, key="im", parent=None):
        options = [dict(name="name", type=3, value="X"), dict(name="game", type=3, value=key)]
        data = wire.command("campaign create", options)
        start = len(base._opens)
        with base._responses(c) as calls:
            c._connection.parse_interaction_create(base._payload(None, 2, channel=channel, parent=parent,
                                                                 name="campaign", options=data["options"]))
            await base._drain()
        (game, line, private), = calls
        assert private
        if game is None:
            assert all(path.endswith("?mode=ro") for path in base._opens[start:])
            return line
        assert game is c.started[key]
        own = Path(c.database_paths[key])
        opened = base._opens[start:]
        assert str(own) in opened
        allowed = {Path(p).as_uri() + "?mode=ro" for p in c.database_paths.values()}
        assert set(opened) <= allowed | {str(own)}, opened
        assert Path(c.database_paths["coc"]).as_uri() + "?mode=ro" in opened
        return line

    before = base._snapshot(c)
    for channel, parent in ((87, None), (88, 87)):
        line = await create(channel, parent=parent)
        assert "Leave out game" in line and c.titles["coc"] in line, line
    with closing(sqlite3.connect(c.database_paths["coc"])) as db:
        db.execute("BEGIN EXCLUSIVE")
        assert await create(89) == "The database is busy. Please try again in a moment."
    with patch.dict(c.channel_games, {"86": "coc"}):
        for channel, parent in ((86, None), (88, 86)):
            line = await create(channel, parent=parent)
            assert "Leave out game" in line and c.titles["coc"] in line
    assert before == base._snapshot(c)
    data = wire.command("campaign create", [dict(name="name", type=3, value="X")])
    assert "/bot channel" in await base._request(c, None, name="campaign", channel=89, options=data["options"])
    assert "X" in await create(89, "mosh")
    assert "Leave out game" in await create(89, "im")
    with closing(sqlite3.connect(c.database_paths["mosh"])) as db:
        assert db.execute("SELECT name FROM campaign_records JOIN campaign_links USING(campaign_id) "
                          "WHERE channel_id='89'").fetchall() == [("X",)]
    async def reached(it, **params):
        await it.response.send_message(launch.current().key, ephemeral=True)
    with patch.object(c.game_commands["mosh"].roots["test"], "_callback", reached):
        assert "mosh" == await base._request(c, c.started["mosh"], name="test", channel=89,
                                             options=[dict(name="subject", type=3, value="x")])
    after = base._snapshot(c)
    assert all(after[k] == before[k] for k in before if k != "mosh")


async def menu(c, base):
    import discord
    before = base._snapshot(c)

    async def request(permissions, custom=None):
        packet = base._payload(custom, 3 if custom else 2, name="language", channel=90)
        packet["member"]["permissions"] = str(permissions)
        if custom:
            packet["data"].update(component_type=3, values=["im"])
        views = []
        with base._responses(c) as calls:
            send = discord.InteractionResponse.send_message

            async def observe(response, text, **kw):
                views.append(kw.get("view"))
                await send(response, text, **kw)

            with patch.object(discord.InteractionResponse, "send_message", observe):
                c._connection.parse_interaction_create(packet)
                await base._drain()
        (game, line, private), = calls
        assert game is None and private
        return line, views[0]

    assert (await request(0))[1] is None
    for permission in (8, 16):
        line, view = await request(permission)
        select, = view.children
        assert "/bot channel" in line and view.is_finished()
        assert {o.value for o in select.options} == {"coc", "im", "mosh"}
    assert "Manage Channels" in (await request(0, select.custom_id))[0] and "90" not in c.channel_games
    assert c.titles["im"] in (await request(16, select.custom_id))[0]
    assert c.channel_games["90"] == c.store.preview("81").channels["90"] == "im"
    assert before == base._snapshot(c)


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    from engine import launch
    launch.universal()
    from tests.test_universal_merge import run
    asyncio.run(run(Path(sys.argv[1]), publication))
else:
    from tests import early
    from tests.test_universal_merge import _start

    @early.ahead(partial(_start, __file__))
    def test_publication():
        _start(__file__).result()
