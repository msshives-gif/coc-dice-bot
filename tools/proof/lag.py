"""Five offline overlaps per workload. Run from the checkout being measured."""
import asyncio
from contextlib import closing
from itertools import count
from pathlib import Path
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter as clock
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from engine import launch

launch.universal()
import discord
from engine.discord import announcer, report, resolver, sheet_list
from engine.storage import connection, history
from engine.table import results
from tests import test_launch_universal as wire
from tests.test_universal_merge import installation


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("Network unavailable")


async def overlap(bot, key, work):
    """Queue work immediately ahead of two arrivals in a different game."""
    loop = asyncio.get_running_loop()
    times = {}
    timer = None
    delays = []
    peer = "mosh" if key != "mosh" else "im"
    bot.server_games["81"] = {peer}
    start = clock()

    def tick(due):
        nonlocal timer
        now = clock()
        delays.append(max(0, now - due))
        timer = loop.call_later(.005, tick, now + .005)

    async def send(response, *args, **kwargs):
        it = response._parent
        assert launch.current().key == peer and kwargs["ephemeral"]
        times.setdefault(it.data["name"], clock() - start)
        response._response_type = discord.InteractionResponseType.channel_message
        return object()

    async def slow():
        with launch.using(bot.started[key]):
            began = clock()
            await work()
            return clock() - began

    tick(clock())
    try:
        with patch.object(discord.InteractionResponse, "send_message", send):
            job = asyncio.create_task(slow())
            for name in ("help", "rolls"):
                packet = wire._payload(None, 2, name=name)
                packet["id"] = str(int(packet["id"]) + (name == "rolls"))
                bot._connection.parse_interaction_create(packet)
            duration = await job
            await wire._drain()
            await asyncio.sleep(.01)
            return times["help"], times["rolls"], max(delays), duration
    finally:
        timer.cancel()


async def measure(bot, label, key, work):
    samples = [await overlap(bot, key, work) for _ in range(5)]
    print(label, *(f"{median(row)*1000:.2f}/{max(row)*1000:.2f}" for row in zip(*samples)), flush=True)


