"""A second GM can open Restore here while End is saved but not yet published."""
import asyncio
from pathlib import Path
import sys
from unittest.mock import patch


def _start():
    from functools import partial
    from tests import early

    run = partial(early.run, cwd=Path(__file__).resolve().parents[1], env=early.environ(), timeout=30)
    return early.start("eote restore during end", run, [sys.executable, "-I", "-B", __file__])


def test_restore_during_end():
    result = _start().result()
    assert result.returncode == 0, result.stdout + result.stderr


test_restore_during_end.early_starter = _start


async def race(g):
    from apps.eote_bot import encounters
    from cases._made import notified
    from cases.eote_campaign import GM, person
    from cases.eote_encounters import opening, scalar
    from engine.discord import interactions

    post = await opening(g)
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    ask = await g.press(post, "End encounter", who=GM)
    present = interactions.present
    tasks = []

    def assistant(message=None):
        it = g.r.play.it(g.uid("peer"), g.ch, next(g.ids), message)
        it.client, it.channel = g.bot, g.room(g.ch)
        it.response, it.followup = g.r.Response(g, it), g.r.Followup(g)
        return it

    async def after_save(*args, **kwargs):
        assert scalar(g, "SELECT status FROM eote_encounters") == "recovery"
        await encounters.open_card(assistant())
        _, menu, restore = g.posts.get("Restore here")
        tasks.append(asyncio.create_task(restore.callback(assistant(menu))))
        await asyncio.sleep(0)  # Let Restore reach the encounter lock before the answer goes out.
        return await present(*args, **kwargs)

    with patch.object(interactions, "present", after_save):
        await g.press(ask, "Confirm", who=GM)
    await asyncio.gather(*tasks)
    assert len(tasks) == 1
    offers = [m for view, m in g.posts.views
              if any(c.label == "Recover strain" and not c.disabled for c in view.children)]
    assert len(offers) == 1 and str(offers[0].id) == scalar(g, "SELECT message FROM eote_encounters")
    notified(g, "hero")


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd() / "tools/proof"))
    import driver
    import games
    import offline_game

    game = games.load("eote")
    world = driver.World(offline_game.open_tree(Path.cwd(), game), game, sites={})
    asyncio.run(world.scenario(game.spec("eote_encounters.competing", False, False), lambda row: None, race))
