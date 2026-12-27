"""Exercise each launch order in a fresh interpreter, before tests/__init__.py can offer a game."""
import asyncio
import os
import pickle
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest import TestCase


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
