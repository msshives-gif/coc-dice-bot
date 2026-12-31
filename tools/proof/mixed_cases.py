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

PLACES = dict(coc=82, im=83, mosh=84, eote=85)


def servers(db):
    for guild, keys in ((81, PLACES), (91, ("coc", "im")), (101, PLACES)):
        db.executemany("INSERT INTO server_games VALUES (?, ?, 'owner', 'then')",
                       [(str(guild), k) for k in keys])
    db.executemany("INSERT INTO channel_games VALUES (?, '101', ?, 'owner', 'then')",
                   [(str(channel + 100), k) for k, channel in PLACES.items()])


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
            if k == "eote":
                db.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (11,'7','Wisp','eote')")
                db.execute("INSERT INTO eote_sheets(character_id, finished, career) VALUES (11, 1, 'Weaver')")
                db.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (12,'8','Pip','eote')")
                db.execute("INSERT INTO eote_sheets(character_id, finished) VALUES (12, 1)")
                from eotebot.content import content
                db.executemany("INSERT INTO eote_scores VALUES (?, ?, 3)",
                               [(sheet, code) for sheet in (11, 12) for code in content().characteristics])


def competition(host):
    """Make a live button in the selected room before carrying it to a foreign one."""
    import time
    from engine.discord import roll_posts
    from engine.table import actions, results
    from engine.table.confirmation import Button, OfferButton
    from engine.table.records import About, Action, Request, Viewer

    path = host.paths["eote"]
    channel = str(PLACES["eote"] + 100)
    with launch.using(host.client.started["eote"]):
        def start(request, button=None):
            req = Request(request, "8", channel, Action("start_test", 12), in_place=True)
            return actions.start_test(path, req, "kite_mending", {"difficulty": "still"}, contest="open",
                                      confirm=button, dice=lambda n, sides: [1] * n)
        preview = start("801")
        number, = start("802", Button.shown(preview.confirmation)).contests
        about = About("contest", number)
        with closing(sqlite3.connect(path)) as db:
            db.row_factory = sqlite3.Row
            offer, = results.offers_for(db, about, Viewer("7"), "channel", int(time.time()), channel)
            assert offer.key == "answer"
        return controls.stamped(roll_posts.code(OfferButton.shown(about, offer), "channel"))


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

    def start(self, case, key, name="help", *, guild=81, options=(), press=None, kind=2, refused=False, room=None):
        here = wire.place(PLACES[room or key] + (100 if guild == 101 else 0))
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
            assert req.fake.private or (row["type"] == 4 and isinstance(req.fake.text, list))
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
            for name, field, value in (("roll", "expr", "2+1"), ("report", "text", "Check the table")):
                options = [dict(name=field, type=3, value=value)]
                answer = await self.request("M7", k, name, options=options)
                if name == "report":
                    assert answer.private and "saved" in answer.text
                    long = [dict(name="text", type=3, value="x" * 1001)]
                    answer = await self.request("M7", k, name, options=long, refused=True)
                    assert answer.private and "1000" in answer.text
                else:
                    assert not answer.private and "3" in answer.text
                with patch.dict(PLACES, empty=899):
                    answer = await self.request("M7", k, name, options=options, room="empty", refused=True)
                    assert "game" in answer.text
            for name in ("help", "rolls", "sheet", "test", "attack"):
                options = []
                if name == "sheet":
                    options = [dict(name="sheet", type=4, value=1)]
                if name == "test":
                    options = [dict(name="subject", type=3, value="test")]
                if name == "attack":
                    options = [dict(name="weapon", type=4, value=1), dict(name="target", type=4, value=2)
                               if k == "im" else dict(name="distance", type=3, value="near")]
                missing = (k == games.LEGACY and name in ("sheet", "test", "attack"))
                answer = await self.request("M7", k, name, options=options, refused=missing)
                if missing:
                    assert self.host.client.titles[k] in answer.text and "no /" + name in answer.text
        # R9. The only owner of these commands cannot bypass a foreign or disabled link.
        client = self.host.client
        with patch.dict(client.server_games, {"81": {"coc", "mosh"}}):
            for path, hint in (("test", "/check"), ("sheet", "/character"), ("campaign required", None)):
                options = [dict(name="subject", type=3, value="Demo")] if path == "test" else []
                answer = await self.request("M7", "coc", path, options=options, refused=True)
                assert "has no /" + path in answer.text and client.titles["mosh"] in answer.text
                assert not hint or hint in answer.text
                answer = await self.request("M7", "im", path, options=options, refused=True)
                assert "Table im" in answer.text and "off on this server" in answer.text
            focus = [dict(name="subject", type=3, value="", focused=True)]
            answer = await self.request("M7", "coc", "test", options=focus, kind=4, refused=True)
            assert answer.text == []
        answer = await self.request("M7", "mosh", guild=91, refused=True)
        assert "Table mosh" in answer.text and "off on this server" in answer.text

    async def merged(self, case, key, path, *, refused=False, focus=None, native=None, **values):
        from engine.discord import merged
        groups = merged.declarations(self.host.client, PLACES)
        name = path.split()[0]
        root = merged.merge(name, groups[name]).root
        options = wire.merged_options(root, path, focus, **values)
        before = snapshot(self.host.paths, None if refused else key)
        req = self.start(case, key, path, guild=101, options=options, kind=4 if focus else 2, refused=refused)
        await self.host.drain()
        reply = self.check(req)
        assert snapshot(self.host.paths, None if refused else key) == before
        if not refused:
            assert req.it.command.qualified_name == path
            assert set(vars(req.it.namespace)) == (native or set(values))
        return reply.text, req.it

    async def fitted(self):
        _, it = await self.merged("M12", "im", "test", subject="test", no_spend=False)
        assert it.namespace.no_spend is False
        _, it = await self.merged("M12", "mosh", "test", subject="test", advantage=1)
        assert it.namespace.advantage is True
        _, it = await self.merged("M12", "eote", "test", subject="Kite", against="com", helper=11)
        assert it.namespace.against == "com" and it.namespace.helper == 11
        for game, inputs in (("im", dict(no_spend=True)), ("eote", dict(helper=11, destiny=True))):
            _, it = await self.merged("M12", game, "answer", subject="Kite", contest=99, **inputs)
            assert it.namespace.contest == 99
        for game, option in (("coc", "investigator"), ("im", "sheet"), ("mosh", "sheet"), ("eote", "sheet")):
            line, it = await self.merged("M12", game, "campaign join", character="999", campaign="1",
                                         native={option, "campaign"})
            assert getattr(it.namespace, option) == "999" and "character" in line
            choices, it = await self.merged("M12", game, "campaign join", focus="character",
                                            character="Demo", native={option})
            assert isinstance(choices, list) and getattr(it.namespace, option) == "Demo"
            line, _ = await self.merged("M12", game, "campaign join", refused=True)
            assert "needs character" in line

    async def refusals(self):
        line, _ = await self.merged("M13", "im", "answer", subject="Kite", contest=9, helper=1, refused=True)
        assert "helper" in line and self.host.client.titles["eote"] in line
        # Press a stamped invitation from the fourth game in the second game's linked room.
        press = (competition(self.host), next(self.ids["eote"]), [], [])
        req = self.start("M13", "eote", press=press, room="im", guild=101)
        await self.host.drain()
        answer = self.check(req)
        assert answer.private and not req.row["writes"]
        line, _ = await self.merged("M13", "mosh", "test", refused=True, subject="x", no_spend=False)
        assert "no_spend" in line and self.host.client.titles["im"] in line
        for game, option in (("im", "target"), ("mosh", "distance")):
            line, _ = await self.merged("M13", game, "attack", refused=True, weapon=1)
            assert "needs " + option in line

        line, _ = await self.merged("M13", "eote", "attack", weapon=1)
        assert line

    async def layout(self):
        for keys, count in ((("eote",), 7), (("im", "eote"), 22), (("mosh", "eote"), 13),
                            (("mosh", "im"), 22), (tuple(PLACES), 25)):
            root = next(c for c in self.host.client.projection(keys).payload if c["name"] == "attack")
            assert len(root["options"]) == count

    async def foreign(self):
        from eote_press import fight

        with launch.using(self.host.client.started["eote"]):
            path = self.host.paths["eote"]
            with closing(sqlite3.connect(path)) as db:
                cid, = db.execute("SELECT campaign_id FROM campaign_links WHERE channel_id='85'").fetchone()
            custom = fight(path, "85", cid)["hit_apply"]
        press = (custom, next(self.ids["eote"]), [], [])
        req = self.start("M17", "eote", press=press, room="im", guild=101)
        await self.host.drain()
        assert self.check(req).private and not req.row["writes"]

    async def foreign_spend(self):
        from eote_press import spend
        with launch.using(self.host.client.started["eote"]):
            custom = spend(self.host.paths["eote"])["Spend advantage"]
        press = (custom, next(self.ids["eote"]), [], [])
        req = self.start("M21", "eote", press=press, room="im", guild=101)
        await self.host.drain()
        assert self.check(req).private and not req.row["writes"]

    async def foreign_mark(self):
        options = [dict(name="sheet", type=4, value=11)]
        page = await self.request("M22", "eote", "sheet", options=options, guild=101)
        button = next(b for b in page.view.children if b.label == "Advancement")
        panel = await self.request("M22", "eote", press=(button.custom_id, page.mid, page.rows, []), guild=101)
        mark = next(b for b in panel.view.children if b.label == "Mark career skills")
        assert not mark.disabled
        req = self.start("M22", "eote", press=(mark.custom_id, panel.mid, panel.rows, []), room="im", guild=101)
        await self.host.drain()
        assert self.check(req).private and not req.row["writes"]

    async def foreign_creation(self):
        options = [dict(name="name", type=3, value="Leaf"), dict(name="guided", type=5, value=True)]
        page = await self.request("M23", "eote", "sheet", options=options, guild=101)
        roll = next(b for b in page.view.children if getattr(b, "label", None) == "Roll d100")
        req = self.start("M23", "eote", press=(roll.custom_id, page.mid, page.rows, []), room="im", guild=101)
        await self.host.drain()
        assert self.check(req).private and not req.row["writes"]

    async def arsenal(self):
        with launch.using(self.host.client.started["eote"]), closing(sqlite3.connect(self.host.paths["eote"])) as db:
            weapon, = db.execute("SELECT weapon_id FROM eote_weapons WHERE character_id=13").fetchone()
        for name, kind, wanted in (("weapon", 4, weapon), ("distance", 3, "nest"), ("target", 4, 12)):
            focus = [dict(name=name, type=kind, value="", focused=True)]
            answer = await self.request("M18", "eote", "attack", options=focus, kind=4)
            assert wanted in [o.value for o in answer.text]

    async def encounter(self):
        with launch.using(self.host.client.started["eote"]):
            from engine.discord import controls
            from apps.eote_bot.encounters import Card
            card = Card(dict(encounter_id=1, status="open"))
            controls.prepare(card)
            custom = card.children[0].custom_id
        press = (custom, next(self.ids["eote"]), [], [])
        req = self.start("M19", "eote", press=press, room="im", guild=101)
        await self.host.drain()
        assert self.check(req).private and not req.row["writes"]

    async def patients(self):
        choices, _ = await self.merged("M20", "eote", "test", focus="target", target="", subject="root_binding")
        assert [item.value for item in choices] == [11]  # Unlinked, own sheet only.
        options = [dict(name="subject", type=3, value="root_binding"),
                   dict(name="target", type=4, value="", focused=True)]
        linked = await self.request("M20", "eote", "test", options=options, kind=4)
        assert 12 in [item.value for item in linked.text]
        other, _ = await self.merged("M20", "im", "test", focus="target", target="", refused=True)
        assert not other

    async def suggestions(self):
        for option in ("against", "helper"):
            choices, _ = await self.merged("M14", "eote", "test", focus=option, **{option: ""})
            assert [item.value for item in choices] == (["competitive"] if option == "against" else [11])
            wrong, _ = await self.merged("M14", "im", "test", focus=option, refused=True, **{option: ""})
            assert wrong == []
        options, _ = await self.merged("M14", "im", "attack", focus="distance", distance="hi", refused=True)
        assert [o.value for o in options] == ["Hill"]
        options, _ = await self.merged("M14", "mosh", "attack", focus="distance", distance="")
        assert options
        options, _ = await self.merged("M14", "mosh", "attack", focus="target", target="", refused=True)
        assert options == [] and not self.host.client.publisher.signals

    async def old_commands(self):
        from engine.discord import command_sets
        from engine.storage.bot_store import Published

        client = self.host.client
        rows = {}
        for guild in ("91", "92"):
            _, owners, _ = command_sets.guild_set(client, client.server_games.get(guild, ()))
            rows[guild] = Published("confirmed", owners, "", "", 0)
        # The game is enabled, but the last confirmed upload did not contain this command.
        del rows["91"].owners["patron"]
        empty = "No games are on. Someone with Manage Server can use /bot enable."
        disabled = client.titles["mosh"] + " is off on this server."
        unavailable = "This command is not available on this server."
        with patch.dict(client.published, rows):
            for guild, path, expected in (
                (92, "help", empty), (91, "ship list", disabled), (91, "campaign required", disabled),
                (91, "patron", unavailable), (91, "retired", unavailable), (91, "campaign retired", unavailable),
            ):
                answer = await self.request("M15", "mosh", path, guild=guild, refused=True)
                assert answer.text.startswith(expected)
                focus = [dict(name="old", type=3, value="", focused=True)]
                choices = await self.request("M15", "mosh", path, guild=guild, kind=4, options=focus, refused=True)
                assert choices.text == []
            for guild, expected in ((92, empty), (91, disabled)):
                press = ("~00test", next(self.ids["mosh"]), [], [])
                answer = await self.request("M15", "mosh", guild=guild, press=press, refused=True)
                assert answer.text.startswith(expected)
        assert not client.publisher.signals and not client.publisher.queue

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
            assert sorted(o[0] for o in opens) == sorted(self.host.client.started)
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
        assert self.host.ready_count == len(self.host.client.started)
        for k in PLACES:
            answer = await self.request("M5", k, press=old[k])
            assert answer.view and answer.view.back_button

    async def clocks(self):
        """An EotE restart sweeps a recent CoC roll. Neither client's timers survive retirement."""
        from mixed import Capture
        from apps.discord_bot.play.rolls import deadlines

        schedule = [
            dict(coc="pending_answers.rejoin.talent", eote="eote_open.restart"),
            dict(coc="pending_answers.rejoin.therapy.month", eote="eote_progress_controls.Gear.back.fresh"),
            dict(coc="phone_creation.press.second.0"),
        ]
        host = self.host
        first_round = host.number + 1
        rows = host.load(schedule)
        loop = asyncio.get_running_loop()
        later, start = loop.call_later, host.start
        delays, survivors = [], []

        def observe(delay, callback, *args, **kwargs):
            if (host.number == first_round and host.readying and host.stepping is host.tables["eote"]
                    and getattr(callback, "__module__", None) == deadlines.__name__
                    and callback.__defaults__ == ("roll", 1)):
                delays.append(delay)
            return later(delay, callback, *args, **kwargs)

        async def restart(*args, **kwargs):
            # Inspect the worker loop independently of the host's timer accounting.
            previous = tuple(loop._scheduled)
            await start(*args, **kwargs)
            survivors.append(sum(not timer.cancelled() for timer in previous))

        with ExitStack() as stack:
            Capture(stack, host.args.out, "clocks", ("coc", "eote"))
            stack.enter_context(patch.object(loop, "call_later", observe))
            stack.enter_context(patch.object(host, "start", restart))
            for group in schedule:
                await host.round({k: rows[k, name] for k, name in group.items()})
        print("M24 CoC roll delays at EotE restart", delays, "timers surviving each restart", survivors)
        assert len(delays) == 1 and delays[0] > 1700
        assert not any(survivors)


