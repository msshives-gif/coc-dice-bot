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
from engine.storage import campaigns, questions
from engine.storage.connection import PathLike, get_conn, using_connection
from engine.storage.one_tx import Shared, one_tx
from engine.table import contracts, prompts, results
from engine.table.authority import (  # who may write: the runner's checks before the writer
    Cancel as _Cancel, _refuse, authorize as _authorize, check_touched as _check_touched, follow_up as _follow_up,
    check_choice as _check_choice, invitation as _invitation,
    revisions as _revisions, at_table,
)
from engine.table.confirmation import Button, OfferButton
from engine.table.journal import ChangedOffer, InvalidSource, Journal, JournalError, UnauthorizedRecord, closed, version_of
from engine.table.receipts import _receipt, _replay, _valid_id, answered, recorded
from engine.table.records import (
    About, Answer, Call, Choice, Confirmation, Dice, Expect, Made, Need, Offer, Options, Outcome, Place,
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
    active = [_Locked(conn)]
    token = _running.set(active)
    try:
        yield active[0]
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
    touches: tuple[int, ...] = ()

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
    journal = Journal(context.tx, req, context.now, context.rules.version, scope=context.scope,
                      touches=context.touches)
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
                                       expired=expired, declined=declined, resolving=True)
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
        withdrawn = results.unavailable_named(declined, key)
        if withdrawn and withdrawn.unavailable != "out_of_date":
            raise _Cancel(Outcome("refused", why=withdrawn.unavailable))
        for item in declined:
            if item.immediate and item.key == key and shown.matches(about, item):
                redraw = (f"test:{about.id}",) if item.price and place == "channel" else ()
                raise _Cancel(Outcome("refused", why=item.unavailable, redraw=redraw))
    _refuse("expired" if key in expired else "out_of_date")


def _names(context: Context, request: Request, place: Place) -> bool:
    """Whether the test offers this presser a named follow-up with the pressed key (so a stale one is out of date,
    not someone else's)."""
    action = request.action
    viewer = Viewer(request.actor, action.character)
    declined = []
    available = results.offers_for(context.tx, About("test", action.test), viewer, place, context.now,
                                   request.channel, declined=declined, resolving=True)
    return (any(item.key == action.offer and item.may in results.NAMED_AUDIENCES for item in available)
            or results.unavailable_named(declined, action.offer) is not None)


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
                     contest=about.id if invitation else None,
                     offer="" if invitation and button.key == "answer" else button.key)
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
    if (not questions.finish(tx, scope.question, "stale", request.actor, result.why)
            or tx.total_changes != before + 1):
        raise JournalError("Expected one open question")