async def probe(bot, folder):
    await bot._async_setup_hook()
    with wire._responses(bot):
        pass  # Install a synthetic gateway user.
    with launch.using(bot.started["coc"]):
        from tests.test_sheet_pdf_layout import _standin, sp
        from cocbot.export import sheet_import
        blank = folder / "sheet.pdf"
        _standin(str(blank))
        raw = blank.read_bytes()
        values = sp.SheetValues("standard", flows=[("word " * 400, sp.STORY_FIELDS)])
    with launch.using(bot.started["im"]):
        from tests.im_patron_form import form, NAMES
        from imbot import patron_pdf
        patron = form()
    off = getattr(launch, "blocking", asyncio.to_thread)
    print("milliseconds median/max: help rolls wake work")
    await measure(bot, "sheet-fill", "coc", lambda: off(sp.fill, blank, values, None))
    await measure(bot, "sheet-import", "coc", lambda: off(sheet_import.fields_from_pdf, raw))
    await measure(bot, "patron-read", "im", lambda: off(patron_pdf.read, patron))
    fields = dict.fromkeys(NAMES, "Test")
    await measure(bot, "patron-fill", "im", lambda: off(patron_pdf.fill, patron, fields))

    from tests.mosh_sheet_form import blank as invented
    for kind in ("character", "ship"):
        with launch.using(bot.started["mosh"]):
            from moshbot import sheet_forms
            raw = invented(kind)
            values = await off(sheet_forms.read, kind, raw)
            fields = {k: True if isinstance(v, bool) else "Demo" for k, v in values.items()}
        await measure(bot, kind + "-read", "mosh", lambda: off(sheet_forms.read, kind, raw))
        await measure(bot, kind + "-fill", "mosh", lambda: off(sheet_forms.fill, kind, raw, fields))

    serial = count(100)
    async def ticket():
        with connection.get_conn() as db:
            reply = report.file(db, next(serial), 81, 82, "en-US", "Demo")
            assert reply.text

    async def write():
        with connection.get_conn() as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE characters SET revision=revision+1 WHERE character_id=1")

    with closing(sqlite3.connect(bot.database_paths["mosh"])) as db, db:
        for query, size in (
            ("characters(owner,name,variant) VALUES ('7','Demo',?)", 1000),
            ("tests(roller,subject,label,created_at,request,channel,rules_version,typed_name) VALUES ('8','a','b',?,?1,'82',1,'Test')", 10000),
            ("events(campaign_id,kind,actor,lines,created_at,request,authority,reason,reads) VALUES (1,'a','7','[]',?,?1,'user','','[]')", 10000),
        ):
            db.executemany("INSERT INTO " + query, ((bot.started["mosh"].default_variant if size == 1000 else n,)
                                                    for n in range(size)))

    async def lists():
        with connection.get_conn() as db:
            sheet_list._entries(db, SimpleNamespace(user="7", lang="en"))
            assert len(results.recent(db, "8", 82, per_channel=False)) == 10
            assert len(list(history.entries(db, 1))) == 10000

    async def links():
        from contextvars import Context
        assert Context().run(resolver.active_links, bot, None, "82", None) == {}

    async def project():
        bot.server_games["91"] = {"im", "mosh", "coc"}
        bot.publisher._project("91")

    await measure(bot, "report", "coc", ticket)
    with closing(sqlite3.connect(bot.database_paths["coc"])) as db:
        assert db.execute("SELECT count(*) FROM bug_report_shares").fetchone() == (5,)
    await measure(bot, "write", "mosh", write)
    await measure(bot, "lists", "mosh", lists)
    await measure(bot, "links", "coc", links)
    await measure(bot, "publication", "coc", project)
    for key in bot.started:
        await measure(bot, "ready-" + key, key, lambda: bot._game_ready(key))

    async def sweep():
        await announcer.sweep(bot.db_path, bot=bot)

    async def send(*args, **kwargs):
        pass

    path = bot.database_paths["coc"]
    with closing(sqlite3.connect(path)) as seed:
        with seed:
            seed.executemany("""INSERT INTO sheet_outbox
                (interaction_id,channel_id,actor_id,investigator_id,name,field,old_value,new_value,language,delivery)
                VALUES (?,'82','7',1,'Demo','hp',2,1,'en','pending')""", ((str(i),) for i in range(150)))
        async def pending():
            with seed:
                seed.execute("UPDATE sheet_outbox SET delivery='pending',created_at=2000000000")
            await sweep()
            assert not seed.execute("SELECT 1 FROM sheet_outbox WHERE delivery='pending'").fetchone()
        with patch.object(bot, "get_channel", return_value=SimpleNamespace(send=send)):
            await measure(bot, "sweep", "coc", pending)

        async def wait():
            try:
                with connection.get_conn() as db:
                    db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError("expected contention")

        async def read():
            try:
                with closing(connection.connect_read_only(Path(path))) as db:
                    db.execute("SELECT * FROM characters")
            except sqlite3.OperationalError as error:
                assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError("expected contention")

        seed.execute("BEGIN EXCLUSIVE")
        async def help_read():
            from engine.discord import help
            from engine.game import resolve
            try:
                help._situation(path, SimpleNamespace(user=SimpleNamespace(id=7)), resolve(launch.current().help)())
            except sqlite3.OperationalError as error:
                assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY

        async def busy_ticket():
            try:
                await ticket()
            except sqlite3.OperationalError as error:
                assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY

        await measure(bot, "locked-help", "coc", help_read)
        await measure(bot, "locked-report", "coc", busy_ticket)
        await measure(bot, "locked-read", "coc", read)
        await measure(bot, "locked-write", "coc", wait)


async def main():
    sys.addaudithook(offline)
    from engine.discord.universal import UniversalBot
    from tools.packages import FIRST

    durations = []
    originals = {name: (Path(FIRST.data) / name).read_bytes()
                 for name in FIRST.data_files if name.endswith(".json")}
    open_games = UniversalBot.open_games

    def prepared(client):
        for name, data in originals.items():
            target = folder / "coc" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return open_games(client)

    # Keep the bundled input paths bound at first import alive for every startup.
    with TemporaryDirectory() as tmp:
        for index in range(5):
            folder = Path(tmp) / str(index)
            folder.mkdir()
            with patch.object(UniversalBot, "open_games", prepared):
                start = clock()
                client = installation(folder)
                durations.append((clock() - start) * 1000)
            try:
                if index == 4:
                    print(f"startup {median(durations):.2f}/{max(durations):.2f}", flush=True)
                    await probe(client, folder)
            finally:
                await client.close()
            launch.reset_for_offline_proof()


if __name__ == "__main__":
    asyncio.run(main())
