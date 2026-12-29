"""Evaluate saved tests without storing a verdict or changing an invitation on expiry."""
from __future__ import annotations

import json
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from sqlite3 import Connection

from engine.table import shown_ids
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.storage.connection import PathLike, get_conn
from engine.storage.one_tx import Shared, one_tx
from engine.table import audience, contracts, recovery
from engine.table.audience import previous_holder
from engine.table.contracts import Reader
from engine.table.roster import roster
from engine.table.journal import KIND, NAMED_AUDIENCES, UNANSWERED, Dependency, closed  # noqa: F401
from engine.table.records import (
    About, ChoiceSpec, Comparison, Contest, Entry, Offer, Place, Position, Result, Test, Throw, Verdict, Version, Viewer, in_time,
)
from engine.text import refusals


def named_campaign(tx, sheet, test=None, contest=None, key=""):
    """Additional audience for a named invitation or free follow-up. Never grants a journal permit."""
    if contracts.current().named_campaign and sheet is not None:
        return contracts._read("named_campaign", tx, sheet, test, contest, key)


def answerer(tx: Reader, match: Contest) -> tuple[str, tuple[str, ...], int | None]:
    """Who may answer the contest: (audience, the people named, the named sheet or None). A named sheet's owner is
    read now, so a sheet that changed hands is answered by its new owner and a deleted one by nobody."""
    if match.may == audience.OTHERS:
        return audience.OTHERS, (), None
    rule, _, rest = match.may.partition(":")
    kind, _, value = rest.partition(":")
    if rule not in NAMED_AUDIENCES or kind not in ("sheet", "user") or not value:
        raise Unreadable(match.id)
    if kind == "user":
        return rule, (value,), None
    if not value.isdecimal():
        raise Unreadable(match.id)
    sheet = int(value)
    if contracts.current().commands.cast_invitations:
        origin, _ = test_subject(tx, match.first)
        player = roster(tx).player(origin.campaign, sheet)
        return rule, ((player,) if player else ()), sheet
    owner = tx.execute("SELECT owner FROM live_characters WHERE character_id=?", (sheet,)).fetchone()
    if rule == audience.NAMED and named_campaign(tx, sheet, contest=match.id) is not None:
        rule = audience.NAMED_OR_GM
    return rule, ((owner[0],) if owner else ()), sheet


def settlement(tx, match):
    """A game may assign a named invitation's timeout to current holders instead of its starter."""
    if contracts.current().unanswered_by and match.may != audience.OTHERS:
        return contracts._read("unanswered_by", tx, match)


def may_settle(tx, match, user):
    if assigned := settlement(tx, match):
        return audience.may(tx, audience.NAMED_OR_GM, assigned[0], user)
    return user == match.starter


def holder(tx: Reader, sheet: int) -> tuple[tuple[str, ...], str | None]:
    """The person a record belongs to, read now (a transferred record's new owner, a deleted one's nobody), and its
    name: (people, name)."""
    found = tx.execute("SELECT owner, name FROM characters WHERE character_id=?", (sheet,)).fetchone()
    return ((found[0],), found[1]) if found else ((), None)


def active(tx, campaign):
    if campaign is None:
        return True
    row = campaigns.record(tx, campaign)
    return bool(row and row[2] == "active")


def test_subject(tx, number):
    """The original actor and the current owner. A removed sheet leaves the actor, but no owner."""
    row = tx.execute("""
        SELECT t.channel, t.campaign_id, t.roller, c.owner, c.character_id, t.visibility
        FROM tests t LEFT JOIN characters c USING(character_id) WHERE t.test_id=?
    """, (number,)).fetchone()
    if not row:
        raise Unreadable(number)
    channel, campaign, roller, owner, sheet, visibility = row
    # With cast attribution the campaign records where the roll happened. The roller
    # and current holder still have to match, but neither needs a seat today.
    return audience.About(channel, campaign, roller, owner,
                          in_play=campaign is not None and not contracts.current().commands.cast_actions,
                          private=visibility != "public"), sheet


