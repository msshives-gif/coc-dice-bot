"""Server settings and command publication on discord.py's offline gateway path."""
import asyncio
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch


def _start():
    from tests import early
    return early.start(("universal servers",), _child, early.environ())


def _child(env):
    from tests import early
    result = early.run([sys.executable, "-I", "-B", __file__, str(early.folder())],
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def _client(folder):
    from apps.universal.main import descriptions
    from discord import app_commands
    from engine import config
    from engine.discord import bot_admin, command_sets
    from engine.discord.universal import UniversalBot
    from tools.packages import GAMES

    values = dict(GAMES="coc,im,mosh", BOT_APPLICATION_ID="432", DISCORD_TOKEN="offline")
    config.configure_universal(values)
    client = UniversalBot(store=folder / "bot" / "choices.db")
    loads = descriptions(values, folder / "installation", GAMES)
    client._load_store()
    # Exercise the real, incompatible campaign declarations during a switch.
    async def unexpected(it):
        raise AssertionError("A game handler ran")

    schema = Path("engine/schema/013_campaigns.sql").read_text(encoding="utf8")
    for key, name in (("coc", "check"), ("im", "patron"), ("mosh", "vitals")):
        path = str(folder / (key + ".db"))
        with closing(sqlite3.connect(path)) as db:
            db.executescript(schema)
        game = replace(loads[key](), data_dir=str(folder), db_default=path)
        client.started[key] = game
        client.titles[key] = game.title
        client.database_paths[key] = path
        client._prepared[key] = SimpleNamespace(path=path)
        roots = {n: app_commands.Command(name=n, description="Test", callback=unexpected)
                 for n in ("campaign", "help", "rolls", name)}
        with launch.using(game):
            if key == "coc":
                from apps.discord_bot.campaigns.campaign_cog import CampaignCog
                roots["campaign"] = CampaignCog(client, path).app_command
            elif key == "im":
                from apps.im_bot.campaigns import Campaign
                roots["campaign"] = Campaign(client, path).app_command
        client.game_commands[key] = command_sets.GameCommands(key, roots, ())
    client.admin_root = bot_admin.declaration(client, loads)
    assert not client.tree.get_commands()
    _two_opens(client)
    return client


def _two_opens(client):
    path = client.store.path
    assert [s for s in base._opens if path.name in s] == [str(path), path.as_uri() + "?mode=ro"], base._opens


def _restart(client, *, failure=False):
    from engine.discord.universal import UniversalBot

    fresh = UniversalBot(store=client.store.path)
    fresh.started = client.started.copy()
    fresh.database_paths = client.database_paths
    fresh._prepared = client._prepared
    fresh.game_commands = client.game_commands.copy()
    fresh.titles = client.titles
    fresh.admin_root = client.admin_root
    if failure:
        fresh.started.pop("im")
        fresh.game_commands.pop("im")
        fresh.failed["im"] = "startup"
    base._opens.clear()
    fresh._load_store()
    _two_opens(fresh)
    return fresh


def _check(client):
    games, channels, defaults, _, published, roots = client.store.load("432")
    assert (games, channels, defaults) == (client.server_games, client.channel_games, client.server_default)
    assert (published, roots) == (client.published, client.known_roots)
    assert all(key in games[guild] for guild, key in defaults.items())
    with closing(sqlite3.connect(client.store.path)) as db:
        for guild, key in db.execute("SELECT guild_id, game FROM channel_games"):
            assert key in games[guild]


async def _ask(client, action, key=None, *, perms=32, custom=None, name="bot", kind=2, user=7,
               guild=81, reads=(), write=False, preview=False, **kwargs):
    import discord
    from engine.discord import bot_admin

    args = [] if key is None else [dict(name="game", type=3, value=key)]
    options = [dict(type=1, name=action, options=args)] if action else []
    data = base._payload(custom, 3 if custom else kind, guild=guild, name=name, options=options, **kwargs)
    data["member"]["permissions"] = str(perms)
    data["member"]["user"]["id"] = str(user)
    views = []
    original = bot_admin._request

    async def request(*args):
        assert launch.peek() is None
        return await original(*args)

    start = len(base._opens)
    with base._responses(client) as calls, patch.object(client.tree, "_call") as invoke, \
            patch.object(bot_admin, "_request", request):
        respond = discord.InteractionResponse.send_message

        async def capture(sender, content, **options):
            assert options["allowed_mentions"].to_dict() == discord.AllowedMentions.none().to_dict()
            if "view" in options:
                views.append(options["view"])
            await respond(sender, content, **options)

        with patch.object(discord.InteractionResponse, "send_message", capture):
            client._connection.parse_interaction_create(data)
            assert launch.peek() is None and len(base._opens) == start
            await base._drain()
        invoke.assert_not_called()
    (game, text, private), = calls
    assert game is None and private is (None if kind == 4 else True)
    expected = [str(client.store.path)] if write else []
    if preview:
        expected.append(client.store.path.as_uri() + "?mode=ro")
    expected.extend(Path(client.database_paths[k]).as_uri() + "?mode=ro" for k in reads)
    assert base._opens[start:] == expected, (text, base._opens[start:], expected)
    _check(client)
    if views:
        yes, no = views[0].children
        assert views[0].is_finished()
        assert views[0].to_components()[0]["components"][0]["custom_id"] == yes.custom_id
        assert (yes.label, no.label) == ("Confirm", "Cancel")
        return text, yes.custom_id, no.custom_id
    return text


async def _status(client, **kwargs):
    return await _ask(client, "status", perms=0, reads=client.started, **kwargs)


async def _admin(c):
    from engine.discord import command_sets

    empty = await _status(c)
    assert "/bot enable" in empty and "/bot channel" not in empty
    assert "Manage Server" in await _ask(c, "enable", "coc", perms=16, locale="zh-CN")
    assert not c.server_games
    assert "is on for this server" in await _ask(c, "enable", "coc", write=True)
    assert c.server_games == {"81": {"coc"}} and "81" in c.publisher.queue
    with closing(sqlite3.connect(c.store.path)) as db:
        actor, when = db.execute("SELECT set_by, set_at FROM server_games").fetchone()
        assert actor == "7" and datetime.fromisoformat(when).utcoffset() == timedelta()
    line = await _ask(c, "enable", "im", write=True)
    assert all(word in line for word in (c.titles["im"], "/campaign", "/help", "/rolls", "/bot status"))
    _, yes, _ = await _ask(c, "disable", "im", preview=True, reads=["im"])
    await _ask(c, None, custom=yes, write=True, reads=["im"])
    assert c.server_games["81"] == {"coc"}
    assert "Manage Channels" in await _ask(c, "channel", "coc")
    with closing(sqlite3.connect(c.store.path)) as db:
        db.execute("BEGIN IMMEDIATE")
        assert "busy" in await _ask(c, "default", "coc", write=True)
        assert not c.server_default
    assert "play" in await _ask(c, "default", "coc", write=True)
    for channel in (82, 83):
        assert "only game enabled" in await _ask(c, "channel", "coc", perms=16, channel=channel, reads=c.started, write=True)
    base._campaign(c, "coc", "*North*", 82, 83)
    before = base._snapshot(c)
    text, yes, no = await _ask(c, "disable", "coc", preview=True, reads=["coc"])
    assert all(w in text for w in ("2 channel choices", "the server default", "sheets", "linked on this server: 1"))
    assert "Only the person" in await _ask(c, None, custom=yes, user=9)
    assert "Manage Server" in await _ask(c, None, custom=yes, perms=16)
    assert "restart" in await _ask(_restart(c), None, custom=yes)
    assert "Cancelled" in await _ask(c, None, custom=no)
    assert "used" in await _ask(c, None, custom=yes)
    _, old, _ = await _ask(c, "disable", "coc", preview=True, reads=["coc"])
    assert "cleared" in await _ask(c, "default", "-", write=True)
    assert "changed" in await _ask(c, None, custom=old, write=True)
    assert "play" in await _ask(c, "default", "coc", write=True)
    _, yes, _ = await _ask(c, "disable", "coc", preview=True, reads=["coc"])
    assert len(c.channel_games) == 2 and c.server_default["81"] == "coc"
    text = await _ask(c, None, custom=yes, perms=8, write=True, reads=["coc"])
    assert "Cleared 2 channel choices and the server default" in text and "linked on this server: 1" in text
    assert "used" in await _ask(c, None, custom=yes)
    assert not (c.server_games or c.channel_games or c.server_default)
    assert before == base._snapshot(c)

    assert "is on" in await _ask(c, "enable", "mosh", write=True)
    for place in ({}, dict(channel=84, parent=82)):
        text = await _ask(c, "channel", "mosh", perms=16, write=True, reads=c.started, **place)
        assert all(w in text for w in (r"\*North\*", c.titles["coc"], "off on this server", "Manage Server"))
    assert not c.channel_games
    text = await _status(c)
    assert "off on this server" in text and "go directly" not in text
    base._campaign(c, "mosh", "South", 85)
    assert "takes precedence" in await _ask(c, "channel", "mosh", perms=16, channel=85, write=True, reads=c.started)
    assert c.channel_games == {"85": "mosh"}
    assert "cleared" in await _ask(c, "channel", "-", perms=16, channel=85, write=True)
    with closing(sqlite3.connect(c.database_paths["mosh"])) as db:
        db.execute("BEGIN EXCLUSIVE")
        start = perf_counter()
        text = await _ask(c, "channel", "mosh", perms=16, write=True, reads=c.started)
        assert text == "The database is busy. Please try again in a moment."
        assert perf_counter() - start < 1
        assert not c.channel_games
    for action, key in (("unknown", None), ("enable", "other")):
        assert "being updated" in await _ask(c, action, key, locale="zh-CN")
    assert "81" in c.publisher.queue and not c.publisher.forced
    assert await _ask(c, "enable", "im", kind=4) == []
    assert "is on" in await _ask(c, "enable", "im", guild=91, write=True)
    failed = _restart(c, failure=True)
    assert "cannot be checked" in await _ask(failed, "enable", "mosh", guild=91, write=True)
    status = await _status(failed, guild=91)
    assert "campaign links cannot be checked" in status and "commands here report" not in status
    assert "This channel cannot use" not in status
    failed.publisher.changed("91", games=True)
    assert "being updated" in await _ask(failed, None, name="help", guild=91)
    assert "being updated" in await _ask(failed, None, name="patron", guild=91)
    assert [r["name"] for r in command_sets.guild_set(failed, ["im"])[0]] == ["bot"]
    with patch.object(failed.http, "bulk_upsert_guild_commands", new=AsyncMock()) as send:
        await failed.publisher._turn("91")
        _validate(send.await_args.args[2])
    assert failed.published["91"].owners == {"bot": "bot"}
    assert "commands here report" not in await _status(failed, guild=91)
    assert "not available on this server" in await _ask(failed, None, name="help", guild=91)
    _, yes, _ = await _ask(failed, "disable", "im", guild=91, preview=True)
    assert "failed to start" in await _ask(failed, None, guild=91, custom=yes, write=True)
    assert "91" not in failed.server_games
    return _restart(c)


class Clock:
    now = 0

    def utc(self):
        return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=self.now)

    def advance(self, publisher, seconds):
        self.now += seconds
        publisher.wake.set()


