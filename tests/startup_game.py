"""Offline launcher used by test_game_startup in a fresh process."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

if __package__ != "tests":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools.packages import RULES
    for package in (*RULES, "apps"):
        assert package not in sys.modules
        sys.modules[package] = None

from engine.game import Commands, Game, Schema, Texts
from engine.launch import choose
from engine.text import neutral

folder = Path(sys.argv[1])
# A language the engine does not speak supplies the shared wording too (here, the English).
entries = {**{key: (text,) for key, text in neutral.ENGLISH.items()}, "hello": ("Greet the table",), "word": ("Welcome",), "other": ("Farewell",),
           "wrong": ("Expected {mode}",), "ability": ("Use {gift}",),
           "rd_invalid": ("Unknown term",), "charm": ("Charm",), "adjust_invalid": ("Bad {field}",)}
choose(Game(
    key="greetings", title="Greetings", env_prefix="GREET_", env_file=str(folder / "settings"),
    data_dir=str(folder), db_default=str(folder / "unused"), first_migration="001_greetings.sql",
    variants={"plain": "word", "bye": "other"}, default_variant="plain", roles={},
    adjust_digits=2, dice_terms="__main__:terms",
    schema=Schema((str(folder),), ("__main__:install",)), load_content="__main__:seed",
    commands=Commands(groups=(), free=("__main__:register",), after_ready=("__main__:ready",)),
    texts=Texts(languages={"xx": "Table"}, entries="__main__:entries",
                variant_params={"wrong": ("mode",)}, names="__main__:names", name_params={"gift"}),
))

from engine.config import settings
from engine.discord.bot import GameBot, check_default_variant
from engine.discord.replies import error_text, language
from engine.rolling.adjust import parse_adjust
from engine.storage.connection import get_conn
from engine.errors import ValidationError
from engine.text.i18n import LANGS, Msg, localized_names, render
from engine.text.preferences import language_from_locale
from engine.rolling import expression

if __package__ == "tests":
    # The separate package-offer case also checks the original game's data readers.
    from cocbot import combat, weapon_list
    from cocbot.characters import experience
    from cocbot.export import sheet_pdf
    from cocbot.occupations import catalogue
    from cocbot.pulp import data

description = render("hello")  # like a command that builds labels at import time


def terms(character):
    return {"charm": expression.NamedTerm("charm", character.charm if character else "0")}


def names(conn):
    return {"xx": {"talk": conn.execute("SELECT message FROM greetings").fetchone()[0]}}


def install(conn, path):
    conn.create_function("greeting", 0, lambda: render("word"))


def seed(conn, settings, log):
    with conn:
        conn.execute("INSERT INTO greetings VALUES (greeting())")


def register(bot):
    with get_conn(bot.db_path) as conn:
        assert conn.execute("SELECT message FROM greetings").fetchone()[0] == "Welcome"
        assert render("ability", "xx", localized_names(conn), gift="talk") == "Use Welcome"

    @bot.tree.command(name="hello", description=description)
    async def hello(interaction):
        await interaction.response.send_message(render("word"))


async def ready(bot):
    bot.welcome = render("word", "both")


async def start():
    check_default_variant()
    assert settings.has_discord_token
    assert settings.DISCORD_GUILD_ID == 987
    assert settings.ISSUES_URL == ""
    assert settings.DATA_DIR == folder
    if __package__ == "tests":
        assert sheet_pdf.blank_path("standard") == folder / "sheets" / "standard.pdf"
        assert data.data_dir() == folder / "pulp"
        assert catalogue.configured_catalogue_path() == folder / "occupations" / "occupations.json"
        assert catalogue.configured_pulp_catalogue_path() == folder / "pulp" / "occupations.json"
        assert combat._WEAPONS_FILE == folder / "combat_weapons.json"
        assert weapon_list._FILE == folder / "combat_weapon_list.json"
        assert experience.packages() == ()
    assert LANGS == ("xx",)
    assert all(language_from_locale(locale) == "xx" for locale in (None, "en-US", SimpleNamespace(value="zh-CN")))
    assert error_text(ValidationError(Msg("wrong", mode="bye")), "xx", None) == "⚠️ Expected Farewell"
    try:
        parse_adjust({"coins": "+100"}, {"coins": 3})
    except ValidationError as exc:
        assert str(exc) == "Bad COINS"
    else:
        raise AssertionError("Ignored the game's digit limit")
    named = expression.named_terms()
    parsed = expression.parse("2-CHARM", named)
    rolled, total = expression.roll(parsed, expression.named_terms(SimpleNamespace(charm="-1d1")), "xx")
    assert total == 3 and rolled[1].shown == "Charm -1d1 [1]"
    try:
        expression.parse("db", named)
    except expression.ExpressionError as exc:
        assert str(exc) == "Unknown term"
    else:
        raise AssertionError("A different game's term was accepted")
    bot = GameBot()
    bot._connection.user = SimpleNamespace(id=123)
    bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    bot.tree.clear_commands = Mock()
    bot.add_cog = AsyncMock()
    try:
        await bot.setup_hook()
        bot.tree.clear_commands.assert_not_called()
        bot.tree.sync.assert_awaited_once_with()
        assert [(cmd.name, cmd.description) for cmd in bot.tree.get_commands()] == [("hello", "Greet the table")]
        send = AsyncMock()
        interaction = SimpleNamespace(client=bot, user=SimpleNamespace(id=1), channel_id=2,
                                      id=3, response=SimpleNamespace(send_message=send))
        assert language(bot.db_path, interaction) == "xx"
        await bot.tree.get_command("hello").callback(interaction)
        send.assert_awaited_once_with("Welcome")
        await bot.on_ready()
        assert bot.welcome == "Welcome"
        bot.http.request.assert_not_awaited()
    finally:
        await bot.close()


asyncio.run(start())
