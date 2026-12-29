"""python -m apps.im_bot.main"""
import logging

from engine.launch import choose
from imbot.game import GAME

choose(GAME)

from engine.config import settings
from imbot.content import content_path, read_file
from engine.discord.bot import main as run_bot


def main():
    # Check the file before login. Bootstrap also checks the saved sheet keys.
    read_file(content_path(settings), log=logging.getLogger(__name__))
    run_bot()


if __name__ == "__main__":
    main()
