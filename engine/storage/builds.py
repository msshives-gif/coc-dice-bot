"""A shared draft's live address, the identity behind one press, and sharings ended elsewhere."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


class Expired(Exception):
    """The displayed draft, message or run is no longer current."""


@dataclass(frozen=True)
class Build:
    character: int
    owner: str
    guild: str
    channel: str
    run: str
    screen: int
    message: str | None
    revision: int


def read(tx, character):
    row = tx.execute(
        "SELECT character_id, owner, guild, channel, run, screen, message, revision "
        "FROM open_builds JOIN characters USING(character_id) WHERE character_id=?", (character,)).fetchone()
    return Build(*row) if row else None


def start(tx, character, owner, guild, channel, request, *, reopen=False):
    old = read(tx, character)
    if (not guild or not channel or bool(old) != reopen
            or old and (old.guild, old.channel) != (str(guild), str(channel))
            or not tx.execute("SELECT 1 FROM live_characters WHERE character_id=? AND owner=?",
                              (character, str(owner))).fetchone()):
        raise Expired
    if old:
        # Never recycle the current run or roll it back to an earlier Discord request.
        if old.run == str(request) or old.run.isdecimal() and int(request) <= int(old.run):
            raise Expired
        tx.execute("DELETE FROM open_builds WHERE run=?", (old.run,))
    tx.execute("INSERT INTO open_builds(character_id, run, guild, channel, presser) VALUES (?,?,?,?,?)",
               (character, str(request), str(guild), str(channel), str(owner)))
    claim(tx, str(request), str(request), character, str(owner))
    return read(tx, character)


def claim(tx, request, run, character, actor):
    if not tx.execute("INSERT INTO build_presses VALUES (?,?,?,?) ON CONFLICT(request) DO NOTHING",
                      (request, run, character, actor)).rowcount:
        raise Expired


@dataclass
class Press:
    build: Build
    request: str
    actor: str
    guard: object
    claimed: bool = False
    closed: bool = False
    acknowledged: bool = False
    saved: bool = False
    # A committed decision can leave the sheet revision untouched. Retain its
    # receipt for a failed redraw independently of the sheet's saved flag.
    receipt: str = field(default="", init=False)

    def check(self, tx):
        if self.closed or read(tx, self.build.character) != self.build:
            raise Expired
        self.guard(tx, self.build.channel)
        if not self.claimed and tx.execute("SELECT 1 FROM build_presses WHERE request=?", (self.request,)).fetchone():
            raise Expired

    def before(self, tx):
        self.check(tx)
        if not self.claimed:
            claim(tx, self.request, self.build.run, self.build.character, self.actor)

    def outcome(self, tx):
        fresh = read(tx, self.build.character)
        if fresh and fresh.revision != self.build.revision:
            tx.execute("UPDATE open_builds SET presser=? WHERE run=?", (self.actor, self.build.run))
        return fresh

    def committed(self, fresh):
        self.claimed = True
        if not fresh:
            self.closed = self.saved = True
        else:
            self.saved |= self.build.revision != fresh.revision
            self.build = fresh


current: ContextVar[Press | None] = ContextVar("build_press", default=None)
_ending: ContextVar[list | None] = ContextVar("build_ending", default=None)


@dataclass(frozen=True)
class Ended:
    build: Build
    presser: str


def ending(tx, character):
    """Inside the write that ends a sharing from elsewhere, keep its card's address for one edit
    after the commit. A press on the card itself redraws its own card."""
    pending = _ending.get()
    press = current.get()
    if pending is None or not (build := read(tx, character)) or press and press.build.run == build.run:
        return
    row = tx.execute("SELECT presser FROM open_builds WHERE run=?", (build.run,)).fetchone()
    pending.append(Ended(build, row[0]))


@contextmanager
def collecting():
    """Gather the sharings one interaction ends. Only those whose run is gone were committed."""
    pending = []
    token = _ending.set(pending)
    try:
        yield pending
    finally:
        _ending.reset(token)


def gone(tx, ended):
    build = read(tx, ended.build.character)
    return not build or build.run != ended.build.run


@contextmanager
def outside_press():
    """Discord starts view timeout tasks during delivery. They must inherit no authority."""
    token = current.set(None)
    try:
        yield
    finally:
        current.reset(token)


def owner(actor, character=None):
    press = current.get()
    if not press:
        return actor
    if character is not None and character != press.build.character:
        raise Expired
    return int(press.build.owner)


def presser(actor):
    press = current.get()
    return press.actor if press else actor
