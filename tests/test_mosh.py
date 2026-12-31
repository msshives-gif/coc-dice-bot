"""Keep the selected game isolated from pytest's default installation."""
from pathlib import Path
import sys

# This file is also the children's script, run with -I, where the tests package cannot be imported: the
# starters import tests.early when they are called, and mark their tests by the attribute it reads.
CHILDREN = {"boundaries": (["tests/mosh_table.py"], 20), "views": (["-I", "-B", __file__], 20),
            "lists": (["-I", "-B", __file__, "lists"], 60)}


def _child(args, timeout, env):
    from tests import early
    result = early.run([sys.executable, *args], cwd=Path(__file__).resolve().parents[1], env=env,
                       encoding="utf8", errors="replace", timeout=timeout)
    assert result.returncode == 0, result.stdout + result.stderr


def _start(name):
    from tests import early
    return early.start(("mosh", name), _child, *CHILDREN[name], early.environ())


def test_sheet_and_roll_boundaries():
    _start("boundaries").result()


def test_sealed_views_and_card_damage():
    _start("views").result()


def test_ready_sheet_lists():
    _start("lists").result()


test_sheet_and_roll_boundaries.early_starter = lambda: _start("boundaries")
test_sealed_views_and_card_damage.early_starter = lambda: _start("views")
test_ready_sheet_lists.early_starter = lambda: _start("lists")


def offline_world():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tools/proof"))
    import driver
    import games
    import offline_game

    game = games.load("mosh")
    harness = offline_game.open_tree(root, game)
    return game, driver.World(harness, game, sites={})  # Record messages without a coverage inventory.


async def check_views():
    # Share one isolated game and fixed clock. Each scenario gets a fresh database.
    game, world = offline_world()
    from cases.mosh_table import carry, covered, install_death
    from cases.mosh_contractors import confidence, SECRET, WARDEN

    spec = game.spec("mosh_table.ceiling", False, False)

    async def views(face):
        seen = []

        def capture(step):
            if "messages" in step:
                seen.append(step["messages"])

        async def concealed(g):
            install_death(g)
            await covered(g, face)

        await world.scenario(spec, capture, concealed)
        assert seen
        return seen

    assert await views(10) == await views(1)
    async def armour(g):
        install_death(g)
        await carry(g)

    await world.scenario(game.spec("mosh_table.carry", False, False), lambda _: None, armour)

    def private_only(step):
        action = step.get("input", {})
        concealed = action.get("command") == "contractor check" and action["options"].get("secret")
        for message in step.get("messages", ()):
            if concealed and message["kind"] != "defer":
                assert message.get("private") and message["to"] == WARDEN
            if SECRET in str(message):
                assert message.get("private") and message["to"] == WARDEN

    await world.scenario(game.spec("mosh_contractors.confidence", False, False), private_only, confidence)

    from cases.mosh_battle import BID, MARKER, SECRET_FUEL, fight
    revealed = False

    def battle_views(step):
        nonlocal revealed
        for message in step.get("messages", ()):
            if message.get("private") and message.get("to") == WARDEN:
                continue
            assert step["input"].get("options", {}).get("subject") != "morale"
            text = str(message)
            assert MARKER not in text and str(SECRET_FUEL) not in text
            if not message.get("private") and "Crew · evade" in text:
                assert f"Enemy · pursue, bid {BID}" in text
                revealed = True
            if not revealed:
                assert str(BID) not in text

    await world.scenario(game.spec("mosh_battle.fight", False, False), battle_views, fight)
    assert revealed

    from cases.mosh_ships import ALL, TAKE, board, make, shares
    from cases.mosh_table import cast, enter, person

    from cases.mosh_economy import accept, begin, supplies

    async def alerts(g):
        ship = await begin(g, True)
        await board(g, ship, "peer")
        offer = await g.cmd("ship check", ship=ship, subject="systems", who=WARDEN, feed=[99])
        await g.press(offer, TAKE)
        assert "must roll here" in str(g.line["messages"])
        assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
        await accept(g, "distress", 2, 3, ship=ship, who="hero")
        sent = [m for m in g.line["messages"] if (m.get("mentions") or {}).get("users")]
        assert len(sent) == 1 and not sent[0]["private"] and sent[0]["kind"] != "edit"
        assert sorted(sent[0]["mentions"]["users"]) == sorted([g.uid("hero"), g.uid("peer")])

    await world.scenario(game.spec("mosh_ships.alerts", False, False), lambda _: None, alerts)
    await world.scenario(game.spec("mosh_economy.supplies", False, False), lambda _: None, supplies)

    from cases.mosh_upkeep import yard
    await world.scenario(game.spec("mosh_upkeep.yard", False, False), lambda _: None, yard)

    async def long_receipt(g):
        install_death(g)
        n = await cast(g, mate=True, stress="2")
        owners = [g.uid("hero"), g.uid("peer"), *range(902, 913)]
        for i, user in enumerate(owners[2:], 2):
            name = {2: "Early <@912>", 12: "XX <@872>"}.get(i, f"Crew {i}")
            await enter(g, name=name, who=user, stress="2")
            await g.cmd("warden invite", player=person(g, user), who=WARDEN)
            await g.cmd("campaign join", sheet=str(n+i), who=user)
        ship = await make(g)
        for user in owners:
            await board(g, ship, user)
        post = await g.cmd("ship check", ship=ship, subject="systems", feed=[99])
        await g.press(post, ALL, who=WARDEN)
        parts = [m for m in g.line["messages"] if "must roll here" in (m.get("content") or "")]
        assert len(parts) == 2 and parts[1]["kind"] == "followup" and "XX " in parts[1]["content"]
        edit, = [m for m in g.line["messages"] if m["kind"] == "edit"]
        assert edit["mentions"] == {"parse": []}
        assert "Early " in parts[0]["content"] and "<@912>" not in parts[0]["tags"]
        assert "<@872>" not in parts[1]["tags"]
        assert [u for part in parts for u in part["mentions"]["users"]] == owners
        for part in parts:
            for user in part["mentions"]["users"]:
                assert f"<@{user}> must roll here" in part["content"]

    await world.scenario(game.spec("mosh_ships.long_receipt", False, False), lambda _: None, long_receipt)

    async def suspended(g):
        install_death(g)
        n = await cast(g, stress="6")
        ship = await make(g)
        await board(g, ship)
        page = await g.press(await g.cmd("sheet", sheet=n), "Skills")
        picker = await g.press(page, "Choose skill")
        filtered = await g.fill(await g.press(picker, "Search"), "Cloud")
        await g.press(await g.option(filtered, g.r.MENU), "Take")
        await g.cmd("panic", feed=[6])
        listing = await g.press(await g.cmd("sheet", sheet=n), "Skills")
        await g.press(await g.option(listing, g.r.MENU), "Suspend bonus")
        for actor in ({}, dict(who=WARDEN, helper=n)):
            await g.cmd("ship check", ship=ship, subject="thrusters", skill="cloud_pleating", feed=[46], **actor)
            assert "target 43" in str(g.line["messages"]) and "Take my Stress" in str(g.line["messages"])

    await world.scenario(game.spec("mosh_ships.suspended", False, False), lambda _: None, suspended)
    await world.scenario(game.spec("mosh_ships.shares", False, False), lambda _: None, shares)


