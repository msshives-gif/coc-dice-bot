"""One disposable installation per switch rehearsal. Invoked only inside its private root."""
import asyncio
import base64
from contextlib import closing
import importlib
import json
import logging
from itertools import count
import os
from pathlib import Path
import signal
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE))

import engine
from engine import instance, launch
from engine.storage.generation import Generation, read_generation
from scripts.switch_files import FIRST, KEYS, SECOND, SETTINGS, STORE, output, read, require, save
from scripts.switch_prepare import encode
from scripts.switch_rehearse import CHECKS
from tools.proof import switch_writes
from tools.packages import GAMES
from tools.proof.instance_check import offline

ROOT = Path.cwd()
MENU = "screen:jhelp:s"


phase = "start"
sequence = count(1)


def check(name):
    global phase
    require(not evidence.bad)
    phase = name


def guard(event, args):
    offline(event, args)
    if event == "sqlite3.connect":
        name = str(args[0])
        if name.startswith("file:"):
            require(name.startswith(ROOT.as_uri() + "/") and ".." not in name)
        elif name != ":memory:":
            require(Path(name).resolve().is_relative_to(ROOT))
    if event == "open" and not isinstance(args[0], int) and args[0] != os.devnull:
        path = Path(args[0])
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC) or (
                path.name.startswith(".env") or path.suffix == ".settings"):
            require(path.resolve().is_relative_to(ROOT))
    if event in ("os.remove", "os.mkdir", "os.rmdir", "os.rename"):
        for name in args[:2 if event == "os.rename" else 1]:
            require(Path(name).resolve().is_relative_to(ROOT))


class Evidence(logging.Handler):
    def __init__(self):
        super().__init__()
        self.events = []
        self.bad = False
        self.expected = None
        self.expired_errors = 0

    def emit(self, record):
        line = str(record.msg)
        if (self.expected is not None and record.name == "engine.discord.recovery"
                and record.levelno == logging.ERROR and record.args == (self.expected,)
                and line == "Unstamped control on a newer message (interaction %s)"):
            self.expired_errors += 1
            self.expected = None
            return
        if "Ignoring legacy" in line:
            self.bad = "legacy mapping"
        elif record.levelno >= logging.ERROR:
            self.bad = phase
        if line.startswith("Database ready"):
            self.events.append("database")
            if record.args[-1] != 0:
                self.bad = "migration or generation"
        if line in ("Application identity verified.", "Database lock acquired.", "Application lock acquired."):
            self.events.append(line)


def database(key):
    item = GAMES[key]
    return ROOT / item.data / item.data_files[0]


def original():
    with closing(sqlite3.connect(database(FIRST))) as db:
        generation = read_generation(db)
        row = db.execute("""SELECT kind,question_id,channel_id,user_id,snapshot,message_id FROM question_records
                            WHERE status='open' ORDER BY channel_id IS NULL,kind='confirm' DESC,
                            question_id DESC LIMIT 1""").fetchone()
    return generation.stamp, row


def old_control(client, stamp, row):
    from engine.discord import decisions

    if row:
        name, key, channel, actor, snapshot, message = row
        actor = actor or "7"
        if name == "confirm":
            code = "x" + json.loads(snapshot)["button"][1:]
        else:
            ask = decisions.read(client.db_path, key)
            kind = decisions.kind_for(ask)
            if kind:
                choices = [c for c in kind.draw(ask, actor, "en").choices if not c.disabled and not c.form]
                require(choices)
                choice = max(choices, key=lambda c: c.withdraws)
                code = decisions.custom_id(key, choice.key)
            else:
                # Older screens kept the row key but not their random component suffix.
                code = f"question:{key}:" + "0" * 32
        return stamp + code, channel, actor, message
    return stamp + MENU, None, "7", None


