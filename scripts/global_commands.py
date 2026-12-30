"""Count or clear old global commands for one universal installation."""
from contextlib import ExitStack
import logging
import math
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import launch
from scripts import run_test_bot as kit, switch_commands
from scripts.switch import Parser
from scripts.switch_files import SETTINGS, Stop, require

CHECK_PASSES = 4
LIST_PAUSE = 5
WAIT_BUDGET = 60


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


class RetryLater(Exception):
    def __init__(self, delay):
        minutes = max(1, (math.ceil(delay) + 59) // 60)
        self.when = f"in about {minutes} minute" + ("s" if minutes != 1 else "")


class ReadExhausted(RetryLater):
    """The GET cannot retry again, but another verification pass may be available."""


class ClearWaits:
    """One wait budget for verification, pacing and the final global read."""

    def __init__(self, sleep):
        self.sleep = sleep
        self.remaining = WAIT_BUDGET
        self.pause = LIST_PAUSE
        self.last_delay = 0
        self.list_gap = 0

    def wait(self, seconds, reason):
        if seconds > self.remaining:
            raise RetryLater(seconds)
        print(f"{reason}. Waiting {seconds} seconds.", flush=True)
        self.remaining -= seconds
        self.sleep(seconds)

    def pace(self, minimum=0):
        self.list_gap = max(self.pause, minimum)
        self.wait(self.list_gap, "Spacing server lists")

    def rate_limit(self, route, data, *, exhausted):
        delay = data.get("retry_after") if isinstance(data, dict) else None
        if type(delay) not in (int, float) or delay < 0 or (type(delay) is float and not math.isfinite(delay)):
            raise ValueError("Invalid retry delay")
        self.last_delay = delay
        if delay > self.remaining:
            raise RetryLater(delay)
        if route.startswith("/users/@me/guilds?"):
            # retry_after is the time still needed *after* the gap we already tried.
            self.pause = max(self.pause, self.list_gap + delay + 1)
            self.list_gap = 0
            delay += 1
        if exhausted:
            raise ReadExhausted(self.last_delay)
        self.wait(delay, "Rate limited")


def server_list(api, expected):
    try:
        servers = api.servers()
    except Stop:
        raise Stop("Server list unknown. Nothing cleared.") from None
    if expected is not None and servers != expected:
        changed = ', '.join(sorted(servers ^ expected))
        raise Stop(f"Server membership changed for {changed}. Nothing cleared.")
    require(servers, "No servers found. Nothing cleared.")
    return servers


def verify_commands(api, servers):
    from engine.discord.publication import command_names

    for server in sorted(servers):
        unknown = f"Server {server} command list unknown. Nothing cleared."
        try:
            commands = api.commands(server)
        except Stop:
            raise Stop(unknown) from None
        try:
            command_names(commands)
        except ValueError:
            raise Stop(unknown) from None
        keys = {(c["name"], c.get("type", 1)) for c in commands}
        require(len(keys) == len(commands) and all(
            c.get("guild_id", server) == server and c.get("application_id", api.application) == api.application
            for c in commands
        ), f"Server {server} command list inconsistent. Nothing cleared.")
        require(any(c["name"] == "bot" and c.get("type") == 1 for c in commands),
                f"Server {server} lacks the /bot slash command. Nothing cleared.")


def verify_servers(api, pacing):
    servers = None
    minimum = 0
    for attempt in range(1, CHECK_PASSES + 1):
        print(f"Checking servers (pass {attempt}/{CHECK_PASSES}).", flush=True)
        if attempt > 1:
            pacing.pace(minimum)
            minimum = 0
        waits = api.waits
        try:
            servers = server_list(api, servers)
            pacing.pace()
            verify_commands(api, servers)
            server_list(api, servers)
        except ReadExhausted:
            # The next pass's pause also covers the outstanding retry delay.
            minimum = pacing.last_delay
            continue
        # A retry can age earlier reads. Only an uninterrupted pass authorizes the PUT.
        if api.waits == waits:
            print("Verified servers", len(servers))
            return
    raise RetryLater(pacing.last_delay)


def clear(api, pacing):
    try:
        verify_servers(api, pacing)
    except RetryLater as limit:
        raise Stop(f"Server checks were rate limited. Nothing cleared. Try again {limit.when}.") from None
    except Stop:
        raise
    except (Exception, SystemExit):
        raise Stop("Server list unknown. Nothing cleared.") from None
    # A lost response can follow a successful write. Always read back, never retry the PUT.
    try:
        status, response = api.clear_globals_once()
        confirmed = status == 200 and response == []
    except Exception:
        confirmed = False
    if not confirmed:
        print("Clear request unconfirmed. Checking the global list.", file=sys.stderr)


def global_count(api):
    from engine.discord.publication import command_names

    try:
        return len(command_names(api.commands()))
    except RetryLater as limit:
        raise Stop(f"Global command count unknown. Run count {limit.when}.") from None
    except Exception:
        raise Stop("Global command count unknown. Run count again.") from None


def run(api, action):
    if action == "count":
        print("Global commands", global_count(api))
        return 0
    require(action == "clear")
    pacing = ClearWaits(api.sleep)
    api.on_rate_limit = pacing.rate_limit
    try:
        clear(api, pacing)
        count = global_count(api)
    finally:
        api.on_rate_limit = None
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