def run(path: PathLike, request: Request, write: Callable[[Call], Outcome] | None, *,
        confirm: Button | None = None, preview: Preview | None = None, quote: Quote | None = None,
        shown: Offer | OfferButton | Button | None = None, place: Place = "channel",
        lookup: VersionLookup | None = None, clock: Callable[[], float] = time.time,
        dice: Dice = roll_dice, ask_only: bool = False, replacement: Callable | None = None, inside: Shared | None = None) -> Outcome:
    """Run a synchronous writer. The preview callback must read the present
    state, including all conditions and numbers, from the locked database.
    With ask_only, only a question may come of it: any other outcome is refused as out of date and undone.
    """
    if _running.get():
        raise RuntimeError("Nested writers must use the existing call")
    try:
        # A pending decision may already own the transaction. Its answer and this action
        # must commit together. Never implicitly borrow an unrelated writer's transaction.
        with (nullcontext(inside) if inside is not None else get_conn(path)) as conn:
            if inside is not None:
                inside._require_transaction()
                while isinstance(conn, Shared):
                    conn = conn._conn
            elif isinstance(conn, Shared) or conn.in_transaction:
                raise RuntimeError("Nested writers must use the existing call")
            with one_tx(conn), _guard(conn) as tx, using_connection(path, tx):
                if saved := recorded(tx, request.request):
                    return saved
                if confirm and (confirm.actor != request.actor or confirm.channel != request.channel):
                    _refuse("unavailable")
                if confirm and (saved := answered(tx, confirm)):
                    return saved
                if confirm and confirm.screen is not None and not prompts.matches(tx, confirm):
                    _refuse("unavailable")
                if isinstance(shown, Button) and shown != confirm:
                    _refuse("unavailable")
                now = int(clock())
                invitation = scope = None
                roller = True
                request = at_table(tx, request)
                action = request.action
                if contracts.current().event_scope is not None:
                    with _preview(conn, path, request) as reader:
                        scope = contracts.event_scope(reader, request)
                    tx._journal_scope = scope
                if isinstance(action.contest, int):
                    with _preview(conn, path, request) as reader:
                        invitation, opener = _invitation(reader, request, now, scope)
                    # Rebuild the same dependencies under lock when confirming. A change
                    # to the opening reading need not change the invitation itself.
                    expect = request.expect
                    if opener not in expect.versions:
                        request = replace(request, expect=replace(expect, versions=(*expect.versions, opener)))
                else:
                    with _preview(conn, path, request) as reader:
                        roller = _authorize(reader, request, scope)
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
                with _preview(conn, path, request) as reader:
                    touched = contracts.touches(reader, request)
                    revisions = _revisions(reader, touched)
                if None in revisions.values():
                    _refuse("unavailable")
                context = Context(tx, request, now, rules, sheet, scope, touched)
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
                            try:
                                offer = resolved = _offer(reading, quote, shown, place)
                            except _Cancel as refused:
                                if roller or refused.outcome.why not in ("out_of_date", "expired") or _names(
                                        reading, request, place):
                                    raise
                                _refuse("unavailable")  # someone else's control, as before named follow-ups
                            _follow_up(tx, request, offer, roller)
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
                if offer:
                    _check_choice(offer, request.action)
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
                    _follow_up(tx, request, offer, roller)
                    if offer:
                        _check_choice(offer, request.action)
                offered = offer.price if offer else None
                if changed and (invitation or shown):
                    _refuse("out_of_date")
                if confirmed and offered is not None and confirmed.need.price != offered:
                    raise ChangedOffer(test)
                if confirmed and changed:
                    # Asked again with the new terms; the old question is closed as replaced, under this lock.
                    fresh = context.confirmation(request.expect, confirmed.need, offer=offer)
                    prompts.replace_in(tx, confirm, request.request, request.actor, now)
                    return Outcome("needs", why="out_of_date", need=confirmed.need, confirmation=fresh)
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
                journal = Journal(tx, request, now, rules.version, lambda: tuple(throws), scope, touched)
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
                    if result.current is not None:  # only the runner can attach a public result
                        result = replace(result, current=None)
                    _require_lock(conn)
                    if attempt and result.close_question is not None:
                        attempt.discard()
                if ask_only and result.status != "needs":
                    _refuse("out_of_date")
                if result.close_question is not None:
                    _close_question(tx, request, scope, result, before)
                    receipt = json.dumps(dict(status="refused", why=result.why, close_question=result.close_question,
                                              **metadata))
                    tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                               (request.request, receipt, now, confirm.encode() if confirm else None))
                    if conn.total_changes != before + 2:
                        raise JournalError("Unexpected write on refusal")
                    if result.why == "replaced" and replacement is not None:
                        # The game supplies data only. Roll back even DDL in the callback, then let the
                        # runner create exactly one successor with the same subject and audience.
                        with _preview(conn, path, request) as reader:
                            snapshot = replacement(reader)
                            if not isinstance(snapshot, dict):
                                raise JournalError("Expected replacement terms")
                            encoded = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
                        key = questions.successor(tx, result.close_question, encoded)
                        if conn.total_changes != before + 3:
                            raise JournalError("Unexpected write on replacement")
                        return replace(result, successor=key)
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
                if touched:
                    with _preview(conn, path, request) as reader:
                        _check_touched(reader, request, revisions, events)
                if hasattr(tx, "_permanent_set"):
                    metadata["throws"] = tx._remaining_throws
                result = replace(result, tests=tests, events=events, contests=contests)
                _require_lock(conn)
                # The question this Confirm answered ends with its receipt, in this transaction.
                question = prompts.settle_in(tx, confirm, request.actor, request.request) if confirm else None
                if confirm and confirm.screen is not None and question is None:
                    raise JournalError("Missing open confirmation")
                if question is not None:
                    metadata = dict(metadata, confirm_question=question)   # not the campaign's own `question`
                tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                           (request.request, _receipt(result, metadata), now, confirm.encode() if confirm else None))
        return result
    except _Cancel as stop:
        if (stop.outcome.why in ("out_of_date", "expired", "closed")
                and (request.action.test is not None or isinstance(request.action.contest, int))):
            with (nullcontext(inside) if inside is not None else get_conn(path)) as reader:
                about = (About("contest", request.action.contest) if isinstance(request.action.contest, int)
                         else About("test", request.action.test))
                state = results.position(reader, about, now)
                return replace(stop.outcome, current=results.refusal_result(reader, state))
        return stop.outcome


