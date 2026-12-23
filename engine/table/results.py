"""Evaluate saved tests without storing a verdict or changing an invitation on expiry."""
from __future__ import annotations

import json
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from sqlite3 import Connection

from engine.storage.connection import PathLike, get_conn
from engine.storage.one_tx import Shared, one_tx
from engine.table import contracts
from engine.table.contracts import Reader
from engine.table.journal import Dependency, closed
from engine.table.records import (
    About, Comparison, Contest, Entry, Offer, Place, Position, Result, Test, Throw, Version, Viewer, in_time,
)


class Unreadable(ValueError):
    """The game cannot interpret a saved record."""


class UnknownVersion(Unreadable):
    """The input history is intact but the evaluator is unavailable."""

    def __init__(self, test: Test):
        super().__init__(test.id)
        self.history = (test,)


class InvalidResult(ValueError):
    """A callback returned an incomplete or inconsistent result."""


class DuplicateOfferKey(ValueError):
    """Report the game error while retaining the unambiguous choices."""

    def __init__(self, keys: tuple[str, ...], available: tuple[Offer, ...]):
        super().__init__("offers_for repeated " + ", ".join(keys))
        self.available = available


@contextmanager
def _snapshot(tx):
    # In a writer the lock already covers every query. A standalone reader also
    # needs to see both sides, the comparison and its offers at a single instant.
    own = isinstance(tx, Connection) and not tx.in_transaction
    if own:
        tx.execute("BEGIN")
    try:
        yield
    finally:
        if own:
            tx.rollback()


def contest(tx: Reader, number: int, now: int) -> Contest | None:
    row = tx.execute("""
        SELECT contest_id, version, state, first_test_id, second_test_id, starter, channel,
               may, until, first_post, second_post FROM contests WHERE contest_id=?
    """, (number,)).fetchone()
    if row is None:
        return None
    item = Contest(*row)
    if item.state == "open" and not in_time(now, item.until):
        return replace(item, state="expired")
    return item


def note_post(path: PathLike, number: int | None, test: int, channel: str, post: str) -> bool:
    """Record a successful channel send for the given side in its own transaction."""
    with get_conn(path) as conn:
        if isinstance(conn, Shared):
            raise RuntimeError("Post references belong after commit")
        with one_tx(conn) as tx:
            if number is None:
                return tx.execute("UPDATE tests SET post=? WHERE test_id=? AND channel=? AND contest_id IS NULL",
                                  (post, test, channel)).rowcount == 1
            changed = tx.execute("""
                UPDATE contests SET
                    first_post=CASE WHEN first_test_id=? THEN ? ELSE first_post END,
                    second_post=CASE WHEN second_test_id=? THEN ? ELSE second_post END
                WHERE contest_id=? AND channel=? AND ? IN (first_test_id, second_test_id)
            """, (test, post, test, post, number, channel, test))
            return changed.rowcount == 1


def _test(tx, number, *, imported=False):
    row = tx.execute("""
        SELECT test_id, roller, character_id, typed_name, subject, label, channel, rules_version,
               replaces, contest_id, last_roll_or_choice_at, created_at FROM tests WHERE test_id=?
    """, (number,)).fetchone()
    if row is None:
        raise Unreadable(number)
    history = []
    for version, kind, record, source, rereads, throws, at, chosen in tx.execute("""
            SELECT version, kind, record, source, rereads, throws, created_at, chosen
            FROM test_versions WHERE test_id=? ORDER BY version
            """, (number,)):
        rolls = tuple(Throw(r["sides"], tuple(r["faces"])) for r in json.loads(throws or "[]"))
        history.append(Entry(version, kind, json.loads(record), source, rereads, rolls, at, chosen))
    test = Test(*row, tuple(history))
    if not history or (not imported and test.last_roll_or_choice_at is None):
        raise Unreadable(number)
    return test


def _own(tx, test, now):
    value = contracts.read_result(tx, test, now, (None, None))
    if (not isinstance(value, Result) or value.test != test.id or value.version != test.version
            or not (type(value.passed) is bool or value.passed == "waiting")
            or not isinstance(value.word, str) or type(value.counts_as_failed) is not bool
            or not isinstance(value.closed, tuple) or not all(isinstance(d, Dependency) for d in value.closed)):
        raise InvalidResult("read_result must return the complete test result")
    if value.passed == "waiting":
        raise Unreadable(test.id)
    return replace(value, closed=closed(tx, test.id) + value.closed, counts_as_failed=not value.passed)


