"""python -m apps.universal.main starts one installation."""
from contextlib import nullcontext
from functools import partial
import logging
import sys

from engine import instance, launch

log = logging.getLogger(__name__)


def descriptions(values, path, inventory):
    # Validate the whole list before even importing the first description.
    from engine.game import resolve

    keys = [key.strip() for key in values.get("GAMES", "").split(",")]
    if len(set(keys)) != len(keys) or any(key not in inventory for key in keys):
        raise SystemExit(f"Set GAMES in {path} to one or more known game keys without duplicates.")
    return {key: partial(resolve, inventory[key].description + ":GAME") for key in keys}


def _logging(values):
    handler = logging.StreamHandler()
    handler.addFilter(launch.GameKey())

    def clean(record):
        # Third-party traces and exception arguments can include request URLs.
        error = record.exc_info and record.exc_info[1]
        text = launch.safe_trace(error) if error else record.getMessage()
        record.exc_info = record.exc_text = record.stack_info = None
        for name, value in values.items():
            if value and (name in ("DISCORD_TOKEN", "BOT_APPLICATION_ID")
                          or name.endswith(("_FILE", "_PATH", "_DIR", "_URL"))):
                text = text.replace(value, "[redacted]")
        record.msg, record.args = text, ()
        return True

    handler.addFilter(clean)
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(game)s %(name)s: %(message)s")


def autocomplete_limit(values, *, test):
    limit = 20
    if values.get("BOT_AUTOCOMPLETE_TYPES") != "1":
        return 0
    if not test:
        log.warning("Autocomplete types are only available on the test application.")
        return 0
    log.info("Autocomplete types enabled for the first %d packets.", limit)
    return limit


def run(values, path, store, *, test=None):
    # Mode is selected by the caller before importing anything that binds a game.
    from tools.packages import GAMES, validate_content
    from engine import config
    from engine.discord.universal import UniversalBot
    from discord import LoginFailure

    _logging(values)
    enabled = descriptions(values, path, GAMES)
    config.configure_universal(values)
    if test:
        enabled = test.descriptions(enabled)
        # The test kit took the application lock before logging was configured.
        log.info("Application lock acquired.")
    with nullcontext() if test else instance.hold(values["BOT_APPLICATION_ID"], "apps.universal.main", path.parent):
        bot = UniversalBot(store=store)
        bot.autocomplete_left = autocomplete_limit(values, test=test)
        bot.prepare(enabled, bot_settings=path, inventory=GAMES)
        if test:
            bot.before_databases = test.check(bot, path)
        if not bot.check_inputs(validate_content):
            log.error("No game passed startup checks. Stopping before login.")
            return 1
        try:
            paths = [item.path for item in bot._prepared.values()]
            with instance.databases(paths, "apps.universal.main", path.parent):
                bot.run(values["DISCORD_TOKEN"], log_handler=None)
        except LoginFailure:
            log.error("Login refused. Check the application settings.")
            return instance.CONFIGURATION
    return 0


def main(*, test=None) -> int:
    launch.universal()
    from engine import config

    try:
        if test:
            return test.start(run)
        root = config.repo_root()
        path = root / "bot.settings"
        return run(config.read_universal(path), path, root / "bot-data/bot.sqlite3")
    except instance.LockFailure as error:
        print(error, file=sys.stderr)
        return error.code
    except (SystemExit, config.ConfigurationError) as error:
        if isinstance(error, SystemExit) and isinstance(error.code, int):
            return error.code or 1
        print(config.startup_message(str(error)), file=sys.stderr)
        return instance.CONFIGURATION
    except Exception as error:
        print("Start failed." + launch.safe_trace(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