def invitation_refusal(tx, channel, campaign):
    """An invitation from a campaign stays local to its link. A standalone one needs no link."""
    if campaign is not None and contracts.current().commands.cast_actions:
        link = linked_channel(tx, channel)
        if not link or link[0] != campaign:
            return refusals.message("invitation_unlinked")


def unlinked(why):
    return (getattr(why, "code", None) is not None and contracts.current().commands.cast_actions
            and why.code == refusals.key("invitation_unlinked"))


def offer_refusal(tx, offer, subject, viewer, sheet, test):
    """Use the same audience for a fresh quote and the write. A charge still needs the payer's sheet."""
    rule = audience.ACTOR if offer.may == "roller" else offer.may
    if (test is not None and rule in (audience.ACTOR, audience.OWNER)
            and subject.actor != subject.owner and previous_holder(tx, test, viewer.user)):
        return audience.NOT_YOURS
    if rule in NAMED_AUDIENCES:
        if offer.price or offer.confirm or type(offer.sheet) is not int:
            raise ValueError("A named follow-up must be free, unconfirmed and name its record")
        people, _ = holder(tx, offer.sheet)
        subject = replace(subject, people=people)
        if rule == audience.NAMED_OR_GM and contracts.current().named_campaign:
            subject = replace(subject, campaign=named_campaign(tx, offer.sheet, test, key=offer.key))
        if contracts.current().commands.cast_actions and subject.campaign is not None and subject.private:
            subject = replace(subject, in_play=True)
    elif rule == audience.SIDES:
        people = tuple(user for user, in tx.execute(
            "SELECT roller FROM tests WHERE contest_id=(SELECT contest_id FROM tests WHERE test_id=?)", (test,)))
        subject = replace(subject, people=people)
    if rule == audience.OWNER or offer.price:
        if sheet is None or viewer.character != sheet or not audience.may(tx, audience.OWNER, subject, viewer.user):
            return audience.NOT_YOURS
    if test is not None and rule == audience.OWNER and offer.price:
        # A transferred sheet cannot pay to change its former owner's roll.
        return audience.refusal(tx, audience.ACTOR, subject, viewer.user)
    return audience.refusal(tx, rule, subject, viewer.user)


def secret_visible(tx, number, campaign, user, place):
    return tx is not None and (bool(reveal_address(tx, number)) or (
        place == "private" and active(tx, campaign) and audience.is_gm(tx, campaign, user)
        and tx.execute("SELECT 1 FROM tests WHERE test_id=? AND visibility='concealed' AND campaign_id=?",
                       (number, campaign)).fetchone() is not None))


def readable(tx, number, user, place):
    """Check access before asking the game to interpret a possibly damaged reading."""
    row = tx.execute("SELECT visibility, campaign_id, roller FROM tests WHERE test_id=?", (number,)).fetchone()
    if not row:
        return False
    if row[0] in ("concealed", "sealed"):
        return secret_visible(tx, number, row[1], user, place)
    return row[0] == "public" or (place == "private" and row[2] == user)


def visible(histories, user, place, *, tx=None):
    """Campaign secrets belong to the original table's current GMs, even when the roller leaves."""
    for t in histories:
        if t.visibility == "sealed" or (t.visibility == "concealed" and contracts.current().commands.cast_actions):
            if not secret_visible(tx, t.id, t.campaign, user, place):
                return False
        elif t.visibility != "public" and (place == "channel" or t.roller != user):
            return False
    return True


