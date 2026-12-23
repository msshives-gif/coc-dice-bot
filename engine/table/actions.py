"""The only transaction boundary for a journal action."""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from typing import Literal, Protocol

from engine.rolling.dice import listen, roll_dice
from engine.storage import campaigns
from engine.storage.connection import PathLike, get_conn, using_connection
from engine.storage.one_tx import Shared, one_tx
from engine.table import contracts, results
from engine.table.confirmation import Button, OfferButton
from engine.table.journal import ChangedOffer, InvalidSource, Journal, JournalError, closed, version_of
from engine.table.records import (
    About, Answer, Call, Confirmation, Dice, Expect, Made, Need, Offer, Options, Outcome, Place,
    Request, Rules, Subject, Throw, Version, Viewer, in_time,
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
    def _require_transaction(self):
        _require_lock(self._conn)

    def cursor(self):
        return self._conn.cursor(factory=_Cursor)

    def execute(self, sql, *args):
        _require_lock(self._conn)
        if sql.lstrip()[:5].upper() == "BEGIN":
            return super().execute(sql, *args)
        return self.cursor().execute(sql, *args)

    def executemany(self, *args):
        return self.cursor().executemany(*args)


_running = ContextVar("journal_running", default=False)


@contextmanager
def _guard(conn: sqlite3.Connection):
    """Keep transaction control with one_tx. Nested writers use SQLITE_SAVEPOINT."""
    def authorize(operation, *args):
        if operation == sqlite3.SQLITE_TRANSACTION or not conn.in_transaction:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorize)
    active = [True]
    token = _running.set(active)
    try:
        yield _Locked(conn)
    finally:
        active.clear()
        _running.reset(token)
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
            if getattr(inner, "_journal_failed", False):
                raise JournalError("A journal operation failed during preview")
    finally:
        _require_lock(conn)
        try:
            conn.execute("ROLLBACK TO journal_preview")
            conn.execute("RELEASE journal_preview")
        except sqlite3.DatabaseError as exc:
            raise LostTransaction("The preview savepoint was lost") from exc


@dataclass(frozen=True)
class Context:
    """Read side of an action, available before granting access to dice."""
    tx: Shared
    request: Request
    now: int
    rules: Rules
    sheet: contracts.Values | None
    scope: contracts.EventScope | None = None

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


class _PreviewDice(JournalError):
    """The writer went past the point where it previously asked a question."""


class Preview(Protocol):
    def __call__(self, context: Context) -> tuple[Expect, Need] | None:
        """Read present state under the lock and rebuild all terms, including the displayed values."""
        ...


def preview_input(context: Context, write: Callable[[Call], Outcome], expect: Expect) -> tuple[Expect, Need] | None:
    """Ask a form writer for its current terms. Discard any provisional edits."""
    def no_dice(count, sides):
        raise _PreviewDice("A preview cannot roll")

    req = replace(context.request, expect=expect)
    if getattr(context.tx, "_preview_request", None) != context.request:
        raise JournalError("Preview outside its authorized request")
    context.tx._journal_request = req
    journal = Journal(context.tx, req, context.now, context.rules.version, scope=context.scope)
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
        elif ref.kind == "contest":
            row = results.contest(context.tx, ref.id, context.now)
            actual = row.version if row else None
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
        _refuse("sheet" if action.kind == "start_test" else "unavailable")
    if action.test is not None and not tx.execute("""
            SELECT 1 FROM tests WHERE test_id=? AND roller=? AND channel=? AND
            (character_id IS ? OR (? IS NULL AND NOT EXISTS
                (SELECT 1 FROM characters WHERE character_id=tests.character_id)))
            """, (action.test, req.actor, req.channel, action.character, action.character)).fetchone():
        if tx.execute("SELECT 1 FROM tests WHERE test_id=? AND channel<>?",
                      (action.test, req.channel)).fetchone():
            _refuse("channel")
        _refuse("unavailable")