def prepare_failure(host):
    from dataclasses import replace

    host.seed_store(servers)
    if host.broken == "eote":
        # Model a failed installation with no campaign support for linked M6 rounds.
        game = replace(host.descriptions["eote"], campaign_gm_role=None, campaign_assistant_role=None, gm_roles=())
        host.enabled["eote"] = lambda: game


async def failed(host):
    cases = Cases(host)
    assert set(host.client.failed) == {host.broken}
    if host.broken == "eote":
        assert host.broken in host.client.without_campaigns
        print("M6 failed game without campaigns PASS")
        return
    # M6 submits a command Discord retained. Model its prior declaration here.
    host.client.known_roots["im"] = wire.upload(host.headers["im"]["commands"])
    for kwargs in ({}, dict(press=("^00test", next(cases.ids["im"]), [], [])),
                   dict(kind=4, options=[dict(name="action", type=3, value="", focused=True)])):
        answer = await cases.request("M6", "im", "patron", refused=True, **kwargs)
        if kwargs.get("kind") == 4:
            assert answer.text == []
        else:
            assert "off on this bot: its start-up failed" in answer.text
    before = snapshot(host.paths)
    options = [dict(name="name", type=3, value="Example"), dict(name="game", type=3, value="mosh")]
    for enabled in (True, False):
        keys = set(PLACES) if enabled else set(PLACES) - {"im"}
        with patch.dict(host.client.server_games, {"101": keys}):
            answer = await cases.request("M6", "mosh", "campaign create", guild=101, options=options, refused=enabled)
            assert answer.private and "start-up failed" in answer.text and host.client.titles["im"] in answer.text
    assert snapshot(host.paths) == before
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
                       ("M12", cases.fitted), ("M13", cases.refusals), ("M14", cases.suggestions),
                       ("M15", cases.old_commands), ("M16", cases.layout), ("M17", cases.foreign),
                       ("M18", cases.arsenal), ("M19", cases.encounter), ("M20", cases.patients),
                       ("M21", cases.foreign_spend), ("M22", cases.foreign_mark), ("M23", cases.foreign_creation),
                       ("M4", cases.identical), ("M5", cases.restart), ("M24", cases.clocks)):
        try:
            await test()
            print(case, "PASS")
        except Exception as exc:
            import traceback
            print(case, "FAIL", type(exc).__name__, [(f.name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-4:]])
            bad = True
    host.stats()
    return int(bad or bool(host.errors)), {}
