"""Make a token-free installation from two independent backups."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from engine import launch
from engine.storage.bot_store import BotStore
from scripts.switch_commands import memberships
from scripts.switch_files import (
    ACTOR, FIRST, KEYS, SECOND, SETTINGS, STORE, backup, checked_inventory, checking, description, digest, first_login,
    identity, now, output, private, publish, read, require, save, suffixes, sync_dir, unlinked,
)
from scripts.switch_services import previous
from tools.packages import GAMES, validate_content


def encode(values):
    def quote(value):
        require(isinstance(value, str) and not any(c in value for c in "\n\r\0"))
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

    return "".join(f"{k}={quote(v)}\n" for k, v in values.items()).encode()


@checking("Draft settings and database paths")
def draft(root, rows, options):
    app, _, values = first_login(root)
    prefix = description(SECOND).env_prefix
    require(isinstance(options, dict) and options.keys() <= {prefix + s for s in suffixes(SECOND)},
            "Check non-credential options.")
    values.update(options)
    for key in KEYS:
        game = description(key)
        field = game.env_prefix + "DB_PATH"
        selected = Path(values.get(field) or root / game.db_default)
        require(selected.samefile(rows[key]["path"]), "Separate database differs from inventory.")
        values[field] = str(selected.absolute())
    return dict(values, BOT_APPLICATION_ID=app, BOT_LEGACY_GAME=FIRST, GAMES=",".join(KEYS))


@checking("Channel assignments")
def plan(rows, first, second, locations):
    require(not rows[FIRST]["links"].keys() & rows[SECOND]["links"].keys(),
            "Overlapping link: unlink one campaign on a separate service before preparing.")
    games = {g: sorted(k for k, group in zip(KEYS, (first, second)) if g in group) for g in first | second}
    activity = {}
    for key, row in rows.items():
        for channel, guild in row["locations"].items():
            require(locations.setdefault(channel, guild) == guild, "Inconsistent channel map.")
        for channel in row["channels"]:
            activity.setdefault(channel, set()).add(key)
    chosen = {}
    for channel, keys in activity.items():
        if len(keys) != 1:
            continue
        key, = keys
        guild = locations.get(channel)
        if key in games.get(guild, ()) and not any(channel in rows[k]["links"] for k in KEYS if k != key):
            chosen[channel] = (guild, key)
    return games, chosen, len(activity) - len(chosen)


async def seed(store, games, chosen, application, lineage):
    store.initialize()
    for guild, keys in games.items():
        async with store.writer() as db:
            with store.change(db, guild, ACTOR) as change:
                for key in keys:
                    change.enable(key)
        async with store.writer() as db:
            with store.change(db, guild, ACTOR) as change:
                for channel, (server, key) in chosen.items():
                    if server == guild:
                        change.choose(key, channel)
    require(store.record_legacy(application, FIRST, lineage) == (FIRST, lineage))


@checking("Launcher preflight")
def validate(root, work, rows, record, folder, *, installed=False):
    """Live paths only for preflight. Bootstrap, migration and projection run on copies."""
    from apps.universal.main import descriptions
    from engine import config
    from engine.discord.universal import UniversalBot
    from scripts.switch_rehearse import simulate, unlinked_input

    path = private(folder / SETTINGS)
    values = config.read_universal(path, test_token="offline")
    require(values.pop("DISCORD_TOKEN") == "offline" and values == draft(root, rows, record["options"]),
            "Draft or separate configuration changed.")
    app = values["BOT_APPLICATION_ID"]
    require(app == record["application"] and values["BOT_LEGACY_GAME"] == FIRST)
    config.configure_universal(values)
    bot = UniversalBot(store=root / STORE)
    require(bot.prepare(descriptions(values, path, GAMES), bot_settings=root / SETTINGS, inventory=GAMES) == KEYS,
            "Check game settings, content paths and file collisions.")
    inputs = {}
    for key, item in bot._prepared.items():
        require(Path(item.path).samefile(rows[key]["path"]), "Universal database identity differs.")
        require(all(unlinked_input(p, rows) for p in item.content), "Check required content files.")
        inputs[key] = [str(p) for p in item.content]
    require(bot.check_inputs(validate_content) and not bot.failed, "Content check failed.")
    # Never bootstrap the installed store or any served database.
    store = BotStore(private(folder / STORE))
    games, channels, defaults, legacy, uploads, _ = store.load(app)
    expected, chosen, left = plan(rows, *memberships(work), dict(record["locations"]))
    require(games == {g: set(keys) for g, keys in expected.items()} and not defaults and not uploads
            and channels == {c: key for c, (_, key) in chosen.items()}
            and legacy == (FIRST, rows[FIRST]["lineage"]), "Seed verification failed.")
    projections = simulate(work, root, rows, inputs, folder, full=False)
    require(projections.keys() == games.keys() and all(projections[g]["games"] == expected[g] for g in games),
            "Published game projection differs.")
    if installed:
        require(projections == record["sets"], "Command declarations changed.")
    print("servers", len(games), "chosen first", list(channels.values()).count(FIRST),
          "chosen second", list(channels.values()).count(SECOND), "unchosen", left)
    for guild in sorted(games):
        print("games", len(games[guild]), "creates at most", len(projections[guild]["payload"]))
    return projections, inputs


@checking("Preparation")
def prepare(root, work, names, revision, services, prior, options, locations):
    rows = checked_inventory(work)
    require(all(row["release"] == revision for row in rows.values()), "Inventory release changed.")
    files = {k: {s: r[s] for s in ("path", "identity")} for k, r in rows.items()}
    values = draft(root, rows, options)
    app = values["BOT_APPLICATION_ID"]
    with checking("Server membership"):
        first, second = memberships(work)
    if prior:
        old = previous(prior, root, revision, names)
        require(old["files"] == files and old["application"] == app and old["options"] == options
                and old["units"] == names and memberships(prior) == (first, second),
                "Final deployment, settings or membership differs from running preparation.")
        services.stopped(old)
        units = old["services"]
    else:
        with checking("Running deployment baseline"):
            units = services.capture(names, {k: r["path"] for k, r in rows.items()}, app)
            require(units == read(work / "deployment.json"), "Separate units changed since baseline.")
        print("Running services hold expected locks. Installation requires a stopped inventory.")
    require(isinstance(locations, dict) and all(launch.valid_id(c) and launch.valid_id(g)
                                               for c, g in locations.items()), "Invalid channel map.")
    games, chosen, _ = plan(rows, first, second, locations)
    record = dict(units=names, services=units, files=files, release=revision, time=now(), root=str(root),
                  application=app, lineage=rows[FIRST]["lineage"], options=options, locations=locations,
                  stopped=bool(prior), inventory=digest(work / "inventory.json"))
    with TemporaryDirectory(dir=work) as tmp:
        stage = Path(tmp) / "prepared"
        stage.mkdir(mode=0o700)
        output(stage / SETTINGS, encode(values))
        (stage / STORE.parent).mkdir(mode=0o700)
        with checking("Server and legacy seeding"):
            asyncio.run(seed(BotStore(stage / STORE), games, chosen, app, record["lineage"]))
        save(stage / "addresses.json", rows[SECOND]["posts"])
        record["sets"], record["inputs"] = validate(root, work, rows, record, stage)
        record["store"] = digest(stage / STORE)
        record["draft"] = digest(stage / SETTINGS)
        with (stage / STORE).open("rb+") as db:
            os.fsync(db.fileno())
        sync_dir(stage / STORE.parent)
        save(stage / "switch.json", record)
        with checking("Prepared directory publication"):
            publish(stage, work / "prepared")
    print("switch.json addresses.json bot.settings bot.sqlite3")


def completion(work):
    path = work / "prepared/switch.json"
    inputs = read(path)["inputs"]
    return {"record": digest(private(path)), "content": [digest(Path(p)) for paths in inputs.values() for p in paths]}


@checking("Installation completion mark")
def installed(root, work, record, *, unsigned=False):
    mark = read(work / "installed.json")
    require(mark["record"] == digest(private(work / "prepared/switch.json"))
            and mark["identity"] == identity(root / STORE), "Installation incomplete or store replaced.")
    private(root / SETTINGS)
    private(root / STORE)
    if unsigned:
        require(digest(root / SETTINGS) == record["draft"] and digest(root / STORE) == record["store"],
                "Unsigned installation differs from preparation.")
        print("complete installation 1")


@checking("Installation")
def install(root, work, record, services, *, resume=False):
    rows = checked_inventory(work)
    require(record["stopped"] and record["inventory"] == digest(work / "inventory.json"),
            "Use the final stopped inventory.")
    stage = work / "prepared"
    with checking("Final rehearsal and content"):
        mark = completion(work)
        require(read(work / "rehearsed.json") == mark, "Final rehearsal required.")
    require(record["store"] == digest(private(stage / STORE)) and record["draft"] == digest(private(stage / SETTINGS)),
            "Prepared pair changed.")
    services.stopped(record)
    with TemporaryDirectory(dir=work) as tmp:
        for key, row in rows.items():
            copy = Path(tmp) / (key + ".sqlite3")
            backup(Path(row["path"]), copy)
            require(digest(copy) == row["hash"], "Database changed after the final backup.")
    intent = work / "installing.json"
    require(not os.path.lexists(work / "installed.json"), "Installation already completed.")
    require(unlinked(root / STORE.parent) and not any(os.path.lexists(str(root / STORE) + suffix)
            for suffix in ("-wal", "-shm", "-journal")), "Existing companions or linked store directory.")
    present = {name for name in (STORE, SETTINGS) if os.path.lexists(root / name)}
    if resume:
        require(read(intent) == mark and (not present or STORE in present),
                "No matching incomplete installation.")
        for name in present:
            require(digest(private(root / name)) == digest(stage / name), "Partial installation differs.")
    else:
        require(not present and not os.path.lexists(intent), "Existing or partial installation. Check before resuming.")
    validate(root, work, rows, record, stage, installed=True)
    services.stopped(record)
    require(mark == completion(work), "Content changed during validation.")
    if not resume:
        save(intent, mark)
    (root / STORE.parent).mkdir(mode=0o700, exist_ok=True)
    for name in (STORE, SETTINGS):
        if name not in present:
            output(root / name, (stage / name).read_bytes())
        require(digest(private(root / name)) == digest(stage / name), "Installed pair differs.")
    save(work / "installed.json", dict(mark, identity=identity(root / STORE)))
    print("bot.settings bot.sqlite3 installed.json")
