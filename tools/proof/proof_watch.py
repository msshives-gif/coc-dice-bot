"""Track SQLite handles, gateway descendants and each offline client's timers."""
import asyncio
from contextvars import ContextVar
from functools import cache
import sqlite3
import sys
from unittest.mock import patch

import games
import wire

BOT_PACKAGES = {"engine", "apps", *(game.rules for game in games.GAMES.values())}


@cache
def watched_factory(base):
    # Preserve the engine's connection class and any temporary transaction guard.
    class Connection(base):
        deserializing = False

        def deserialize(self, *args, **kwargs):
            # SQLite loads the image through an internal ATTACH of the same schema.
            self.deserializing = True
            try:
                return super().deserialize(*args, **kwargs)
            finally:
                self.deserializing = False

        def set_authorizer(self, guard):
            def both(*args):
                decision = self.observe(*args)
                return guard(*args) if decision == sqlite3.SQLITE_OK else decision
            super().set_authorizer(both if guard is not None else self.observe)
    return Connection


class Watch:
    parsing = last = None

    def __init__(self, stack):
        self.errors = []
        self.pending = {}
        self.expected = ContextVar("expected_open", default=None)
        self.count = 0
        self.short_bot_timers = 0
        sys.addaudithook(self.audit)
        loop = asyncio.get_running_loop()
        if loop.get_task_factory() is not None:
            raise RuntimeError("expected a fresh worker loop")
        loop.set_task_factory(self.child)
        stack.callback(loop.set_task_factory, None)
        self.timers = None
        call_at = loop.call_at

        def arm(*args, **kwargs):
            # This worker loop runs one client at a time. asyncio's call_later
            # delegates to call_at, including calls with an empty context.
            timer = call_at(*args, **kwargs)
            if self.timers is not None:
                self.timers.append(timer)
            return timer
        stack.enter_context(patch.object(loop, "call_at", arm))

    def start_client(self, factory, **kwargs):
        self.timers = []
        return factory(**kwargs)

    def cancel_timers(self):
        now = asyncio.get_running_loop().time()
        for timer in self.timers:
            # The list also retains timers that already fired or were cancelled.
            if timer._scheduled and not timer.cancelled() and timer.when() - now < 60:
                module = getattr(timer._callback, "__module__", None) or ""
                if module.partition(".")[0] in BOT_PACKAGES:
                    self.short_bot_timers += 1
            timer.cancel()
        self.timers.clear()

    async def close_client(self, client):
        # Stop callbacks before close can yield, then catch any armed during close.
        self.cancel_timers()
        try:
            await client.close()
        finally:
            self.cancel_timers()
            self.timers = None

    def owner(self):
        if request := wire.current.get():
            return request
        # A game-free refusal deliberately discards its context. Retain proof
        # ownership on the task without restoring any game or interaction state.
        try:
            task = asyncio.current_task()
            return self.parsing or getattr(task, "proof_request", None)
        except RuntimeError:
            return None

    def fail(self, reason, req=None):
        req = req or self.owner()
        self.errors.append(reason)
        requests = (req,) if req else tuple(self.pending.values())
        if requests:
            for owner in requests:
                print("isolation", owner.row["scenario"], owner.row["step"], reason)
        elif self.last:
            print("isolation", *self.last, "after end of last dispatched request", reason)
        else:
            print("isolation worker 0", reason)

    def child(self, loop, coro, **kwargs):
        task = asyncio.Task(coro, loop=loop, **kwargs)
        if req := self.owner() or task.get_context().get(wire.current):
            task.proof_request = req
            req.children.add(task)
            if req.closed:
                self.fail("child scheduled after drain", req)
        return task

    def audit(self, event, args):
        if event != "sqlite3.connect":
            return
        if self.expected.get() is not args[0] or args[0] is None:
            self.fail("unwatched SQLite open")
            raise RuntimeError("unwatched SQLite open")
        self.expected.set(None)
        self.count += 1

    def open(self, connect, database, *args, **kw):
        kw["factory"] = watched_factory(kw.get("factory", sqlite3.Connection))
        # A cached statement can run under a different request without authorizing again.
        if self.owner() or not (str(database) == ":memory:" or "?mode=ro" in str(database)):
            kw["cached_statements"] = 0
        token = self.expected.set(database)
        try:
            db = connect(database, *args, **kw)
            if self.expected.get() is not None:
                self.fail("missing SQLite audit event")
                db.close()
                raise RuntimeError("missing SQLite audit event")
            return db
        finally:
            self.expected.reset(token)

    def access(self):
        req = self.owner()
        if req and (req.closed or req.late) and not getattr(req, "late_access", False):
            req.late_access = True
            self.fail("database access after dispatch drain", req)
        return req
