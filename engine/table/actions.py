"""The only transaction boundary for a journal action."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from typing import Protocol

from engine.rolling.dice import roll_dice
from engine.storage.connection import PathLike, get_conn, using_connection
from engine.storage.one_tx import Shared, one_tx
from engine.table import contracts
from engine.table.confirmation import Button
from engine.table.journal import ChangedOffer, Journal, JournalError, closed, version_of
from engine.table.records import (
    Call, Confirmation, Dice, Expect, Made, Need, Offer, Outcome, Request, Rules, Viewer,
)


class LostTransaction(JournalError):
    """SQLite discarded the action, including its write lock."""


def _require_lock(conn):
    if not conn.in_transaction:
        raise LostTransaction("The journal transaction ended inside the action")


class _Cursor(sqlite3.Cursor):
    # A cached statement can run without another call to the authorizer.
    def execute(self, *args):
        _require_lock(self.connection)
        return super().execute(*args)

    def executemany(self, *args):
        _require_lock(self.connection)
        return super().executemany(*args)


class _Locked(Shared):
    def cursor(self):
        return self._conn.cursor(factory=_Cursor)

    def execute(self, sql, *args):
        _require_lock(self._conn)
        if sql.lstrip()[:5].upper() == "BEGIN":
            return super().execute(sql, *args)
        return self.cursor().execute(sql, *args)

    def executemany(self, *args):
        return self.cursor().executemany(*args)


@contextmanager
def _guard(conn: sqlite3.Connection):
    """Keep transaction control with one_tx. Nested writers use SQLITE_SAVEPOINT."""
    def authorize(operation, *args):
        if operation == sqlite3.SQLITE_TRANSACTION or not conn.in_transaction:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorize)
    try:
        yield _Locked(conn)
    finally:
        conn.set_authorizer(None)


@contextmanager
def _preview(conn, path, request):
    # Keep this savepoint outside the game's stack of nested writers.
    conn.execute("SAVEPOINT journal_preview")
    try:
        inner = _Locked(conn)
        inner._preview_request = request
        with using_connection(path, inner):
            yield inner
    finally:
        _require_lock(conn)
        try:
            conn.execute("ROLLBACK TO journal_preview")
            conn.execute("RELEASE journal_preview")
        except sqlite3.DatabaseError as exc:
            raise LostTransaction("The preview savepoint was lost") from exc


def in_time(now: int, until: int | None) -> bool:
    """Both times are whole UTC epoch seconds. The final second counts."""
    return until is None or now <= until


@dataclass(frozen=True)
class Context:
    """Read side of an action, available before granting access to dice."""
    tx: Shared
    request: Request
    now: int
    rules: Rules
    sheet: contracts.Values | None

    def confirmation(self, expect: Expect, need: Need, *, until: int | None = None,
                     offer: Offer | None = None, prompt: int | None = None) -> Confirmation:
        req = self.request
        if until is None:
            until = self.now + 30 * 60
            if expect.until is not None:
                until = min(until, expect.until)
            if offer is not None and offer.until is not None:
                until = min(until, offer.until)
        if prompt is None:
            prompt = int.from_bytes(hashlib.sha256(req.request.encode()).digest()[:4], "big") or 1
        return Confirmation(req.action, req.actor, req.channel, req.campaign,
                            self.sheet.revision if self.sheet else None, self.rules.version,
                            expect, need, until, prompt)


class Preview(Protocol):
    def __call__(self, context: Context) -> tuple[Expect, Need] | None:
        """Read present state under the lock and rebuild all terms, including the displayed values."""
        ...


def preview_input(context: Context, write: Callable[[Call], Outcome], expect: Expect) -> tuple[Expect, Need] | None:
    """Ask a form writer for its current terms. Discard any provisional edits."""
    def no_dice(count, sides):
        raise JournalError("A preview cannot roll")

    req = replace(context.request, expect=expect)
    if getattr(context.tx, "_preview_request", None) != context.request:
        raise JournalError("Preview outside its authorized request")
    context.tx._journal_request = req
    journal = Journal(context.tx, req, context.now, context.rules.version)
    call = Call(req.request, req.actor, req.channel, req.action, expect, req.campaign,
                rules=context.rules, now=context.now, confirmed=None, dice=no_dice, journal=journal, tx=context.tx)
    result = write(call)
    if result.status == "needs" and result.need is not None:
        return expect, result.need
    return None


Quote = Callable[[Context], Offer | None]
VersionLookup = Callable[[Shared, str, int], int | None]


def matches(context: Context, expect: Expect, lookup: VersionLookup | None = None) -> bool:
    """Check every dependency. Unrecognized or missing records fail closed."""
    if not in_time(context.now, expect.until):
        return False
    for ref in expect.versions:
        if ref.kind == "test":
            actual = version_of(context.tx, ref.id)
        elif ref.kind == "sheet":
            if ref.id == context.request.action.character and context.sheet is not None:
                actual = context.sheet.revision
            else:
                row = context.tx.execute("SELECT revision FROM characters WHERE character_id=?", (ref.id,)).fetchone()
                actual = row[0] if row else None
        elif ref.kind == "rules":
            actual = context.rules.version
        elif lookup:
            actual = lookup(context.tx, ref.kind, ref.id)
        else:
            return False
        if actual is None or actual != ref.version:
            return False
    if expect.values:
        if context.sheet is None:
            return False
        sheet = {v.key: v.now for v in context.sheet.items if v.row is None}
        if not expect.values.items() <= sheet.items():
            return False
    return True


class _Cancel(Exception):
    def __init__(self, outcome: Outcome):
        self.outcome = outcome


def _refuse(reason: str):
    raise _Cancel(Outcome("refused", why=reason))


def _authorize(tx: Shared, req: Request) -> None:
    action = req.action
    if req.campaign is not None:
        _refuse("unsupported_authority")
    if action.character is not None and not tx.execute(
            "SELECT 1 FROM characters WHERE character_id=? AND owner=?",
            (action.character, req.actor)).fetchone():
        _refuse("unavailable")
    if action.test is not None and not tx.execute("""
            SELECT 1 FROM tests WHERE test_id=? AND roller=? AND channel=? AND character_id IS ?
            """, (action.test, req.actor, req.channel, action.character)).fetchone():
        _refuse("unavailable")


def _receipt(outcome: Outcome) -> str:
    return json.dumps(dict(status=outcome.status, tests=outcome.tests, contests=outcome.contests,
                           events=outcome.events, made=asdict(outcome.made), redraw=outcome.redraw))


def _replay(receipt: str) -> Outcome:
    saved = json.loads(receipt)
    made = saved["made"]
    rows = {name: {int(k): v for k, v in mapping.items()} for name, mapping in made["rows"].items()}
    return Outcome("replayed", tests=tuple(saved["tests"]), contests=tuple(saved["contests"]),
                   events=tuple(saved["events"]), made=Made(made["character"], rows),
                   redraw=tuple(saved["redraw"]))


def recorded(tx, request: str) -> Outcome | None:
    row = tx.execute("SELECT outcome FROM receipts WHERE request=?", (request,)).fetchone()
    return _replay(row[0]) if row else None


def answered(tx, button: Button) -> Outcome | None:
    row = tx.execute("SELECT outcome FROM receipts WHERE confirmation=?", (button.encode(),)).fetchone()
    return _replay(row[0]) if row else None


def _offer(context: Context, quote: Quote | None) -> Offer | None:
    action = context.request.action
    if not action.offer:
        if quote is not None:
            raise JournalError("A quote requires an offer")
        return None
    seen = context.request.expect.versions
    if action.test is not None and not any(v.kind == "test" and v.id == action.test for v in seen):
        _refuse("out_of_date")
    offer = quote(context) if quote else None
    if offer is None:
        _refuse("unavailable")
    if not in_time(context.now, offer.until):
        _refuse("expired")
    # matches() has already verified every version the caller saw against storage.
    if not set(offer.reads).issubset(seen) or (action.test is None and not offer.reads):
        _refuse("out_of_date")
    return replace(offer, price=tuple(dict(entry) for entry in offer.price))


def run(path: PathLike, request: Request, write: Callable[[Call], Outcome], *,
        confirm: Button | None = None, preview: Preview | None = None, quote: Quote | None = None,
        lookup: VersionLookup | None = None, clock: Callable[[], float] = time.time,
        dice: Dice = roll_dice) -> Outcome:
    """Run a synchronous writer. The preview callback must read the present
    state, including all conditions and numbers, from the locked database.
    """
    try:
        with get_conn(path) as conn:
            if isinstance(conn, Shared):
                raise RuntimeError("Nested writers must use the existing call")
            with one_tx(conn), _guard(conn) as tx, using_connection(path, tx):
                if saved := recorded(tx, request.request):
                    return saved
                if confirm and (confirm.actor != request.actor or confirm.channel != request.channel):
                    _refuse("unavailable")
                if confirm and (saved := answered(tx, confirm)):
                    return saved
                now = int(clock())
                _authorize(tx, request)
                if confirm and not in_time(now, confirm.until):
                    _refuse("expired")
                if not confirm and not in_time(now, request.expect.until):
                    _refuse("expired")

                character = request.action.character
                rules = contracts.rules_in_force(tx, request.campaign, character)
                sheet = None
                if character is not None:
                    sheet = contracts.read_values(tx, character, None, Viewer(request.actor, character),
                                                  "private", "rule")
                context = Context(tx, request, now, rules, sheet)
                confirmed = None
                changed = False
                if confirm:
                    with _preview(conn, path, request) as inner:
                        terms = preview(replace(context, tx=inner)) if preview else None
                    if terms is None:
                        _refuse("unavailable")
                    expect, need = terms
                    confirmed = context.confirmation(expect, need, until=confirm.until, prompt=confirm.prompt)
                    changed = Button.shown(confirmed) != confirm
                    request = replace(request, expect=expect)
                    context = replace(context, request=request)
                if not matches(context, request.expect, lookup):
                    _refuse("out_of_date")

                test = request.action.test
                if request.action.offer and test is not None and tx.execute(
                        "SELECT 1 FROM tests WHERE replaces=?", (test,)).fetchone():
                    _refuse("out_of_date")
                if request.action.offer and test is not None and closed(tx, test):
                    _refuse("closed")
                offer = _offer(context, quote)
                offered = offer.price if offer else None
                if confirmed and offered is not None and confirmed.need.price != offered:
                    raise ChangedOffer(test)
                if confirmed and changed:
                    fresh = context.confirmation(request.expect, confirmed.need, offer=offer)
                    raise _Cancel(Outcome("needs", why="out_of_date", need=confirmed.need, confirmation=fresh))
                agreed = tuple(dict(item) for item in confirmed.need.price) if confirmed else None

                rolled = False

                def throw(count: int, sides: int) -> list[int]:
                    nonlocal rolled
                    rolled = True
                    return dice(count, sides)

                tx._journal_request = request
                journal = Journal(tx, request, now, rules.version)
                call = Call(request.request, request.actor, request.channel, request.action, request.expect,
                            request.campaign, rules=rules, now=now, confirmed=confirmed,
                            dice=throw, journal=journal, tx=tx)
                result = write(call)
                _require_lock(conn)
                if result.status == "refused":
                    raise _Cancel(result)
                if result.status == "needs":
                    if rolled or confirmed or result.need is None:
                        raise JournalError("Invalid confirmation request")
                    if offered is not None and result.need.price != offered:
                        raise ChangedOffer(test)
                    parts = context.confirmation(request.expect, result.need, offer=offer)
                    raise _Cancel(replace(result, confirmation=parts))
                if result.status != "done":
                    raise JournalError("Unexpected outcome status")

                tests, events = journal.check(offered, sheet, agreed)
                result = replace(result, tests=tests, events=events)
                _require_lock(conn)
                tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                           (request.request, _receipt(result), now, confirm.encode() if confirm else None))
        return result
    except _Cancel as stop:
        return stop.outcome
