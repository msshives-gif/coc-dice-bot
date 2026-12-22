"""Offline launcher used by test_game_startup in a fresh process."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cocbot.game import Commands, Game, Schema, Texts
from cocbot.startup import choose

folder = Path(sys.argv[1])
entries = {"hello": ("Greet the table",), "word": ("Welcome",)}
choose(Game(
    key="greetings", title="Greetings", env_prefix="GREET_", env_file=str(folder / "settings"),
    data_dir=str(folder), db_default=str(folder / "unused"), first_migration="001_greetings.sql",
    variants={"plain": "word"}, default_variant="plain", roles={},
    schema=Schema((str(folder),), ("__main__:install",)), load_content="__main__:seed",
    commands=Commands(groups=(), free=("__main__:register",), after_ready=("__main__:ready",)),
    texts=Texts(languages={"en": "English"}, entries="__main__:entries"),
))

from cocbot.config import settings
from apps.discord_bot import main
from cocbot import combat, weapon_list
from cocbot.characters import experience
from cocbot.db.connection import get_conn
from cocbot.export import sheet_pdf
from cocbot.i18n import LANGS, render
from cocbot.occupations import catalogue
from cocbot.pulp import data

description = render("hello")  # like a command that builds labels at import time


def install(conn, path):
    conn.create_function("greeting", 0, lambda: render("word"))


def seed(conn, settings, log):
    with conn:
        conn.execute("INSERT INTO greetings VALUES (greeting())")


def register(bot):
    with get_conn(bot.db_path) as conn:
        assert conn.execute("SELECT message FROM greetings").fetchone()[0] == "Welcome"

    @bot.tree.command(name="hello", description=description, announce=False)
    async def hello(interaction):
        await interaction.response.send_message(render("word"))


async def ready(bot):
    bot.welcome = render("word", "both")


async def start():
    main.check_default_ruleset()
    assert settings.has_discord_token
    assert settings.DISCORD_GUILD_ID == 987
    assert settings.ISSUES_URL == ""
    assert settings.DATA_DIR == folder
    assert sheet_pdf.blank_path("standard") == folder / "sheets" / "standard.pdf"
    assert data.data_dir() == folder / "pulp"
    assert catalogue.configured_catalogue_path() == folder / "occupations" / "occupations.json"
    assert catalogue.configured_pulp_catalogue_path() == folder / "pulp" / "occupations.json"
    assert combat._WEAPONS_FILE == folder / "combat_weapons.json"
    assert weapon_list._FILE == folder / "combat_weapon_list.json"
    assert experience.packages() == ()
    assert LANGS == ("en",)
    bot = main.CocBot()
    bot._connection.user = SimpleNamespace(id=123)
    bot.login = bot.connect = bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    bot.tree.clear_commands = Mock()
    bot.add_cog = AsyncMock()
    try:
        await bot.setup_hook()
        bot.tree.clear_commands.assert_not_called()
        bot.tree.sync.assert_awaited_once_with()
        assert [(cmd.name, cmd.description) for cmd in bot.tree.get_commands()] == [("hello", "Greet the table")]
        await bot.on_ready()
        assert bot.welcome == "Welcome"
    finally:
        await bot.close()


asyncio.run(start())