def _invitation(tx: Shared, req: Request, now: int):
    """After receipt lookup, both entry points observe the same refusal order."""
    number = req.action.contest
    match = results.contest(tx, number, now)
    if match is None:
        _refuse("not_found")
    if match.channel != req.channel:
        _refuse("channel")
    _authorize(tx, req)
    if match.state == "answered":
        current = results.read_result(tx, About("contest", number), now)
        raise _Cancel(Outcome("refused", "already_answered", tests=(match.first, match.second),
                              contests=(number,), current=current))
    if match.may != "others":
        _refuse("unavailable")
    if req.actor == match.starter:
        _refuse("starter")
    if match.state == "expired":
        _refuse("expired")
    if match.state != "open" or Version("contest", number, match.version) not in req.expect.versions:
        _refuse("out_of_date")
    current = results.position(tx, About("contest", number), now)
    if not current.reads:
        raise _Cancel(Outcome("refused", "unknown", current=current.result))
    opener = current.histories[0]
    return match, Version("test", opener.id, opener.version)


def _validate_results(tx, tests, contests, now):
    # Each compared position covers both histories and the contest in one evaluation.
    written = [About("test", n) for n in tests]
    written.extend(About("contest", n) for n in contests)
    checked = set()
    for about in written:
        if about in checked:
            continue
        state = results.position(tx, about, now)
        if not state.reads:
            raise results.InvalidResult(f"Unreadable write to {about}")
        for test in state.histories:
            checked.add(About("test", test.id))
        if state.contest:
            checked.add(About("contest", state.contest.id))


def _valid_id(value):
    return type(value) is int and 0 < value < 2**63


def _receipt(outcome: Outcome, metadata) -> str:
    made = outcome.made
    if (outcome.status != "done" or outcome.need is not None or outcome.confirmation is not None
            or not isinstance(outcome.redraw, tuple)
            or not all(isinstance(tag, str) and tag.strip() for tag in outcome.redraw)
            or not isinstance(made, Made) or (made.character is not None and not _valid_id(made.character))
            or not isinstance(made.rows, dict)
            or any(not isinstance(name, str) or not name.strip() or not isinstance(rows, dict)
                   or not all(_valid_id(k) and _valid_id(v) for k, v in rows.items())
                   for name, rows in made.rows.items())):
        raise JournalError("Invalid completed outcome")
    encoded = json.dumps(dict(status=outcome.status, tests=outcome.tests, contests=outcome.contests,
                              events=outcome.events, made=asdict(made), redraw=outcome.redraw, **metadata))
    if _replay(encoded) != Outcome("replayed", tests=outcome.tests, contests=outcome.contests,
                                   events=outcome.events, made=made, redraw=outcome.redraw):
        raise JournalError("Cannot reconstruct completed outcome")
    return encoded


def _replay(receipt: str) -> Outcome:
    saved = json.loads(receipt)
    if saved.get("status") == "refused":
        return Outcome("refused", why=saved["why"], close_question=saved["close_question"])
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


def _include(expect: Expect, shown: Offer | OfferButton) -> Expect:
    if isinstance(shown, OfferButton):
        reads, until = (shown.target,), None
    else:
        reads, until = shown.reads, shown.until
    deadlines = (d for d in (expect.until, until) if d is not None)
    return replace(expect, versions=tuple(dict.fromkeys((*expect.versions, *reads))),
                   until=min(deadlines, default=None))


def _resolve(context: Context, about: About, shown: Offer | OfferButton | Button, place: Place) -> Offer:
    """Requote under the write lock, comparing with the original display."""
    if isinstance(shown, Offer):
        results.check_selector(shown)
    viewer = Viewer(context.request.actor, context.request.action.character)
    expired = set()
    declined = []
    try:
        available = results.offers_for(context.tx, about, viewer, place, context.now, context.request.channel,
                                       expired=expired, declined=declined)
    except results.DuplicateOfferKey as exc:
        logging.getLogger(__name__).exception("Invalid offers for %s", about)
        available = exc.available
    for item in available:
        if isinstance(shown, Button):
            # Reconstruct a candidate for the confirmation fingerprint below.
            if item.key == shown.offer:
                return item
            continue
        if item.key == shown.key:
            if isinstance(shown, OfferButton):
                if shown.matches(about, item):
                    return item
            elif item == shown:
                return item
    key = shown.offer if isinstance(shown, Button) else shown.key
    if isinstance(shown, OfferButton):
        for item in declined:
            if item.immediate and item.key == key and shown.matches(about, item):
                redraw = (f"test:{about.id}",) if item.price and place == "channel" else ()
                raise _Cancel(Outcome("refused", why=item.unavailable, redraw=redraw))
    _refuse("expired" if key in expired else "out_of_date")


