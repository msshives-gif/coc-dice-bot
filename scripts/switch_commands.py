"""First-application membership and command registration. No gateway connection."""
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
import json
import math
from tempfile import TemporaryDirectory
import time

from engine import launch
from engine.storage.bot_store import BotStore
from scripts.switch_files import (
    FIRST, SECOND, SETTINGS, STORE, Stop, backup, digest as file_digest, first_login, operator_file, private, read,
    require, save,
)


def request(token, method, route):
    # No redirects, proxy environment or exception bodies in diagnostics.
    headers = {"Authorization": "Bot " + token, "Content-Type": "application/json",
               "User-Agent": "DiscordBot (https://github.com/Asurazpr/coc-dice-bot, 1)"}
    with closing(HTTPSConnection("discord.com", timeout=30)) as conn:
        conn.request(method, "/api/v10" + route, b"[]" if method == "PUT" else None, headers)
        response = conn.getresponse()
        body = response.read()
        return response.status, json.loads(body) if response.status in (200, 429) else None


class Registration:
    def __init__(self, token, application, transport=request, sleep=time.sleep):
        require(launch.valid_id(application) and launch.token_bot_id(token) == application)
        self.application = application
        self.token = token
        self.transport = transport
        self.sleep = sleep
        self.waits = 0
        self.before_clear = None
        self.on_rate_limit = None

    def get(self, route, *, clear=False):
        for attempt in range(4):
            if clear and self.before_clear:
                self.before_clear()
            status, data = self.transport(self.token, "PUT" if clear else "GET", route)
            if status == 200 and isinstance(data, list):
                return data
            require(status != 403, "Permission refused.")
            require(status == 429, "Registration request failed.")
            if self.on_rate_limit:
                self.on_rate_limit(route, data, exhausted=attempt == 3)
            else:
                delay = float(data["retry_after"])
                require(math.isfinite(delay) and delay >= 0 and attempt < 3, "Rate limit. Try again later.")
                self.sleep(delay)
            self.waits += 1

    def servers(self):
        after = 0
        servers = set()
        while True:
            page = self.get(f"/users/@me/guilds?limit=200&after={after}")
            keys = {item["id"] for item in page}
            require(len(keys) == len(page) and all(launch.valid_id(k) and int(k) > after for k in keys))
            servers.update(keys)
            if len(page) < 200:
                return servers
            after = max(map(int, keys))

    def commands(self, guild=None, *, clear=False):
        route = "/applications/" + self.application
        if guild:
            require(launch.valid_id(guild))
            route += "/guilds/" + guild
        route += "/commands"
        if clear:
            self.get(route, clear=True)
        return self.get(route + "?with_localizations=true")

    def clear_globals_once(self):
        """The standalone host check authorizes one attempt, even on a rate limit."""
        return self.transport(self.token, "PUT", f"/applications/{self.application}/commands")


def listed(path):
    lines = operator_file(path).read_text(encoding="utf8").splitlines()
    require(lines and all(map(launch.valid_id, lines)) and len(set(lines)) == len(lines),
            "Check the private server list.")
    return set(lines)


def memberships(work):
    groups = [set(read(work / name)) for name in ("servers.json", "other.json")]
    require(all(group and all(map(launch.valid_id, group)) for group in groups))
    return tuple(groups)


def servers(work, root, source, second_count, transport=request):
    inventory = read(work / "inventory.json")
    second = set(inventory[SECOND]["servers"])
    require(second and len(second) == second_count and all(map(launch.valid_id, second)),
            "Second server count differs from database evidence. Hold the switch.")
    if source:
        first = listed(source)
    else:
        application, token, _ = first_login(root)
        first = Registration(token, application, transport).servers()
    require(first, "First application has no servers.")
    save(work / "servers.json", sorted(first))
    save(work / "other.json", sorted(second))
    print("servers.json", len(first), "other.json", len(second), "both", len(first & second),
          "second only", len(second - first), "unlisted first", len(set(inventory[FIRST]["servers"]) - first),
          "unlisted second", len(set(inventory[SECOND]["servers"]) - second))


