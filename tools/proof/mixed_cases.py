"""Constructed gateway probes in independent installations. All values are invented."""
import asyncio
from contextlib import closing, ExitStack
from unittest.mock import patch
import sqlite3

import games
import wire
from engine import launch
from engine.discord import controls
from universal_host import snapshot

PLACES = dict(coc=82, im=83, mosh=84)


def servers(db):
    for guild, keys in ((81, PLACES), (91, ("coc", "im"))):
        db.executemany("INSERT INTO server_games VALUES (?, ?, 'owner', 'then')",
                       [(str(guild), k) for k in keys])


def campaigns(host):
    for k, channel in PLACES.items():
        with launch.using(host.client.started[k]), closing(sqlite3.connect(host.paths[k])) as db, db:
            role = host.client.started[k].campaign_gm_role
            cid = db.execute("INSERT INTO campaign_records(name, created_by) VALUES (?, '7')",
                             ("Table " + k,)).lastrowid
            db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'7',?,'active')",
                       (cid, role))
            db.execute("INSERT INTO campaign_links(channel_id,campaign_id,guild_id,added_by) VALUES (?,?,'81','7')",
                       (str(channel), cid))


class Reply:
    done = False
    view = text = None

    def is_done(self):
        return self.done

    async def defer(self, **options):
        self.done = True

    async def send_message(self, content=None, **kw):
        self.done, self.private = True, kw.get("ephemeral")
        self.text = content if content is not None else getattr(kw.get("embed"), "title", "")
        self.view = kw.get("view")
        self.rows = self.view.to_components() if self.view else []
        if "view" in kw:
            wire.register(self.state, self.view, self.mid)
        return object()

    send = edit_message = autocomplete = send_message


