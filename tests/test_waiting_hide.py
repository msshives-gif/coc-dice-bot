"""Waiting controls affect exactly one viewer and one occurrence."""
import asyncio
from pathlib import Path
import sys


async def keeper(g):
    k = g.r.K
    form = await g.r.npc_form(g)
    roster = await g.keep("panel")
    pick = menu(roster)
    key = roster.get(pick)[2].options[0].value
    assert key.startswith("q")
    before = list(g.db.execute("SELECT * FROM question_records"))
    hidden = await g.option(roster, pick, who=k)
    assert hidden.has("=Undo")
    check_read_only_draw(g, k)
    mine = await g.keep("panel")
    assert "Waiting on you (0) · 1 dismissed" in str(g.line["messages"])
    assert [o.label for o in mine.get(menu(mine))[2].options] == ["Show dismissed…"]
    duplicate = await g.option(roster, pick, who=k)
    assert "Already dismissed from your list; it is still open." in str(g.line["messages"])
    assert duplicate.get("=Undo")[2].custom_id == hidden.get("=Undo")[2].custom_id
    assistant = await g.cmd("keeper panel", who=g.r.A)
    assert assistant.get(menu(assistant))[2].options[0].value == key
    assert list(g.db.execute("SELECT * FROM question_records")) == before
    restored = await g.restart(hidden, "=Undo", k)
    assert restored.get(menu(restored))[2].options[0].value == key
    again = await g.option(restored, menu(restored), who=k)
    await g.dead(hidden, "=Undo", k, True)
    assert "Nothing to undo." in str(g.line["messages"])
    assert "1 dismissed" in str(g.line["messages"])
    await g.submit(form, k, (3,), formula="d6", impales=True, last_bonus=False)
    assert g.db.execute("SELECT status FROM question_records WHERE kind='npc'").fetchone()[0] == "answered"
    await g.keep("panel")
    assert not g.db.execute("SELECT 1 FROM waiting_hidden").fetchone()
    await g.press(again, "=Undo", k)
    assert "Nothing to undo." in str(g.line["messages"])
    await g.option(restored, menu(restored), who=k)
    assert "no longer on this list" in str(g.line["messages"])


def check_read_only_draw(g, viewer):
    """A current dismissal needs no cleanup, even on the whole roster."""
    import discord
    from cocbot.ui.keeper_text import waiting_feed
    from engine.discord import waiting
    from engine.storage.connection import get_conn, using_connection

    path = g.bot.db_path
    statements = []
    with get_conn(path) as db, using_connection(path, db):
        before = db.total_changes
        db.set_trace_callback(statements.append)
        embed, _ = waiting.panel(discord.Embed(), discord.ui.View(), path=path, viewer=g.uid(viewer),
                                 channel=g.ch, lang=g.lang, campaign=g.cid, feed=waiting_feed, row=4)
        assert "1 dismissed" in embed.description
        assert db.total_changes == before
        assert "BEGIN IMMEDIATE" not in statements


async def chain_renewal(g):
    """The Keeper dismisses a renewal on a replacement roll. A later revert renews it again."""
    from unittest.mock import patch
    from cocbot.campaigns.sanity_loss import apply_loss
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.roll_talent_service import RollTalentService
    from engine.storage.one_tx import one_tx

    k = g.r.K

    def lose_and_revert(roll):
        loss = apply_loss(g.db, g.uid(k), roll, "1")
        with one_tx(g.db) as tx:
            CampaignService(tx).revert(g.uid(g.r.A), g.cid, loss.event_id)

    first = await g.check("SAN", 21)
    original = first.get("sanity_button")[0].roll_id
    lose_and_revert(original)
    # Supply the replacement link without depending on a particular talent being available.
    service = RollTalentService(g.db)
    with patch.object(service, "refusal", return_value=None):
        g.r.play.feed(3)
        new = service.apply(g.uid("hero"), original, "fixture", "die", "bonus_die").roll.id
    page = await g.keep("panel")
    await g.option(page, menu(page), who=k)
    assert g.posts.has("=Undo")
    lose_and_revert(new)
    await g.keep("panel")
    assert any("enter Sanity loss" in (embed.get("description") or "")
               for message in g.line["messages"] for embed in message.get("embeds", ()))


