"""python -m apps.discord_bot.main"""
from engine.launch import choose
from cocbot.coc import GAME

choose(GAME)

from engine.discord.bot import main  # noqa: E402

if __name__ == "__main__":
    main()
