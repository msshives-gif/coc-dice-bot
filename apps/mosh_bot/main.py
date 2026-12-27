"""python -m apps.mosh_bot.main"""
from engine.launch import choose
from moshbot.game import GAME

choose(GAME)

from engine.config import settings
from engine.discord.bot import main as run_bot
from moshbot.content import content_path, read_file


def main():
    read_file(content_path(settings))
    run_bot()


if __name__ == "__main__":
    main()