def menu(posts, label="Dismiss an item…"):
    for view, _ in posts.views:
        for i, control in enumerate(view.children):
            if getattr(control, "placeholder", "") == label:
                assert control.row == 3
                assert all(0 < len(o.value) <= 90 for o in control.options)
                return i
    raise AssertionError(label)


async def rolls(g):
    k = g.r.K
    await g.check("SAN", 25)
    page = await g.keep("panel")
    first = page.get(menu(page))[2].options[0].value
    detail = await g.panel()
    assert detail.get(menu(detail))[2].options[0].value == first
    await g.option(page, menu(page), who=k)
    detail = await g.panel()
    assert [o.value for o in detail.get(menu(detail))[2].options] == ["dismissed"]
    await g.check("SAN", 26)
    page = await g.keep("panel")
    second, browse = page.get(menu(page))[2].options
    assert second.value != first and browse.label == "Show dismissed…"
    old = await g.option(page, menu(page), 1, who=k)
    restore = menu(old, "Restore an item…")
    back = await g.option(old, restore, who=k)
    assert [o.value for o in back.get(menu(back))[2].options] == [first, second.value]
    await live(g, back, k)


async def seated(g):
    from cases.eote_healing import pending_care, GM

    await pending_care(g)
    page = await g.cmd("rolls", pending=True, who="peer")
    key = page.get(menu(page))[2].options[0].value
    await g.option(page, menu(page), who="peer")
    mine = await g.cmd("rolls", pending=True, who="peer")
    assert [o.value for o in mine.get(menu(mine))[2].options] == ["dismissed"]
    current = await g.cmd("rolls", pending=True, who=GM)
    assert current.get(menu(current))[2].options[0].value == key
    await live(g, current, GM)


async def live(g, page, actor):
    hidden = await g.live_press(page, menu(page), 0, who=actor)
    undo = "=Undo" if g.game.NAME == "coc" else "Undo"
    restored = await g.live_press(hidden, undo, who=actor)
    again = await g.live_press(restored, menu(restored), 0, who=actor)
    assert again.has(undo)
    assert g.db.execute("SELECT 1 FROM waiting_hidden WHERE viewer=?", (str(g.uid(actor)),)).fetchone()


async def redirected(g):
    from cases.mosh_table import WARDEN, cast
    from cases.mosh_downtime import confirmed
    from engine.storage.one_tx import one_tx
    from engine.table import transfer

    sheet = await cast(g)
    await confirmed(g, "warden panic", WARDEN, sheet=sheet)
    page = await g.cmd("warden waiting", who=WARDEN)
    await live(g, page, WARDEN)
    receiver = str(g.uid("peer"))
    with one_tx(g.db) as tx:
        errors, counts = transfer.host_move(g.bot.db_path, tx, sheet, receiver)
    assert not errors and counts["redirected"] == 1
    current = await g.cmd("warden waiting", who=WARDEN)
    assert f"<@{receiver}>" in current.get(menu(current))[2].options[0].label
    # Even an old menu with the same question id cannot dismiss the redirected call.
    old = await g.option(page, menu(page), who=WARDEN)
    assert not old.has("Undo") and f"<@{receiver}>" in str(g.line["messages"])


def test_shipped_feeds_supply_an_identity():
    """A host can list an unkeyed item. No installed feed should produce one."""
    from tests import source_scan

    missing = source_scan.start().result()["unkeyed"]
    assert not missing, missing


def _start():
    from functools import partial
    from tests import early

    run = partial(early.run, cwd=Path(__file__).resolve().parents[1], env=early.environ(), timeout=45)
    return [early.start("waiting " + game, run, [sys.executable, "-I", "-B", "-X", "utf8", __file__, game])
            for game in ("coc", "eote", "mosh")]


def test_waiting():
    for job in _start():
        result = job.result()
        assert result.returncode == 0, result.stdout + result.stderr


test_waiting.early_starter = _start


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd() / "tools/proof"))
    import driver
    import games
    import offline_game

    game = games.load(sys.argv[1])
    world = driver.World(offline_game.open_tree(Path.cwd(), game), game, sites={})

    async def check():
        from cases.waiting import psychic
        for case in {"coc": (keeper, rolls, psychic, chain_renewal), "eote": (seated,), "mosh": (redirected,)}[game.NAME]:
            spec = game.spec("waiting." + case.__name__, False, False)
            await world.scenario(spec, lambda row: None, case)

    asyncio.run(check())
