"""The append operations and accounting checks for one writing request."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from functools import wraps

from engine.storage import builds, history
from engine.storage.one_tx import Shared
from engine.table import audience, shown_ids
from engine.table.contracts import EventScope, Reader, TestPermit, Values, allocate
from engine.table.records import Choice, Price, Request, Scalar, Source, Throw, Version, whole


# A contest's kinds of answer are offers keyed KIND + the game's name for the kind; the form answer stays "answer".
# UNANSWERED is the engine's own kind: the starter settles a contest that names its answerer once it has expired.
KIND = "answer_"
UNANSWERED = KIND + "unanswered"
# contests.may: "others", or who is named: "<audience>:sheet:<character>" (the sheet's owner, resolved under the
# lock when pressed) or "<audience>:user:<id>", the audience engine/table/audience.py's named or named_or_gm (the
# second requires a campaign and an authorized acting sheet, see Journal.open_contest).
NAMED_AUDIENCES = (audience.NAMED, audience.NAMED_OR_GM)


def answerer_text(*, sheet: int | None = None, user: str | None = None, gm: bool = False) -> str:
    """The stored ``may`` of a contest that names who answers it."""
    if (sheet is None) == (user is None):
        raise ValueError("Name a sheet or a user")
    rule = audience.NAMED_OR_GM if gm else audience.NAMED
    return f"{rule}:sheet:{int(sheet)}" if sheet is not None else f"{rule}:user:{user}"


class JournalError(ValueError):
    """A writer violated an invariant. Let the exception abort the transaction."""


class MissingReading(JournalError):
    pass


class InvalidSource(JournalError):
    """A reading cannot be explained by this action's dice or a previous reading."""


class InvalidContest(JournalError):
    """The contest and the tests recorded in this action disagree."""


class ContestReplacement(InvalidContest):
    """A side keeps its identity through every reading."""


class TooLate(InvalidContest):
    """An invitation did not accept the second test."""


class MultipleVersions(JournalError):
    pass


class UnclaimedPayment(JournalError):
    pass


class WrongPayment(JournalError):
    pass


class WrongPrice(JournalError):
    pass


class ChangedOffer(JournalError):
    pass


class UnsettledDebit(JournalError):
    pass


class MissingOffer(JournalError):
    pass


class InvalidCause(JournalError):
    pass


class AlreadyReverted(JournalError):
    pass


class UnauthorizedRecord(JournalError):
    """No right in this action covers the requested record."""


@dataclass(frozen=True)
class Line:
    """One value an event changed. ``character`` names the record the line changes when it is not the event's own:
    one change across two records (an attack lowers the attacker's magazine and raises the target's wounds) is one
    event whose lines name both. Only a record the action may touch (engine/table/contracts.py::touches)."""
    key: str
    old: Scalar
    new: Scalar
    asked: Scalar = None
    row: int | None = None
    character: int | None = None


def _stored(item):
    """Lines are stored as they were before ``character`` existed unless they name another record."""
    data = asdict(item)
    if isinstance(item, Line) and data["character"] is None:
        del data["character"]
    return data


@dataclass(frozen=True)
class Pays:
    effect: str
    payer: int
    beneficiary: int
    source: str
    lasting: bool
    also: str | None = None
    test: int | None = None
    version: int | None = None


@dataclass(frozen=True)
class Dependency:
    event: int | None
    reason: str


def closed(tx: Reader, test: int) -> tuple[Dependency, ...]:
    """Return each outstanding consequence once, across the test's entire history."""
    rows = tx.execute("""
        SELECT DISTINCT e.event_id, coalesce(nullif(e.reason, ''), e.kind)
        FROM event_causes c JOIN events e USING(event_id)
        WHERE c.kind='test' AND c.record_id=? AND e.paid_test_id IS NOT ?
          AND NOT EXISTS (SELECT 1 FROM event_reversals r WHERE r.event_id=e.event_id)
        ORDER BY e.event_id
    """, (test, test))
    return tuple(Dependency(*row) for row in rows)


