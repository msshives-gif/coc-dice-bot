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
    for channel, game, name, other in ((84, first, "investigator", "sheet"), (82, second, "sheet", "investigator")):
        with observe(game, "campaign join"):
            ns, params = await send("campaign join", channel, game, **{name: "3"})
            assert ns == {name: "3"} and params[name] == "3"
        assert await send("campaign join", channel, game, focus=name, **{name: ""}) == []
        assert f"needs {name}" in await send("campaign join", channel)
        assert other in await send("campaign join", channel, **{other: ""})
    assert await send("campaign join", 84, focus="campaign", campaign="") == []
    with observe(third, "campaign required"):
        assert await send("campaign required", 84, third, shared=False) == ({}, {})
    with patch.dict(c.server_games, {"81": {"coc", "im"}}):
        assert "off on this server" in await send("campaign required", 84, shared=False)
        line = await send("help", 89)
        assert all(w in line for w in (first.title, second.title, "/bot channel", "/help", "Manage Channels"))
    assert "has no /test" in await send("test", 84, subject="x")
    with patch.dict(c.server_games, {"81": {"mosh", "eote"}}), patch.dict(c.channel_games, {"85": "eote"}):
        assert "at most 60 characters" in await send("test", 85, subject="x" * 61)
        assert "guided" in await send("sheet", 85, guided=False)
    fourth = c.started["eote"]
    with patch.dict(c.server_games, {"81": {"im", "eote"}}), patch.dict(c.channel_games, {"85": "eote"}):
        for path, options in (("gm test", dict(subject="Cloud", adjustments="1 boo")),
                              ("test", dict(subject="Wind", adjustments="2 set")),
                              ("gm session", {}), ("campaign info", {})):
            with observe(fourth, path):
                ns, params = await send(path, 85, fourth, **options)
                assert ns == options and all(params[k] == v for k, v in options.items())
        assert "adjustments" in await send("gm test", 82, sheet=1, subject="Cloud", adjustments="1 boo")
        assert "modifier" in await send("gm test", 85, subject="Cloud", modifier=1)
    # A packet from the previous layout must not silently lose a field on any shared root.
    with patch.dict(c.server_games, {"81": {"coc"}}):
        assert "target_or_skill" in await send("check", 84, shared=False)
        assert c.publisher.signals.pop("81")
    for key, path, name, value in (
        ("coc", "help", "removed", 0), ("coc", "rolls", "number", 3), ("im", "rolls", "roll", 3),
        ("coc", "campaign join", "sheet", ""), ("mosh", "campaign join", "investigator", ""),
        ("eote", "sheet", "guided", False), ("mosh", "test", "no_spend", False),
        ("mosh", "attack", "target", 0), ("im", "campaign create", "game", "coc"),
    ):
        with patch.dict(c.server_games, {"81": {key}}):
            line = await send(path, 82, shared=False, **{name: value})
            assert name in line.replace(r"\_", "_"), (key, path, line)
            assert c.publisher.signals.pop("81")
            assert await send(path, 82, shared=False, focus=name, **{name: value}) == []
            assert c.publisher.signals.pop("81")
    # From a different pair, including a retired selector value.
    with patch.dict(c.server_games, {"81": {"mosh", "eote"}}):
        assert r"no\_spend" in await send("test", 83, subject="x", no_spend=False)
        assert await send("test", 83, focus="no_spend", no_spend=False) == []
    with patch.dict(c.server_games, {"81": {"coc", "mosh"}}):
        for focus in (None, "game"):
            data = wire.command("campaign create", [dict(name="game", type=3, value="im", focused=bool(focus))])
            answer = await base._request(c, None, shared=False, name="campaign", kind=4 if focus else 2,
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
    row = Published("confirmed", {"test": ["im", "mosh"], "patron": "im"}, "", "", 0)
    with patch.dict(c.published, {"81": row}), patch.dict(c.server_games, {"81": set(c.started)}):
        assert "being updated" in await send("test", 82, shared=False, subject="x")
        assert "81" in c.publisher.signals
        with observe(second, "patron"):
            await send("patron", 82, second, shared=False)

    packet = base._payload(None, 2, name="rolls", options=[dict(name="roll", type=4, value=3)])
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
        request = partial(base._request, c, name=name, channel=channel, shared=len(keys) > 1)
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

    @early.ahead(partial(_start, __file__))
    def test_routes():
        _start(__file__).result()