async def packet(client, guild, channel, *, name=None, custom=None, actor="7", message=None,
                 options=(), foreign=False, capture=False):
    with patch.dict(os.environ):
        from tests.test_launch_universal import _payload, _drain
    import discord

    data = _payload(custom, 3 if custom else 2, name=name, options=options, guild=int(guild), channel=int(channel))
    data["id"] = str(int(data["id"]) + next(sequence))
    data["user"]["id"] = actor
    if foreign:
        from engine.discord.controls import active
        newer = discord.utils.snowflake_time(int(data["message"]["id"])) > active.started_at
        require(custom.startswith(GAMES[SECOND].marker))
        evidence.expected = int(data["id"]) if newer else None
    data["member"]["permissions"] = "16"
    if custom:
        if "screen:jhelp:m:" in custom:
            data["data"].update(component_type=3, values=[])
            data["message"]["components"][0]["components"] = [
                dict(type=3, custom_id=custom, options=[dict(label="Topic", value="topic")])]
        data["message"]["channel_id"] = str(channel)
        if message:
            data["message"]["id"] = message
        else:
            data["message"]["flags"] = 64
    calls = []

    async def send(sender, content=None, **kwargs):
        if isinstance(sender, discord.InteractionResponse):
            sender._response_type = discord.InteractionResponseType.channel_message
        view = kwargs.get("view")
        components = view.to_components() if view else []
        embed = kwargs.get("embed")
        body = content or getattr(embed, "title", None)
        if capture:
            body = (content or "", embed.to_dict() if embed else {})
        calls.append((launch.peek(), body, components, kwargs.get("ephemeral")))
        return SimpleNamespace(id=int(data["id"]), channel_id=channel,
                               flags=SimpleNamespace(ephemeral=bool(kwargs.get("ephemeral"))))

    async def defer(sender, **kwargs):
        sender._response_type = discord.InteractionResponseType.deferred_channel_message

    with patch.object(discord.InteractionResponse, "defer", defer), \
            patch.object(discord.InteractionResponse, "send_message", send), \
            patch.object(discord.InteractionResponse, "edit_message", send), \
            patch.object(discord.Webhook, "send", send), patch.object(discord.abc.Messageable, "send", send):
        client._connection.parse_interaction_create(data)
        await asyncio.sleep(0)
        await _drain()
    if foreign:
        require(evidence.expired_errors == int(newer) and evidence.expected is None)
    if capture:
        return calls
    require(len(calls) == 1 and calls[0][1])
    return calls[0]


async def inaccessible(client, *, returning):
    """Use a recorded roll address when available. Stand in only for the card drawing and Discord."""
    import discord
    from engine.discord import roll_posts, replies
    from tests.test_launch_universal import _payload

    with closing(sqlite3.connect(client.db_path)) as db, db:
        if returning:
            number, channel, message = read(ROOT / "sent.json")
        else:
            found = db.execute("""SELECT t.test_id,t.channel,p.message_id FROM tests t JOIN posts p
                ON p.about_kind='test' AND p.about_id=t.test_id AND p.destination=t.channel
                WHERE p.part=0 AND p.private=0 AND t.visibility='public' AND t.contest_id IS NULL
                AND p.message_id!='' LIMIT 1""").fetchone()
            if found:
                number, channel, message = found
            else:
                channel, message = "82", "83"
                number = add_post(db, channel, message)


    data = _payload(None, 2, channel=int(channel))
    it = discord.Interaction(data=data, state=client._connection)
    refused, answers = [], []

    async def edit(post, **kwargs):
        require(post.id == int(message))
        refused.append(True)
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Different author")

    async def private(interaction, text, **kwargs):
        answers.append(text)
        return object()

    with patch.object(discord.PartialMessage, "edit", edit), patch.object(replies, "private", private):
        posts = roll_posts.Posts(it, None)
        with patch.object(posts, "draw", return_value={"content": "update"}):
            await posts.redraw(number, saved=True)
    require(len(refused) == len(answers) == 1 and answers[0])


def add_post(db, channel, message):
    number = db.execute("""INSERT INTO tests(roller,subject,label,channel,created_at,request,typed_name,
                                                rules_version,permanent)
                           VALUES('8','numeric','example',?,1,?,'guest',1,1)""", (channel, message)).lastrowid
    db.execute("INSERT INTO posts VALUES('test',?,0,?,0,?,0,NULL)", (number, channel, message))
    return number