def version_of(tx: Reader, test: int) -> int | None:
    """A missing test has no version. An empty reservation has version zero."""
    row = tx.execute("""
        SELECT coalesce(max(v.version), 0) FROM tests t LEFT JOIN test_versions v USING(test_id)
        WHERE t.test_id=? GROUP BY t.test_id
    """, (test,)).fetchone()
    return row[0] if row else None


@dataclass(frozen=True)
class _Payment:
    pays: Pays
    lines: tuple[Line, ...]

    def changes(self) -> dict[str, int]:
        result = {}
        for line in self.lines:
            if line.key in result or type(line.new) is not int or type(line.old) is not int:
                raise WrongPrice(line.key)
            result[line.key] = line.new - line.old
        if not result or not any(result.values()):
            raise WrongPrice("Payment without a change")
        return result


def _operation(method):
    """A caught failure still invalidates every journal bound to this transaction."""
    @wraps(method)
    def guarded(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception:
            self.tx._journal_failed = True
            raise

    return guarded


@dataclass(frozen=True)
class Journal:
    tx: Shared
    request: Request
    now: int
    rules_version: int
    _dice: Callable[[], tuple[Throw, ...]] = tuple
    scope: EventScope | None = None
    touches: tuple[int, ...] = ()  # other records this action may change (contracts.touches)

    @property
    def throws(self) -> tuple[Throw, ...]:
        return self._dice()

    @_operation
    def __post_init__(self):
        if self.tx._journal_request != self.request:
            raise UnauthorizedRecord("Journal belongs to another action")

    @_operation
    def start(self, name: str, variant: str, limit: int) -> Journal | None:
        """Only allocation can bind a new sheet to the current action."""
        if self.scope or self.request.action.character is not None or self.tx._journal_request != self.request:
            raise UnauthorizedRecord("This action already has a character")
        number = allocate(self.tx, self.request.actor, name, variant, limit)
        if number is None:
            return None
        bound = replace(self.request, action=replace(self.request.action, character=number))
        self.tx._journal_request = bound
        return replace(self, request=bound)

    def _authorize(self, character, kind=None):
        allowed = character == self.request.action.character or (character is not None and character in self.touches)
        if self.scope:
            allowed = kind is not None and any(
                (p.kind, p.character) == (kind, character) for p in self.scope.required + self.scope.optional)
        if self.request != self.tx._journal_request or not allowed:
            raise UnauthorizedRecord("No authority for this character")

    def _permit(self, permit: TestPermit):
        if not self.scope:
            self._authorize(self.request.action.character)
        elif self.request != self.tx._journal_request or permit not in self.scope.versions:
            raise UnauthorizedRecord("No authority for this version")

    @_operation
    def reserve(self, subject: str, label: str, *, replaces: int | None = None, visibility="public") -> int:
        req = self.request
        self._permit(TestPermit(replaces=replaces))
        if visibility == "sealed" and (replaces is not None or req.action.contest is not None):
            raise JournalError("A sealed test stands alone")
        if replaces is not None and replaces != req.action.test:
            raise JournalError("Replacement needs the original test as its target")
        if replaces is not None and not req.action.offer:
            raise MissingOffer(replaces)
        if replaces is not None and self.tx.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND contest_id IS NOT NULL", (replaces,)).fetchone():
            raise ContestReplacement(replaces)
        return self.tx.execute("""
            INSERT INTO tests(request, roller, character_id, typed_name, subject, label,
                              channel, rules_version, replaces, created_at, campaign_id, visibility, shown_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (req.request, req.actor, req.action.character, req.action.typed_name, subject,
              label, req.channel, self.rules_version, replaces, self.now, req.campaign, visibility,
              shown_ids.allocate(self.tx, visibility))).lastrowid

    def _side(self, test: int):
        self._permit(TestPermit())
        if not self.tx.execute("""
                SELECT 1 FROM tests JOIN test_versions USING(test_id)
                WHERE test_id=? AND tests.request=? AND contest_id IS NULL AND version=1 AND visibility!='sealed'
                """, (test, self.request.request)).fetchone():
            raise InvalidContest("A side must be a fresh test with a reading")

    @_operation
    def open_contest(self, test_id: int, until: int, *, sheet: int | None = None, user: str | None = None,
                     gm: bool = False) -> int:
        """Attach an invitation to the first test in this transaction: open to anyone but the starter, or named, to
        the owner of ``sheet`` (or to ``user``). The starter may settle a named contest as unanswered once it
        expires (engine/table/results.py::UNANSWERED). A named_or_gm answer for another person's
        sheet also needs the game's permission for that character under the lock."""
        named = sheet is not None or user is not None
        if (self.request.action.contest not in ("open", "named") or (self.request.action.contest == "named") != named
                or type(until) is not int or until < self.now):
            raise InvalidContest("Invalid invitation")
        self._side(test_id)
        may = "others" if sheet is None and user is None else answerer_text(sheet=sheet, user=user, gm=gm)
        number = self.tx.execute("""
            INSERT INTO contests(version, state, first_test_id, starter, channel, may, until)
            VALUES (1, 'open', ?, ?, ?, ?, ?)
        """, (test_id, self.request.actor, self.request.channel, may, until)).lastrowid
        self.tx.execute("UPDATE tests SET contest_id=? WHERE test_id=?", (number, test_id))
        return number

    @_operation
    def answer_contest(self, contest_id: int, test_id: int) -> int:
        """Claim the open slot only for the invitation checked by the runner."""
        if self.request.action.contest != contest_id:
            raise InvalidContest("Different invitation")
        self._side(test_id)
        changed = self.tx.execute("""
            UPDATE contests SET second_test_id=?, state='answered', version=version+1
            WHERE contest_id=? AND state='open' AND second_test_id IS NULL
        """, (test_id, contest_id))
        if changed.rowcount != 1:
            raise TooLate(contest_id)
        self.tx.execute("UPDATE tests SET contest_id=? WHERE test_id=?", (contest_id, test_id))
        return self.tx.execute("SELECT version FROM contests WHERE contest_id=?", (contest_id,)).fetchone()[0]

    @_operation
    def event(self, kind: str, character_id: int | None, *, reason: str = "", lines: tuple[Line, ...] = (),
              follows: int | None = None, causes: tuple[Version, ...] = (), reads: tuple[Version, ...] = (),
              reverts: int | None = None, pays: Pays | None = None,
              closing_campaign: int | None = None) -> int:
        req = self.request
        campaign = req.campaign if req.in_place or (self.scope and self.scope.record_campaign) else None
        if closing_campaign is not None:
            # Sheet retirement can settle work at several former tables in one action.
            if req.action.kind not in ("delete", "archive") or character_id != req.action.character or self.scope:
                raise UnauthorizedRecord("Expected the owner retiring this sheet")
            campaign = closing_campaign
        self._authorize(character_id, kind)
        # Shared actions use the owner's authority. Keep the person who made the change too.
        if (press := builds.current.get()) and character_id == press.build.character:
            lines = (*lines, Line("pressed_by", None, press.actor))
        allowed = {character_id, req.action.character, *self.touches}  # the event's record, the action's, the touched
        if any(line.character is not None and line.character not in allowed for line in lines):
            raise UnauthorizedRecord("No authority for this character")
        authority = self.scope.authority if self.scope else req.authority
        # Some games enforce append-only campaign history. Bind the action on insert,
        # under the same writer lock as history.append, including after a deletion.
        first, = self.tx.execute("""
            SELECT coalesce(min(event_id), (SELECT seq+1 FROM sqlite_sequence WHERE name='events'), 1)
            FROM events WHERE request=?
        """, (req.request,)).fetchone()
        if follows is not None and self.tx.execute(
                "SELECT 1 FROM events WHERE event_id=? AND request IS NOT ?", (follows, req.request)).fetchone() is None:
            raise JournalError("follows needs a previous action")
        if reverts is not None and self.tx.execute(
                "SELECT 1 FROM event_reversals WHERE event_id=?", (reverts,)).fetchone():
            raise AlreadyReverted(reverts)
        for cause in causes:
            if cause.kind == "test" and not self.tx.execute(
                    "SELECT 1 FROM test_versions WHERE test_id=? AND version=?",
                    (cause.id, cause.version)).fetchone():
                raise InvalidCause(cause)
        if pays and pays.test is not None and self.tx.execute(
                "SELECT 1 FROM test_versions WHERE test_id=? AND version=? AND request=?",
                (pays.test, pays.version, req.request)).fetchone():
            raise UnclaimedPayment("Version written before payment")
        metadata = asdict(pays) if pays else {}
        if pays and (req.action.offer or isinstance(req.action.contest, int)):
            reads = tuple(dict.fromkeys((*reads, *req.expect.versions)))
        test = metadata.pop("test", None)
        version = metadata.pop("version", None)
        number = self.tx.execute("""
            INSERT INTO events(request, action, kind, character_id, actor, authority, reason, lines,
                               follows, reads, reverts, pays, paid_test_id, paid_version, created_at, campaign_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (req.request, first, kind, character_id, req.actor, authority, reason,
              json.dumps(lines, default=_stored), follows, json.dumps(reads, default=asdict), reverts,
              json.dumps(metadata) if pays else None, test, version, self.now,
              campaign)).lastrowid
        if reverts is not None:
            history.reverse(self.tx, number, reverts)
        self.tx.executemany("INSERT INTO event_causes(event_id, kind, record_id, version) VALUES (?, ?, ?, ?)",
                            ((number, c.kind, c.id, c.version) for c in dict.fromkeys(causes)))
        return number

    @_operation
    def reading(self, test_id: int, record: object, price: Price, paid_by: tuple[int, ...],
                *, source: Source, rereads: int | None = None, choice: Choice | None = None) -> int:
        """The game stores selected dice in its record alongside the new throws. Only a chosen
        number goes in the integer column. A writer cannot substitute another selection."""
        chosen = None
        selected = self.request.action.choice
        if choice is not None and (not isinstance(choice, Choice) or not choice.key
                                   or (selected is not None and choice != selected)):
            raise InvalidSource("Unexpected choice")
        if source == "chosen":
            if choice is None or not whole(choice.value):
                raise InvalidSource("Expected a chosen whole number")
            chosen = choice.value
        elif choice is not None or (selected and isinstance(selected.value, tuple)):
            if (source != "thrown" or choice != selected or not isinstance(choice.value, tuple)
                    or not choice.value or not all(map(whole, choice.value))
                    or len(set(choice.value)) != len(choice.value)):
                raise InvalidSource("Expected the selected dice and a new throw")
        if source == "same":
            if type(rereads) is not int or not self.tx.execute("""
                    SELECT 1 FROM test_versions WHERE test_id=? AND version=? AND kind='reading'
                    AND source IN ('thrown', 'same')
                    """, (test_id, rereads)).fetchone():
                raise InvalidSource("No earlier dice for this test")
        elif source not in ("thrown", "chosen") or rereads is not None:
            raise InvalidSource(source)
        return self._append(test_id, "reading", record, price, paid_by, source, rereads, chosen)

    @_operation
    def adjust(self, test_id: int, data: object, price: Price, paid_by: tuple[int, ...]) -> int:
        return self._append(test_id, "adjust", data, price, paid_by)

    def _append(self, test: int, kind: str, record: object, price: Price, paid_by: tuple[int, ...],
                source: Source | None = None, rereads: int | None = None, chosen: int | None = None) -> int:
        previous = version_of(self.tx, test)
        if previous is None or (not previous and kind != "reading"):
            raise MissingReading(test)
        fresh = self.tx.execute("SELECT replaces FROM tests WHERE test_id=? AND request=?",
                                (test, self.request.request)).fetchone()
        if fresh:
            self._permit(TestPermit(version=previous + 1, replaces=fresh[0]))
        else:
            self._permit(TestPermit(test, previous + 1))
            if test != self.request.action.test:
                raise JournalError("No authority for this test")
            if not self.request.action.offer:
                raise MissingOffer(test)
        version = previous + 1
        throws = None
        if source == "thrown":
            snapshot = self._dice()
            if not snapshot:
                raise InvalidSource(test)
            throws = json.dumps(snapshot, default=asdict)
        self.tx.execute("""
            INSERT INTO test_versions(test_id, version, request, kind, record, price, paid_by,
                                      created_at, source, rereads, throws, chosen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (test, version, self.request.request, kind, json.dumps(record, allow_nan=False),
              json.dumps(tuple(price)), json.dumps(tuple(paid_by)), self.now, source, rereads, throws, chosen))
        return version

    def _sources(self, throws: tuple[Throw, ...]):
        key = self.request.request
        complete = json.dumps(throws, default=asdict) if throws else None
        for test, source, saved in self.tx.execute(
                "SELECT test_id, source, throws FROM test_versions WHERE request=?", (key,)):
            if (source == "thrown") != bool(throws):
                raise InvalidSource(test)
            if saved != complete:
                # Include any further dice used before the writer finished.
                self.tx.execute("UPDATE test_versions SET throws=? WHERE request=? AND test_id=?",
                                (complete, key, test))
            if source in ("chosen", "thrown"):
                self.tx.execute("UPDATE tests SET last_roll_or_choice_at=? WHERE test_id=?", (self.now, test))

    def _contests(self, versions) -> tuple[int, ...]:
        expected = self.request.action.contest
        if expected is None:
            if not versions:
                return ()
            return tuple(row[0] for row in self.tx.execute("""
                SELECT DISTINCT contest_id FROM tests JOIN test_versions USING(test_id)
                WHERE test_versions.request=? AND contest_id IS NOT NULL ORDER BY contest_id
            """, (self.request.request,)))
        rows = self.tx.execute("""
            SELECT t.test_id, c.contest_id, c.first_test_id, c.second_test_id
            FROM tests t LEFT JOIN contests c USING(contest_id) WHERE t.request=?
        """, (self.request.request,)).fetchall()
        if len(rows) != 1:
            raise InvalidContest("Expected one new side")
        test, number, first, second = rows[0]
        if expected == "named" and number is None:
            return ()  # settled at once: no one could answer
        if expected in ("open", "named"):
            if first != test or second is not None:
                raise InvalidContest("Missing invitation")
        elif number != expected or second != test:
            raise InvalidContest("Missing answer")
        return (number,)

    @_operation
    def prepare(self, throws: tuple[Throw, ...]):
        """Complete the histories before the game reads them for verification."""
        if getattr(self.tx, "_journal_failed", False):
            raise JournalError("A journal operation failed during this action")
        tests = tuple(row[0] for row in self.tx.execute(
            "SELECT test_id FROM test_versions WHERE request=?", (self.request.request,)))
        if len(tests) != len(set(tests)):
            raise MultipleVersions(tests)
        permanent = getattr(self.tx, "_permanent_set", None)
        if permanent is None:
            self._sources(throws)
        elif set(permanent) != set(tests) or throws:
            raise UnauthorizedRecord("Unexpected permanent tests or dice")
        return tests, self._contests(tests)

    def _history_payments(self):
        """A permanent adjustment can claim a campaign event from this same transaction.
        Its history entry keeps its own request and stores the balances as text.
        """
        from engine.storage.one_tx import history_request
        for event, character, test, version, lines, kind, actor, authority, request, campaign, ref in self.tx.execute("""
                SELECT e.event_id,e.character_id,v.test_id,v.version,e.lines,e.kind,e.actor,e.authority,
                       e.request,e.campaign_id,e.ref
                FROM test_versions v JOIN payments p USING(test_id,version)
                JOIN events e ON e.event_id=p.event_id
                WHERE v.request=? AND e.request<>? AND p.actor=e.actor AND p.external_key=v.request
                """, (self.request.request, self.request.request)):
            if (campaign is None or campaign != self.request.campaign or request != history_request(self.tx)
                    or ref != test or test != self.request.action.test or character != self.request.action.character):
                raise WrongPayment(event)
            entries = json.loads(lines)
            for entry in entries:
                entry.update(old=int(entry["old"]), new=int(entry["new"]))
            pays = dict(effect=kind, payer=character, beneficiary=character, source=entries[0]["key"], lasting=False)
            yield event, character, json.dumps(pays), test, version, json.dumps(entries), kind, actor, authority

    @_operation
    def check(self, offered: Price | None, before: Values | dict[int, Values] | None,
              confirmed: Price | None, after: Values | dict[int, Values] | None
              ) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
        """Inspect the actual writes, so a rolled-back savepoint contributes nothing."""
        key = (self.request.request,)
        missing = self.tx.execute("""
            SELECT test_id FROM tests t WHERE request=? AND NOT EXISTS (
                SELECT 1 FROM test_versions v WHERE v.test_id=t.test_id AND version=1 AND kind='reading')
        """, key).fetchone()
        if missing:
            raise MissingReading(missing[0])

        versions = {}
        for test, version, price, paid_by in self.tx.execute("""
                SELECT test_id, version, price, paid_by FROM test_versions WHERE request=? ORDER BY rowid
                """, key):
            versions[test] = (version, tuple(json.loads(price)), json.loads(paid_by))

        events = {}
        payments = {}
        rows = self.tx.execute("""
                SELECT event_id, character_id, pays, paid_test_id, paid_version, lines, kind, actor, authority
                FROM events WHERE request=? ORDER BY event_id""", key).fetchall()
        batch = getattr(self.tx, "_permanent_set", ())
        if batch and offered:
            rows.extend(self._history_payments())
        required = list(self.scope.required) if self.scope else []
        optional = list(self.scope.optional) if self.scope else []
        adjustments = {}
        for event, character, pays, test, version, lines, kind, actor, authority in rows:
            event_lines = tuple(Line(**v) for v in json.loads(lines))
            events[event] = character, event_lines
            if pays is not None:
                payments[event] = _Payment(Pays(**json.loads(pays), test=test, version=version), event_lines)
            if self.scope:
                if (actor, authority) != (self.request.actor, self.scope.authority):
                    raise UnauthorizedRecord(event)
                if event in payments and payments[event].pays.beneficiary not in before:
                    raise UnauthorizedRecord(event)
                price = payments[event].changes() if event in payments else None
                choices = [p for p in required + optional if (p.kind, p.character) == (kind, character)]
                if not choices:
                    raise UnauthorizedRecord(event)
                permit = next((p for p in choices if p.price == price), None)
                if permit is None:
                    raise WrongPrice(event)
                (required if permit in required else optional).remove(permit)
                adjustments[event] = permit.adjusts
        if self.scope:
            if self.scope.price is not None and offered != self.scope.price:
                raise WrongPrice("Offer differs from the authorized price")
            permits = list(self.scope.versions)
            for test, (version, _, _) in versions.items():
                request, predecessor, parent = self.tx.execute(
                    "SELECT request, replaces, parent_test_id FROM tests WHERE test_id=?", (test,)).fetchone()
                permit = (TestPermit(version=version, replaces=predecessor, parent=parent) if request == self.request.request
                          else TestPermit(test, version))
                if permit not in permits:
                    raise UnauthorizedRecord("Unexpected test version")
                permits.remove(permit)
            if any(p.parent is not None for p in permits):
                raise UnauthorizedRecord("Missing child test")
            if self.scope.check_set:
                with self.tx._journal_reader() as reader:
                    if not self.scope.check_set(reader, tuple(versions)):
                        raise UnauthorizedRecord("Tests outside the permitted relationship")
        if required:
            raise UnauthorizedRecord("Incomplete or unexpected records")

        claims = Counter(event for _, _, ids in versions.values() for event in ids)
        for event, payment in payments.items():
            p = payment.pays
            if p.test is None and p.version is None:
                continue
            if (p.test not in versions or versions[p.test][0] != p.version
                    or event not in versions[p.test][2] or claims[event] != 1):
                raise UnclaimedPayment(event)

        for test, (version, price, ids) in versions.items():
            for event in ids:
                payment = payments.get(event)
                if payment is None or (payment.pays.test, payment.pays.version) != (test, version):
                    raise WrongPayment(event)
            if tuple(payments[event].changes() for event in ids) != price:
                raise WrongPrice(test)

        target = self.request.action.test
        if self.request.action.kind == "start_test" and (
                len(versions) != 1 or next(iter(versions.values()))[0] != 1):
            raise JournalError("start_test must create exactly one test")
        # An unpriced offer may also leave its test as it is: a follow-up that writes only events (an attack's
        # Fumble roll on a settled side). Any other offer writes exactly one version of its test, at its price.
        if offered is not None and target is not None and (offered or versions):
            answers = [target] if target in versions else []
            answers.extend(row[0] for row in self.tx.execute(
                "SELECT test_id FROM tests WHERE request=? AND replaces=?", (self.request.request, target)))
            if batch:
                answers.extend(row[0] for row in self.tx.execute(
                    "SELECT test_id FROM tests WHERE request=? AND parent_test_id=?", (self.request.request, target)))
            if len(versions) != (len(batch) or 1) or len(answers) != 1 or versions[answers[0]][1] != offered:
                raise ChangedOffer(target)
        if confirmed is not None or offered is not None:
            price = confirmed if confirmed is not None else offered
            if tuple(p.changes() for p in payments.values()) != price:
                raise WrongPrice("Action payments differ from the agreed price")
        if versions and payments and (len(versions) != (len(batch) or 1)
                                      or any(p.pays.test is None for p in payments.values())):
            raise WrongPayment("A payment must name the version written by this action")
        if self.scope:
            protected = {}
            for permit in self.scope.required + self.scope.optional:
                if permit.price:
                    protected.setdefault(permit.character, set()).update(permit.price)
            for event, payment in payments.items():
                if payment.pays.payer != events[event][0]:
                    raise UnsettledDebit(payment.pays.payer)
            for payer, keys in protected.items():
                group = {i: p for i, p in payments.items() if p.pays.payer == payer}
                self._check_debits(payer, events, group, before.get(payer), after.get(payer), keys, adjustments)
        else:
            self._check_debits(self.request.action.character, events, payments, before, after)
        return tuple(versions), tuple(events), self._contests(versions)

    def _check_debits(self, character, events: dict[int, tuple[int | None, tuple[Line, ...]]],
                      payments: dict[int, _Payment], before: Values | None, after: Values | None,
                      protected=(), adjustments=None) -> None:
        if not payments and not protected:
            return
        if before is None or after is None or character is None:
            raise UnsettledDebit("Missing payer")
        balances = {(v.key, v.row): v.now for v in before.items}
        actual = {(v.key, v.row): v.now for v in after.items}
        paid = {key for key in balances.keys() | actual.keys() if key[0] in protected}
        if any(key not in balances or key not in actual for key in paid):
            raise UnsettledDebit("Changed balance rows")
        for event, payment in payments.items():
            if payment.pays.payer != character or events[event][0] != character or not payment.lines:
                raise UnsettledDebit(payment.pays.payer)
            paid.update((line.key, line.row) for line in payment.lines)
        for event, (owner, lines) in events.items():
            if owner != character:
                continue
            for line in lines:
                if line.character not in (None, owner):
                    continue  # a line about another record the action touched
                key = (line.key, line.row)
                if key not in paid:
                    if line.key in protected:
                        raise UnsettledDebit(key)
                    continue
                if (protected and event not in payments and line.new != line.old
                        and line.key not in adjustments[event]):
                    raise UnsettledDebit(key)
                if (type(line.old) is not int or type(line.new) is not int
                        or balances.get(key) != line.old or (event in payments and line.new == line.old)):
                    raise UnsettledDebit(key)
                balances[key] = line.new
        for key in paid:
            if actual.get(key) != balances[key]:
                raise UnsettledDebit(key)