async def _tick(c, clock, seconds=2):
    clock.advance(c.publisher, seconds)
    for _ in range(20):
        await asyncio.sleep(0)
    _check(c)


def _validate(payload):
    def size(item):
        assert len(item.get("description", "")) <= 100
        fields = sum(max(map(len, [str(item[field]), *(item.get(field + "_localizations") or {}).values()]))
                     for field in ("name", "description", "value") if field in item)
        return fields + sum(size(child) for part in ("options", "choices") for child in item.get(part, []))

    assert len({r["name"] for r in payload}) == len(payload) <= 100
    assert all(size(root) <= 8000 for root in payload)


def _limits():
    roots = [dict(name=str(i), description="a" * 100) for i in range(100)]
    _validate(roots)
    # 100 for the root, six options of 1,300 each and one more of 100.
    root = dict(name="a", description="b" * 99, options=[
        dict(type=3, name=str(i), description="d" * 99,
             choices=[dict(name=str(j) * 100, value=str(j) * 100) for j in range(6)]) for i in range(6)])
    root["options"].append(dict(type=3, name="x", description="d" * 99))
    _validate([root])
    for invalid in (roots + [dict(name="extra")], [dict(name="x", description="d" * 101)],
                    [dict(root, name="aa")], [root, root]):
        with TestCase().assertRaises(AssertionError):
            _validate(invalid)