async def interactions(client, old):
    from engine.discord import controls
    from engine.text.i18n import render

    check("menu")
    guild = next(g for g, games in client.server_games.items() if set(KEYS) == games)
    with closing(sqlite3.connect(ROOT / STORE)) as db:
        choices = {k: db.execute("SELECT channel_id FROM channel_games WHERE guild_id=? AND game=? LIMIT 1",
                                 (guild, k)).fetchone() for k in KEYS}
    # Some installations have no single-game activity. Exercise a manager's choice in memory there.
    for key, channel in zip(KEYS, ("91", "92")):
        if not choices[key]:
            client.channel_games[channel] = key
            choices[key] = (channel,)
    check("old control")
    with launch.using(client.started[FIRST]):
        custom, channel, actor, message = old_control(client, *old)
        expired_texts = {render("control_expired", lang) for lang in ("en", "zh")}
    question = old[1] is not None
    channel = channel or choices[FIRST][0]
    answer = await packet(client, guild, channel, custom=custom, actor=actor, message=message)
    require(answer[0] == client.started[FIRST] and answer[1] not in expired_texts and (question or answer[2]))
    if custom[3:].startswith("x:"):
        with closing(sqlite3.connect(database(FIRST))) as db:
            require(db.execute("""SELECT 1 FROM question_records WHERE kind='confirm'
                                  AND json_extract(snapshot,'$.button')=? AND
                                  ((status='withdrawn' AND answer='cancel') OR
                                   (status='stale' AND answer='expired'))""", ("c" + custom[4:],)).fetchone())
    with launch.using(client.started[FIRST]):
        n = controls.active.number
        older = Generation("", n - 1 if n else 1295, controls.active.started_at).stamp
        expired = render("control_expired", "en")
    answer = await packet(client, guild, channel, custom=older + MENU)
    require(answer[1] == expired)
    check("game commands")
    new = {}
    for key in KEYS:
        for name in ("help", "rolls"):
            owner, _, components, private = await packet(client, guild, choices[key][0], name=name)
            require(owner == client.started[key] and private)
            if name == "help":
                require(components)
                new[key] = components[0]["components"][0]["custom_id"]
                require(new[key].startswith("!" if key == FIRST else GAMES[key].marker))
    check("menu")
    unused = next(str(n) for n in range(93, 10000) if str(n) not in client.channel_games)
    owner, _, components, private = await packet(client, guild, unused, name="rolls")
    require(owner is None and private and len(components[0]["components"][0]["options"]) == len(KEYS))
    check("refused edit")
    with launch.using(client.started[SECOND]):
        await inaccessible(client, returning=False)
    await switch_writes.write(client, database, guild, packet, check)
    save(ROOT / "checks.json", dict(old=custom, guild=guild, channel=channel, actor=actor,
                                     new=new, question=question, message=message, pending=len(read(ROOT / "pending.json"))))


async def universal(client, mode, uploads, old):
    from engine.discord import command_sets, publication

    require(tuple(client.started) == KEYS and client.markers["!"] == FIRST and not client.failed)
    check("publish")
    sets = {}
    for guild, keys in client.server_games.items():
        payload, owners, included = command_sets.guild_set(client, keys)
        require(set(included) == keys and len(payload) < 100 and len(owners) <= 200)
        require(all(command_sets.command_size(root) <= command_sets.MAX_CHARACTERS for root in payload))
        sets[guild] = dict(payload=payload, owners=owners, games=sorted(keys), creates=len(owners))
    if mode == "restart":
        require(read(ROOT / "sets.json") == sets)
    else:
        save(ROOT / "sets.json", sets)
    if mode == "projection":
        return
    for guild in sets:
        client._connection._guilds[int(guild)] = SimpleNamespace(id=int(guild))
    check("delivery")
    for _ in range(2):
        await client.on_ready()
        await asyncio.gather(*client.ready_tasks.values())
        delivery.check()
    check("publish")
    await client.publisher.stop()
    if mode == "restart":
        check("restart")
        switch_writes.verify(database, KEYS, check)
        require(not uploads)
        return
    for guild in sets:
        if guild in client.publisher.queue:
            await client.publisher._turn(guild)
        row = client.published[guild]
        require(row.digest == publication.digest(uploads[guild]) and row.created == sets[guild]["creates"]
                and uploads[guild] == sets[guild]["payload"])
    require(uploads.keys() == sets.keys())
    client._connection._guilds.clear()
    await interactions(client, old)


async def separate(client, mode, uploads):
    from engine.text.i18n import render

    check("separate global upload")
    require(uploads.get("global"))
    check("delivery")
    await client.on_ready()
    delivery.check()
    check("way back")
    switch_writes.verify(database, [mode], check, returning=True)
    evidence = read(ROOT / "checks.json")
    if mode == FIRST:
        for custom in [evidence["old"], *evidence["new"].values()]:
            options = {k: evidence[k] for k in ("actor", "message")} if custom == evidence["old"] else {}
            game, text, view, _ = await packet(client, evidence["guild"], evidence["channel"], custom=custom,
                                               foreign=custom.startswith(GAMES[SECOND].marker), **options)
            if custom.startswith("!"):
                require(game.key == FIRST and text not in {render("control_expired", lang) for lang in ("en", "zh")})
                if custom == evidence["new"][FIRST]:
                    require(view)
            else:
                require(text == render("control_expired", "en"))
    else:
        await switch_writes.returned(client, evidence["guild"], packet, check)
        check("refused edit")
        await inaccessible(client, returning=True)


