"""A pending confirmation: the terms its question was asked on, kept so that a press after a restart reads them,
and how it ends (confirmed, cancelled, replaced by a newer question, or past its deadline).

When a shared screen asks before a write, it stores what the live button would need to ask again (the asker's
name and its terms, plain data) in a `question_records` row of kind `confirm`, under the button's own code. An open
row is found through the index on its channel (`questions_channel`); a settled one through its receipt, which names
it. A Confirm with no live view reads the row back; the runner then rebuilds the terms under its lock and compares
them with the fingerprint in the button, as it does for a live press, and closes the row in the transaction that
writes the receipt. A Cancel writes, under the lock, a receipt whose `confirmation` is the button's code and whose
outcome is cancelled (engine/table/receipts.py::answered finds it); a question asked again with new terms gets a
receipt of its own saying it was replaced. So a later press of an old button, before or after a restart, is told
what became of it.
"""
from __future__ import annotations

from dataclasses import replace as updated
import json
import time
from typing import NamedTuple

from engine.storage import builds
from engine.storage import questions
from engine.storage.connection import PathLike, get_conn
from engine.storage.one_tx import one_tx
from engine.table.confirmation import Button
from engine.table.receipts import answered
from engine.table.records import Outcome, in_time


class Asked(NamedTuple):
    asker: str            # the screen that asked (engine/discord/confirm.py::ASKERS)
    terms: dict           # what it needs to ask again, as plain JSON
    in_place: bool        # the question replaced the private screen it was asked from
    status: str = "open"  # the row's status: only an open question can still be confirmed
    ended: str | None = None  # how a closed one ended (its answer): "expired" when past its deadline


class Unreadable(ValueError):
    """A stored question of a shape this version cannot read: a newer version asked it."""


def _open(tx, button: Button):
    # The partial index questions_channel (channel_id, asked_at) WHERE status='open' serves this.
    return tx.execute(
        "SELECT question_id, snapshot, status, answer FROM question_records WHERE status='open' AND channel_id=? "
        "AND kind='confirm' AND user_id=? AND json_extract(CASE WHEN json_valid(snapshot) THEN snapshot END, '$.button')=? ORDER BY question_id DESC LIMIT 1",
        (button.channel, button.actor, button.encode())).fetchone()


def _settled(tx, button: Button):
    # A settled question is named by its receipt (the unique index receipts_confirmation), then read by its key.
    row = tx.execute("SELECT json_extract(outcome, '$.confirm_question') FROM receipts WHERE confirmation=?",
                     (button.encode(),)).fetchone()
    if not row or type(row[0]) is not int:
        return None
    return tx.execute("SELECT question_id, snapshot, status, answer FROM question_records WHERE question_id=? "
                      "AND kind='confirm'", (row[0],)).fetchone()


def _stale(tx, button: Button):
    # A question closed by the sweep or a refused Confirm has no receipt. Rare, so unindexed.
    return tx.execute(
        "SELECT question_id, snapshot, status, answer FROM question_records WHERE status='stale' "
        "AND kind='confirm' AND channel_id=? AND user_id=? AND json_extract(CASE WHEN json_valid(snapshot) THEN snapshot END, '$.button')=? "
        "ORDER BY question_id DESC LIMIT 1", (button.channel, button.actor, button.encode())).fetchone()


def _close(tx, button, status, actor, answer):
    if row := _open(tx, button):
        if not questions.finish(tx, row[0], status, None if actor is None else str(builds.presser(actor)), answer):
            raise RuntimeError("Expected one open confirmation")
        return row[0]
    return None


def _sweep(tx, channel, now):
    """Open questions of this channel past their button's deadline are stale: they can no longer be confirmed."""
    questions.close_matching(
        tx, "stale", "SELECT question_id FROM question_records WHERE status='open' AND channel_id=:channel "
        "AND kind='confirm' AND json_extract(CASE WHEN json_valid(snapshot) THEN snapshot END,"
        " '$.until') < :now", dict(channel=channel, now=now),
        answer="expired")


def for_screen(button: Button, asked: Asked | None) -> Button:
    """Bind exactly the terms the screen passed to the callback, independently of the wire fingerprint."""
    return updated(button, screen=json.dumps(asked, sort_keys=True, allow_nan=False))


def matches(tx, button: Button) -> bool:
    """After receipt lookup and before a fresh screen write, require one consistent open question."""
    rows = tx.execute(
        "SELECT question_id, snapshot, status, answer, audience, answered_by, ended_at FROM question_records "
        "WHERE status='open' AND channel_id=? AND user_id=? AND kind='confirm' AND "
        "json_extract(CASE WHEN json_valid(snapshot) THEN snapshot END, '$.button')=? LIMIT 2",
        (button.channel, button.actor, button.encode())).fetchall()
    if len(rows) != 1:
        return False
    row = rows[0]
    try:
        return (tuple(row[3:]) == (None, "actor", None, None)
                and json.loads(row[1]).get("until") == button.until
                and for_screen(button, _read(row, button)).screen == button.screen)
    except (Unreadable, ValueError, TypeError):
        return False