def refusal_result(tx, state: Position):
    """A refusal has no viewer-specific projection. Only fully public results can accompany it."""
    if not state.histories:
        # Reading failed before we had even the histories. Establish publicity from the
        # stored addresses, including both sides when the address names just one side.
        about = state.about
        match = about.id
        if about.kind == "test":
            row = tx.execute("SELECT visibility, contest_id FROM tests WHERE test_id=?", (about.id,)).fetchone()
            if not row or row[0] != "public":
                return None
            match = row[1]
        if match is not None and not tx.execute("""
                SELECT 1 FROM contests c JOIN tests a ON a.test_id=c.first_test_id
                LEFT JOIN tests b ON b.test_id=c.second_test_id
                WHERE c.contest_id=? AND a.visibility='public'
                  AND (c.second_test_id IS NULL OR b.visibility='public')
                """, (match,)).fetchone():
            return None
    if all(test.visibility == "public" for test in state.histories):
        return state.comparison or state.result
    return None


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
               may, until FROM contests WHERE contest_id=?
    """, (number,)).fetchone()
    if row is None:
        return None
    item = Contest(*row, post_id(tx, row[3], row[6]), post_id(tx, row[4], row[6]) if row[4] else None)
    if item.state == "open" and not in_time(now, item.until):
        return replace(item, state="expired")
    return item


# For queries on tests (including attack eligibility). A reveal is a permanent public address,
# never a rewrite of the immutable visibility saved at reservation.
PUBLIC_TEST = """(visibility='public' OR (visibility IN ('concealed','sealed') AND EXISTS (
    SELECT 1 FROM posts WHERE about_kind='reveal' AND about_id=tests.test_id AND side=0 AND part=0 AND private=0)))"""


def recent(tx: Reader, user: object, channel: object, *, per_channel: bool) -> list[int]:
    """Filter before the limit so an inaccessible roll cannot displace a visible one."""
    if contracts.current().commands.cast_actions:
        roles = audience.gm_roles()
        rows = tx.execute(f"""SELECT test_id FROM tests WHERE (? OR channel=?) AND (
            (? AND {PUBLIC_TEST} AND campaign_id IN (
                SELECT campaign_id FROM campaign_people p JOIN campaign_records c USING(campaign_id)
                WHERE p.user_id=? AND p.status='active' AND c.status='active')) OR
            (roller=? AND (visibility='private' OR {PUBLIC_TEST})) OR
            (visibility IN ('concealed','sealed') AND {PUBLIC_TEST} AND character_id IN (
                SELECT character_id FROM characters WHERE owner=?)) OR
            (visibility='concealed' AND NOT {PUBLIC_TEST} AND campaign_id IN (
                SELECT campaign_id FROM campaign_people p JOIN campaign_records c USING(campaign_id)
                WHERE p.user_id=? AND p.status='active' AND c.status='active'
                  AND role IN ({','.join('?' for _ in roles)}))))
            ORDER BY test_id DESC LIMIT 10""", (not per_channel, str(channel),
                                               contracts.current().commands.recent_cast_rolls, str(user),
                                               str(user), str(user), str(user), *roles))
        return [number for number, in rows]
    rows = tx.execute(f"""SELECT test_id FROM tests WHERE roller=? AND (? OR channel=?)
                         AND (visibility!='sealed' OR {PUBLIC_TEST})
                         ORDER BY test_id DESC LIMIT 10""", (str(user), not per_channel, str(channel)))
    return [number for number, in rows]


def may_unseal(tx, test, campaign, user):
    """Only a prospective publisher may be told how to open a sealed roll."""
    return (active(tx, campaign) and contracts.current().may_unseal
            and contracts._read("may_unseal", tx, test, str(user)))


def unseal(path, test, channel, user, *, parent=None):
    """The game grants publication only. There is no private preview, even for the publisher."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = tx.execute("SELECT campaign_id FROM tests WHERE test_id=? AND channel=? AND visibility='sealed'",
                         (test, str(channel))).fetchone()
        if not row or not may_unseal(tx, test, row[0], user):
            return "denied"
        if reveal_address(tx, test):
            return "published"
        _publish(tx, test, str(channel), "", parent, "sealed")
        return "revealed"


def publication_pending(tx, test):
    """A lost acknowledgement can survive a restart. This is never a reveal address."""
    return tx.execute("SELECT 1 FROM posts WHERE about_kind='publication_attempt' AND about_id=?",
                      (test,)).fetchone() is not None


def begin_publication(tx, test, channel):
    tx.execute("""INSERT INTO posts(about_kind,about_id,side,destination,part,message_id,private)
                  VALUES('publication_attempt',?,0,?,0,'',1)""", (test, str(channel)))


