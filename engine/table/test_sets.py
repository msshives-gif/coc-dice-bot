"""Game-directed sets of permanent tests inside a caller's write transaction."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
import json
import time
from uuid import uuid4

from engine.rolling.dice import listen
from engine.storage import campaigns, requests
from engine.storage.one_tx import Shared, one_tx
from engine.table import authority, contracts, results, shown_ids
from engine.table.actions import _receipt
from engine.table.action_lock import _running
from engine.table.journal import JournalError, MultipleVersions, UnauthorizedRecord, WrongPayment, version_of
from engine.table.records import Action, Comparison, Expect, Outcome, Request, Result, Version, Viewer

_active = ContextVar("test_set", default=None)


def _raw(conn):
    while isinstance(conn, Shared):
        conn = conn._conn
    return conn


def _stamp(tx):
    return tx.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]


def check_test_set(journal=None, parent=None):
    """A separate request would escape the scoped writer's version and receipt checks."""
    active = _running.get()
    if active and getattr(active[0], "_journal_scope", None) is not None:
        tx = active[0]
        scope = tx._journal_scope
        if (journal is not None and journal.tx is tx and journal.request == tx._journal_request
                and parent is not None and parent == journal.request.action.test
                and (contracts.TestPermit(parent=parent) in scope.versions
                     or (scope.price and scope.check_set
                         and contracts.TestPermit(parent, version_of(tx, parent) + 1) in scope.versions))):
            return
        active[0]._journal_failed = True
        raise UnauthorizedRecord("A scoped writer cannot open an independent test set")