def _compare(tx, match, sides, now):
    result = contracts.read_result(tx, match, now, sides)
    if (not isinstance(result, Comparison) or result.contest != match.id
            or (result.state, result.version, result.until) != (match.state, match.version, match.until)
            or not isinstance(result.sides, tuple) or len(result.sides) != 2
            or any(actual is not original for actual, original in zip(result.sides, sides))
            or not isinstance(result.promised, tuple)
            or result.promised not in ((), ("first",), ("second",), ("first", "second"), ("second", "first"))):
        raise InvalidResult("read_result must return the complete comparison")
    if match.state in ("open", "expired"):
        if ("second" in result.promised or (result.winner, result.by, result.margin) != (None, None, None)):
            raise InvalidResult("Unanswered comparison has a verdict")
    elif result.winner == "gm":
        if result.by != "tie" or result.margin is not None:
            raise InvalidResult("Invalid tie")
    elif (result.winner not in ("first", "second") or not isinstance(result.by, str)
          or not result.by or result.by == "tie" or type(result.margin) is not int):
        raise InvalidResult("Incomplete verdict")
    final = tuple(replace(side, counts_as_failed=not side.passed or result.winner == other) if side else None
                  for side, other in zip(sides, ("second", "first")))
    return replace(result, sides=final)


def _position(tx, about, now):
    test = _test(tx, about.id) if about.kind == "test" else None
    number = test.contest if test else about.id
    if number is None:
        return Position(about, _own(tx, test, now), test, None, None,
                        (Version("test", test.id, test.version),), test.last_roll_or_choice_at, (test,), now)
    match = contest(tx, number, now)
    if (match is None or match.state not in ("open", "expired", "answered")
            or (match.state == "answered") != (match.second is not None)):
        raise Unreadable(number)
    records = tuple(test if test and test.id == n else _test(tx, n)
                    for n in (match.first, match.second) if n is not None)
    if (test and test.id not in (match.first, match.second)) or any(
            r.contest != number or r.channel != match.channel for r in records):
        raise Unreadable(number)
    try:
        first = _own(tx, records[0], now)
        second = _own(tx, records[1], now) if match.second is not None else None
    except UnknownVersion as exc:
        exc.history = records
        raise
    comparison = _compare(tx, match, (first, second), now)
    reads = (Version("contest", number, match.version),)
    result = comparison
    if test:
        result = comparison.sides[0 if test.id == match.first else 1]
        reads += tuple(Version("test", r.id, r.version) for r in records)
    return Position(about, result, test, match, comparison, reads,
                    max(r.last_roll_or_choice_at for r in records), records, now)


def position(tx: Reader, about: About, now: int) -> Position:
    """Evaluate local results before comparing them and assigning losses."""
    with _snapshot(tx):
        try:
            return _position(tx, about, now)
        except (Unreadable, json.JSONDecodeError) as exc:
            histories = exc.history if isinstance(exc, UnknownVersion) else ()
            if about.kind == "test":
                unknown = Result(about.id, None, "waiting", "unknown", False, (Dependency(None, "unknown"),), None)
                return Position(about, unknown, None, None, None, (), None, histories, now)
            missing = Comparison(about.id, "unknown", None, None, (None, None), (), None, None, None)
            return Position(about, missing, None, None, missing, (), None, histories, now)


def read_result(tx: Reader, about: About, now: int) -> Result | Comparison:
    """Read the current verdict for internal use. Callers control channel access."""
    return position(tx, about, now).result


def check_selector(offer: Offer) -> None:
    if offer.key == "answer":
        for field in ("price", "confirm", "number"):
            if getattr(offer, field):
                raise ValueError(f"Invitation answer cannot specify {field}")


def offers_for(tx: Reader, about: About, viewer: Viewer, place: Place, now: int, channel: str,
               *, expired: set[str] | None = None, declined: list[Offer] | None = None) -> tuple[Offer, ...]:
    """Return only applicable offers and require all comparison inputs in their versions."""
    with _snapshot(tx):
        state = position(tx, about, now)
        if not state.reads:
            return ()
        test, match = state.test, state.contest
        if test:
            if (test.channel != channel or test.roller != viewer.user or state.result.closed
                    or tx.execute("SELECT 1 FROM tests WHERE replaces=?", (test.id,)).fetchone()):
                return ()
        elif (match.channel != channel or match.state != "open" or match.starter == viewer.user
              or match.may != "others"):
            return ()
        offers = tuple(contracts.offers_for(tx, state, viewer, place, now))
        counts = Counter(item.key for item in offers)
        repeated = tuple(key for key, count in counts.items() if count > 1)
        found = []
        for offer in offers:
            if (not isinstance(offer, Offer) or not offer.key or not isinstance(offer.label, str)
                    or not offer.label.strip() or type(offer.number) is not bool or type(offer.confirm) is not bool):
                raise ValueError("Invalid choice from offers_for")
            check_selector(offer)
            if offer.key in repeated:
                continue
            if not set(state.reads).issubset(offer.reads):
                continue
            if test:
                if offer.may not in ("owner", "roller"):
                    continue
                if offer.may == "owner" or offer.price:
                    if viewer.character != test.character or not tx.execute(
                            "SELECT 1 FROM characters WHERE character_id=? AND owner=?",
                            (test.character, viewer.user)).fetchone():
                        continue
            elif offer.key != "answer" or offer.may != "anyone":
                continue
            if not in_time(now, offer.until):
                if expired is not None:
                    expired.add(offer.key)
            elif offer.unavailable is not None:
                if declined is not None:
                    declined.append(offer)
            else:
                found.append(offer)
        if repeated:
            raise DuplicateOfferKey(repeated, tuple(found))
        return tuple(found)
