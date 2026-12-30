"""Count or clear old global commands for one universal installation."""
from contextlib import ExitStack
import logging
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import launch
from scripts import run_test_bot as kit, switch_commands
from scripts.switch import Parser
from scripts.switch_files import SETTINGS, Stop, require


def installation(name, read_universal):
    require("DISCORD_TOKEN" not in os.environ, "Remove DISCORD_TOKEN from the environment.")
    try:
        if name == "test":
            expected = os.environ[kit.TEST_ID]
            with ExitStack() as locks:
                token = kit.shared_token(kit.test_file(), locks, expected)
                values = read_universal(kit.ROOT / "bot.test.settings", test_token=token)
            require(values["BOT_APPLICATION_ID"] == expected)
        else:
            values = read_universal(kit.ROOT / SETTINGS)
        token = values["DISCORD_TOKEN"]
        require(kit.safe_token(token))
        return switch_commands.Registration(token, values["BOT_APPLICATION_ID"], switch_commands.request)
    except (Exception, SystemExit):
        message = "Check the installation's token and application ID."
        if name == "test":
            message += " Stop the test bot first and set BOT_TEST_BOT_ID."
        raise Stop(message) from None


def verify_servers(api):
    from engine.discord.publication import command_names

    servers = api.servers()
    require(servers, "No servers found. Nothing cleared.")
    for server in sorted(servers):
        try:
            commands = api.commands(server)
            command_names(commands)
        except Exception:
            raise Stop(f"Server {server} command list unknown. Nothing cleared.") from None
        require(any(c["name"] == "bot" and c.get("type") == 1 for c in commands),
                f"Server {server} lacks the /bot slash command. Nothing cleared.")
    changed = api.servers() ^ servers
    if changed:
        raise Stop(f"Server membership changed for {', '.join(sorted(changed))}. Nothing cleared.")
    require(not api.waits, "Server checks were rate limited. Nothing cleared. Try again later.")
    print("Verified servers", len(servers))


def run(api, action):
    from engine.discord.publication import command_names

    if action == "clear":
        verify_servers(api)
        # A lost response can follow a successful write. Always read back, never retry the PUT.
        try:
            status, response = api.clear_globals_once()
            confirmed = status == 200 and response == []
        except Exception:
            confirmed = False
        if not confirmed:
            print("Clear request unconfirmed. Checking the global list.", file=sys.stderr)
    try:
        count = len(command_names(api.commands()))
    except Exception:
        raise Stop("Global command count unknown. Run count again.") from None
    if action == "count":
        print("Global commands", count)
        return 0
    print(f"{count} left")
    return int(count != 0)


def main(argv=None, *, read_settings=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("count", "clear"),
                        help="clear removes all global commands after checking each server for /bot")
    parser.add_argument("--installation", choices=("test", "live"), required=True, action="append")
    args = parser.parse_args(argv)
    if len(args.installation) != 1:
        parser.error("Choose one installation.")
    try:
        launch.universal()
        from engine import config

        return run(installation(args.installation[0], read_settings or config.read_universal), args.action)
    except Stop as error:
        print(error, file=sys.stderr)
    except (Exception, SystemExit):
        print("Could not verify the installation or server list. Result unknown.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    raise SystemExit(main())
