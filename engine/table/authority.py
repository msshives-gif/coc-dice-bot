"""Who may write: the shared rules runner's checks before a writer runs (engine/table/actions.py::run).

The owner of the acting sheet in the request's channel; an invitation's answerer (anyone but the starter, or the
people the contest names, engine/table/audience.py); a named follow-up's presser (the person the record it writes
on belongs to); and, after the writer, that a record the action touched changed
exactly when one of its events names it (one change across two records, engine/table/contracts.py::touches).
"""
from __future__ import annotations

import json

from engine.storage.one_tx import Shared
from engine.table import audience, results
from engine.table.journal import JournalError
from engine.table.records import About, Outcome, Request, Version


class Cancel(Exception):
    def __init__(self, outcome: Outcome):
        self.outcome = outcome


def _refuse(reason: str):
    raise Cancel(Outcome("refused", why=reason))


FOLLOW_UPS = ("answer", "answer_p", "inspect")  # presses of an offer on a test


def authorize(tx: Shared, req: Request) -> bool:
    """True when the presser is the test's roller, or the request is not about a test; False for a press of a
    test's offer by someone else, which only a named follow-up may be (follow_up, once the offer is known)."""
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
        if action.offer and action.kind in FOLLOW_UPS and tx.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND channel=?", (action.test, req.channel)).fetchone():
            return False
        _refuse("unavailable")
    return True


def follow_up(tx: Shared, req: Request, offer, roller: bool) -> None:
    """After the offer resolves under the lock: a named follow-up is pressed by the person its record belongs to
    (audience NAMED, read now) and written on that record alone; any other offer of a test by its roller."""
    if offer is None or offer.may != "named":
        if not roller:
            _refuse("unavailable")
        return
    people, _ = results.holder(tx, offer.sheet)
    if not audience.may(tx, audience.NAMED, audience.About(channel=req.channel, people=people), req.actor):
        _refuse("not_yours")
    if req.action.character != offer.sheet:
        _refuse("unavailable")  # a follow-up for the named record is written on that record, never another


def invitation(tx: Shared, req: Request, now: int):
    """After receipt lookup, both entry points observe the same refusal order."""
    number = req.action.contest
    match = results.contest(tx, number, now)
    if match is None:
        _refuse("not_found")
    if match.channel != req.channel:
        _refuse("channel")
    authorize(tx, req)
    if match.state == "answered":
        current = results.read_result(tx, About("contest", number), now)
        raise Cancel(Outcome("refused", "already_answered", tests=(match.first, match.second),
                              contests=(number,), current=current))
    try:
        rule, people, sheet = results.answerer(tx, match)
    except results.Unreadable:
        _refuse("unavailable")  # an answerer this version cannot read
    settle = req.action.offer == results.UNANSWERED
    if settle:
        # The starter settles a named contest that went unanswered in time, and only then (as nobody's sheet).
        if rule == audience.OTHERS or req.actor != match.starter or req.action.character is not None:
            _refuse("unavailable")
        if match.state != "expired":
            _refuse("unavailable")
    elif rule == audience.OTHERS:
        if req.actor == match.starter:
            _refuse("starter")
    else:
        campaign = tx.execute("SELECT campaign_id FROM tests WHERE test_id=?", (match.first,)).fetchone()
        # Not in_play and from any channel (checked above): the only refusal a named audience gives is not_yours.
        if not audience.may(tx, rule, audience.About(channel=match.channel, campaign=campaign and campaign[0],
                                                     actor=match.starter, people=people), req.actor):
            _refuse("not_yours")
        if sheet is not None and req.action.character != sheet:
            _refuse("unavailable")  # an answer for the named sheet is written on that sheet, never another
    if match.state == "expired" and not settle:
        _refuse("expired")
    if (match.state != ("expired" if settle else "open")
            or Version("contest", number, match.version) not in req.expect.versions):
        _refuse("out_of_date")
    current = results.position(tx, About("contest", number), now)
    if not current.reads:
        raise Cancel(Outcome("refused", "unknown", current=current.result))
    opener = current.histories[0]
    return match, Version("test", opener.id, opener.version)


def revisions(tx, characters):
    return {i: (row[0] if (row := tx.execute("SELECT revision FROM characters WHERE character_id=?",
                                              (i,)).fetchone()) else None) for i in characters}


def check_touched(tx, request, before, events):
    """One change across two records: a record the action touched changed exactly when one of its events names
    it, as the event's own character or a line's."""
    named = set()
    for character, lines in tx.execute(f"SELECT character_id, lines FROM events WHERE event_id IN "
                                       f"({','.join('?' * len(events))})", events).fetchall() if events else ():
        named.add(character)
        named.update(line.get("character") for line in json.loads(lines))
    for character, revision in before.items():
        changed = revisions(tx, (character,))[character] != revision
        if changed != (character in named):
            raise JournalError("A touched record changed without a line naming it" if changed
                               else "A line names a record that did not change")