class Cases:
    def __init__(self, host):
        self.host = host
        self.ids = {k: games.ids(module) for k, module in host.games.items()}

    def start(self, case, key, name="help", *, guild=81, options=(), press=None, kind=2, refused=False):
        here = wire.place(PLACES[key])
        message = None
        if press:
            kind = 3
            custom, mid, rows, values = press
            data = dict(custom_id=custom, component_type=3 if values else 2, values=values)
            message = mid, rows, True
        else:
            data = wire.command(name, options)
        iid = next(self.ids[key])
        packet = wire.payload(iid, kind, data, here, guild=guild, message=message)
        fake = Reply()
        fake.state = self.host.client._connection
        fake.mid = mid if press else next(self.ids[key])
        fake.followup = fake.response = fake
        fake.edit_original_response = fake.send_message
        req = self.host.begin(packet, fake, None if refused else key, case, iid)
        req.row["target"] = key
        return req

    def check(self, req):
        self.host.finish(req)
        row = req.row
        assert row["routed"] == row["game"] and row["outbound"] and set(row["outbound"]) == {row["game"]}
        assert req.fake.text is not None and "Something went wrong" not in req.fake.text
        if row["game"] is None:
            assert not row["writes"] and all(o[3] == "resolver" for o in row["opens"])
            assert req.fake.private or req.fake.text == []
        elif row["scenario"] in ("M4", "M5"):
            assert any(file == row["game"] and phase == "handler" for file, _, _, phase in row["opens"])
        return req.fake

    async def request(self, case, key, *a, **kw):
        expected = None if kw.get("refused") else key
        before = snapshot(self.host.paths, expected)
        req = self.start(case, key, *a, **kw)
        await self.host.drain()
        answer = self.check(req)
        assert snapshot(self.host.paths, expected) == before
        return answer

    async def shared(self):
        for k in PLACES:
            for name in ("help", "rolls", "sheet", "test", "attack"):
                options = []
                if name == "sheet":
                    options = [dict(name="sheet", type=4, value=1)]
                if name == "test":
                    options = [dict(name="subject", type=3, value="test")]
                if name == "attack":
                    options = [dict(name="weapon", type=4, value=1), dict(name="target", type=4, value=2)
                               if k == "im" else dict(name="distance", type=3, value="near")]
                missing = k == games.LEGACY and name in ("sheet", "test", "attack")
                answer = await self.request("M7", k, name, options=options, refused=missing)
                if missing:
                    assert self.host.client.titles[k] in answer.text and "no /" + name in answer.text
        answer = await self.request("M7", "mosh", guild=91, refused=True)
        assert "Table mosh" in answer.text and "off on this server" in answer.text

    async def concurrent(self):
        before = snapshot(self.host.paths)
        suspended, resume = asyncio.Event(), asyncio.Event()

        def paused(key, callback):
            async def invoke(it):
                game = launch.current()
                if not suspended.is_set():
                    suspended.set()
                    await resume.wait()
                else:
                    resume.set()
                assert game is launch.current() and it.extras["routed_game"] == game.key == key
                await callback(it)
            return invoke

        with ExitStack() as stack:
            for k, commands in self.host.client.game_commands.items():
                root = commands.roots["help"]
                stack.enter_context(patch.object(root, "_callback", paused(k, root.callback)))
            rows = [self.start("M8", tuple(PLACES)[i % len(PLACES)]) for i in range(30)]
            await self.host.drain()
            assert suspended.is_set() and resume.is_set()
            for req in rows:
                assert self.check(req).view
        assert snapshot(self.host.paths) == before

    async def reads(self):
        for name in ("language", "help"):
            req = self.start("M11", games.LEGACY, name)
            await self.host.drain()
            self.check(req)
            opens = [o for o in req.row["opens"] if o[3] == "resolver"]
            assert sorted(o[0] for o in opens) == ([] if name == "language" else sorted(PLACES))
            assert all(mode == "ro" and k == ctx for k, ctx, mode, _ in opens)

    def control(self, k, answer, menu=False):
        item = answer.view.menu if menu else answer.view.back_button
        return item.custom_id, answer.mid, answer.rows, [item.options[0].value] if menu else []

    async def identical(self):
        back = {}
        for k in PLACES:
            menu = self.control(k, await self.request("M4", k), True)
            page = await self.request("M4", k, press=menu)
            back[k] = self.control(k, page)
        assert len({address[0][1:] for address in back.values()}) == 1
        for k, address in back.items():
            assert address[0].startswith(("!" if k == games.LEGACY else games.GAMES[k].marker) + "00")
            assert (await self.request("M4", k, press=address)).view
        # A foreign draw of the help menu has never been registered in the recipient.
        custom, mid, rows, values = menu
        changed = games.GAMES["im"].marker + custom[1:]
        page = await self.request("M4", "im", press=(changed, mid, rows, values))
        assert page.view and page.view.menu

    async def restart(self):
        old = {k: self.control(k, await self.request("M5", k), True) for k in PLACES}
        await self.host.start()
        await self.host.ready()
        assert self.host.ready_count == len(PLACES)
        for k in PLACES:
            answer = await self.request("M5", k, press=old[k])
            assert answer.view and answer.view.back_button


async def failed(host):
    cases = Cases(host)
    assert set(host.client.failed) == {"im"}
    for kwargs in ({}, dict(press=("^00test", next(cases.ids["im"]), [], [])),
                   dict(kind=4, options=[dict(name="action", type=3, value="", focused=True)])):
        answer = await cases.request("M6", "im", "patron", refused=True, **kwargs)
        if kwargs.get("kind") == 4:
            assert answer.text == []
        else:
            assert "off on this bot: its start-up failed" in answer.text
    print("M6 failed-game refusals PASS")


async def run(host):
    mismatch = host.args.shard == "lineage"
    host.seed_store(servers, mismatch)
    await host.start()
    cases = Cases(host)
    if mismatch:
        k = games.LEGACY
        with launch.using(host.client.started[k]):
            assert controls.active.stamp.startswith(games.GAMES[k].marker)
        answer = await cases.request("M10", k, press=("!00test", next(cases.ids[k]), [], []), refused=True)
        assert "earlier version" in answer.text
        print("M10 PASS")
        host.stats()
        return int(bool(host.errors)), {}
    try:
        host.load([])
        print("M9 PASS")
    except (ValueError, RuntimeError):
        print("M9 FAIL")
        host.errors.append("projection")
    campaigns(host)
    bad = False
    for case, test in (("M7", cases.shared), ("M8", cases.concurrent), ("M11", cases.reads),
                       ("M4", cases.identical), ("M5", cases.restart)):
        try:
            await test()
            print(case, "PASS")
        except Exception as exc:
            import traceback
            print(case, "FAIL", type(exc).__name__, [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-4:]])
            bad = True
    host.stats()
    return int(bad or bool(host.errors)), {}
