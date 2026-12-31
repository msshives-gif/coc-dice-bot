"""One offline installation per worker. Imported only after choosing the launch mode."""
import asyncio
from contextlib import closing, contextmanager, ExitStack
from contextvars import Context
from copy import deepcopy
from dataclasses import replace
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace
from unittest.mock import patch

import discord
import compare
import driver
import games
import offline_game
import play
import tape
import wire
from apps.universal.main import descriptions
from engine import config, launch
from engine.bootstrap import bootstrap
from engine.discord import bot, post_views, routing, tasks, universal
from engine.storage import connection, generation
from engine.storage.bot_store import BotStore

GUILD = "900000000000000001"


Base = universal.UniversalBot if launch._universal else bot.GameBot


class Tree(Base.tree_class):
    def _from_interaction(self, interaction):
        wire.attach(interaction)
        return super()._from_interaction(interaction)


class Client(Base):
    tree_class = Tree

    def dispatch(self, name, /, *args, **kw):
        if name == "interaction" and args[0].type.value in (3, 5):
            wire.attach(args[0])
        return super().dispatch(name, *args, **kw)

    async def fetch_user(self, *args):
        raise OSError("offline")


def key():
    game = launch.peek()
    return game.key if game else None


def outside(coroutine):
    return Context().run(asyncio.create_task, coroutine)


def write(stream, obj):
    print(json.dumps(obj, separators=(",", ":")), file=stream)


def snapshot(paths, except_key=None):
    return {(k, p.name): hashlib.sha256(p.read_bytes()).digest()
            for k, path in paths.items() if k != except_key
            for p in (path, *path.parent.glob(path.name + "-*"))}


class Playback:
    """Check balances on actual outputs, even when a reply already differs from the tape."""
    def __init__(self, host, g, compare):
        self.host, self.g, self.compare = host, g, compare
        self.option_labels = compare.option_labels

    def check(self, expected, actual, context=None):
        # Compare the complete projected result across workers without writing
        # table contents to disk. Keep the tape comparison for diagnosis only.
        data = offline_game.portable(compare.encode(actual)).encode("utf8")
        self.host.outcome.append(hashlib.sha256(data).hexdigest())
        if "facts" in actual and "step" in actual:
            try:
                self.g.audit.check(actual)
            except (KeyError, ValueError):
                print("balance failure", self.g.game.NAME, self.g.scenario, expected["step"])
                self.host.errors.append("balances")
        self.compare.check(expected, actual, context)


