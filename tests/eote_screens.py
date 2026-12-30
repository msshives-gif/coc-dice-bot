"""Carry a pool preview both ways and exercise new public and private controls on rollback."""
import asyncio
from dataclasses import replace
from itertools import count
import json
import os
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock


mode, source, directory, phase = sys.argv[1:]
if mode != "mixed" or phase not in ("make", "press"):
    raise SystemExit("mixed TREE FOLDER make|press")
tree, folder = Path(source).resolve(), Path(directory).resolve()
os.chdir(tree)
sys.path[:0] = [str(tree / "tests"), str(tree)]
from helpers import fixed_database_path
from engine.launch import choose
from eotebot.game import GAME
from tools.offline import isolate


loop = asyncio.new_event_loop()
isolate(read_settings=True)
settings = folder / "settings"
DB = str(folder / "table.db")
transfer = folder / "preview.json"
if any(path.exists() != (phase == "press") for path in (Path(DB), transfer)):
    raise SystemExit("Use an empty folder for make and its saved preview for press")
settings.write_text("DISCORD_TOKEN=offline\nEOTE_APPLICATION_ID=432\n", encoding="utf8")
shutil.copyfile(tree / "tests/eote_fixture.json", folder / "eote-content.json")
choose(replace(GAME, env_file=str(settings), data_dir=str(folder), db_default=DB))

import discord
from engine.discord.bot import GameBot
from engine.rolling import dice
from engine.storage.connection import get_conn
from fakes import fake_interaction, fake_thread
from roll_screen_game import click, interaction as message, reply


requests = count(10001 if phase == "make" else 20001)
missed = []


def query(sql):
    with get_conn(DB) as tx:
        return [tuple(row) for row in tx.execute(sql)]


def interaction(bot, user, channel, request):
    it = fake_interaction(user)
    it.id, it.client, it.channel_id = request or next(requests), bot, channel
    it.channel = fake_thread(channel, None, discord.ChannelType.text)
    return it


async def seed(bot):
    from engine.discord import sheets
    from eotebot.content import content

    with get_conn(DB) as db:
        cid = db.execute("INSERT INTO campaign_records(name, created_by) VALUES ('Bay','7')").lastrowid
        db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'7',?,'active')",
                   (cid, GAME.campaign_gm_role))
        db.execute("INSERT INTO campaign_links(channel_id,campaign_id,guild_id,added_by) VALUES ('85',?,'81','7')",
                   (cid,))
        db.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (12,'8','Pip','eote')")
        db.execute("INSERT INTO eote_sheets(character_id,finished) VALUES (12,1)")
        db.executemany("INSERT INTO eote_scores VALUES (12,?,3)", [(code,) for code in content().characteristics])
        db.commit()
    if not (tree / "eotebot/attacks.py").exists():
        return {}
    from tools.proof.eote_press import fight
    buttons = fight(DB, "85", cid)
    _, view = sheets.draw(message(bot, user=8, channel=85), 12)
    buttons.update({b.label: b.custom_id for b in view.children if b.label in ("Weapons", "Injuries")})
    assert set(buttons) == {"Weapons", "Injuries", "hit_apply", "hit_decline", "crit_buy", "crit_pass"}
    if (tree / "eotebot/encounters.py").exists():
        from tools.proof.eote_press import recovery
        more = recovery(DB, "85", cid)
        it = message(bot, user=8, channel=85)
        hint, rows = sheets.draw(it, 12, "rows", place=sheets.Place("", "recovery"))
        detail, edit = sheets.draw(message(bot, user=7, channel=85), 14, "edit")
        assert rows and edit, (hint, detail)
        for page in (view, rows, edit):
            more.update({b.label: b.custom_id for b in page.children if getattr(b, "label", None) in
                         ("Recovery", "Rest a night", "Rest a week", "Group and wounds")})
        assert {"Recovery", "Rest a night", "Rest a week", "Group and wounds", "Roll initiative",
                "Second manoeuvre", "End encounter", "heal_apply", "heal_decline"} == set(more), sorted(more)
        buttons.update(more)
    if (tree / "eotebot/advancement.py").exists():
        from tools.proof.eote_press import progress
        buttons.update(await progress(bot, DB, view, message, reply, cid))
        _, panel = sheets.draw(message(bot, user=8, channel=85), 12, "rows", place=sheets.Place("", "advancement"))
        buttons.update({b.label: b.custom_id for b in panel.children if b.label in ("Buy talent", "Buy specialisation")})
    if (tree / "eotebot/trees.py").exists():
        from tools.proof.eote_press import tree_controls
        buttons.update(await tree_controls(bot, DB, view, message, reply))
    return buttons


