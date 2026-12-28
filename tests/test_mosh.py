"""Keep the selected game isolated from pytest's default installation."""
from pathlib import Path
import subprocess
import sys


def test_sheet_and_roll_boundaries():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "tests/mosh_table.py"], cwd=root, check=True, timeout=20)


def test_sealed_views_and_card_damage():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-I", "-B", __file__], cwd=root, check=True, timeout=20)


def test_ready_sheet_lists():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-I", "-B", __file__, "lists"], cwd=root, check=True, timeout=60)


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
    from cases.mosh_table import carry, covered
    from cases.mosh_contractors import confidence, SECRET, WARDEN

    spec = game.spec("mosh_table.ceiling", False, False)

    async def views(face):
        seen = []

        def capture(step):
            if "messages" in step:
                seen.append(step["messages"])

        await world.scenario(spec, capture, lambda g: covered(g, face))
        assert seen
        return seen

    assert await views(10) == await views(1)
    await world.scenario(game.spec("mosh_table.carry", False, False), lambda _: None, carry)

    def private_only(step):
        action = step.get("input", {})
        concealed = action.get("command") == "contractor check" and action["options"].get("secret")
        for message in step.get("messages", ()):
            if concealed and message["kind"] != "defer":
                assert message.get("private") and message["to"] == WARDEN
            if SECRET in str(message):
                assert message.get("private") and message["to"] == WARDEN

    await world.scenario(game.spec("mosh_contractors.confidence", False, False), private_only, confidence)


async def check_lists():
    """A finished sheet's Choose lists open through the picker, which reads the page without a channel. With Death
    Saves installed, the page's play-channel check must not need one (day 14: every press failed)."""
    game, world = offline_world()
    from cases.mosh_table import cast, install_death, number
    from engine.table import audience, contracts, records
    from engine.text.i18n import render

    async def lists(g):
        install_death(g)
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

    await world.scenario(game.spec("mosh_table.ceiling", False, False), lambda _: None, lists)


if __name__ == "__main__":
    import asyncio
    asyncio.run(check_lists() if sys.argv[1:] == ["lists"] else check_views())
