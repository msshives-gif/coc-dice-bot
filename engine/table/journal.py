"""The append operations and accounting checks for one writing request."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, replace

from engine.storage.one_tx import Shared
from engine.table.contracts import Reader, Values, allocate, read_values
from engine.table.records import Price, Request, Scalar, Version, Viewer


class JournalError(ValueError):
    """A writer violated an invariant. Let the exception abort the transaction."""


class MissingReading(JournalError):
    pass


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
    key: str
    old: Scalar
    new: Scalar
    asked: Scalar = None
    row: int | None = None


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
    event: int
    reason: str


def closed(tx: Reader, test: int) -> tuple[Dependency, ...]:
    """Return each outstanding consequence once, across the test's entire history."""
    rows = tx.execute("""
        SELECT DISTINCT e.event_id, coalesce(nullif(e.reason, ''), e.kind)
        FROM event_causes c JOIN events e USING(event_id)
        WHERE c.kind='test' AND c.record_id=? AND e.paid_test_id IS NOT ?
          AND NOT EXISTS (SELECT 1 FROM events r WHERE r.reverts=e.event_id)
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


@dataclass(frozen=True)
class Journal:
    tx: Shared
    request: Request
    now: int
    rules_version: int

    def __post_init__(self):
        if self.tx._journal_request != self.request:
            raise UnauthorizedRecord("Journal belongs to another action")

    def start(self, name: str, variant: str, limit: int) -> Journal | None:
        """Only allocation can bind a new sheet to the current action."""
        if self.request.action.character is not None or self.tx._journal_request != self.request:
            raise UnauthorizedRecord("This action already has a character")
        number = allocate(self.tx, self.request.actor, name, variant, limit)
        if number is None:
            return None
        bound = replace(self.request, action=replace(self.request.action, character=number))
        self.tx._journal_request = bound
        return replace(self, request=bound)

    def _authorize(self, character):
        # Additional table rights must explicitly permit a different character.
        if self.request != self.tx._journal_request or character != self.request.action.character:
            raise UnauthorizedRecord("No authority for this character")

    def reserve(self, subject: str, label: str, *, replaces: int | None = None) -> int:
        req = self.request
        self._authorize(req.action.character)
        if replaces is not None and replaces != req.action.test:
            raise JournalError("Replacement needs the original test as its target")
        if replaces is not None and not req.action.offer:
            raise MissingOffer(replaces)
        return self.tx.execute("""
            INSERT INTO tests(request, roller, character_id, typed_name, subject, label,
                              channel, rules_version, replaces, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (req.request, req.actor, req.action.character, req.action.typed_name, subject,
              label, req.channel, self.rules_version, replaces, self.now)).lastrowid

    def event(self, kind: str, character_id: int | None, *, reason: str = "", lines: tuple[Line, ...] = (),
              follows: int | None = None, causes: tuple[Version, ...] = (), reads: tuple[Version, ...] = (),
              reverts: int | None = None, pays: Pays | None = None) -> int:
        req = self.request
        self._authorize(character_id)
        first, = self.tx.execute("SELECT min(event_id) FROM events WHERE request=?", (req.request,)).fetchone()
        if follows is not None and self.tx.execute(
                "SELECT 1 FROM events WHERE event_id=? AND request<>?", (follows, req.request)).fetchone() is None:
            raise JournalError("follows needs a previous action")
        if reverts is not None and self.tx.execute(
                "SELECT 1 FROM events WHERE reverts=?", (reverts,)).fetchone():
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
        test = metadata.pop("test", None)
        version = metadata.pop("version", None)
        number = self.tx.execute("""
            INSERT INTO events(request, action, kind, character_id, actor, authority, reason, lines,
                               follows, reads, reverts, pays, paid_test_id, paid_version, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (req.request, first, kind, character_id, req.actor, req.authority, reason,
              json.dumps(lines, default=asdict), follows, json.dumps(reads, default=asdict), reverts,
              json.dumps(metadata) if pays else None, test, version, self.now)).lastrowid
        self.tx.executemany("INSERT INTO event_causes(event_id, kind, record_id, version) VALUES (?, ?, ?, ?)",
                            ((number, c.kind, c.id, c.version) for c in dict.fromkeys(causes)))
        if first is None:
            self.tx.execute("UPDATE events SET action=? WHERE event_id=?", (number, number))
        return number

    def reading(self, test_id: int, record: object, price: Price, paid_by: tuple[int, ...]) -> int:
        return self._append(test_id, "reading", record, price, paid_by)

    def adjust(self, test_id: int, data: object, price: Price, paid_by: tuple[int, ...]) -> int:
        return self._append(test_id, "adjust", data, price, paid_by)

    def _append(self, test: int, kind: str, record: object, price: Price, paid_by: tuple[int, ...]) -> int:
        self._authorize(self.request.action.character)
        previous = version_of(self.tx, test)
        if previous is None or (not previous and kind != "reading"):
            raise MissingReading(test)
        if not self.tx.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND request=?", (test, self.request.request)).fetchone():
            if test != self.request.action.test:
                raise JournalError("No authority for this test")
            if not self.request.action.offer:
                raise MissingOffer(test)
        version = previous + 1
        self.tx.execute("""
            INSERT INTO test_versions(test_id, version, request, kind, record, price, paid_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (test, version, self.request.request, kind, json.dumps(record, allow_nan=False),
              json.dumps(tuple(price)), json.dumps(tuple(paid_by)), self.now))
        return version

    def check(self, offered: Price | None, before: Values | None,
              confirmed: Price | None) -> tuple[tuple[int, ...], tuple[int, ...]]:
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
            if test in versions:
                raise MultipleVersions(test)
            versions[test] = (version, tuple(json.loads(price)), json.loads(paid_by))

        events = {}
        payments = {}
        for event, character, pays, test, version, lines in self.tx.execute("""
                SELECT event_id, character_id, pays, paid_test_id, paid_version, lines
                FROM events WHERE request=? ORDER BY event_id""", key):
            event_lines = tuple(Line(**v) for v in json.loads(lines))
            events[event] = character, event_lines
            if pays is not None:
                payments[event] = _Payment(Pays(**json.loads(pays), test=test, version=version), event_lines)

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
        if offered is not None and target is not None:
            answers = [target] if target in versions else []
            answers.extend(row[0] for row in self.tx.execute(
                "SELECT test_id FROM tests WHERE request=? AND replaces=?", (self.request.request, target)))
            if len(answers) != 1 or versions[answers[0]][1] != offered:
                raise ChangedOffer(target)
        if confirmed is not None or offered is not None:
            price = confirmed if confirmed is not None else offered
            if tuple(p.changes() for p in payments.values()) != price:
                raise WrongPrice("Action payments differ from the agreed price")
        if versions and payments and (len(versions) != 1 or any(p.pays.test is None for p in payments.values())):
            raise WrongPayment("A payment must name the version written by this action")
        self._check_debits(events, payments, before)
        return tuple(versions), tuple(events)

    def _check_debits(self, events: dict[int, tuple[int | None, tuple[Line, ...]]],
                      payments: dict[int, _Payment], before: Values | None) -> None:
        if not payments:
            return
        character = self.request.action.character
        if before is None or character is None:
            raise UnsettledDebit("Missing payer")
        balances = {(v.key, v.row): v.now for v in before.items}
        paid = set()
        for event, payment in payments.items():
            if payment.pays.payer != character or events[event][0] != character or not payment.lines:
                raise UnsettledDebit(payment.pays.payer)
            paid.update((line.key, line.row) for line in payment.lines)
        for event, (owner, lines) in events.items():
            if owner != character:
                continue
            for line in lines:
                key = (line.key, line.row)
                if key not in paid:
                    continue
                if (type(line.old) is not int or type(line.new) is not int
                        or balances.get(key) != line.old or (event in payments and line.new == line.old)):
                    raise UnsettledDebit(key)
                balances[key] = line.new
        viewer = Viewer(self.request.actor, character)
        values = read_values(self.tx, character, tuple(sorted({k for k, _ in paid})), viewer, "private", "rule")
        actual = {(v.key, v.row): v.now for v in values.items}
        for key in paid:
            if actual.get(key) != balances[key]:
                raise UnsettledDebit(key)