class Host(wire.Inputs):
    stepping = client = None
    round_label = "before round 1"
    number = switches = starts = restore_count = 0
    startup_time = restore_time = dispatch_time = 0.
    seeded = starting = readying = False

    def __init__(self, args, stack, folder):
        self.args, self.folder = args, folder
        self.single = args.separate
        self.games = {k: games.load(k) for k in ((self.single,) if self.single else games.NAMES)}
        self.paths = {k: folder / (games.GAMES[k].data if k == games.LEGACY else k) / "proof.db"
                      for k in self.games}
        self.store = folder / "store.db"
        self.files = {}
        self.installation = folder / "installation"
        self.watch = args.watch
        self.retired, self.errors = [], self.watch.errors
        self.pending = self.watch.pending
        self.own_writes = {}
        self.ready_count = self.steps = self.deliveries = 0
        self.active, self.images, self.fixtures, self.worlds = {}, {}, {}, {}
        self.checks, self.headers, self.seeds = {}, {}, {}
        self.requests = stack.enter_context(gzip.open(args.out / f"requests-{args.shard}.jsonl.gz",
                                                      "wt", compresslevel=2))
        self.results = stack.enter_context(gzip.open(args.out / f"results-{args.shard}.jsonl.gz", "wt"))
        for name in tuple(os.environ):
            if name.startswith(tuple(k.upper() + "_" for k in self.games) + ("DISCORD_",)):
                del os.environ[name]
        fields = ["DISCORD_TOKEN=offline", f"BOT_APPLICATION_ID={wire.APPLICATION}", "GAMES=" + ",".join(self.games)]
        for k, path in self.paths.items():
            fields.append(f"{k.upper()}_DISCORD_GIVE=1")
            data = path.parent
            (data / "sheets").mkdir(parents=True)
            fields.extend([f"{k.upper()}_DB_PATH={path}", f"{k.upper()}_SHEETS_DIR={data / 'sheets'}"])
            if k == games.LEGACY:
                package = games.GAMES[k]
                for rel in package.data_files:
                    if rel.endswith(".json"):
                        (data / rel).parent.mkdir(exist_ok=True)
                        shutil.copyfile(args.tree / package.data / rel, data / rel)
        if self.single:
            self.descriptions = {self.single: launch.current()}
        else:
            self.installation.write_text("\n".join(fields) + "\n", encoding="utf8")
            self.values = config.read_universal(self.installation)
            loads = descriptions(self.values, self.installation, games.GAMES)
            config.configure_universal(self.values)
            self.descriptions = {k: replace(f(), data_dir=str(self.paths[k].parent)) for k, f in loads.items()}
            self.enabled = {k: lambda game=v: game for k, v in self.descriptions.items()}
        for k, game in self.descriptions.items():
            settings = config.settings_for(game)
            for location in (settings.DATA_DIR, settings.DB_PATH, settings.SHEETS_DIR):
                if not location.resolve().is_relative_to(self.paths[k].parent) or any(
                        location.resolve().is_relative_to((args.tree / pack.data).resolve())
                        for pack in games.GAMES.values()):
                    raise RuntimeError("unsafe proof folder")
        for k, path in {**self.paths, "store": self.store}.items():
            self.files[str(path)] = self.files[path.as_uri()] = k
        self.tables = offline_game.open_trees(args.tree, self.games, self)
        # The existing portable comparison recognizes both spellings of the source
        # root in the missing-blank reply. Its temporary mirror has the same layout.
        if games.LEGACY in self.tables:
            self.tables[games.LEGACY].roots += (str(folder), folder.as_posix())
        wire.transport(stack)
        self.broken = getattr(args, "broken", None)
        self.store_opens = []
        for k, r in self.tables.items():
            with launch.using(self.descriptions[k]), closing(connection.connect()) as db:
                bootstrap(db)
                if k != games.LEGACY:
                    r.check_tables(db)
                    r.number_ranges(db)
                self.fixtures[k] = r.seed(db)
                if db.in_transaction:
                    raise RuntimeError("uncommitted seed")
                self.images[k] = db.serialize()
                if k == games.LEGACY:
                    self.lineage = generation.read_generation(db).lineage
                if r.preferences.language_from_locale(wire.LOCALE) != r.preferences.language_from_locale(None):
                    raise RuntimeError("unexpected fallback language")
                self.worlds[k] = driver.World(r, self.games[k])
                async def edit(post, *a, original=r.Message.edit, **kw):
                    wire.outbound()
                    return await original(post, *a, **kw)
                stack.enter_context(patch.object(r.Message, "edit", edit))
                self.checks[k] = compare.Compare(report=lambda s, game=k: self.report(game, s),
                                                normalize=offline_game.portable)
        if self.broken:
            content = self.tables[self.broken].CONTENT
            content.write_bytes(b"invalid fixture")
        if not self.single:
            BotStore(self.store).initialize()

    def report(self, k, message):
        if message.startswith("{"):
            m = json.loads(message)
            if m["field"] == "/interaction" and isinstance(m["after"], str):
                error = sys.exception()
                self.missing = wire.missing_reason(error)
                print("error", type(error).__name__, getattr(error, "name", ""),
                      [(Path(f.filename).stem, f.lineno) for f in traceback.extract_tb(error.__traceback__)[-5:]])
            print("difference", k, m["scenario"], m["step"], m["field"], m["occurrence"])
        else:
            print(k, message)

    def seed_store(self, additional=None, mismatch=False):
        if self.single:
            return
        with closing(sqlite3.connect(self.store)) as db, db:
            db.executemany("INSERT INTO server_games VALUES (?, ?, 'owner', 'then')", [(GUILD, k) for k in self.games])
            db.execute("INSERT INTO legacy VALUES (?,?,?, 'then')",
                       (str(wire.APPLICATION), games.LEGACY, "other" if mismatch else self.lineage))
            if additional:
                additional(db)
        self.seeded = True

    def fixture(self, k):
        return str(self.paths[k]), self.fixtures[k]

    @contextmanager
    def prepared_db(self, *args, **kw):
        yield self.fixture(games.LEGACY)

    def path(self, g):
        return self.client.db_path if self.single else self.client.database_paths[g.game.NAME]

    def opened(self, database, owner):
        name, _, mode = str(database).partition("?mode=")
        file = self.files.get(name, "other")
        context = owner.key if owner else None
        if self.readying and file != context:
            self.errors.append("ready opened another file")
        if file == "store" and self.seeded:
            if not self.starting:
                self.errors.append("store outside startup")
            self.store_opens.append(mode or "rw")
        trace = None
        if req := self.request():
            phase = "handler"
            if mode == "ro" and not self.single and (trace := wire.link_read(owner, req.row)):
                phase = "link" if req.it.extras.get("routed_game") else "resolver"
            req.row["opens"].append([file, context, mode or "rw", phase])
        elif not (self.pending or self.starting or self.readying) and file not in ("store", context) \
                and name != ":memory:":
            # Between requests only host phases may open without the file's own game
            # context. Restore and seeding run in that context.
            self.watch.fail(f"background open {file} in {context or 'no game'} context")
        return file, trace

    def request(self):
        if req := self.watch.access():
            return req
        if self.pending:
            # A refusal can explicitly discard context. A database access there
            # must never be silently classified as a fact-reader or restore.
            self.watch.fail("unattributed request database access")

    def written(self, file, table, operation):
        if file == "store" and self.seeded:
            self.errors.append("store write")
        if req := self.request():
            req.row["writes"].append([file, table, operation])
        else:
            address = file, table, operation
            self.own_writes[address] = self.own_writes.get(address, 0) + 1

    def sending(self):
        wire.outbound()
        wire.stop_delivery()

    def channel(self, cid, *, partial=False, **kwargs):
        g = self.active.get(key())
        if not g:
            return None
        if partial and hasattr(g, "_partial_channel"):
            return g._partial_channel(cid)
        if not partial and not hasattr(g, "_partial_channel"):
            return g.channels.get(cid)
        if hasattr(g, "room"):
            return g.room(cid)
        return g.channels.get(cid)

    async def close(self):
        if self.client:
            await self.watch.close_client(self.client)
            # Keep identities alive until worker exit. Drop heavy command/view graphs.
            if not self.single:
                self.client.game_commands.clear()
            store = self.client._connection._view_store
            for view in [*store._synced_message_views.values(), *store._modals.values()]:
                view.stop()
            store._views.clear()
            store._synced_message_views.clear()
            store._modals.clear()
            self.retired.append(self.client)
            self.client = None

    def restore(self, keys):
        start = time.perf_counter()
        for k in keys:
            self.tables[k].instant = self.tables[k].epoch
            path = self.paths[k]
            if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
                raise RuntimeError("leftover database sidecar")
            with closing(sqlite3.connect(":memory:")) as source, launch.using(self.descriptions[k]), \
                    closing(sqlite3.connect(path)) as dest:
                source.deserialize(self.images[k])
                source.backup(dest)
            if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
                raise RuntimeError("restore left a sidecar")
            self.restore_count += 1
        self.restore_time += time.perf_counter() - start

    async def start(self, restore=()):
        await self.close()
        self.restore(restore)
        start = time.perf_counter()
        if self.starts and not self.single:
            launch.reset_for_offline_proof()
            config.configure_universal(self.values)
        self.starts += 1
        post_views._held.clear()
        for table in self.tables.values():
            for registry in getattr(table, "client_registries", ()):
                registry.clear()
        self.starting = True
        self.store_opens.clear()
        client = self.client = self.watch.start_client(Client, **({} if self.single else {"store": self.store}))
        await client._async_setup_hook()
        client._connection.user = discord.ClientUser(state=client._connection, data=wire.user(wire.APPLICATION))
        client.get_channel = self.channel
        client.get_partial_messageable = lambda cid, **kw: self.channel(cid, partial=True)
        if not self.single:
            client.prepare(self.enabled, bot_settings=self.installation, inventory=games.GAMES)
        with ExitStack() as startup:
            for r in self.tables.values():
                startup.enter_context(patch.object(r, "instant", r.epoch))
            if self.single:
                with patch.object(client.tree, "sync", return_value=[]):
                    await client.setup_hook()
            else:
                client.open_games()
        self.starting = False
        self.startup_time += time.perf_counter() - start
        if self.single:
            return
        if self.store_opens != ["rw", "ro"]:
            raise RuntimeError("unexpected store access")
        if set(client.started) != set(self.games) - {self.broken}:
            summary = f"failed startup {self.round_label}"
            print(summary)
            for game, reason in client.failed.items():
                print("startup reason", game, reason)
            # Playback can catch a startup error as an interaction difference.
            self.errors.append(summary)
            raise RuntimeError("unexpected failed games")

    async def restart(self, g):
        await outside(self.start())
        g.live.clear()
        g.bot = self.client
        self.enable(g.game.NAME)
        return self.path(g)

    def enable(self, k):
        if self.single:
            return
        self.client.server_games[GUILD] = frozenset((k,))
        self.switches += 1

    async def ready(self):
        expected = [self.single] if self.single else sorted(self.client.started)
        returned, callback = [], bot.after_ready

        async def observe(client):
            await callback(client)
            returned.append(key())

        self.readying = True
        try:
            with patch.object(bot, "after_ready", observe):
                await outside(self.client.on_ready())
                if not self.single:
                    await asyncio.gather(*self.client.ready_tasks.values())
        finally:
            self.readying = False
            if sorted(returned) != expected:
                g = self.active.get(key())
                print("ready failed", g.scenario if g else "M5", g.tape_step if g else 1,
                      "expected", expected, "returned", returned)
                self.errors.append("ready barrier")
                raise RuntimeError("ready barrier")
        self.ready_count += len(returned)

    def begin(self, packet, fake, game, scenario, step, *, event="interaction_create", attachments=None,
              switch=0, stop=False):
        data = packet.get("data", {})
        raw = wire.qualify(data) if "name" in data else data.get("custom_id")
        row = dict(shard=self.args.shard, round=self.number, game=game, scenario=scenario, step=step,
                   id=packet.get("id", packet.get("ids")), type=packet.get("type", event), raw=raw,
                   outbound=[], opens=[], writes=[], switches=switch)
        req = SimpleNamespace(row=row, it=None, fake=fake, attachments=attachments or {},
                              children=set(), closed=False, late=False, message=packet.get("message"),
                              issued=discord.utils.utcnow(), stop=stop, stopped=False)
        def parse():
            if key() != self.single:
                raise RuntimeError("selected game at gateway")
            wire.current.set(req)
            getattr(self.client._connection, "parse_" + event)(packet)
        self.pending[id(req)] = self.watch.parsing = req
        self.watch.last = scenario, step
        try:
            Context().run(parse)
        except BaseException:
            self.watch.fail("parser failure", req)
            del self.pending[id(req)]
            raise
        finally:
            self.watch.parsing = None
        return req

    async def drain(self, req=None):
        store = self.client._connection._view_store
        dead = self.tables[self.single or games.LEGACY].dead_buttons._TASKS
        async with asyncio.timeout(420):
            while True:
                await asyncio.sleep(0)
                pending = set(tasks.pending) | set(store._ViewStore__tasks) | set(dead)
                pending.update(t for t in asyncio.all_tasks() if t.get_name() == "CommandTree-invoker"
                               or t.get_name().startswith("discord.py: on_raw_"))
                owners = [req] if req else list(self.pending.values())
                pending = [t for t in pending if not t.done() and
                           (req is None or getattr(t, "proof_request", None) is req)]
                if not pending:
                    for owner in owners:
                        owner.late = True
                        pending.extend(t for t in owner.children if not t.done())
                    if not pending:
                        return
                    await asyncio.wait(pending)
                    continue
                try:
                    await asyncio.gather(*pending)
                except wire.Shutdown:
                    if not req or not req.stopped:
                        raise

    def finish(self, req):
        if any(not t.done() for t in req.children):
            self.watch.fail("unfinished request children", req)
            raise RuntimeError("cannot close request with unfinished work")
        del self.pending[id(req)]
        req.closed = True
        req.children.clear()
        row = req.row
        if self.single:
            row["separate"] = self.single
        row["routed"] = req.it.extras.get("routed_game") if req.it else None
        write(self.requests, row)
        if error := wire.violation(row):
            print("isolation", row["scenario"], row["step"], error)
            self.errors.append(error)
        if row["type"] in (2, 3, 4, 5) and not req.it:
            raise RuntimeError("parser did not deliver interaction")

    async def feed(self, g, fake, packet, attachments=None, event="interaction_create", control=None):
        if g.action.get("redeliver"):
            packet = deepcopy(g.last_packet)
        else:
            g.last_packet = deepcopy(packet)
        k = g.game.NAME
        other = snapshot(self.paths, k) if self.paired and packet.get("type") == 3 else None
        start = time.perf_counter()
        req = self.begin(packet, fake, k, g.scenario, g.tape_step, event=event, attachments=attachments,
                         switch=int(not self.single and self.deliveries == 0),
                         stop="interrupt" if g.action.get("interrupt") else "stop_before_post" in g.action)
        self.deliveries += 1
        if control:
            req.row["control"] = control
        try:
            await self.drain(req)
            if "stop_before_post" in g.action and not req.stopped:
                raise RuntimeError("public send not reached")
            if req.it and g.pressed is fake:
                g.pressed = req.it
        except TimeoutError:
            print("drain timeout", k, g.scenario, g.tape_step)
            self.errors.append("drain timeout")
            raise
        finally:
            self.finish(req)
            self.dispatch_time += time.perf_counter() - start
            if other is not None and snapshot(self.paths, k) != other:
                self.errors.append("neighbour changed")

    def projection(self, k, spec):
        tree = self.client.tree
        if self.single:
            return tape.header(self.tables[k], tree, self.games[k])
        with launch.using(self.descriptions[k]):
            projection = self.client.projection([k])
            if projection.payload != wire.upload(spec["commands"]):
                print("M9", 0, k, "projection payload differs")
                raise RuntimeError("projected command mismatch")
            with patch.object(tree, "get_commands", return_value=list(projection.roots)):
                return tape.header(self.tables[k], tree, self.games[k])

    def selected(self, k, needed):
        path = getattr(self.args, k)
        positions = self.args.out / "positions.json"
        if not needed or not positions.exists():
            yield from compare.records(path)
            return
        index = json.loads(positions.read_bytes())[k]
        starts = {offset: (name, size) for name, (offset, size) in index.items()}
        numbers = {}
        with gzip.open(path, "rb") as source:
            lines = enumerate(source)
            for offset, line in lines:
                if offset not in starts:
                    spec = json.loads(line)
                    if "seed" in spec:
                        numbers[spec["seed"]] = spec.get("numbers")
                    yield spec, None
                    continue
                name, size = starts[offset]
                if name not in needed:
                    for _ in range(size + 1):
                        next(lines)
                    continue
                spec = json.loads(line)
                steps = [json.loads(next(lines)[1]) for _ in range(size)]
                if (spec["scenario"] != name or json.loads(next(lines)[1])["end"] != name
                        or any(r["scenario"] != name or r["step"] != i for i, r in enumerate(steps, 1))):
                    raise ValueError("scenario moved since indexing")
                if numbers[spec["fixture"]] is not None:
                    compare.bind(steps, numbers[spec["fixture"]])
                yield spec, steps

    def load(self, schedule):
        needed = {k: set() for k in self.games}
        for group in schedule:
            for k, name in group.items():
                needed[k].add(name)
        rows = {}
        for k in self.games:
            self.seeds[k] = {}
            for spec, steps in self.selected(k, needed[k]):
                if "format" in spec:
                    self.headers[k] = spec
                    if k != self.broken:
                        header = self.projection(k, spec)
                        if header != spec:
                            print("header", k, [f for f in header if header[f] != spec.get(f)])
                            raise RuntimeError("header mismatch")
                elif "seed" in spec:
                    self.seeds[k][spec["seed"]] = spec
                elif spec["scenario"] in needed[k]:
                    rows[k, spec["scenario"]] = spec, steps
                    needed[k].remove(spec["scenario"])
                    if not needed[k]:
                        break
                if not needed[k]:
                    break
            if needed[k]:
                raise RuntimeError("missing scenario")
        return rows

    async def scenario(self, k, spec, steps, turns):
        check = self.checks[k]
        def emit(obj):
            if "seed" in obj:
                before = check.count
                check.check(play.result(self.seeds[k][obj["seed"]]), play.result(obj),
                            dict(scenario=spec["scenario"], step=0, actor="bot", language=spec["language"]))
                if check.count != before:
                    print("starting facts differ", k, spec["scenario"], 0)
                    self.errors.append("starting facts")

        async def execute(g):
            self.active[k] = g
            feeds = [r for r in steps if "unsealed" in r]
            for row, (go, done) in zip(steps, turns):
                await go.wait()
                self.steps += 1
                self.deliveries = 0
                g.tape_step = row["step"]
                previous = self.switches
                self.stepping = g.r
                if not (row["input"].get("restart") or row["input"].get("replace")):
                    self.enable(k)
                self.outcome, self.missing = [], None
                await play.replay(g, OneStep(row, feeds), Playback(self, g, check))
                if not self.outcome:
                    raise RuntimeError("step produced no result")
                local = any(x in row["input"] for x in ("inspect", "legacy_prompt", "join_posts", "restart"))
                status = "delivered" if self.deliveries else "local" if local else "failed"
                write(self.results, [k, g.scenario, g.tape_step, self.deliveries, self.outcome, status,
                                     self.missing if status == "failed" else None])
                if self.switches != previous + int(not self.single):
                    self.errors.append("enablement count")
                await self.drain()
                self.stepping = None
                done.set()
        await self.worlds[k].scenario(spec, emit, execute)

    async def round(self, entries):
        self.active.clear()
        self.number += 1
        names = " ".join(spec["scenario"] for spec, _ in entries.values())
        self.round_label = f"round {self.number} {names}"
        self.paired = len(entries.keys() - {games.LEGACY}) > 1
        # Even games absent from this round are consulted by the link guard.
        await self.start(self.games)
        turns, running = {}, {}
        try:
            for k, (spec, steps) in entries.items():
                turns[k] = [(asyncio.Event(), asyncio.Event()) for _ in steps]
                with launch.using(self.descriptions[k]):
                    running[k] = asyncio.create_task(self.scenario(k, spec, steps, turns[k]))
            await asyncio.sleep(0)  # Finish every world's synchronous fixture and dice setup before step one.
            for k, i in wire.interleave({k: steps for k, (_, steps) in entries.items()}):
                if running[k].done():
                    await running[k]
                    continue
                go, done = turns[k][i]
                go.set()
                waiter = asyncio.create_task(done.wait())
                await asyncio.wait([waiter, running[k]], return_when=asyncio.FIRST_COMPLETED)
                if not done.is_set():
                    waiter.cancel()
                    await running[k]
            await asyncio.gather(*running.values())
        finally:
            for job in running.values():
                if not job.done():
                    job.cancel()
            await asyncio.gather(*running.values(), return_exceptions=True)

    def stats(self):
        print("steps", self.steps, "ready tasks", self.ready_count, "non-request write authorizations",
              sum(self.own_writes.values()))
        print("starts", self.starts, round(self.startup_time, 3), "restores", self.restore_count,
              round(self.restore_time, 3), "dispatch", round(self.dispatch_time, 3), "switches", self.switches)
        if self.errors:
            print("failed checks", sorted(set(self.errors)))