def end_publication(tx, test):
    tx.execute("DELETE FROM posts WHERE about_kind='publication_attempt' AND about_id=?", (test,))


def note_reveal(tx, test: int, channel: str, message: str, *, parent: str | int | None = None) -> None:
    """Publish in this channel. An empty message means the channel alone is the address. Never an edit target."""
    _publish(tx, test, channel, message, parent, "concealed")


def _publish(tx, test, channel, message, parent, visibility):
    context = json.dumps({"thread_parent": str(parent)}) if parent is not None else None
    tx.execute("""
        INSERT INTO posts(about_kind, about_id, side, destination, part, message_id, private, context)
        SELECT 'reveal', test_id, 0, ?, 0, ?, 0, ? FROM tests WHERE test_id=? AND visibility=?
    """, (channel, message, context, test, visibility))


def reveal_address(tx: Reader, test: int) -> tuple[str, str, str | None] | None:
    """Read the destination of the explicit reveal separately from the original roll."""
    row = tx.execute("""
        SELECT destination, message_id, json_extract(context, '$.thread_parent')
        FROM posts WHERE about_kind='reveal' AND about_id=?
        AND side=0 AND part=0 AND private=0
    """, (test,)).fetchone()
    return (row[0], row[1], row[2]) if row else None


def reveal_delivered(tx, test, channel):
    """Publication grants access before a channel send has been confirmed."""
    return bool(tx.execute("""
        SELECT 1 FROM posts WHERE about_kind='reveal' AND about_id=? AND destination=?
        AND side=0 AND part=0 AND private=0 AND json_extract(context, '$.delivered')=1
    """, (test, channel)).fetchone())


def note_reveal_delivery(path, test, channel):
    """Keep the channel-only address and any thread parent intact."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        tx.execute("""
            UPDATE posts SET context=json_set(coalesce(context, '{}'), '$.delivered', 1)
            WHERE about_kind='reveal' AND about_id=? AND destination=? AND side=0 AND part=0 AND private=0
        """, (test, channel))


def revealed_requests(tx, requests):
    """Published roll references and channels for a page of private event history."""
    keys = tuple(dict.fromkeys(requests))
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    rows = tx.execute(f"""
        SELECT t.request, t.test_id, p.destination FROM tests t
        JOIN posts p ON p.about_kind='reveal' AND p.about_id=t.test_id AND p.side=0 AND p.part=0 AND p.private=0
        WHERE t.visibility='concealed' AND t.request IN ({marks})
    """, keys).fetchall()
    shown = shown_ids.shown_many(tx, (row[1] for row in rows))
    return {request: (shown[number], channel) for request, number, channel in rows}


def unrevealed(tx, campaign):
    return tx.execute(f"SELECT count(*) FROM tests WHERE campaign_id=? AND visibility='concealed' "
                      f"AND NOT {PUBLIC_TEST}", (campaign,)).fetchone()[0]


def reveal_refusal(tx, test, campaign, channel, user, *, again=False):
    # The control supplies the campaign. A former GM gets the same reason even for a
    # missing number. A public result, however, is already public whoever presses.
    row = tx.execute("SELECT 1 FROM tests WHERE test_id=? AND campaign_id=? AND channel=? "
                     "AND visibility='concealed'", (test, campaign, channel)).fetchone()
    published = row and reveal_address(tx, test)
    if published and not again:
        return "secret_done"
    if not active(tx, campaign):
        return "secret_ended_post" if again else "secret_ended"
    if not audience.is_gm(tx, campaign, user):
        return "secret_post_gm" if again else "secret_gm"
    if not row or (again and not published):
        return "jr_missing"
    link = linked_channel(tx, channel)
    if not link or link[0] != campaign:
        return "secret_unlinked_post" if again else "secret_unlinked"


def reveal(path, test, campaign, channel, user, *, again=False, parent=None):
    """Commit publication once, before any attempt to deliver a copy."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        if why := reveal_refusal(tx, test, campaign, channel, user, again=again):
            return why
        if not again:
            note_reveal(tx, test, channel, "", parent=parent)