def _offer(context: Context, quote: Quote | None, shown: Offer | OfferButton | Button | None, place: Place) -> Offer | None:
    action = context.request.action
    if not action.offer:
        if quote is not None or shown is not None:
            raise JournalError("A quote requires an offer")
        return None
    seen = context.request.expect.versions
    if action.test is not None and not isinstance(shown, Button) and not any(
            v.kind == "test" and v.id == action.test for v in seen):
        _refuse("out_of_date")
    if shown is not None:
        if action.test is None or (shown.offer if isinstance(shown, Button) else shown.key) != action.offer:
            raise JournalError("An offer needs a test")
        offer = _resolve(context, About("test", action.test), shown, place)
    else:
        if action.test is not None and context.tx.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND contest_id IS NOT NULL", (action.test,)).fetchone():
            _refuse("out_of_date")
        offer = quote(context) if quote else None
    if offer is None:
        _refuse("unavailable")
    results.check_selector(offer)
    if not in_time(context.now, offer.until):
        _refuse("expired")
    if offer.unavailable is not None:
        _refuse(offer.unavailable)
    # A compact button's remaining reads are checked after resolving its digest.
    if not isinstance(shown, (OfferButton, Button)) and (
            not set(offer.reads).issubset(seen) or (action.test is None and not offer.reads)):
        _refuse("out_of_date")
    return replace(offer, price=tuple(dict(entry) for entry in offer.price))


class _Input(Exception):
    """Leave the read of a form's terms without keeping any provisional writes."""


def inspect_button(path: PathLike, request: Request, button: OfferButton, place: Place, *,
                   clock: Callable[[], float] = time.time) -> Offer | Outcome:
    """Check a form opener with the same precedence as submission."""
    about = button.about
    invitation = about.kind == "contest"
    action = replace(request.action, test=None if invitation else about.id,
                     contest=about.id if invitation else None, offer="" if invitation else button.key)
    request = replace(request, action=action, expect=_include(request.expect, button))
    try:
        return run(path, request, None, shown=button, place=place, clock=clock)
    except _Input as prompt:
        return prompt.args[0]


def _close_question(tx, request, scope, result, before):
    """The runner alone may persist a mark on a refused action."""
    if (getattr(tx, "_journal_failed", False) or not scope or not _valid_id(result.close_question)
            or result != Outcome("refused", why=result.why, close_question=result.close_question)
            or result.close_question != scope.question or tx.total_changes != before):
        raise JournalError("Unexpected write on refusal")
    mark = tx.execute("""
        UPDATE questions SET status='stale', answered_by=?, answer=?,
            ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
        WHERE question_id=? AND status='open'
    """, (request.actor, result.why, scope.question))
    if mark.rowcount != 1 or tx.total_changes != before + 1:
        raise JournalError("Expected one open question")