async def check_lists():
    """A finished sheet's Choose lists open through the picker, which reads the page without a channel. With Death
    Saves installed, the page's play-channel check must not need one (day 14: every press failed)."""
    game, world = offline_world()
    from cases.mosh_table import cast, install_death, number
    from engine.table import audience, contracts, records
    from engine.text.i18n import render

    async def lists(g):
        install_death(g)
        import json
        from copy import deepcopy
        from unittest import TestCase
        from unittest.mock import patch
        from moshbot import creation, creation_content

        raw = json.loads(Path(__file__).with_name("mosh_fixture.json").read_text(encoding="utf8"))["creation"]
        raw["classes"][3]["routes"].append([1, 0])
        with TestCase().assertRaisesRegex(ValueError, r"classes\[3\]\.routes\[1\].*duplicate"):
            creation_content.validate(raw, creation.content())

        book = deepcopy(creation.content())
        names = ["Dew " + letter * 33 for letter in "ABC"]
        codes = ["cloud_pleating", "moth_song", "puddle_sketching"]
        book.creation["prerequisites"]["tea_dowsing"] = codes
        for code, name in zip(codes, names):
            book.skills[code]["name"] = name
        with patch.object(creation, "content", return_value=book):
            panel = creation.skill_panel({"class": "Lantern Tender", "picks": []})
            assert any("Tea Dowsing" in line and all(name in line for name in names) for line in panel.page.lines)
        old = {"class": "Lantern Tender", "route": 0, "picks": ["cloud_pleating", "tea_dowsing", "sky_tending"]}
        assert creation.need(old, "skills")
        assert not creation.need(dict(old, picks=["kite_bells", *old["picks"]]), "skills")
        assert creation.route(dict(old, picks=[*old["picks"], "frost_painting"])) is None
        n = await cast(g)  # finished, and seated in a campaign whose play channel is the test's channel
        assert [tuple(row) for row in g.db.execute("SELECT finished FROM mosh_sheets")] == [(1,)]
        for section, button in (("Armour & Bleeding", "Choose armour"), ("Weapons", "Choose weapon"),
                                ("Skills", "Choose skill")):
            choices = await g.press(await g.press(await g.cmd("sheet", sheet=number(g)), section), button)
            assert "went wrong" not in str(g.line["messages"]), button
            await g.option(choices, g.r.MENU, 0)  # the list, with its menu
        # Every viewer shape the engine hands sheet_view. Away from the play channel, or with no channel known,
        # the page keeps the play-channel notice: unknown is never treated as the play channel.
        (play, cid), = g.db.execute("SELECT channel_id, campaign_id FROM campaign_links")
        owner, warden = str(g.uid("hero")), str(g.uid("third"))
        notice = render("death_place", sheet=n)
        shapes = ((records.Viewer(owner, n), "private", True),
                  (contracts.Viewing(owner, n, "", int(play), None, audience.EDIT), "private", False),
                  (contracts.Viewing(owner, n, "", int(play) + 1, None, audience.EDIT), "private", True),
                  (contracts.Viewing(owner, n, "", int(play), None, audience.EDIT, place="channel"), "channel", False),
                  (contracts.Viewing(warden, n, "", int(play), None, audience.VIEW, cid), "private", False),
                  (contracts.Viewing(warden, n, "", None, None, audience.VIEW, cid), "private", True))
        for viewer, place, outside in shapes:
            page = contracts.sheet_view(g.db, n, "", viewer, place)
            assert (notice in page.lines) == outside, (viewer, place)

        # A stale active seat must never expose a draft to the Warden.
        assert audience.sheet_access(g.db, warden, n, cid, gm_page=True) == audience.Access(audience.VIEW, cid)
        g.db.execute("UPDATE mosh_sheets SET finished=0 WHERE character_id=?", (n,))
        assert audience.sheet_access(g.db, warden, n, cid, gm_page=True) is None
        assert audience.sheet_access(g.db, owner, n) == audience.Access(audience.EDIT)

    await world.scenario(game.spec("mosh_table.ceiling", False, False), lambda _: None, lists)


if __name__ == "__main__":
    import asyncio
    asyncio.run(check_lists() if sys.argv[1:] == ["lists"] else check_views())