def _address(tx, test, channel, part):
    return tx.execute("""
        SELECT coalesce(p.message_id, CASE WHEN ?=0 THEN
               CASE WHEN t.contest_id IS NULL THEN t.post WHEN c.first_test_id=t.test_id THEN c.first_post
                    WHEN c.second_test_id=t.test_id THEN c.second_post END END), p.context
        FROM tests t LEFT JOIN contests c ON c.contest_id=t.contest_id AND c.channel=t.channel
        LEFT JOIN posts p ON p.about_kind=CASE WHEN t.contest_id IS NULL THEN 'test' ELSE 'contest' END
          AND p.about_id=coalesce(t.contest_id,t.test_id)
          AND p.side=CASE WHEN t.contest_id IS NULL THEN 0 WHEN c.first_test_id=t.test_id THEN 1
                          WHEN c.second_test_id=t.test_id THEN 2 END
          AND p.destination=t.channel AND p.private=0 AND p.part=?
        WHERE t.test_id=? AND t.visibility='public' AND t.channel=?
    """, (part, part, test, channel)).fetchone()


def note_receipt(tx, event: int, purpose: str, channel: str, message: str) -> None:
    """Each purpose owns one part of the event at this destination, even after a restart."""
    tx.execute("""
        INSERT INTO posts(about_kind,about_id,side,destination,part,message_id,private,context)
        SELECT 'event',e.event_id,0,:channel,coalesce(
            max(p.part) FILTER (WHERE p.context=:purpose), max(p.part)+1, 0),:message,0,:purpose
        FROM events e LEFT JOIN posts p ON p.about_kind='event' AND p.about_id=e.event_id
            AND p.side=0 AND p.destination=:channel AND p.private=0
        WHERE e.event_id=:event GROUP BY e.event_id
        ON CONFLICT(about_kind,about_id,side,destination,part,private)
        DO UPDATE SET message_id=excluded.message_id
    """, dict(channel=channel, message=message, purpose=json.dumps(purpose), event=event))


def receipt_address(tx: Reader, event: int, purpose: str):
    """An event receipt is independent of any roll whose result it describes."""
    return tx.execute("""
        SELECT destination,message_id FROM posts WHERE about_kind='event' AND about_id=?
        AND side=0 AND private=0 AND context=?""", (event, json.dumps(purpose))).fetchone()


def post_id(tx: Reader, test: int, channel: str, part: int = 0) -> str | None:
    """The public message for this test in its own channel, including either side of a contest."""
    row = _address(tx, test, channel, part)
    return row[0] if row else None


def post_context(tx, test, channel):
    """Game-supplied attribution on this public card, independent of the current viewer."""
    row = _address(tx, test, channel, 0)
    return json.loads(row[1]) if row and row[1] else {}