def run(path: PathLike, request: Request, write: Callable[[Call], Outcome] | None, *,
        confirm: Button | None = None, preview: Preview | None = None, quote: Quote | None = None,
        shown: Offer | OfferButton | Button | None = None, place: Place = "channel",
        lookup: VersionLookup | None = None, clock: Callable[[], float] = time.time,
        dice: Dice = roll_dice) -> Outcome:
    """Run a synchronous writer. The preview callback must read the present
    state, including all conditions and numbers, from the locked database.
    """
    if _running.get():
        raise RuntimeError("Nested writers must use the existing call")
    try:
        with get_conn(path) as conn:
            if isinstance(conn, Shared) or conn.in_transaction:
                raise RuntimeError("Nested writers must use the existing call")
            with one_tx(conn), _guard(conn) as tx, using_connection(path, tx):
                if saved := recorded(tx, request.request):
                    return saved
                if confirm and (confirm.actor != request.actor or confirm.channel != request.channel):
                    _refuse("unavailable")
                if confirm and (saved := answered(tx, confirm)):
                    return saved
                if isinstance(shown, Button) and shown != confirm:
                    _refuse("unavailable")
                now = int(clock())
                invitation = None
                scope = None
                if isinstance(request.action.contest, int):
                    with _preview(conn, path, request) as reader:
                        invitation, opener = _invitation(reader, request, now)
                    # Rebuild the same dependencies under lock when confirming. A change
                    # to the opening reading need not change the invitation itself.
                    expect = request.expect
                    if opener not in expect.versions:
                        request = replace(request, expect=replace(expect, versions=(*expect.versions, opener)))
                else:
                    action = request.action
                    if (action.kind != "start_test" and action.test is None and action.contest is None
                            and not action.offer and contracts.current().event_scope is not None):
                        with _preview(conn, path, request) as reader:
                            scope = contracts.event_scope(reader, request)
                    if scope is None:
                        _authorize(tx, request)
                metadata = {}
                if scope and request.campaign is not None and contracts.current().campaign_gm_role:
                    role = campaigns.role(tx, request.campaign, request.actor)
                    scope = replace(scope, authority=role or "anyone")
                    metadata = dict(campaign=request.campaign, actor=request.actor, role=role, action=action.kind,
                                    characters=scope.subjects(action.character), question=scope.question)
                if confirm and not in_time(now, confirm.until):
                    _refuse("expired")
                if not confirm and not in_time(now, request.expect.until):
                    _refuse("expired")
                character = request.action.character
                with _preview(conn, path, request) as reader:
                    rules = contracts.rules_in_force(reader, request.campaign, character)
                    opening = contracts.action_sheets(reader, request, scope)
                    sheet = opening.get(character)
                if metadata:
                    metadata["rules_version"] = rules.version
                context = Context(tx, request, now, rules, sheet, scope)
                def check_expected(current):
                    def read_version(_tx, kind, number):
                        with _preview(conn, path, current.request) as reader:
                            return lookup(reader, kind, number)

                    if not matches(current, current.request.expect, read_version if lookup else None):
                        _refuse("out_of_date")

                if not confirm or invitation or shown:
                    check_expected(context)
                test = request.action.test
                if request.action.offer and test is not None and tx.execute(
                        "SELECT 1 FROM tests WHERE replaces=?", (test,)).fetchone():
                    _refuse("out_of_date")
                if request.action.offer and test is not None and closed(tx, test):
                    _refuse("closed")
                offer = None
                if shown:
                    with _preview(conn, path, request) as reader:
                        reading = replace(context, tx=reader)
                        if invitation:
                            resolved = _resolve(reading, About("contest", invitation.id), shown, place)
                        else:
                            offer = resolved = _offer(reading, quote, shown, place)
                    if isinstance(shown, (OfferButton, Button)):
                        expect = request.expect
                        if isinstance(shown, Button):
                            candidate = OfferButton.shown(About("test", test), resolved)
                            expect = _include(expect, candidate)
                            action = replace(request.action, data=dict(request.action.data, digest=candidate.digest))
                            request = replace(request, action=action)
                        request = replace(request, expect=_include(expect, resolved))
                        context = replace(context, request=request)
                        check_expected(context)
                        if write is None and isinstance(shown, OfferButton):
                            raise _Input(resolved)
                if write is None:
                    raise JournalError("Missing writer")
                if offer and offer.number and type(request.action.number) is not int:
                    _refuse("number")
                confirmed = None
                changed = False
                if confirm:
                    try:
                        with _preview(conn, path, request) as inner:
                            terms = preview(replace(context, tx=inner)) if preview else None
                    except _PreviewDice:
                        if request.action.kind != "start_test" and not shown:
                            raise
                        _refuse("out_of_date")
                    if terms is None:
                        if request.action.kind == "start_test" or shown:
                            _refuse("out_of_date")
                        _refuse("unavailable")
                    expect, need = terms
                    confirmed = context.confirmation(expect, need, until=confirm.until, prompt=confirm.prompt)
                    changed = Button.shown(confirmed) != confirm
                    request = replace(request, expect=expect)
                    context = replace(context, request=request)
                    check_expected(context)
                if not shown:
                    with _preview(conn, path, request) as reader:
                        offer = _offer(replace(context, tx=reader), quote, None, place)
                    if offer and offer.number and type(request.action.number) is not int:
                        _refuse("number")
                offered = offer.price if offer else None
                if changed and (invitation or shown):
                    _refuse("out_of_date")
                if confirmed and offered is not None and confirmed.need.price != offered:
                    raise ChangedOffer(test)
                if confirmed and changed:
                    fresh = context.confirmation(request.expect, confirmed.need, offer=offer)
                    raise _Cancel(Outcome("needs", why="out_of_date", need=confirmed.need, confirmation=fresh))
                agreed = tuple(dict(item) for item in confirmed.need.price) if confirmed else None

                throws = []

                def throw(count: int, sides: int) -> list[int]:
                    with listen(None):  # recorded once below, including an injected source
                        faces = dice(count, sides)
                    if count < 1 or len(faces) != count or any(type(f) is not int or not 1 <= f <= sides for f in faces):
                        raise InvalidSource("Invalid dice")
                    throws.append(Throw(sides, tuple(faces)))
                    return faces

                tx._journal_request = request
                tx._journal_reader = lambda: _preview(conn, path, request)
                journal = Journal(tx, request, now, rules.version, lambda: tuple(throws), scope)
                call = Call(request.request, request.actor, request.channel, request.action, request.expect,
                            request.campaign, rules=rules, now=now, confirmed=confirmed,
                            dice=throw, journal=journal, tx=tx)
                before = conn.total_changes
                # Even changes not counted by SQLite (such as DDL) must not escape
                # a refusal. Apply the one permitted mark outside this savepoint.
                can_close = scope and scope.question is not None
                with (one_tx(tx) if can_close else nullcontext()) as attempt:
                    with listen(lambda sides, faces: throws.append(Throw(sides, faces))):
                        result = write(call)
                    _require_lock(conn)
                    if attempt and result.close_question is not None:
                        attempt.discard()
                if result.close_question is not None:
                    _close_question(tx, request, scope, result, before)
                    receipt = json.dumps(dict(status="refused", why=result.why, close_question=result.close_question,
                                              **metadata))
                    tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                               (request.request, receipt, now, confirm.encode() if confirm else None))
                    if conn.total_changes != before + 2:
                        raise JournalError("Unexpected write on refusal")
                    return result
                if result.status == "refused":
                    raise _Cancel(result)
                if result.status == "needs":
                    if throws or confirmed or result.need is None:
                        raise JournalError("Invalid confirmation request")
                    if offered is not None and result.need.price != offered:
                        raise ChangedOffer(test)
                    parts = context.confirmation(request.expect, result.need, offer=offer)
                    if invitation:
                        parts = replace(parts, until=min(parts.until, invitation.until))
                    raise _Cancel(replace(result, confirmation=parts))
                if result.status != "done":
                    raise JournalError("Unexpected outcome status")
                if any(not isinstance(ids, tuple) or not all(map(_valid_id, ids))
                       for ids in (result.tests, result.events, result.contests)):
                    raise JournalError("Invalid completed outcome IDs")
                if offer and offer.confirm and not confirmed:
                    raise JournalError("Offer requires confirmation")

                written, matches_written = journal.prepare(tuple(throws))
                with _preview(conn, path, request) as reader:
                    _validate_results(reader, written, matches_written, now)
                after = None
                if scope or (sheet and tx.execute("SELECT 1 FROM events WHERE request=? AND pays IS NOT NULL",
                                                  (request.request,)).fetchone()):
                    with _preview(conn, path, request) as reader:
                        closing = contracts.action_sheets(reader, request, scope)
                        after = closing if scope else closing[character]
                tests, events, contests = journal.check(offered, opening if scope else sheet, agreed, after)
                result = replace(result, tests=tests, events=events, contests=contests)
                _require_lock(conn)
                tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                           (request.request, _receipt(result, metadata), now, confirm.encode() if confirm else None))
        return result
    except _Cancel as stop:
        if (stop.outcome.why in ("out_of_date", "expired", "closed")
                and (request.action.test is not None or isinstance(request.action.contest, int))):
            with get_conn(path) as reader:
                about = (About("contest", request.action.contest) if isinstance(request.action.contest, int)
                         else About("test", request.action.test))
                state = results.position(reader, about, now)
                return replace(stop.outcome, current=state.comparison or state.result)
        return stop.outcome