def start_test(path: PathLike, request: Request, subject: Subject | str, options: Options, *,
               contest: int | Literal["open", "named"] | None = None, replaces: int | None = None,
               shown: Offer | OfferButton | None = None, confirm: Button | None = None, place: Place = "channel",
               clock: Callable[[], float] = time.time, dice: Dice = roll_dice, ask_only: bool = False) -> Outcome:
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
               preview=lambda ctx: preview_input(ctx, write, ctx.request.expect), confirm=confirm, clock=clock, dice=dice,
               ask_only=ask_only)


def answer(path: PathLike, request: Request, about: About, offer: Offer | OfferButton | Button, typed: Answer | None = None, *,
           place: Place = "channel", confirm: Button | None = None, inside: Shared | None = None,
           clock: Callable[[], float] = time.time, dice: Dice = roll_dice, ask_only: bool = False) -> Outcome:
    """Submit the displayed key and terms. An invitation starts a new test."""
    typed = typed or Answer()
    if typed.choice is not None and (not isinstance(typed.choice, Choice) or about.kind == "contest"):
        return Outcome("refused", why="out_of_date")
    if about.kind == "contest" and not isinstance(offer, Button) and offer.key.startswith(results.KIND):
        return _answer_kind(path, request, about.id, offer, place=place, confirm=confirm, clock=clock, dice=dice,
                            ask_only=ask_only)
    if about.kind == "contest":
        if isinstance(offer, Button) or offer.key != "answer" or typed.subject is None:
            raise ValueError("Invitation requires an answer and a subject")
        return start_test(path, request, typed.subject, typed.options, contest=about.id, shown=offer,
                          confirm=confirm, place=place, clock=clock, dice=dice, ask_only=ask_only)
    restored = isinstance(offer, Button)
    if (isinstance(offer, Offer) and offer.immediate and any(v.kind == "sheet" for v in offer.reads)
            and sum(v.kind == "test" and v.id == about.id for v in offer.reads) == 1):
        # Full quotes follow the same comparison as their compact buttons.
        offer = OfferButton.shown(about, offer)
    key = offer.offer if restored else offer.key
    expect = request.expect if restored else _include(request.expect, offer)
    # Keep the original answer in the confirmation fingerprint for existing number forms.
    number = typed.choice.value if typed.choice and type(typed.choice.value) is int else None
    data = dict(subject=asdict(typed.subject) if typed.subject else None, options=typed.options, number=number)
    if isinstance(offer, OfferButton):
        data["digest"] = offer.digest
    action = replace(request.action, kind="answer_p" if place == "private" else "answer",
                     test=about.id, contest=None, offer=key, number=number, choice=typed.choice, data=data)

    def write(call):
        return contracts.answer(call, about, key, typed)

    return run(path, replace(request, action=action, expect=expect), write, shown=offer, place=place, inside=inside,
               preview=lambda ctx: preview_input(ctx, write, ctx.request.expect), confirm=confirm, clock=clock, dice=dice,
               ask_only=ask_only)


def _answer_kind(path: PathLike, request: Request, contest: int, shown: Offer | OfferButton, *, place: Place,
                 confirm: Button | None, clock: Callable[[], float], dice: Dice, ask_only: bool = False) -> Outcome:
    """A kind of answer the game offered on the contest ("answer_<kind>"): the game writes the answering side."""
    kind = shown.key[len(results.KIND):]
    if not kind:
        raise ValueError("An answer kind needs a name")
    # The starter's "no answer" is written as nobody's: a side with no sheet, named for what it is.
    typed = "unanswered" if shown.key == results.UNANSWERED and request.action.character is None else None
    action = replace(request.action, kind="start_test", contest=contest, test=None, offer=shown.key,
                     typed_name=request.action.typed_name or typed, data=dict(answer=kind))

    def write(call):
        return contracts.answer_with(call, contest, kind)

    return run(path, replace(request, action=action, expect=_include(request.expect, shown)), write, shown=shown,
               place=place, preview=lambda ctx: preview_input(ctx, write, ctx.request.expect), confirm=confirm,
               clock=clock, dice=dice, ask_only=ask_only)
