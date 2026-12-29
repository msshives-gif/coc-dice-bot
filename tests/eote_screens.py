"""Carry an unanswered pool preview across a change of reader in either direction."""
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


async def check():
    bot = GameBot(DB)
    bot._connection.user = SimpleNamespace(id=432)
    bot.http.request = AsyncMock(side_effect=AssertionError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        if phase == "make":
            it = message(bot)
            await bot.tree.get_command("test").callback(it, subject="Wind", pool="1 Reed")
            view = reply(it)["view"]
            custom, = [b.custom_id for b in view.children if b.label == "Confirm"]
            transfer.write_text(json.dumps(custom), encoding="utf8")
            assert not query("SELECT test_id FROM tests")
        else:
            custom = json.loads(transfer.read_text(encoding="utf8"))
            faces = iter([1])
            dice.set_rng(SimpleNamespace(randint=lambda low, high: next(faces)))
            first = await click(bot, custom)
            assert first.sent and "Wind" in first.sent[0].data["embed"].title
            await click(bot, custom)
            assert query("SELECT label, visibility FROM tests") == [("Wind", "public")]
        bot.http.request.assert_not_awaited()
        print("EotE mixed", phase, "OK")
    finally:
        await bot.close()


try:
    with fixed_database_path(DB):
        loop.run_until_complete(check())
finally:
    loop.close()
