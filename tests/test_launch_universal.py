"""Exercise each launch order in a fresh interpreter, before tests/__init__.py can offer a game."""
import asyncio
import os
import pickle
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest import TestCase

EMPTY = {}


def _run(case):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_"))}
    subprocess.run([sys.executable, "-I", "-B", __file__, case], cwd=Path(__file__).resolve().parents[1],
                   env=env, check=True, timeout=15)


def test_universal_requests():
    _run("universal")


def test_offer_then_choose():
    _run("choose")


def test_first_read_takes_offer():
    _run("promote")


def _texts(first, second):
    from engine import launch
    from engine.text import i18n, neutral, preferences
    from engine.text.i18n import CATALOG, LANGS, render
    from moshbot.game import GAME as third

    wording = {}
    for game in (first, second, third):
        expected = i18n._build_texts(game).catalogue
        with launch.using(game):
            assert CATALOG == expected, game.key
            if game is not third:
                wording[game.key] = render("help_wounds")
                assert wording[game.key] == expected["help_wounds"][0], game.key
    assert wording[first.key] != wording[second.key]

    with launch.using(first):
        assert preferences.language_from_locale("zh-CN") == "zh"
    with launch.using(second):
        assert preferences.language_from_locale("zh-CN") == "en"

    # A replacement keeps the key, but its default language and schema can differ.
    standalone = replace(second, schema=replace(second.schema, folders=()),
                         texts=replace(second.texts, languages={"zh": "中文"}))
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE user_preferences(user_id TEXT PRIMARY KEY, language TEXT, updated_at TEXT)")
        with launch.using(second):
            preferences.set_language(db, "player", "en")
        with launch.using(standalone):
            assert preferences.get_language(db, "player") == i18n.DEFAULT_LANG == "zh"
            assert render("browse_search") == i18n.Msg("browse_search") == neutral.CHINESE["browse_search"]
            with TestCase().assertRaises(ValueError):
                preferences.set_language(db, "player", "zh")
        with launch.using(second):
            assert preferences.has_language(db, "player")
            assert db.execute("SELECT language FROM user_preferences").fetchone() == ("en",)

    empty = replace(second.texts, languages={}, entries="__main__:EMPTY", replaces={})
    with TestCase().assertRaises(IndexError):
        i18n._load_texts(replace(second, texts=empty))
    with launch.using(first):
        assert LANGS[:2] == ("en", "zh") and render("browse_search") == neutral.ENGLISH["browse_search"]
    with TestCase().assertRaises(launch.NoGame):
        render("browse_search")


async def _requests():
    from engine import launch
    from engine.game import Game

    raises = TestCase().assertRaises
    launch.universal()
    with raises(launch.NoGame):
        launch.current()
    import apps.discord_bot
    from cocbot.coc import GAME as first
    from imbot.game import GAME as second

    assert launch.peek() is None
    with raises(launch.NoGame):
        launch.current()
    with raises(SystemExit):
        launch.offer(replace(first))
    with raises(RuntimeError):
        launch.choose(second)

    _texts(first, second)
    with launch.using(first):
        from engine.config import GAME
        assert GAME.key == "coc"

    for invalid in (GAME, None):
        with TestCase().assertRaisesRegex(TypeError, type(invalid).__name__):
            with launch.using(invalid):
                pass

    async def read():
        return launch.current()

    outside = asyncio.create_task(read())
    with raises(ValueError):
        with launch.using(second):
            with launch.using(second):
                assert launch.peek() is second
            with raises(RuntimeError):
                with launch.using(first):
                    pass
            assert launch.current() is second
            assert GAME.key == "im" and GAME == second and first != GAME
            assert isinstance(GAME, Game)
            assert replace(GAME, title="Table") == replace(second, title="Table")
            with raises(TypeError):
                pickle.dumps(GAME)
            inside = asyncio.create_task(read())
            raise ValueError("abort the request")

    assert launch.peek() is None
    with raises(launch.NoGame):
        _ = GAME.key
    assert await inside is second
    with raises(launch.NoGame):
        await outside
    with launch.using(second):
        assert await asyncio.to_thread(launch.current) is second


def _separate(case):
    from engine import launch

    raises = TestCase().assertRaises
    with raises(SystemExit):
        launch.current()
    from cocbot.coc import GAME as first
    from imbot.game import GAME as second

    assert launch.peek() is None
    if case == "choose":
        with raises(RuntimeError):
            launch.universal()
        launch.choose(second)
        assert launch.current() is second
        with raises(RuntimeError):
            with launch.using(first):
                pass
    else:
        assert launch.current() is first
        with raises(RuntimeError):
            launch.choose(second)
    with raises(RuntimeError):
        launch.universal()


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    sys.modules["dotenv"] = None
    if sys.argv[1] == "universal":
        asyncio.run(_requests())
    else:
        _separate(sys.argv[1])