def start_test(path: PathLike, request: Request, subject: Subject | str, options: Options, *,
               contest: int | Literal["open"] | None = None, replaces: int | None = None,
               shown: Offer | OfferButton | None = None, confirm: Button | None = None, place: Place = "channel",
               clock: Callable[[], float] = time.time, dice: Dice = roll_dice) -> Outcome:
    """Start a test or submit either kind of invitation answer to the same runner."""
    expect = request.expect
    if shown:
        expect = _include(expect, shown)
    elif isinstance(contest, int) and not any(v.kind == "contest" for v in expect.versions):
        expect = replace(expect, versions=(*expect.versions, Version("contest", contest, 1)))
    # The invitation selects the contest. The new side sets its own price.
    key = shown.key if shown and not isinstance(contest, int) else ""
    selection = subject if isinstance(subject, str) else asdict(subject)
    action = replace(request.action, kind="start_test", contest=contest, test=replaces,
                     offer=key, data=dict(subject=selection, options=options))

    def write(call):
        selected = subject
        if isinstance(selected, str):
            selected = contracts.resolve_subject(call, selected, call.character, call.action.number, "check")
            if isinstance(selected, Outcome):
                if selected.status != "refused":
                    raise JournalError("resolve_subject must return a subject or refusal")
                return selected
        outcome = contracts.start_test(call, selected, options, contest, replaces)
        if outcome.need and isinstance(subject, str):
            return replace(outcome, need=replace(outcome.need, subject=selected))
        return outcome

    return run(path, replace(request, action=action, expect=expect), write, shown=shown, place=place,
               preview=lambda ctx: preview_input(ctx, write, ctx.request.expect), confirm=confirm, clock=clock, dice=dice)