def _guilds(client, *guilds):
    import discord
    client._connection._guilds = {
        g: discord.Guild(data={"id": str(g), "name": "Test"}, state=client._connection) for g in guilds}


async def _publish(c, clock):
    import discord
    from engine.discord import bot, publication

    calls, errors = [], {}

    async def upload(app, guild, payload):
        assert app == 432 and launch.peek() is None
        _validate(payload)
        calls.append((guild, clock.now, [r["name"] for r in payload]))
        if status := errors.pop(guild, None):
            code, status = (30034, 400) if status == 30034 else (1234, status)
            raise discord.HTTPException(SimpleNamespace(status=status, reason="test"), dict(code=code, message="fake"))

    def setup(client, *guilds):
        client.http.bulk_upsert_guild_commands = upload
        _guilds(client, *guilds)

    setup(c, 81, 82, 83)
    pub = c.publisher
    assert "No games are on" in await _ask(c, None, name="unknown", guild=99)
    with patch.object(bot, "after_ready", AsyncMock()):
        await c.on_ready()
        task = pub.task
        assert "99" not in pub.queue
        await c.on_ready()
        assert pub.task is task
        await _tick(c, clock, 0)
        assert "is on" in await _ask(c, "enable", "coc", guild=82, write=True)
        _, yes, _ = await _ask(c, "disable", "coc", guild=82, preview=True, reads=["coc"])
        await _ask(c, None, custom=yes, guild=82, write=True, reads=["coc"])
        await _tick(c, clock)
        await _tick(c, clock)
        assert [(g, t) for g, t, _ in calls] == [(81, 0), (82, 2), (83, 4)]
        assert calls[1][2] == ["bot"] and "vitals" in calls[0][2]
        assert set(c.published) == {"81", "82", "83"} and set(c.known_roots) == {"mosh"}
        assert c.store.load("123")[4:] == ({}, {})
        await pub.stop()
        c = _restart(c)
        setup(c, 81, 82, 83)
        await c.on_ready()
        pub = c.publisher
        await _tick(c, clock)
        assert not pub.queue and len(calls) == 3
    status = await _status(c, guild=82)
    empty = "No games are on. Someone with Manage Server can use /bot enable."
    assert empty in status and "Commands: up to date." in status
    assert await _ask(c, None, name="help", guild=82) == empty
    assert "up to date" in await _status(c)
    errors[84] = 500
    await c.on_guild_join(SimpleNamespace(id=84))
    await _tick(c, clock)
    assert "waiting to retry" in await _status(c, guild=84)
    await _tick(c, clock, 59)
    assert len(calls) == 4
    await _tick(c, clock, 1)
    assert calls[-1][1] - calls[-2][1] == 60 and "84" in c.published
    errors[85] = 403
    await c.on_guild_join(SimpleNamespace(id=85))
    await _tick(c, clock)
    assert "no permission" in await _status(c, guild=85)
    assert "No games are on" in await _ask(c, None, name="unknown", guild=85)
    assert "85" not in pub.queue
    assert "is on" in await _ask(c, "enable", "im", guild=85, write=True)
    await _tick(c, clock)
    assert "patron" in calls[-1][2] and "im" in c.known_roots
    await c.on_guild_join(SimpleNamespace(id=81))
    await _tick(c, clock)
    assert calls[-1][0] == 81
    await c.on_guild_join(SimpleNamespace(id=82))
    c._connection._guilds.pop(82, None)
    await c.on_guild_remove(SimpleNamespace(id=82))
    assert "82" not in pub.queue and "82" not in c.published
    assert "not available on this server" in await _ask(c, None, name="unknown")
    assert not pub.queue and not pub.signals
    count = len(calls)
    await _tick(c, clock)
    assert len(calls) == count
    assert not pub.queue
    # A late response from before a remove cannot restore the deleted row.
    gate = asyncio.Event()
    guild = SimpleNamespace(id=83)

    async def paused(*args):
        await gate.wait()

    with patch.object(c.http, "bulk_upsert_guild_commands", side_effect=paused) as late:
        await c.on_guild_join(guild)
        await _tick(c, clock)
        late.assert_awaited_once()
        c._connection._guilds.pop(guild.id, None)
        await c.on_guild_remove(guild)
        c._connection._guilds[guild.id] = guild
        await c.on_guild_join(guild)
        gate.set()
        await _tick(c, clock, 0)
        assert "83" not in c.published and "83" in pub.queue
    await _tick(c, clock)
    assert "83" in c.published
    count = len(calls)
    await pub.stop()

    healthy = c
    c = _restart(c, failure=True)
    pub = c.publisher
    setup(c, 81, 83, 84, 85)
    await pub.ready()
    await _tick(c, clock)
    assert len(calls) == count and not pub.queue
    assert "failed" in await _ask(c, None, name="patron", guild=85, channel=89, reads=c.started)
    assert "commands here report" in await _status(c, guild=85)
    pub.next_upload = clock.now + 2
    assert "not available on this server" in await _ask(c, None, name="other", guild=85)
    await _tick(c, clock)
    assert len(calls) == count and not pub.queue
    with closing(sqlite3.connect(c.store.path)) as db, db:
        db.execute("UPDATE published SET created=200 WHERE guild_id='83'")
    await pub.stop()
    c = _restart(healthy)
    setup(c, 83)
    pub = c.publisher
    pub.next_upload = clock.now + 2
    await pub.ready()
    assert "is on" in await _ask(c, "enable", "coc", guild=83, write=True)
    await _tick(c, clock)
    assert pub.queue["83"] == 86400 and "waiting to retry" in await _status(c, guild=83)
    await _tick(c, clock, 86400 - clock.now)
    assert calls[-1][0] == 83 and c.published["83"].created == len(c.game_commands["coc"].roots)
    errors[86] = 400
    count = len(calls)
    with TestCase().assertLogs(publication.__name__, "ERROR") as logs:
        for g in (86, 87, 81):
            await c.on_guild_join(SimpleNamespace(id=g))
        for _ in range(3):
            await _tick(c, clock)
    assert len(logs.records) == 1 and "1234" in logs.output[0] and "86" in logs.output[0]
    assert [g for g, _, _ in calls[count:]] == [86, 87, 81]
    assert "refused by Discord" in await _status(c, guild=86)
    assert "up to date" in await _status(c, guild=87)
    errors[88] = 30034
    for g in (88, 89):
        await c.on_guild_join(SimpleNamespace(id=g))
        await _tick(c, clock)
    assert pub.queue["88"] == 172800 and calls[-1][0] == 89
    await c.on_guild_remove(SimpleNamespace(id=88))
    await c.on_guild_join(SimpleNamespace(id=88))
    await _tick(c, clock)
    assert pub.queue["88"] == 172800 and calls[-1][0] == 89
    await _tick(c, clock, 172800 - clock.now)
    assert calls[-1][0] == 88 and c.published["88"].created == 1
    await pub.stop()
    with closing(sqlite3.connect(c.store.path)) as db, db:
        db.execute("INSERT INTO server_games VALUES ('81', 'im', '7', 'then')")
    c = _restart(c)
    setup(c, 81)
    count = len(calls)
    # A flat command cannot merge with the other game's group.
    with TestCase().assertLogs(publication.__name__, "ERROR") as logs:
        await c.publisher.ready()
        await c.publisher.ready()
        await _tick(c, clock)
    assert len(logs.records) == 1 and len(calls) == count and "held back" in await _status(c)
    await c.publisher.stop()