class TestSet:
    def __init__(self, tx, journal, parent):
        check_test_set(journal, parent)
        self.journal, self.parent = journal, parent
        self.tx = tx
        press = requests.current.get()
        self.request = "tests:" + (press.key + ":" if press else "") + uuid4().hex
        self.now = int(time.time())
        if journal is not None:
            self.request, self.now = journal.request.request, journal.now
        self.dice = []
        self.start = None
        self.changing = None
        self.inputs = {}
        self.payer = None
        self.invited = self.respondent = self.answer = None
        self.fixed = None

    def _pairings(self):
        # Also catch direct SQL outside join(), including changes to an unrelated deadline.
        return {row[0]: tuple(row) for row in self.tx.execute("SELECT * FROM contests")}

    def inputs_for(self, actor, campaign, character):
        key = actor, campaign, character
        if key not in self.inputs:
            rules = contracts.rules_in_force(self.tx, campaign, character)
            role = campaigns.role(self.tx, campaign, actor) if campaign is not None else None
            values = self._values(actor, character) if character is not None else {}
            self.inputs[key] = rules, role, values
        return self.inputs[key]

    def _values(self, actor, character):
        values = contracts.read_values(self.tx, character, None, Viewer(actor, character), "private", "rule")
        return {v.key: v.now for v in values.items}

    def begin(self):
        """Claim only the throws up to the next reading."""
        if self.start is not None:
            raise JournalError("Unfinished reading")
        self.start = len(self.dice)

    def allow(self, test, how, *, single_revision=False):
        """An offered or explicitly single revision of a side cannot add settlement readings."""
        if self.changing is not None or (self.journal and test.id != self.parent):
            raise MultipleVersions()
        refusal = contracts.may_change(test, how)
        if refusal is None:
            self.changing = test.id
            actor, campaign, character, contest = self.tx.execute(
                "SELECT roller,campaign_id,character_id,contest_id FROM tests WHERE test_id=?", (test.id,)).fetchone()
            if contest is not None and (self.journal or single_revision):
                if self.invited or self.fixed is not None:
                    raise UnauthorizedRecord("Unexpected revision")
                self.fixed = self._pairings()
                self.paid_side = contest, version_of(self.tx, test.id)
            _, _, before = self.inputs_for(actor, campaign, character)
            self.payer = character, before
        return refusal

    def new_test(self, roller, character, typed_name, subject, label, channel, rules_version,
                 record, *, visibility="public", campaign=None, parent=None, replaces=None):
        if self.invited:
            if (self.answer is not None or self.respondent != (str(roller), campaign, character, str(channel or ""),
                                                               typed_name) or visibility != "public"
                    or parent is not None or replaces is not None):
                raise UnauthorizedRecord("Reading outside invitation")
        predecessor = replaces if replaces is not None else parent
        if self.start is None or (predecessor is not None and predecessor != self.changing):
            raise JournalError("Unexpected reading")
        if self.journal:
            grant = self.journal.request
            if (replaces is not None or self.changing != self.parent
                    or (str(roller), campaign, character, str(channel or "")) != (
                        grant.actor, grant.campaign, grant.action.character, grant.channel)):
                raise JournalError("Reading outside the granted test set")
        self.inputs_for(roller, campaign, character)
        throws = self.dice[self.start:]
        del self.dice[self.start:]
        self.start = None
        stamp = _stamp(self.tx)
        number = self.tx.execute("""
            INSERT INTO tests(request,roller,character_id,typed_name,subject,label,channel,rules_version,
                              replaces,parent_test_id,campaign_id,visibility,last_roll_or_choice_at,
                              created_at,local_channel,shown_id,permanent)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
        """, (self.request, roller, character, typed_name, subject, label, channel or "", rules_version,
              replaces, parent, campaign, visibility, self.now, stamp, channel is None,
              shown_ids.allocate(self.tx, visibility))).lastrowid
        self.tx.execute("""
            INSERT INTO test_versions(test_id,version,request,kind,record,source,throws,price,paid_by,created_at)
            VALUES (?,1,?,'reading',?,?,?,'[]','[]',?)
        """, (number, self.request, json.dumps(record, allow_nan=False), "thrown" if throws else "derived",
              json.dumps(throws) if throws else None, stamp))
        if self.invited:
            self.answer = number
        return number

    def invitation(self, number, actor, channel, campaign):
        """A permanent answer has a set of readings, but the same locked invitation as a single test."""
        request = Request(self.request, str(actor), str(channel or ""), Action("start_test", contest=number),
                          Expect((Version("contest", number, 1),)), campaign)
        try:
            match, opener = authority.invitation(self.tx, request, self.now, contracts.event_scope(self.tx, request))
        except authority.Cancel as exc:
            return exc.outcome.why
        if self.fixed is not None or match.first != number or results.test_subject(self.tx, number)[0].private:
            raise UnauthorizedRecord("Invalid invitation")
        self.invited = request, match, opener
        self.fixed = self._pairings()
        return None

    def respondent_for(self, character, typed_name=None):
        """Bind the game's chosen sheet or permitted typed value before any reading."""
        request, _, _ = self.invited
        if (self.respondent or (character is None) == (typed_name is None)
                or character is not None and request.actor not in results.holder(self.tx, character)[0]):
            raise UnauthorizedRecord("Wrong respondent")
        self.respondent = request.actor, request.campaign, character, request.channel, typed_name

    def join(self, first, test, *, until=None):
        if self.invited:
            if (first, test) != (self.invited[1].first, self.answer):
                raise UnauthorizedRecord("Wrong pairing")
        elif self.fixed is not None or (first != test and not self.tx.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND request=?", (first, self.request)).fetchone()):
            # A game may make both sides together. Answering a prior request needs its invitation.
            raise UnauthorizedRecord("Missing invitation")
        if first == test:
            if type(until) is not int:
                raise JournalError("A contest invitation needs a deadline")
            changed = self.tx.execute("""
                INSERT INTO contests(contest_id,version,state,first_test_id,starter,channel,may,until)
                SELECT test_id,1,'open',test_id,roller,channel,'others',? FROM tests WHERE test_id=?
            """, (until, first))
        else:
            changed = self.tx.execute("""
                UPDATE contests SET version=version+1,state='answered',second_test_id=?
                WHERE first_test_id=? AND state='open'
            """, (test, first))
        if changed.rowcount != 1 or self.tx.execute("""
                UPDATE tests SET contest_id=? WHERE test_id=? AND contest_id IS NULL AND request=?
                """, (first, test, self.request)).rowcount != 1:
            raise JournalError("Unexpected contest side")

    def adjust(self, test, version, record, actor, kind, payment, external_key, price, *, event=None):
        """Claim an existing event or write a personal one outside the public number sequence."""
        if (self.changing != test or not price or version != 1 + self.tx.execute(
                "SELECT max(version) FROM test_versions WHERE test_id=?", (test,)).fetchone()[0]):
            raise WrongPayment(test)
        stamp = _stamp(self.tx)
        character, before = self.payer
        if character is not None:
            after = self._values(actor, character)
            if any((before[key], after[key]) != pair for key, pair in price.items()):
                raise WrongPayment(test)
        if event is None:
            lines = [dict(key=k, old=a, new=b, asked=None, row=None) for k, (a, b) in price.items()]
            metadata = dict(effect=kind, payer=character, beneficiary=character, source=next(iter(price)),
                            lasting=False, also=None)
            # SQLite supplies -1 to BEFORE INSERT triggers for an unallocated rowid.
            number = self.tx.execute("""
                SELECT min(-1,coalesce((SELECT min(event_id) FROM events),0),
                              coalesce((SELECT min(event_id) FROM payments),0))-1
            """).fetchone()[0]
            event = self.tx.execute("""
                INSERT INTO events(event_id,action,request,character_id,kind,actor,authority,reason,lines,reads,
                                   pays,paid_test_id,paid_version,created_at)
                VALUES (?,?,?,?,?,?,'owner','',?,'[]',?,?,?,?)
            """, (number, number, self.request, character, kind, actor, json.dumps(lines), json.dumps(metadata),
                  test, version, stamp)).lastrowid
        row = self.tx.execute("SELECT lines,actor FROM events WHERE event_id=?", (event,)).fetchone()
        if row is None or row[1] != actor or {
                x["key"]: (int(x["old"]), int(x["new"])) for x in json.loads(row[0])} != price:
            raise WrongPayment(test)
        costs = [{k: b - a} for k, (a, b) in price.items()]
        self.tx.execute("""
            INSERT INTO payments(test_id,version,actor,kind,record,external_key,created_at,event_id)
            VALUES (?,?,?,?,?,?,?,?)
        """, (test, version, actor, kind, json.dumps(payment), external_key, stamp, event))
        self.tx.execute("""
            INSERT INTO test_versions(test_id,version,request,kind,record,price,paid_by,created_at)
            VALUES (?,?,?,'adjust',?,?,?,?)
        """, (test, version, self.request, json.dumps(record), json.dumps(costs), json.dumps([event]), stamp))

    def _check_pairing(self, rows):
        if len(rows) != 1:
            raise UnauthorizedRecord("Expected one side")
        number, contest, payment, _ = rows[0]
        if self.invited:
            request, match, opener = self.invited
            respondent = self.tx.execute("""
                SELECT roller,campaign_id,character_id,channel,typed_name FROM tests
                WHERE test_id=? AND visibility='public' AND request=? AND replaces IS NULL AND parent_test_id IS NULL
            """, (number, request.request)).fetchone()
            if (number != self.answer or contest != match.id or not respondent or tuple(respondent) != self.respondent
                    or version_of(self.tx, number) != 1 or version_of(self.tx, opener.id) != opener.version
                    or results.test_subject(self.tx, opener.id)[0].private):
                raise UnauthorizedRecord("Invalid answer")
            expected = replace(match, version=match.version + 1, state="answered", second=number)
            if results.contest(self.tx, contest, self.now) != expected:
                raise UnauthorizedRecord("Unexpected contest change")
            del self.fixed[contest]
        elif (number != self.changing or not payment
              or (contest, version_of(self.tx, number) - 1) != self.paid_side):
            raise UnauthorizedRecord("Unexpected side payment")
        actual = self._pairings()
        if self.invited:
            del actual[contest]
        if self.fixed != actual:
            raise UnauthorizedRecord("Unexpected pairing change")

    def finish(self):
        rows = self.tx.execute("""
            SELECT v.test_id,t.contest_id,p.event_id,
                   CASE WHEN v.version=1 THEN coalesce(t.replaces,t.parent_test_id) ELSE v.test_id END
            FROM test_versions v JOIN tests t USING(test_id)
            LEFT JOIN payments p USING(test_id,version) WHERE v.request=? ORDER BY v.rowid
        """, (self.request,)).fetchall()
        if self.start is not None:
            raise JournalError("Unfinished reading")
        if self.fixed is not None:
            self._check_pairing(rows)
        # Settlement can require fresh readings alongside the authorized change.
        if self.changing is not None and sum(row[3] == self.changing for row in rows) != 1:
            raise MultipleVersions()
        if not rows:
            return
        tests = tuple(row[0] for row in rows)
        if len(set(tests)) != len(tests):
            raise MultipleVersions(tests)
        contests = tuple(dict.fromkeys(row[1] for row in rows if row[1] is not None))
        events = tuple(row[2] for row in rows if row[2] is not None)
        checked = {}

        def read(number):
            if number is None:
                return None
            if number not in checked:
                item = results._test(self.tx, number, imported=True)
                result = contracts.read_result(self.tx, item, self.now, (None, None))
                if not isinstance(result, Result) or (result.test, result.version) != (number, item.version):
                    raise results.InvalidResult(number)
                checked[number] = result
            return checked[number]

        for test in tests:
            read(test)
        for number in contests:
            match = results.contest(self.tx, number, self.now)
            sides = read(match.first), read(match.second)
            verdict = contracts.read_result(self.tx, match, self.now, sides)
            if (not isinstance(verdict, Comparison) or verdict.contest != number
                    or verdict.version != match.version or verdict.sides != sides):
                raise results.InvalidResult(number)
        if self.journal:
            # The runner validates these same rows against the grants and issues the only receipt.
            adjustment = tests[0] == self.parent
            # A paid revision may belong to a contest. It grants no new side or change of pairing.
            if (rows[0][3] != self.parent or (contests and (not adjustment or not rows[0][1]
                                                          or any(row[1] for row in rows[1:])))
                    or (events != (rows[0][2],) if adjustment else bool(events))):
                raise JournalError("Missing child or unexpected settlement")
            self.journal.tx._permanent_set = tests
            self.journal.tx._remaining_throws = self.dice
            return
        receipt = _receipt(Outcome("done", tests=tests, contests=contests, events=events), {"throws": self.dice})
        self.tx.execute("INSERT INTO receipts(request,outcome,created_at) VALUES (?,?,?)",
                        (self.request, receipt, self.now))


@contextmanager
def run_set(conn, *, commit=True, journal=None, parent=None):
    """Nested writers share a receipt. Read back after the game has settled consequences."""
    outer = _active.get()
    if journal is not None and (journal.tx is not conn or parent is None):
        raise JournalError("Expected the locked parent")
    if outer is not None and _raw(outer.tx) is _raw(conn):
        yield outer
        return
    if not commit and not _raw(conn).in_transaction:
        # A caller may request a transaction it will finish itself.
        conn.execute("BEGIN IMMEDIATE")
    with one_tx(conn) as tx:
        batch = TestSet(tx, journal, parent)
        token = _active.set(batch)
        try:
            with listen(lambda sides, faces: batch.dice.append(dict(sides=sides, faces=faces))):
                yield batch
                batch.finish()
        finally:
            _active.reset(token)