def run(mode):
    global evidence, delivery
    import discord
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / SETTINGS, interpolate=False)
    app = values["BOT_APPLICATION_ID"] if mode != SECOND else "938"
    token = base64.urlsafe_b64encode(app.encode()).decode().rstrip("=") + ".offline.example"
    uploads = {}
    connected = []

    async def login(http, credential):
        require(credential == token)
        return dict(id=app, username="fixture", discriminator="0", avatar=None)

    async def application(client):
        return SimpleNamespace(id=int(app), interactions_endpoint_url=None, flags=discord.ApplicationFlags())

    async def upload(http, application_id, guild_id, payload):
        if mode in KEYS:
            raise AssertionError("Unexpected separate guild overwrite.")
        else:
            require(str(guild_id) not in uploads and str(application_id) == app)
            uploads[str(guild_id)] = payload
        return []

    async def global_upload(http, application_id, payload):
        require(mode in KEYS and "global" not in uploads and str(application_id) == app)
        uploads["global"] = payload
        return []

    async def refuse(*args, **kwargs):
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Offline")

    async def connect(client, **kwargs):
        connected.append(client)
        if mode in KEYS:
            await separate(client, mode, uploads)
        else:
            await universal(client, mode, uploads, old)
            if mode != "projection":
                check("clean stop")
                asyncio.get_running_loop().call_soon(signal.raise_signal, signal.SIGINT)
                await asyncio.Event().wait()

    engine.__path__.insert(0, str(ROOT / "engine"))
    evidence = Evidence()
    logging.basicConfig(handlers=[evidence], level=logging.INFO, force=True)
    if mode in KEYS:
        item = GAMES[mode]
        options = {k: v for k, v in values.items() if k.startswith(mode.upper() + "_")}
        if mode == FIRST:
            os.environ["COC_ENV_FILE"] = str(ROOT / item.settings)
            if "COC_DISCORD_GUILD_ID" in options:
                options["DISCORD_GUILD_ID"] = options.pop("COC_DISCORD_GUILD_ID")
        options[mode.upper() + "_APPLICATION_ID"] = app
        output(ROOT / item.settings, encode(dict(options, DISCORD_TOKEN=token)))
        main = importlib.import_module(item.launcher).main
    else:
        launch.universal()
        from apps.universal.main import main
        old = original()
        if mode != "restart":
            with (ROOT / SETTINGS).open("ab") as stream:
                stream.write(encode(dict(DISCORD_TOKEN=token)))
    from engine import config
    from engine.storage import migrate
    require(config.repo_root() == ROOT)
    migrate.repo_root = lambda: SOURCE
    channel = old[1][2] if mode == "universal" and old[1] else None
    check("delivery")
    delivery = switch_writes.Delivery(database, mode, channel)
    check("start")

    async def fetch(client, number):
        return await delivery.fetch(number)

    http = discord.http.HTTPClient
    with patch.object(discord.Client, "get_channel", return_value=None), \
            patch.object(discord.Client, "fetch_channel", fetch), \
            patch.object(http, "static_login", login), patch.object(http, "request", refuse), \
            patch.object(http, "get_global_commands", return_value=[]), \
            patch.object(http, "bulk_upsert_global_commands", global_upload), \
            patch.object(http, "bulk_upsert_guild_commands", upload), \
            patch.object(discord.Client, "application_info", application), patch.object(discord.Client, "connect", connect):
        require(main() in (0, None))
    require(len(connected) == 1 and connected[0].is_closed() and not evidence.bad)
    require(evidence.events.count("Application lock acquired.") == 1)
    if mode not in KEYS:
        require("Application identity verified." in evidence.events and "global" not in uploads)
    keys = [mode] if mode in KEYS else KEYS
    require(evidence.events.count("database") == evidence.events.count("Database lock acquired.") == len(keys))
    if mode != "projection":
        check("delivery")
        delivery.check()
    check("migration or generation")
    before = read(ROOT / "before.json")
    for key in keys:
        with closing(sqlite3.connect(database(key))) as db:
            g = read_generation(db)
            require(before[key] == [g.number, g.lineage])
    check("clean stop")
    for path in [instance.application_lock(app), *(instance.database_lock(database(k)) for k in keys)]:
        require(path.read_text().endswith("clean\n"))


if __name__ == "__main__":
    sys.addaudithook(guard)
    require(Path(os.environ["BOT_LOCK_DIR"]) == ROOT / "locks" and (ROOT / "before.json").is_file())
    evidence = Evidence()
    try:
        run(sys.argv[1])
    except (Exception, SystemExit):
        raise SystemExit(30 + CHECKS.index(evidence.bad or phase)) from None