def note_post(path: PathLike, number: int | None, test: int, channel: str, post: str, *,
              part=0, context=None, replaces=None) -> bool:
    """Record a successful public send after commit. Private copies are never targets."""
    with get_conn(path) as conn:
        if isinstance(conn, Shared):
            raise RuntimeError("Post references belong after commit")
        with one_tx(conn) as tx:
            if replaces is not None:
                if not tx.execute("SELECT 1 FROM tests WHERE test_id=? AND replaces=? AND contest_id IS NULL",
                                  (test, replaces)).fetchone():
                    return False
                context = post_context(tx, replaces, channel) or context
            changed = tx.execute("""
                INSERT INTO posts(about_kind, about_id, side, destination, part, message_id, private, context)
                SELECT CASE WHEN t.contest_id IS NULL THEN 'test' ELSE 'contest' END,
                       coalesce(t.contest_id,t.test_id),
                       CASE WHEN t.contest_id IS NULL THEN 0 WHEN t.test_id=c.first_test_id THEN 1 ELSE 2 END,
                       t.channel, ?, ?, 0, ?
                FROM tests t LEFT JOIN contests c ON c.contest_id=t.contest_id
                WHERE t.test_id=? AND t.channel=? AND t.visibility='public' AND t.contest_id IS ?
                  AND (t.contest_id IS NULL OR (c.channel=t.channel AND t.test_id IN (c.first_test_id,c.second_test_id)))
                ON CONFLICT DO UPDATE SET message_id=excluded.message_id, context=excluded.context
            """, (part, post, json.dumps(context) if context else None, test, channel, number))
            if changed.rowcount != 1:
                return False
            if replaces is not None:
                tx.execute("""DELETE FROM posts WHERE about_kind='test' AND about_id=? AND destination=?
                              AND message_id=? AND part=0 AND private=0""", (replaces, channel, post))
            if part == 0:
                if number is None:
                    tx.execute("UPDATE tests SET post=? WHERE test_id=? AND permanent=0", (post, test))
                else:
                    tx.execute("""UPDATE contests SET first_post=CASE WHEN first_test_id=? THEN ? ELSE first_post END,
                                  second_post=CASE WHEN second_test_id=? THEN ? ELSE second_post END
                                  WHERE contest_id=?""", (test, post, test, post, number))
            return True