def structure(item, *, root=True):
    """Preserve unknown constraints. Only generated root metadata and equivalent defaults disappear."""
    obj = dict(item)
    if root:
        for key in ("id", "application_id", "guild_id", "version"):
            obj.pop(key, None)
        obj.setdefault("type", 1)
        defaults = dict(nsfw=False, dm_permission=True, default_permission=True)
        for key in ("integration_types", "contexts"):
            if obj.get(key) in (None, [0]):
                obj.pop(key, None)
        if obj.get("default_member_permissions") is None:
            obj.pop("default_member_permissions", None)
        else:
            obj["default_member_permissions"] = str(obj["default_member_permissions"])
    else:
        defaults = dict(required=False, autocomplete=False)
    for key, val in defaults.items():
        if obj.get(key) is val:
            obj.pop(key)
    for key in ("options", "choices", "channel_types", "name_localizations", "description_localizations"):
        if not obj.get(key):
            obj.pop(key, None)
    for key in ("options", "choices"):
        if key in obj:
            obj[key] = [structure(x, root=False) for x in obj[key]]
    if "channel_types" in obj:
        obj["channel_types"] = sorted(obj["channel_types"])
    return obj


def declarations(items):
    return sorted((structure(item) for item in items), key=lambda x: (x["type"], x["name"]))


def receipts(work, root, api, record):
    from engine.discord.publication import digest

    with TemporaryDirectory(dir=work) as tmp:
        path = work / tmp / "store.sqlite3"
        backup(root / STORE, path)
        servers, _, _, legacy, uploads, _ = BotStore(path).load(api.application)
        snapshot = file_digest(path)
    sets = record["sets"]
    require(sets and servers.keys() == sets.keys(), "Server configuration changed.")
    require(legacy == (FIRST, record["lineage"]), "Legacy mapping differs.")
    for guild, expected in sets.items():
        row = uploads.get(guild)
        require(sorted(servers[guild]) == expected["games"] and row and row.published_at
                and row.digest == digest(expected["payload"]) and row.owners == expected["owners"],
                "A server publication is missing or stale.")
    return snapshot


def coverage(api, sets, check):
    # A wait during the last GET can age the earlier reads. Repeat the entire pass.
    for _ in range(4):
        waits = api.waits
        require(api.servers() == sets.keys(), "Server membership changed.")
        for guild, expected in sets.items():
            require(declarations(api.commands(guild)) == declarations(expected["payload"]),
                    "A fetched command set differs.")
        check()
        if api.waits == waits:
            return
    raise Stop("Registration reads rate limited. Retry later.")


def checked_invocation(work, services, record, *, register=False):
    invocation = services.serving(record)
    pid, identifier = invocation[0]
    path = work / ("active-" + identifier + ".json")
    stamp = dict(pid=pid, record=file_digest(work / "prepared/switch.json"))
    if register and not path.exists():
        save(path, stamp)
    require(path.exists() and read(path) == stamp, "Universal invocation changed. Repeat active checks.")
    return invocation


def commands(work, root, action, record, confirmed, services, transport=request):
    from engine import config

    settings = config.read_universal(private(root / SETTINGS))
    require(settings["BOT_APPLICATION_ID"] == record["application"])
    api = Registration(settings["DISCORD_TOKEN"], record["application"], transport)
    if action == "clear-globals":
        invocation = checked_invocation(work, services, record)
        original = receipts(work, root, api, record)

        def stable():
            require(receipts(work, root, api, record) == original, "Publication changed during verification.")
            require(services.serving(record) == invocation, "Universal invocation changed.")

        coverage(api, record["sets"], stable)
        api.before_clear = lambda: coverage(api, record["sets"], stable)
        remaining = api.commands(clear=True)
        print("verified servers", len(record["sets"]))
        print("globals left", len(remaining))
        require(not remaining, "Global clear incomplete.")
        return

    roots = api.commands()
    print("globals", len(roots))
    clear = action == "clear-guilds"
    if clear:
        require(confirmed and roots, "Verify separate global uploads first.")
        invocation = services.serving(record, separate=True)

        def verify_separate():
            require(declarations(api.commands()) == declarations(roots), "First globals changed.")
            require(services.serving(record, separate=True) == invocation, "Separate invocation changed.")

        api.before_clear = verify_separate
    failed = 0
    for guild in sorted(record["sets"]):
        try:
            commands = api.commands(guild, clear=clear)
            print("guild commands", len(commands))
            failed += int(clear and bool(commands))
        except (Stop, HTTPException, OSError, ValueError, KeyError):
            failed += 1
    print("servers left", failed)
    require(not failed, "Check registrations and retry.")
