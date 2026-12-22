"""One game per interpreter. A launcher calls choose before importing any bot features."""
from cocbot.coc import GAME as DEFAULT
from engine.game import Game

_game: Game | None = None


def choose(game: Game) -> None:
    global _game
    if _game is not None and _game is not game:
        raise RuntimeError("Choose the game before importing texts, settings or commands.")
    if game is not DEFAULT and game.first_migration == DEFAULT.first_migration:
        raise SystemExit(f"{game.title} needs a distinct first migration filename.")
    _game = game


def current() -> Game:
    global _game
    if _game is None:
        _game = DEFAULT
    return _game
