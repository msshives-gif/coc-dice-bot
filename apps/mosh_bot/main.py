"""python -m apps.mosh_bot.main"""
import logging

from engine.launch import choose
from moshbot.game import GAME

choose(GAME)

from engine.config import settings
from engine.discord.bot import main as run_bot
from moshbot.content import content_path, read_file


def main():
    read_file(content_path(settings), log=logging.getLogger(__name__))
    run_bot()


if __name__ == "__main__":
    main()