def remember(path: PathLike, button: Button, asked: Asked, *, clock=None) -> None:
    """Store the question before it is shown. Its audience is the person it was drawn for, in its channel."""
    snapshot = json.dumps(dict(button=button.encode(), until=button.until, asker=asked.asker, terms=asked.terms,
                               in_place=asked.in_place), sort_keys=True, separators=(",", ":"), allow_nan=False)
    with get_conn(path) as conn, one_tx(conn) as tx:
        _sweep(tx, button.channel, int((clock or time.time)()))
        if _open(tx, button) is None:      # the same question drawn again (a repeated delivery) keeps its row
            # The kind is stored for good (docs/code/stored-names.md).
            questions.ask(tx, "confirm", snapshot, "actor", user=button.actor, channel=button.channel)


def _read(row, button):
    try:
        saved = json.loads(row[1])
        asked = Asked(saved["asker"], saved["terms"], saved["in_place"], row[2], row[3])
        if (saved["button"] != button.encode() or not isinstance(asked.asker, str)
                or not isinstance(asked.terms, dict) or not isinstance(asked.in_place, bool)):
            raise ValueError("Unexpected stored question")
    except (ValueError, KeyError, TypeError) as exc:
        raise Unreadable(row[0]) from exc
    return asked


def recall(path: PathLike, button: Button) -> Asked | None:
    """The stored question of exactly this button: open, settled and named by its receipt, or stale without
    a receipt. None for a button no question was stored for (drawn before questions were stored, or never issued).
    Unreadable for a shape this version does not know."""
    with get_conn(path) as tx:
        row = _open(tx, button) or _settled(tx, button) or _stale(tx, button)
    return _read(row, button) if row else None


def settle_in(tx, button: Button, actor: str, answer: str) -> int | None:
    """In the runner's transaction, with its receipt: close the stored question its Confirm answered. Returns the
    question's number, which the receipt keeps so a second press finds it."""
    return _close(tx, button, "answered", actor, answer)


def replace_in(tx, button: Button, request: str, actor: str, now: int) -> None:
    """In the runner's transaction: the terms changed under this Confirm and a new question is asked instead. The
    old one is closed, and its receipt says it was replaced, so neither of its buttons claims anything else."""
    question = _close(tx, button, "stale", actor, "replaced")
    tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
               (request, json.dumps(dict(status="replaced", by=str(builds.presser(actor)), confirm_question=question)), now,
                button.encode()))


def replace(path: PathLike, button: Button, request: str, actor: str, *, clock=None) -> None:
    """replace_in for a question asked again outside the runner's transaction (a roll's offer asked anew)."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        if answered(tx, button) is None:
            replace_in(tx, button, request, actor, int((clock or time.time)()))


def acknowledge_sweep(path: PathLike, button: Button) -> bool:
    """Claim the one redraw of a swept question. Never reopen it or change its end or receipt."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = _stale(tx, button)
        return bool(row and _read(row, button).ended == "expired"
                    and questions.acknowledge_expiry(tx, row[0], button.actor))


def retire(path: PathLike, button: Button, actor: str, *, reason="withdrawn") -> bool:
    """Only the press that closes an open question may replace it with the refusal."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        if button.screen is not None and not matches(tx, button):
            return False
        return _close(tx, button, "stale", actor, reason) is not None


def cancel(path: PathLike, request: str, button: Button, *, clock=None) -> Outcome | None:
    """Record a Cancel under the lock. Returns what was already recorded for the prompt (its saved Confirm, an
    earlier Cancel, its replacement), or None when this press cancels it."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        if saved := answered(tx, button):
            return saved
        now = int((clock or time.time)())
        # The sweep may not have reached this open question. Preserve any earlier settlement.
        expired = not in_time(now, button.until)
        question = _close(tx, button, "stale" if expired else "withdrawn", None if expired else button.actor,
                          "expired" if expired else "cancel")
        if question is None:
            row = _stale(tx, button)
            return Outcome("refused", why=row[3] if row else "unavailable")
        if expired:
            return Outcome("refused", why="expired")
        tx.execute("INSERT INTO receipts(request, outcome, created_at, confirmation) VALUES (?, ?, ?, ?)",
                   (request, json.dumps(dict(status="cancelled", by=builds.presser(button.actor), confirm_question=question)),
                    now, button.encode()))
    return None