async def rollback(bot, buttons):
    before = query("SELECT test_id,version FROM test_versions")
    for key, address in buttons.items():
        gm = key.startswith("crit_") or key in ("End encounter", "Group and wounds", "Award", "Spend advantage", "Spend threat")
        press = await click(bot, address, user=7 if gm else 8, channel=85,
                            component=3 if key.startswith("select ") else 2)
        data = reply(press)
        assert data["ephemeral"] and data["body"], key
        assert query("SELECT test_id,version FROM test_versions") == before
    assert query("SELECT sum(wounds) FROM eote_sheets") == [(0,)]
    print("EotE rollback refused", sorted(buttons))


async def check():
    bot = GameBot(DB)
    bot._connection.user = SimpleNamespace(id=432)
    bot.http.request = AsyncMock(side_effect=AssertionError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        if attack := bot.tree.get_command("attack"):
            missing = message(bot)
            await attack.callback(missing, weapon=999999)
            assert reply(missing)["ephemeral"] and reply(missing)["body"]
        if phase == "make":
            it = message(bot)
            await bot.tree.get_command("test").callback(it, subject="Wind", pool="1 Reed")
            view = reply(it)["view"]
            custom, = [b.custom_id for b in view.children if b.label == "Confirm"]
            assert not query("SELECT test_id FROM tests")
            transfer.write_text(json.dumps([custom, await seed(bot)]), encoding="utf8")
        else:
            custom, buttons = json.loads(transfer.read_text(encoding="utf8"))
            if buttons and not (tree / "eotebot/attacks.py").exists():
                await rollback(bot, buttons)
            elif "Recovery" in buttons and not (tree / "eotebot/encounters.py").exists():
                previous = {"Weapons", "Injuries", "hit_apply", "hit_decline", "crit_buy", "crit_pass"}
                await rollback(bot, {k: v for k, v in buttons.items() if k not in previous})
            elif "Advancement" in buttons and not (tree / "eotebot/advancement.py").exists():
                new = {"Advancement", "Talents", "Gear", "Award", "Spend advantage", "Spend threat"}
                await rollback(bot, {k: v for k, v in buttons.items() if k in new})
            if "Buy talent" in buttons and (tree / "eotebot/advancement.py").exists():
                old = {"Buy talent", "Buy specialisation"}
                saved = query("SELECT experience,specialisations FROM eote_sheets")
                saved_rows = query("SELECT name,tier,paid FROM eote_talents")
                await rollback(bot, {k: v for k, v in buttons.items() if k in old or k.startswith("select ") or k in
                                     ("Talent trees", "Buy talent here", "Place on tree", "Mark career skills")})
                assert saved == query("SELECT experience,specialisations FROM eote_sheets")
                assert saved_rows == query("SELECT name,tier,paid FROM eote_talents")
            faces = iter([1])
            dice.set_rng(SimpleNamespace(randint=lambda low, high: next(faces)))
            first = await click(bot, custom)
            assert first.sent and "Wind" in first.sent[0].data["embed"].title
            await click(bot, custom)
            assert query("SELECT label, visibility FROM tests WHERE label='Wind'") == [("Wind", "public")]
        bot.http.request.assert_not_awaited()
        print("EotE mixed", phase, "OK")
    finally:
        await bot.close()


try:
    with fixed_database_path(DB):
        loop.run_until_complete(check())
finally:
    loop.close()