def answer(path: PathLike, request: Request, about: About, offer: Offer | OfferButton | Button, typed: Answer | None = None, *,
           place: Place = "channel", confirm: Button | None = None,
           clock: Callable[[], float] = time.time, dice: Dice = roll_dice) -> Outcome:
    """Submit the displayed key and terms. An invitation starts a new test."""
    typed = typed or Answer()
    if about.kind == "contest":
        if isinstance(offer, Button) or offer.key != "answer" or typed.subject is None:
            raise ValueError("Invitation requires an answer and a subject")
        return start_test(path, request, typed.subject, typed.options, contest=about.id, shown=offer,
                          confirm=confirm, place=place, clock=clock, dice=dice)
    restored = isinstance(offer, Button)
    if (isinstance(offer, Offer) and offer.immediate and any(v.kind == "sheet" for v in offer.reads)
            and sum(v.kind == "test" and v.id == about.id for v in offer.reads) == 1):
        # Full quotes follow the same comparison as their compact buttons.
        offer = OfferButton.shown(about, offer)
    key = offer.offer if restored else offer.key
    expect = request.expect if restored else _include(request.expect, offer)
    data = asdict(typed)
    if isinstance(offer, OfferButton):
        data["digest"] = offer.digest
    action = replace(request.action, kind="answer_p" if place == "private" else "answer",
                     test=about.id, contest=None, offer=key, number=typed.number, data=data)

    def write(call):
        return contracts.answer(call, about, key, typed)

    return run(path, replace(request, action=action, expect=expect), write, shown=offer, place=place,
               preview=lambda ctx: preview_input(ctx, write, ctx.request.expect), confirm=confirm, clock=clock, dice=dice)