class OneStep:
    """Give play.replay its scenario-wide feed lookup pass, then just the current step."""
    def __init__(self, row, feeds):
        self.passes = iter((feeds, [row]))

    def __iter__(self):
        return iter(next(self.passes))

    def __len__(self):
        return 1


async def run(args, capture):
    with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
        host = Host(args, stack, args.folder if args.separate else Path(folder).resolve())
        try:
            if args.shard in ("cases", "lineage"):
                import mixed_cases
                return await mixed_cases.run(host)
            if host.broken:
                import mixed_cases
                mixed_cases.prepare_failure(host)
            else:
                host.seed_store()
            schedule = json.loads((args.out / f"rounds-{args.shard}.json").read_bytes())
            await host.start()
            rows = host.load(schedule)
            keys = sorted({k for group in schedule for k in group})
            seen = capture(stack, args.out, args.shard, keys)
            last = 0
            for group in schedule:
                print("round", host.number + 1, *group.values(), flush=True)
                await host.round({k: rows.pop((k, name)) for k, name in group.items()})
                played = sum(map(len, seen.names.values()))
                if played // 100 != last:
                    print("played", played, flush=True)
                    last = played // 100
            result = {}
            for k in keys:
                r = host.tables[k]
                result[k] = [seen.names[k], r.wire_count, r.wire_longest]
                print(k, "Stamped IDs", r.wire_count, "longest", r.wire_longest)
                host.checks[k].finish()
            if host.broken:
                import mixed_cases
                await mixed_cases.failed(host)
            host.stats()
            return int(bool(host.errors)), result
        finally:
            await host.close()
