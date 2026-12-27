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


async def check_views():
    # Share one isolated game and fixed clock. Each scenario gets a fresh database.
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tools/proof"))
    import driver
    import games
    import offline_game
    from cases.mosh_table import carry, covered

    game = games.load("mosh")
    harness = offline_game.open_tree(root, game)
    world = driver.World(harness, game, sites={})  # Record messages without a coverage inventory.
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


if __name__ == "__main__":
    import asyncio
    asyncio.run(check_views())
