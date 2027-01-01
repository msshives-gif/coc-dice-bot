"""Run with the parent tree and this tree. Only invented offline data crosses the boundary."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def controls(posts):
    for view, message in posts.views:
        if not message:
            continue
        for item in view.children:
            if item.disabled:
                continue
            data = dict(custom_id=item.custom_id, component_type=item.type.value)
            if options := getattr(item, "options", None):
                data["values"] = [options[0].value]
            yield dict(label=getattr(item, "label", None) or item.placeholder, data=data,
                       rows=view.to_components(), mid=message.id, private=message.flags.ephemeral)


def ledger(g):
    return [list(map(list, g.db.execute(f"SELECT * FROM {table} ORDER BY rowid")))
            for table in ("campaign_settings", "events", "campaign_counts")]


async def make(g, key, db):
    questions = []
    if key == "eote":
        from cases.eote_campaign import GM, cast, confirm
        await cast(g)
        await confirm(g, "destiny responders", players="target")
        assert g.db.execute("SELECT count(*) FROM campaign_counts WHERE operation='rule'").fetchone()[0] == 1
        for _ in range(4):
            question = await g.cmd("destiny responders", who=GM, players="any", answers="player")
            assert question.has("Confirm") and question.has("Cancel")
            questions.append(list(controls(question)))
        from cases.eote_table import enter
        await enter(g, "peer", "Fern")
        sheet, = g.db.execute("SELECT max(character_id) FROM characters").fetchone()
        await g.cmd("campaign join", who="peer", sheet=str(sheet))
        panel = await g.cmd("gm panel", who=GM)
        assert list(controls(panel))
    else:
        reply = await g.keep("rules", critical_max=4, modern=True)
        assert not list(controls(reply))
        assert g.db.execute("SELECT count(*) FROM events WHERE kind='rules'").fetchone()[0]
        panel = await g.keep("panel")
    with closing(sqlite3.connect(db)) as target:
        g.db.backup(target)
    return dict(questions=questions, panel=list(controls(panel)), ledger=ledger(g), n=g.n)


async def press(g, who, old):
    import discord
    message = g.r.Message(g, private=old["private"])
    message.id = old["mid"]
    message.components = [discord.ActionRow(row) for row in old["rows"]]
    message.created_at = g.bot.started_at - g.r.dt.timedelta(seconds=1)

    async def invoke(it):
        it.type = discord.InteractionType.component
        it.data = old["data"]
        g.bot.dispatch("interaction", it)
        await asyncio.gather(*g.r.dead_buttons._TASKS, *g.r.recovery._TASKS)

    g.action = dict(dead=old["data"])
    await g.r.Game.act(g, who, "old", invoke, msg=message)
    assert not g.line["dice"] and g.line["messages"], g.line
    text = str(g.line["messages"])
    print("old", ascii(old["label"]), ascii(text[:180]))
    assert "went wrong" not in text and "try again" not in text, text
    return text


async def check(g, key, saved):
    from engine.table.roster import roster
    from cases._made import private
    edge = key == "eote"
    owner = "third" if edge else g.r.K
    g.n = saved["n"]
    for _ in range(300):
        next(g.ids)
    assert ledger(g) == saved["ledger"]
    await g.restart()
    g.line["actor"] = owner
    for old in saved["panel"]:
        await press(g, owner, old)
    if edge:
        from engine.table import counts
        cid, = g.db.execute("SELECT campaign_id FROM campaign_counts WHERE operation='rule'").fetchone()
        assert any(row.operation == "rule" for row in counts.recent(g.db, cid))
        for offset, label in enumerate(("Confirm", "Cancel")):
            used, fresh = [next(x for x in q if x["label"] == label)
                           for q in saved["questions"][offset * 2:offset * 2 + 2]]

            async def try_old(control, actor, first=False):
                text = await press(g, actor, control)
                private(g)
                assert ledger(g) == saved["ledger"]
                if first:
                    if label == "Confirm":
                        assert "Nothing changed" in text and "/gm panel" in text and "Rules" in text
                    else:
                        assert "Cancelled" in text
                elif actor != owner:
                    assert "Nothing changed" not in text and "Cancelled" not in text

            await try_old(used, "hero")
            await try_old(used, owner, True)
            await try_old(used, owner)
            await g.restart()
            await try_old(used, owner)
            await try_old(fresh, owner, True)
        for member in ("hero", owner):
            await g.cmd("destiny view", who=member)
            assert "Response rule" in str(g.line["messages"])
    else:
        assert any(e.kind == "rules" for e in roster(g.db).history(owner, g.cid))
    marker = "targeted player" if edge else "critical range: 4"
    for member in ("hero", owner):
        await g.cmd("campaign info", who=member)
        assert marker in str(g.line["messages"]), g.line
    panel = await g.cmd("gm panel" if edge else "keeper panel", who=owner)
    await g.press(panel, "Rules" if edge else "=Rules", who=owner)
    assert marker in str(g.line["messages"])
    if not edge:
        await g.press(panel, "=Campaign history", who=owner)
        assert "rules" in str(g.line["messages"]).lower()
    assert saved["ledger"] == ledger(g)
    print(key, "controls and views OK, unchanged settings, history and counts")


async def worker(mode, key, directory):
    root = Path.cwd()
    sys.path[0] = str(root / "tools/proof")
    import driver
    import games
    import offline_game

    game = games.load(key)
    r = offline_game.open_tree(root, game)
    await game.registration()
    world = driver.World(r, game, {})
    world.instrument()
    db = directory / (key + ".sqlite")
    posts = directory / (key + ".json")
    if mode == "read":
        offline = r.offline_bot

        async def reopen(uri):
            r.offline_bot = offline  # Subsequent restarts keep the upgraded database.
            with closing(sqlite3.connect(db)) as source, closing(r.connect(uri)) as target:
                source.backup(target)
            return await offline(uri)
        r.offline_bot = reopen

    async def run(g):
        if mode == "write":
            posts.write_text(json.dumps(await make(g, key, db)), encoding="utf8")
        else:
            await check(g, key, json.loads(posts.read_text(encoding="utf8")))

    await world.scenario(game.spec("rules_upgrade", False, False), lambda row: None, run)


if __name__ == "__main__":
    if len(sys.argv) == 4:
        asyncio.run(worker(sys.argv[1], sys.argv[2], Path(sys.argv[3])))
    else:
        parent, current = map(Path, sys.argv[1:])
        with tempfile.TemporaryDirectory() as directory:
            for key in ("eote", "coc"):
                for mode, tree in (("write", parent), ("read", current)):
                    subprocess.run([sys.executable, "-B", "-u", Path(__file__).resolve(), mode, key, directory],
                                   cwd=tree, check=True, timeout=120)