def _test(tx, number, *, imported=False):
    row = tx.execute("""
        SELECT test_id, roller, character_id, typed_name, subject, label, channel, rules_version,
               replaces, contest_id, last_roll_or_choice_at, created_at, visibility, campaign_id, shown_id FROM tests WHERE test_id=?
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
    test = Test(*row[:-1], tuple(history), row[-1])
    if not history or (not imported and test.last_roll_or_choice_at is None):
        raise Unreadable(number)
    return test


def recorded_test(tx: Reader, number: int) -> Test:
    """A test as recorded so far, also inside the write that is adding to it (its clock is set only once the write
    is checked): for a writer that reads a side it has just written, such as the answer that settles an attack."""
    return _test(tx, number, imported=True)


def _own(tx, test, now):
    value = contracts.read_result(tx, test, now, (None, None))
    if (not isinstance(value, Result) or value.test != test.id or value.version != test.version
            or not (type(value.passed) is bool or value.passed == "waiting")
            or not isinstance(value.word, str) or type(value.counts_as_failed) is not bool
            or not isinstance(value.closed, tuple) or not all(isinstance(d, Dependency) for d in value.closed)):
        raise InvalidResult("read_result must return the complete test result")
    return replace(value, closed=closed(tx, test.id) + value.closed)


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
    elif isinstance(result, Verdict):
        if (result.winner not in (None, "first", "second", "gm") or result.margin is not None
                or not isinstance(result.by, str) or not result.by
                or (result.winner == "gm") != (result.by == "tie")):
            raise InvalidResult("Incomplete verdict")
    elif result.winner == "gm":
        if result.by != "tie" or result.margin is not None:
            raise InvalidResult("Invalid tie")
    elif (result.winner not in ("first", "second") or not isinstance(result.by, str)
          or not result.by or result.by == "tie" or type(result.margin) is not int):
        raise InvalidResult("Incomplete verdict")
    if isinstance(result, Verdict):
        return result
    final = tuple(replace(side, counts_as_failed=side.counts_as_failed or result.winner == other) if side else None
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


def _answerable(tx, match, viewer, place):
    try:
        _, people, sheet = answerer(tx, match)
    except Unreadable:
        return False  # an answerer this version cannot read: nobody is offered an answer
    if sheet is not None and contracts.current().commands.cast_invitations:
        return bool(people) and (place == "channel" or viewer.user in people)
    return True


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
    if offer.key == "answer" or offer.key.startswith(KIND):
        for field in ("price", "confirm", "choice"):
            if getattr(offer, field):
                raise ValueError(f"Invitation answer cannot specify {field}")


def unavailable_named(declined, key):
    """A withdrawn follow-up still names its record and explains an old press. A row choice may supply one
    refusal for the whole family (the key without its trailing row number). Never used to authorize a write."""
    for candidate in (key, key.rstrip("0123456789")):
        for item in declined:
            if item.may in NAMED_AUDIENCES and item.key == candidate:
                return item
    return None


def offers_for(tx: Reader, about: About, viewer: Viewer, place: Place, now: int, channel: str,
               *, expired: set[str] | None = None, declined: list[Offer] | None = None,
               withheld: set[str] | None = None, owner_only: set[str] | None = None,
               resolving: bool = False, display: bool = False) -> tuple[Offer, ...]:
    """Only the locked resolution of a press can skip the drawing gate. It still checks the audience."""
    with _snapshot(tx):
        if about.kind == "test" and tx.execute(
                f"SELECT 1 FROM tests WHERE test_id=? AND visibility='sealed' AND NOT {PUBLIC_TEST}",
                (about.id,)).fetchone():
            return ()
        state = position(tx, about, now)
        if not state.reads or (not resolving and not visible(state.histories, viewer.user, place, tx=tx)):
            return ()
        test, match = state.test, state.contest
        cast = contracts.current().commands.cast_actions
        origin = test if cast and test else state.histories[0]
        if not cast and not active(tx, origin.campaign):
            return ()
        if test:
            if recovery.forfeited(tx, test.id):
                return ()
            if not contracts.offer_channel(tx, origin.channel, channel, origin.campaign):
                return ()
            if state.result.closed or tx.execute("SELECT 1 FROM tests WHERE replaces=?", (test.id,)).fetchone():
                return ()
            subject, sheet = test_subject(tx, test.id)
        elif (match.channel != channel or match.state not in ("open", "expired")
              or (match.may == audience.OTHERS and (match.state != "open" or not audience.may(
                  tx, audience.OTHERS, audience.About(actor=match.starter), viewer.user)))
              or not _answerable(tx, match, viewer, place)):
            return ()
        invitation = invitation_refusal(tx, origin.channel, origin.campaign) if cast and not test else None
        offers = tuple(contracts.offers_for(tx, state, viewer, place, now))
        counts = Counter(item.key for item in offers)
        repeated = tuple(key for key, count in counts.items() if count > 1)
        found = []
        for offer in offers:
            if (not isinstance(offer, Offer) or not offer.key or not isinstance(offer.label, str)
                    or not offer.label.strip() or type(offer.confirm) is not bool
                    or (offer.choice is not None and not isinstance(offer.choice, ChoiceSpec))):
                raise ValueError("Invalid choice from offers_for")
            check_selector(offer)
            if offer.key in repeated:
                continue
            if not set(state.reads).issubset(offer.reads):
                continue
            if test:
                reason = offer_refusal(tx, offer, subject, viewer, sheet, test.id)
                # A named follow-up on a public post is visible even to people who cannot press it.
                if reason and not (place == "channel" and offer.may in NAMED_AUDIENCES
                                   and visible(state.histories, viewer.user, place, tx=tx)):
                    if withheld is not None and offer.may in NAMED_AUDIENCES:
                        withheld.add(offer.key)
                    if (owner_only is not None and place == "channel" and offer.may == audience.OWNER
                            and subject.owner and subject.owner != viewer.user and subject.channel == channel
                            and not subject.private):
                        owner_only.add(offer.key)
                    continue
            elif ((offer.key != "answer" and not offer.key.startswith(KIND)) or offer.may != "anyone"
                  or (offer.key == UNANSWERED) != (match.state == "expired")
                  or (offer.key == UNANSWERED and match.may == audience.OTHERS)):
                continue
            if invitation and offer.key != UNANSWERED and offer.unavailable is None:
                offer = replace(offer, unavailable=invitation)
            if not in_time(now, offer.until):
                if expired is not None:
                    expired.add(offer.key)
            elif offer.unavailable is not None:
                if display and offer.show_unavailable:
                    found.append(offer)
                elif declined is not None:
                    declined.append(offer)
            else:
                found.append(offer)
        if repeated:
            raise DuplicateOfferKey(repeated, tuple(found))
        return tuple(found)
