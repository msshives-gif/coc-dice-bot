"""python -m apps.universal.main checks the installation without opening databases."""
import asyncio
from functools import partial
import logging

from engine import launch


def descriptions(values, path, inventory):
    # Validate the whole list before even importing the first description.
    from engine.game import resolve

    keys = [key.strip() for key in values.get("GAMES", "").split(",")]
    if len(set(keys)) != len(keys) or any(key not in inventory for key in keys):
        raise SystemExit(f"Set GAMES in {path} to one or more known game keys without duplicates.")
    return {key: partial(resolve, inventory[key].description + ":GAME") for key in keys}


def main() -> int:
    launch.universal()
    # Select the mode before importing anything that binds settings, texts or loggers.
    from tools.packages import GAMES
    from engine import config
    from engine.discord.universal import UniversalBot

    handler = logging.StreamHandler()
    handler.addFilter(launch.GameKey())
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(game)s %(name)s: %(message)s")
    root = config.repo_root()
    path = root / "bot.settings"
    values = config.read_universal(path)
    enabled = descriptions(values, path, GAMES)
    config.configure_universal(values)

    async def check():
        bot = UniversalBot()
        passed = bot.prepare(enabled, bot_settings=path, inventory=GAMES)
        print("Passed:", ", ".join(passed) or "none")
        print("Failed:", ", ".join(bot.failed) or "none")
        return 0 if passed else 1

    return asyncio.run(check())


if __name__ == "__main__":
    raise SystemExit(main())