async def _switch(c, clock):
    import discord
    from engine.discord import publication

    async def enable(key):
        assert "is on" in await _ask(c, "enable", key, guild=93, write=True)

    async def disable(key):
        _, yes, _ = await _ask(c, "disable", key, guild=93, preview=True, reads=[key])
        assert "is off" in await _ask(c, None, custom=yes, guild=93, write=True, reads=[key])

    remote = {}
    gate = asyncio.Event()

    async def upload(app, guild, payload):
        _validate(payload)
        remote[guild] = {root["name"]: root for root in payload}
        if "patron" in remote[guild]:
            await gate.wait()
            raise TimeoutError

    def options(root):
        create = next(o for o in root["options"] if o["name"] == "create")
        return {arg["name"] for arg in create["options"]}

    await enable("coc")
    denied = discord.Forbidden(SimpleNamespace(status=403, reason="test"), "forbidden")
    # The first PUT and its retries all cover the same five possible creates.
    for failure in (TimeoutError(), TimeoutError(), denied):
        c.publisher.changed("93", games=True)
        with patch.object(c.http, "bulk_upsert_guild_commands", side_effect=failure):
            await c.publisher._turn("93")
        c = _restart(c)
        assert c.published["93"].uncertain and c.published["93"].created == 5
    c.publisher.changed("93", games=True)
    c.http.bulk_upsert_guild_commands = upload
    await c.publisher._turn("93")
    assert c.published["93"].created == 5 and all(c.published["93"].owners.values())
    assert options(remote[93]["campaign"]) == {"name", "link_channel", "ruleset"}
    start = base._snapshot(c)
    await disable("coc")
    await enable("im")
    args = [dict(type=3, name="name", value="Astra"), dict(type=5, name="link_channel", value=False),
            dict(type=3, name="ruleset", value="pulp")]
    create = [dict(name="create", type=1, options=args)]
    line = await base._request(c, None, guild=93, shared=False, name="campaign", options=create)
    assert "being updated" in line
    join = [dict(name="join", type=1, options=[dict(name="investigator", type=3, value="", focused=True)])]
    assert await base._request(c, None, guild=93, shared=False, name="campaign", kind=4, options=join) == []
    assert base._snapshot(c) == start
    assert c.published["93"].owners["campaign"] == "coc" and not c.published["93"].uncertain
    with TestCase().assertLogs(publication.__name__, "ERROR"):
        sending = asyncio.create_task(c.publisher._turn("93"))
        await _tick(c, clock)
        assert options(remote[93]["campaign"]) == {"name", "link_channel"}
        assert c.published["93"].uncertain
        await disable("im")
        await enable("coc")
        gate.set()
        await sending
    assert "93" in c.publisher.queue and "up to date" not in await _status(c, guild=93)
    assert "being updated" in await _ask(c, None, name="help", guild=93)
    assert base._snapshot(c) == start
    c = _restart(c)
    assert c.published["93"].uncertain and "up to date" not in await _status(c, guild=93)
    assert "being updated" in await _ask(_restart(c), None, name="rolls", guild=93)
    assert not c.publisher.queue and not c.publisher.forced
    _guilds(c, 93)
    c.http.bulk_upsert_guild_commands = upload
    await c.publisher.ready()
    await _tick(c, clock)
    assert "check" in remote[93] and "patron" not in remote[93]
    assert not c.published["93"].uncertain and "up to date" in await _status(c, guild=93)
    assert base._snapshot(c) == start
    _, code, _ = await _ask(c, "disable", "coc", guild=93, preview=True, reads=["coc"])
    c.publisher.join("93")
    _guilds(c)
    await c.publisher.ready()
    assert "93" not in c.published and "93" not in c.publisher.queue and code not in c.previews
    _guilds(c, 93)
    remote.clear()
    await c.publisher.ready()
    await _tick(c, clock)
    assert "bot" in remote[93] and "93" not in c.publisher.removed
    await c.publisher.stop()

    async def help_game(it):
        await it.response.send_message(launch.current().title, ephemeral=True)

    confirmed = c.published["93"]
    invalid = discord.HTTPException(SimpleNamespace(status=400, reason="test"), "invalid")
    for failure, reason in ((invalid, "refused by Discord"), (discord.RateLimited(3600), "rate limit"),
                            (denied, "no permission")):
        c = _restart(c)
        c.publisher.stale("93")
        with patch.object(c.http, "bulk_upsert_guild_commands", side_effect=failure) as refused:
            await c.publisher._turn("93")
            assert refused.call_args.args[2] == list(remote[93].values())
        assert reason in await _status(c, guild=93) and c.published["93"] == confirmed
        with patch.object(c.game_commands["coc"].roots["help"], "_callback", help_game):
            assert await base._request(c, c.started["coc"], guild=93, channel=93) == c.titles["coc"]
    await disable("coc")
    await enable("im")
    with patch.object(c.http, "bulk_upsert_guild_commands", side_effect=denied):
        await c.publisher._turn("93")
    assert "no permission" in await _status(c, guild=93)
    assert c.published["93"] == confirmed
    assert "not available" in await base._request(c, None, guild=93, shared=False, name="campaign", options=create)
    assert "not available" in await _ask(c, None, name="help", guild=93)
    assert base._snapshot(c) == start
    await disable("im")
    await enable("coc")
    return c


async def _missing(c):
    from engine.discord import bot_admin, command_sets

    c.started.pop("coc")
    c.game_commands.pop("coc")
    c.admin_root = bot_admin.declaration(c, c.started)
    payload = command_sets.guild_set(c, {"coc"})[0]
    assert [root["name"] for root in payload] == ["bot"]
    assert "coc" in command_sets.admin_payload(c, {"coc"})[1]
    assert "coc" not in command_sets.admin_payload(c, set())[1]
    with closing(sqlite3.connect(c.store.path)) as db, db:
        db.execute("INSERT INTO channel_games VALUES ('82', '93', 'coc', '7', 'then')")
    c = _restart(c)
    text = await _status(c, guild=93)
    assert "/bot disable" in text and "Manage Channels" in text and "/bot channel game: Clear" in text
    assert "not available" in await _ask(c, "enable", "coc", guild=93)
    _, yes, _ = await _ask(c, "disable", "coc", guild=93, preview=True)
    assert "is off" in await _ask(c, None, custom=yes, guild=93, write=True)
    assert "is on" in await _ask(c, "enable", "im", guild=93, write=True)


async def _transport(c, clock):
    import discord
    from discord.webhook.async_ import AsyncWebhookAdapter

    # Exercise discord.py's real bucket handling, request logging and retry loop.
    calls = []
    delays = {94: 3600, 95: 7.25, None: 7.25}
    original = asyncio.sleep

    async def sleep(seconds):
        if seconds == 7.25:
            clock.advance(c.publisher, seconds)
        else:
            assert seconds == 0
        await original(0)

    @asynccontextmanager
    async def request(method, url, **kwargs):
        if method == "POST":
            assert "/webhooks/432/" in url
            guild = None
        else:
            assert method == "PUT" and "/applications/432/guilds/" in url
            _validate(json.loads(kwargs["data"]))
            guild = int(url.split("/")[-2])
        calls.append((guild, clock.now))
        headers = {"content-type": "application/json", "Via": "1.1 test"}
        delay = delays.pop(guild, None)
        if delay:
            headers["Retry-After"] = str(delay)
        body = {"message": "slow down", "retry_after": delay, "global": False} if delay else []
        yield SimpleNamespace(status=429 if delay else 200, reason="test", headers=headers,
                              text=AsyncMock(return_value=json.dumps(body)))

    _guilds(c, 94, 95, 96)
    c.http._HTTPClient__session = SimpleNamespace(request=request)
    c.http._global_over = asyncio.Event()
    c.http._global_over.set()
    c.http.token = "test-authorization"
    start = clock.now
    with TestCase().assertLogs("discord.http", level="DEBUG") as logs, patch.object(discord.http.asyncio, "sleep", sleep):
        await c.publisher.ready()
        await _tick(c, clock, 0)
        assert c.publisher.queue["94"] == start + 3600
        assert "rate limit" in await _status(c, guild=94)
        await _tick(c, clock)
        assert calls == [(94, start), (95, start + 2), (95, start + 9.25)]
        await _tick(c, clock, 1)
        assert len(calls) == 3
        await _tick(c, clock, 1)
        assert calls[-1] == (96, start + 11.25)
        await _tick(c, clock, start + 3600 - clock.now)
        assert calls[-1] == (94, start + 3600) and not c.publisher.queue
        await c.publisher.stop()
        route = discord.http.Route("POST", "/webhooks/{webhook_id}/{webhook_token}",
                                   webhook_id=432, webhook_token=c.http.token)
        with TestCase().assertLogs("discord.webhook.async_", "DEBUG") as hooks:
            await AsyncWebhookAdapter().request(route, c.http._HTTPClient__session)
    assert any("rate limit (429) for 3600.00 seconds" in line for line in logs.output)
    for records in (logs.output, hooks.output):
        assert any("rate limit (429) for 7.25 seconds" in line for line in records)
        assert not any(word in str(records) for word in ("432", "/applications/", "/webhooks/", "https:", c.http.token))


async def _run():
    from engine.discord import publication

    connect = sqlite3.connect

    def fast_files(path, *args, **kwargs):
        # The suite's extra PRAGMA on writable fixtures must never precede
        # the resolver's zero-timeout read of an exclusively locked file.
        opener = connect if kwargs.get("uri") else conftest._connect_without_disk_waits
        return opener(path, *args, **kwargs)

    sys.addaudithook(base._audit)
    _limits()
    clock = Clock()
    with patch.object(sqlite3, "connect", fast_files):
        c = await _admin(_client(Path(sys.argv[1])))
        with patch.object(publication, "monotonic", lambda: clock.now), patch.object(publication, "utcnow", clock.utc):
            await _publish(c, clock)
            c = await _switch(_restart(c), clock)
            await _missing(_restart(c))
            await _transport(_restart(c), clock)


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    from engine import launch
    launch.universal()
    from tests import conftest, test_launch_universal as base
    asyncio.run(_run())
else:
    from tests import early

    @early.ahead(_start)
    def test_universal_servers():
        _start().result()
