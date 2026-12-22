"""The Pleatworks fixture. Run in isolation through test_journal."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
import json
from pathlib import Path
import sqlite3
import sys
from threading import Event
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for package in ("discord", "cocbot", "apps"):
    assert package not in sys.modules
    sys.modules[package] = None

from engine.game import Commands, Game, Schema, Texts
from engine.launch import choose

root = Path(sys.argv[1])
using_journal = sys.argv[2] == "journal"
folders = (str(root), "engine/schema") if using_journal else (str(root),)
entries = {}
(root / "settings").write_text("DISCORD_TOKEN=offline\nPLEAT_APPLICATION_ID=837\n", encoding="utf8")
(root / "001_pleats.sql").write_text("""
    CREATE TABLE spools(owner INTEGER PRIMARY KEY, frills INTEGER, note TEXT);
    CREATE TABLE folds(id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, parent INTEGER REFERENCES folds);
""", encoding="utf8")
game = Game(
    key="pleats", title="Pleatworks", env_prefix="PLEAT_", env_file=str(root / "settings"),
    data_dir=str(root), db_default=str(root / "shelf.db"), first_migration="001_pleats.sql",
    variants={"tucked": "tucked"}, default_variant="tucked", roles={}, adjust_digits=2,
    commands=Commands((), ()), texts=Texts({"xx": "Stitches"}, "__main__:entries"),
    schema=Schema(folders, ("__main__:install",)), load_content=None,
    read_values="__main__:values", rules_in_force="__main__:rules",
    start_sheet="__main__:start", copy_sheet="__main__:copy", forget_sheet="__main__:forget",
    make_change="__main__:edit",
)
if not using_journal:
    game = replace(game, read_values=None, rules_in_force=None, start_sheet=None,
                   copy_sheet=None, forget_sheet=None, make_change=None)
choose(game)

from engine.bootstrap import bootstrap
from engine.storage import migrate
from engine.storage.connection import get_conn, using_connection
from engine.storage.one_tx import one_tx
from engine.table import contracts as sheets
from engine.table import journal as j
from engine.table.actions import LostTransaction, preview_input, run
from engine.table.confirmation import Button, fingerprint
from engine.table.records import Action, Expect, Made, Need, Offer, Outcome, Request, Rules, Say, Subject, Version, Viewer

USER = "537614"
CHANNEL = "983644"
COST = ({"frills": -1},)


def install(conn, path):
    conn.execute("PRAGMA synchronous = OFF")
    conn.create_function("tally", 0, lambda: conn.execute("SELECT sum(frills) FROM spools").fetchone()[0])


def free(ctx):
    return Offer((), None, ctx.request.expect.versions)


def priced(ctx):
    return Offer(COST, None, ctx.request.expect.versions)


def rules(tx, campaign, character):
    return Rules({"weave": "twill"}, 47)


def values(tx, character, keys, viewer, place, purpose):
    revision, frills, note = tx.execute("""
        SELECT revision, frills, note FROM characters JOIN spools ON spools.owner=character_id
        WHERE character_id=?
    """, (character,)).fetchone()
    items = [sheets.Value("frills", frills, frills, revision),
             sheets.Value("note", note, note, revision, blank=sheets.Blank(None, "void"))]
    items.extend(sheets.Value("fold", p, p, revision, row=n) for n, p in tx.execute(
        "SELECT id, parent FROM folds WHERE owner=? ORDER BY id", (character,)))
    return sheets.Values(revision, tuple(v for v in items if keys is None or v.key in keys))


def start(call, name, variant):
    call.tx.execute("INSERT INTO spools VALUES (?, 37, NULL)", (call.character,))
    parent = call.tx.execute("INSERT INTO folds(owner) VALUES (?)", (call.character,)).lastrowid
    call.tx.execute("INSERT INTO folds(owner, parent) VALUES (?, ?)", (call.character, parent))
    if name == "Batiste":
        call.journal.event("open", call.character)
        test = call.journal.reserve("width", "Bolt")
        call.journal.reading(test, call.dice(1, 43), (), ())
    return Outcome("done")


def copy(call, source, target):
    call.tx.execute("INSERT INTO spools SELECT ?, frills, note FROM spools WHERE owner=?", (target, source))
    mapping = {}
    for old, parent in call.tx.execute("SELECT id, parent FROM folds WHERE owner=? ORDER BY id", (source,)):
        mapping[old] = call.tx.execute("INSERT INTO folds(owner, parent) VALUES (?, ?)",
                                       (target, mapping[parent] if parent else None)).lastrowid
    if call.action.kind == "reuse":
        mapping[old] = old
    if call.action.kind == "merge":
        mapping[old] = mapping[parent]
    return Outcome("done", made=Made(rows={"fold": mapping}))


def forget(call, character):
    call.tx.execute("DELETE FROM spools WHERE owner=?", (character,))
    call.tx.execute("DELETE FROM folds WHERE owner=?", (character,))
    return Outcome("done")


def edit(call, change):
    field, = change.fields
    call.tx.execute("UPDATE folds SET parent=? WHERE id=? AND owner=?", (field.value, field.row, change.target))
    call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (change.target,))
    call.journal.event("crease", change.target, lines=(j.Line("fold", None, field.value, row=field.row),))
    return Outcome("done")


def pay(call, test, version, *, fake=False, causes=(), reads=(), fault=None):
    old, = call.tx.execute("SELECT frills FROM spools WHERE owner=?", (call.character,)).fetchone()
    if not fake:
        call.tx.execute("UPDATE spools SET frills=frills-1 WHERE owner=?", (call.character,))
        call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (call.character,))
    payer = call.character + 1 if fault == "payer" else call.character
    if fault == "opening":
        old += 1
    return call.journal.event("unravel", call.character, lines=(j.Line("frills", old, old-1, -1),),
                              causes=causes, reads=reads,
                              pays=j.Pays("crimp", payer, call.character, "frills", False,
                                          test=test, version=version))


def pleat(call, fault=None, points=1):
    log = call.journal
    test = log.reserve("tuck", "Hem width")
    if fault == "early":
        log.adjust(test, {}, (), ())
        raise AssertionError("First adjustment did not stop immediately")
    if fault == "empty":
        return Outcome("done")
    if fault == "late":
        log.reading(test, {}, COST, (1,))
    if fault == "standalone":
        events = (pay(call, None, None),)
    elif fault == "one debit":
        events = (pay(call, test, 1, fake=True), pay(call, test, 1))
    else:
        events = tuple(pay(call, test, 1, fake=fault in ("fiction", "opening"), fault=fault) for _ in range(points))
    if fault == "crash":
        raise RuntimeError("snag")
    if fault == "late":
        return Outcome("done")
    price = COST * points
    if fault == "orphan":
        events, price = (), ()
    elif fault == "short":
        price = COST * (points+1)
    elif fault == "amount":
        price = ({"frills": -2},)
    elif fault == "duplicate":
        price, events = COST * 2, events * 2
    elif fault == "one debit":
        price = COST * 2
    elif fault == "borrow":
        price, events = COST, (call.action.number,)
    log.reading(test, {"ridges": call.dice(1, 43)}, price, events)
    if fault == "twice":
        log.adjust(test, {}, (), ())
    return Outcome("done", redraw=(f"test:{test}",), say=(Say("snip", "channel"),))


def create(call):
    return sheets.start_sheet(call, "Taffeta", "tucked", limit=2)


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.db = root / (self._testMethodName + ".db")
        with get_conn(self.db) as tx:
            self.assertEqual(bootstrap(tx), ["001_pleats.sql", "002_preferences.sql", "010_journal.sql"])
            self.assertEqual(bootstrap(tx), [])
        self.person = run(self.db, Request("new", USER, CHANNEL, Action("start")), create).made.character
        self.req = Request("stitch", USER, CHANNEL, Action("pleat", self.person))

    def rows(self, sql, *params):
        with get_conn(self.db) as tx:
            return [tuple(row) for row in tx.execute(sql, params)]

    def test_invariants(self):
        for fault, error in (("empty", j.MissingReading), ("early", j.MissingReading),
                             ("twice", j.MultipleVersions), ("orphan", j.UnclaimedPayment),
                             ("duplicate", j.UnclaimedPayment), ("late", j.UnclaimedPayment),
                             ("standalone", j.WrongPayment), ("amount", j.WrongPrice),
                             ("one debit", j.UnsettledDebit), ("payer", j.UnsettledDebit),
                             ("opening", j.UnsettledDebit), ("short", j.WrongPrice),
                             ("fiction", j.UnsettledDebit), ("crash", RuntimeError)):
            with self.subTest(fault=fault), self.assertRaises(error):
                run(self.db, self.req, lambda c: pleat(c, fault))
            self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,)])
            for table in ("events", "tests", "test_versions"):
                self.assertFalse(self.rows("SELECT * FROM " + table))
        result = run(self.db, self.req, lambda c: pleat(c, points=2))
        first, second = result.events
        self.assertEqual(self.rows("SELECT event_id, action FROM events ORDER BY event_id"),
                         [(first, first), (second, first)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(35,)])
        borrow = replace(self.req, request="borrow", action=replace(self.req.action, number=first))
        with self.assertRaises(j.WrongPayment):
            run(self.db, borrow, lambda c: pleat(c, "borrow", points=0))
        target, = result.tests
        offer = self.offer(target)
        with self.assertRaises(j.ChangedOffer):
            run(self.db, offer, self.unpaid, quote=priced)
        self.assertEqual(self.rows("SELECT version FROM test_versions"), [(1,)])

    def offer(self, target):
        return Request("pin", USER, CHANNEL, Action("tuck", self.person, target, "pin"),
                       Expect((Version("test", target, 1),)))

    @staticmethod
    def unpaid(call):
        call.journal.adjust(call.action.test, {"twist": True}, (), ())
        return Outcome("done")

    def test_wait_and_replay(self):
        throws = []

        def throw(n, sides):
            throws.append((n, sides))
            return [29]

        first = run(self.db, self.req, pleat, dice=throw)
        test, = first.tests
        req = self.offer(test)
        locked, release, started = Event(), Event(), Event()

        def hold(call):
            locked.set()
            assert release.wait(5)
            return self.unpaid(call)

        def rival():
            started.set()
            return run(self.db, replace(req, request="rival"), self.fail, quote=self.fail,
                       clock=lambda: 88 if release.is_set() else self.fail("clock before lock"))

        with ThreadPoolExecutor(2) as workers:
            writer = workers.submit(run, self.db, req, hold, quote=free)
            self.assertTrue(locked.wait(5))
            second = workers.submit(rival)
            self.assertTrue(started.wait(5))
            release.set()
            self.assertEqual(writer.result().status, "done")
            self.assertEqual(second.result().why, "out_of_date")
        self.assertEqual(run(self.db, req, self.fail, quote=self.fail).status, "replayed")
        retry = run(self.db, self.req, pleat, dice=throw)
        self.assertEqual(retry, replace(first, status="replayed", say=()))
        self.assertEqual(throws, [(1, 43)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])
        self.assertEqual(self.rows("SELECT record FROM test_versions WHERE version=1"), [('{"ridges": [29]}',)])
        receipt, = self.rows("SELECT outcome FROM receipts WHERE request=?", self.req.request)
        self.assertEqual(json.loads(receipt[0])["status"], "done")

    def test_dependencies(self):
        a, = run(self.db, self.req, pleat).tests
        b, = run(self.db, replace(self.req, request="next"), pleat).tests
        own, other = Version("test", a, 1), Version("test", b, 1)

        def spend(call):
            payment = pay(call, a, 2, causes=(own,), reads=(other,))
            call.journal.adjust(a, {}, COST, (payment,))
            return Outcome("done")

        def count(test):
            with get_conn(self.db) as tx:
                return [item.reason for item in j.closed(tx, test)]

        req = replace(self.offer(a), expect=Expect((own, other)))
        run(self.db, req, spend, quote=priced)
        self.assertEqual(count(a), [])
        self.assertEqual(count(b), [])
        self.assertEqual(run(self.db, replace(self.offer(b), request="again", expect=req.expect),
                             self.fail, quote=self.fail).why, "out_of_date")

        def attach(call):
            call.journal.event("fold", self.person, causes=(own, other), reason="pleated")
            return Outcome("done")

        def more(call):
            call.journal.event("fold", self.person, causes=(own, Version("test", a, 2)), reason="tacked")
            return Outcome("done")

        for bad in (Version("test", b+1, 1), Version("test", b, 2)):
            with self.assertRaises(j.InvalidCause):
                run(self.db, replace(self.req, request="ghost"),
                    lambda c: c.journal.event("tear", self.person, causes=(bad,)) and Outcome("done"))
        marks = run(self.db, replace(self.req, request="attach"), attach)
        target = replace(self.req, request="more", action=Action("fold", self.person, a))
        extra = run(self.db, target, more)
        self.assertEqual(count(a), ["pleated", "tacked"])
        self.assertEqual(count(b), ["pleated"])
        self.assertEqual(run(self.db, replace(self.offer(b), request="closed"),
                             self.fail, quote=free).why, "closed")
        for event, expected in zip(marks.events + extra.events, (["tacked"], [])):
            def undo(call):
                call.journal.event("undo", self.person, follows=event, reverts=event)
                return Outcome("done")

            run(self.db, replace(self.req, request=f"undo{event}"), undo)
            with self.assertRaises(j.AlreadyReverted):
                run(self.db, replace(self.req, request="duplicate undo"), undo)
            self.assertEqual(count(a), expected)
            self.assertEqual(count(b), [])
        self.assertFalse(self.rows("SELECT 1 FROM events WHERE follows=action"))

    def test_confirm(self):
        req = replace(self.req, expect=Expect(until=817), action=replace(self.req.action, number=38))
        need = Need(("loose", "twisted"), "Turn?", {"width": 38}, COST,
                    Subject("edge", "hem", "Hem", 38, {"lip": 31}, "ask", "loose"))

        def reconsider(call):
            if call.confirmed:
                self.assertEqual(call.confirmed.need, need)
                pay(call, None, None)
                return Outcome("done")
            call.tx.execute("DELETE FROM spools")
            return Outcome("needs", need=need)

        def preview(ctx):
            return req.expect, need

        def refuse(call):
            call.tx.execute("DELETE FROM spools")
            return Outcome("refused", why="tight")

        self.assertEqual(run(self.db, req, refuse, clock=lambda: 815).why, "tight")
        result = run(self.db, req, reconsider, clock=lambda: 816)
        parts = result.confirmation
        button = Button.decode(Button.shown(parts).encode())
        for record in (parts, button):
            with self.assertRaisesRegex(TypeError, "prompt"):
                type(record)(**{key: value for key, value in vars(record).items() if key != "prompt"})
        with self.assertRaisesRegex(ValueError, "prompt"):
            replace(button, prompt=0).encode()
        with self.assertRaises(ValueError):
            Button.decode("c:delete::" + "A" * 66)
        self.assertEqual(button.until, 817)
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,)])
        self.assertFalse(self.rows("SELECT 1 FROM receipts WHERE request=?", req.request))
        for changed in (
            replace(parts, actor="773"), replace(parts, channel="883"), replace(parts, revision=56),
            replace(parts, prompt=parts.prompt + 1),
            replace(parts, campaign=87), replace(parts, rules_version=48), replace(parts, until=818),
            replace(parts, expect=Expect((Version("other", 73, 38),))),
            replace(parts, need=replace(need, shown={"width": 39})),
            replace(parts, need=replace(need, reasons=("twisted",))),
            replace(parts, need=replace(need, price=())),
            replace(parts, need=replace(need, subject=replace(need.subject, parts={"lip": 39}))),
            *(replace(parts, action=replace(parts.action, **{k: v})) for k, v in
              dict(kind="other", offer="pleated", number=39, character=96, test=97,
                   typed_name="Twill", data={"pin": 97}).items())
        ):
            self.assertNotEqual(fingerprint(changed), button.digest)
        largest = replace(parts, actor=str(2**64-1), channel=str(2**64-1), until=2**32-1,
                          action=Action("rethread_pleats", self.person, 2**63-1, "interweave_fine", -2**63))
        full = Button.shown(largest)
        self.assertLessEqual(len(full.encode()), 100)
        self.assertEqual(Button.decode(full.encode()), full)
        with self.assertRaisesRegex(ValueError, "target"):
            replace(full, target=2**63).encode()

        press = replace(req, request="confirm")
        for wrong in (replace(press, actor="888"), replace(press, channel="666")):
            self.assertEqual(run(self.db, wrong, self.fail, confirm=button, preview=self.fail,
                                 clock=lambda: 818).why, "unavailable")
        self.assertEqual(run(self.db, press, self.fail, confirm=button, preview=self.fail,
                             clock=lambda: 818).why, "expired")
        changed = replace(press, action=replace(req.action, number=39))
        self.assertEqual(run(self.db, changed, self.fail, confirm=button, preview=preview,
                             clock=lambda: 817).why, "out_of_date")
        self.assertEqual(run(self.db, press, reconsider, confirm=button, preview=preview,
                             clock=lambda: 817).status, "done")
        self.assertEqual(run(self.db, press, self.fail, confirm=button, clock=self.fail).status, "replayed")
        stale = run(self.db, replace(press, request="repeat"), self.fail,
                    confirm=button, preview=preview, clock=lambda: 817)
        self.assertEqual(stale.status, "replayed")
        self.assertEqual(self.rows("SELECT confirmation FROM receipts WHERE request='confirm'"), [(button.encode(),)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])

    def test_collection(self):
        test, = run(self.db, self.req, pleat).tests
        for kind in ("reuse", "merge"):
            with self.assertRaisesRegex(ValueError, "fresh row"):
                run(self.db, replace(self.req, request=kind, action=Action(kind, self.person)),
                    lambda c: sheets.copy_sheet(c, "Poplin", limit=2))
        duplicate = replace(self.req, request="duplicate")
        result = run(self.db, duplicate, lambda c: sheets.copy_sheet(c, "Poplin", limit=2))
        clone = result.made.character
        self.assertEqual(run(self.db, duplicate, self.fail).made, result.made)
        self.assertEqual(run(self.db, Request("extra", USER, CHANNEL, Action("start")), create).why, "collection_full")
        with get_conn(self.db) as tx:
            original, copied = (sheets.read_values(tx, number, None, Viewer(USER), "private", "edit")
                                for number in (self.person, clone))
        self.assertIsNone(copied.items[1].stored)
        old, child = original.items[-2:]
        new, link = copied.items[-2:]
        self.assertNotEqual(old.row, new.row)
        self.assertEqual(link.now, new.row)
        self.assertEqual(result.made.rows["fold"], {old.row: new.row, child.row: link.row})
        clear = sheets.Change("flatten", clone, (sheets.Edit("fold", "clear", None, link.row),), "")
        with self.assertRaisesRegex(ValueError, "authorized action"):
            run(self.db, Request("swapped", USER, CHANNEL, clear.action()),
                lambda c: sheets.make_change(c, replace(clear, reason="unexpected")))
        run(self.db, Request("flatten", USER, CHANNEL, clear.action()),
            lambda c: sheets.make_change(c, clear))
        self.assertEqual(self.rows("SELECT parent FROM folds WHERE id=?", link.row), [(None,)])
        self.assertEqual(self.rows("SELECT parent FROM folds WHERE id=?", child.row), [(old.row,)])
        self.assertEqual(self.rows("SELECT count(*) FROM tests"), [(1,)])
        self.assertEqual(run(self.db, replace(self.req, actor="667", request="intruder"),
                             sheets.forget_sheet).why, "unavailable")
        run(self.db, replace(self.req, request="remove"), sheets.forget_sheet)
        self.assertEqual(self.rows("SELECT character_id FROM characters"), [(clone,)])
        self.assertEqual(run(self.db, self.offer(test), self.fail).why, "unavailable")
        self.assertEqual(run(self.db, self.req, self.fail).status, "replayed")
        self.assertEqual(self.rows("SELECT test_id, character_id FROM tests"), [(test, self.person)])
        self.assertEqual(self.rows("SELECT event_id, character_id FROM events WHERE request='stitch'"), [(1, self.person)])
        fresh = run(self.db, Request("fresh", USER, CHANNEL, Action("start")), create).made.character
        self.assertGreater(fresh, clone)
        later = run(self.db, Request("fresh-test", USER, CHANNEL, Action("pleat", fresh)), pleat)
        self.assertGreater(later.tests[0], test)
        self.assertGreater(later.events[0], 1)
        run(self.db, Request("remove highest", USER, CHANNEL, Action("delete", fresh)), sheets.forget_sheet)
        newer = run(self.db, Request("newer", USER, CHANNEL, Action("start")), create).made.character
        self.assertGreater(newer, fresh)

    def test_start(self):
        result = run(self.db, Request("woven", USER, CHANNEL, Action("start")),
                     lambda c: sheets.start_sheet(c, "Batiste", "tucked", limit=2), clock=lambda: 237.8)
        self.assertEqual(self.rows("SELECT character_id, authority FROM events"), [(result.made.character, "owner")])
        self.assertEqual(self.rows("SELECT character_id FROM tests"), [(result.made.character,)])
        self.assertEqual(self.rows("SELECT created_at FROM receipts WHERE request='woven'"), [(237,)])

    def test_balances(self):
        def piece(call):
            for delta in (7, -1, 4):
                if delta < 0:
                    pleat(call)
                    continue
                old, = call.tx.execute("SELECT tally()").fetchone()
                call.tx.execute("UPDATE spools SET frills=frills+?", (delta,))
                call.journal.event("restore", self.person, lines=(j.Line("frills", old, old+delta),))
            return Outcome("done")

        self.assertEqual(run(self.db, self.req, piece).status, "done")
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(47,)])

    def test_authorizer(self):
        def interrupt(call):
            pay(call, call.journal.reserve("bias", "Cut"), 1)
            if control == "script":
                call.tx.executescript("SELECT 1;")
            else:
                call.tx.cursor().execute(control)
            return Outcome("done")

        with get_conn(self.db) as conn, using_connection(self.db, conn):
            def ordinary_write():
                conn.execute("BEGIN")
                conn.rollback()

            for control in ("COMMIT", "ROLLBACK", "BEGIN", "script"):
                with self.subTest(control=control), self.assertRaisesRegex(sqlite3.DatabaseError, "not authorized"):
                    run(self.db, self.req, interrupt)
                ordinary_write()
                self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,)])
                self.assertFalse(self.rows("SELECT * FROM tests"))
                self.assertFalse(self.rows("SELECT * FROM events"))
            self.assertEqual(run(self.db, self.req, lambda c: Outcome("refused")).status, "refused")
            ordinary_write()
            self.assertEqual(run(self.db, self.req, pleat).status, "done")
            ordinary_write()

    def test_rights(self):
        typed = Action("shape", typed_name="Satin")
        first, = run(self.db, replace(self.req, action=typed), lambda c: pleat(c, points=0)).tests
        req = Request("alter", USER, CHANNEL, replace(typed, test=first, offer="pin"),
                      Expect((Version("test", first, 1),)))
        for wrong in (replace(req, channel="886"), replace(req, actor="444")):
            self.assertEqual(run(self.db, wrong, self.fail, quote=free).why, "unavailable")
        other, = run(self.db, replace(self.req, request="own"), pleat).tests

        def cross(call):
            call.journal.adjust(other, {}, (), ())
            return self.unpaid(call)

        with self.assertRaisesRegex(j.JournalError, "No authority"):
            run(self.db, req, cross, quote=free)
        with self.assertRaisesRegex(j.JournalError, "Unexpected outcome"):
            run(self.db, replace(self.req, request="bad"), lambda c: Outcome("unknown"))

    def test_offer(self):
        test, = run(self.db, self.req, pleat).tests
        req = self.offer(test)
        bare = replace(req, action=replace(req.action, offer=""), expect=Expect())
        with self.assertRaises(j.MissingOffer):
            run(self.db, bare, self.unpaid)
        with self.assertRaisesRegex(j.JournalError, "quote"):
            run(self.db, bare, self.fail, quote=priced)
        self.assertEqual(run(self.db, req, self.fail).why, "unavailable")
        self.assertEqual(run(self.db, replace(req, expect=Expect()), self.fail, quote=free).why, "out_of_date")
        stale = replace(req, expect=replace(req.expect, values={"frills": 37}))
        self.assertEqual(run(self.db, stale, self.fail, quote=free).why, "out_of_date")
        self.assertEqual(run(self.db, req, self.fail, quote=lambda c: Offer(
            COST, None, (Version("test", test, 2),))).why, "out_of_date")

        def substitute(call):
            new = call.journal.reserve("dart", "Panel", replaces=test)
            event = pay(call, new, 1)
            call.journal.reading(new, call.dice(1, 43), COST, (event,))
            return Outcome("done")

        with self.assertRaises(j.MissingOffer):
            run(self.db, bare, substitute)
        with self.assertRaises(j.ChangedOffer):
            run(self.db, req, lambda c: substitute(c) and substitute(c), quote=priced)
        with self.assertRaises(j.ChangedOffer):
            run(self.db, req, substitute, quote=free)
        result = run(self.db, req, substitute, quote=priced)
        self.assertEqual(self.rows("SELECT replaces FROM tests WHERE test_id=?", result.tests[0]), [(test,)])
        other = run(self.db, replace(req, request="second"), self.fail, quote=self.fail)
        self.assertEqual(other.why, "out_of_date")
        ref = Version("frame", 946, 3)
        external = Request("frame", USER, CHANNEL, Action("lock", self.person, offer="tie"), Expect((ref,)))
        self.assertEqual(run(self.db, external, lambda c: Outcome("done"), lookup=lambda *args: 3,
                             quote=free).status, "done")

    def test_deadlines(self):
        ordinary = replace(self.req, expect=Expect(until=718))
        self.assertEqual(run(self.db, ordinary, self.fail, clock=lambda: 719).why, "expired")
        accepted = run(self.db, ordinary, pleat, clock=lambda: 718.9)
        self.assertEqual(accepted.status, "done")
        test, = accepted.tests
        req = self.offer(test)
        need = Need(("narrow",), "Pin?", {}, COST)

        def ask(call):
            return Outcome("needs", need=need)

        def quote(ctx):
            return replace(priced(ctx), until=738)

        self.assertEqual(run(self.db, req, self.fail, quote=quote, clock=lambda: 739).why, "expired")
        parts = run(self.db, req, ask, quote=quote, clock=lambda: 738).confirmation
        self.assertEqual(parts.until, 738)
        self.assertEqual(run(self.db, req, ask, quote=priced, clock=lambda: 738).confirmation.until, 2538)
        with self.assertRaises(j.ChangedOffer):
            run(self.db, req, ask, quote=free)
        with self.assertRaises(j.ChangedOffer):
            run(self.db, req, self.fail, confirm=Button.shown(parts), quote=free,
                preview=lambda ctx: (req.expect, need), clock=lambda: 738)

    def test_confirmed_payments(self):
        need = Need(("narrow",), "Snip?", {}, COST)

        def ask(call):
            return Outcome("needs", need=need)

        with self.assertRaises(j.JournalError):
            run(self.db, self.req, lambda c: c.dice(1, 43) and ask(c))
        button = Button.shown(run(self.db, self.req, ask, clock=lambda: 925).confirmation)
        press = replace(self.req, request="yes")

        def confirm(writer, now=2725):
            return run(self.db, press, writer, confirm=button, preview=lambda ctx: (Expect(), need),
                       clock=lambda: now)

        self.assertEqual(confirm(self.fail, 2726).why, "expired")
        with self.assertRaises(j.JournalError):
            confirm(ask)
        with self.assertRaises(j.WrongPrice):
            confirm(lambda c: pleat(c, points=0))
        with self.assertRaises(j.WrongPrice):
            confirm(lambda c: pay(c, None, None) and pleat(c))
        self.assertEqual(confirm(pleat).status, "done")
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])

    def test_lost_transaction(self):
        with get_conn(self.db) as db:
            db.executescript("""
                CREATE TRIGGER torn BEFORE UPDATE OF note ON spools WHEN NEW.note='torn'
                BEGIN SELECT RAISE(ROLLBACK, 'torn'); END;
            """)

        def lose(tx):
            try:
                tx.execute(conflict)
            except sqlite3.IntegrityError:
                return
            self.fail("Expected SQLite to undo the transaction")

        def writer(call):
            cursor = call.tx.cursor()
            sql = "WITH tag AS (SELECT 1) UPDATE spools SET frills=frills+7"
            cursor.execute(sql)
            lose(call.tx)
            if route == "nested":
                with one_tx(call.tx):
                    pleat(call)
            elif route == "cursor":
                cursor.execute(sql)
            elif route == "direct":
                call.tx.execute(sql)
            elif route == "script":
                call.tx.executescript(sql)
            elif route == "return":
                return Outcome("refused")
            self.fail("SQL accepted after automatic rollback")

        for conflict in ("INSERT OR ROLLBACK INTO spools(owner) SELECT owner FROM spools",
                         "UPDATE spools SET note='torn'"):
            for route in ("nested", "cursor", "direct", "script", "return"):
                error = sqlite3.DatabaseError if route == "script" else LostTransaction
                with self.subTest(conflict=conflict, route=route), self.assertRaises(error):
                    run(self.db, self.req, writer)
                self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,)])
                self.assertFalse(self.rows("SELECT * FROM tests"))
                self.assertFalse(self.rows("SELECT * FROM receipts WHERE request='stitch'"))

    def test_protected_preview(self):
        need = Need(("tension",), "Trim?", {})
        ask = lambda c: Outcome("needs", need=need)
        button = Button.shown(run(self.db, self.req, ask).confirmation)
        req = replace(self.req, request="accept")

        def confirm(preview):
            return run(self.db, req, lambda c: Outcome("done"), confirm=button, preview=preview)

        def check_dice(ctx):
            return preview_input(ctx, lambda c: c.dice(1, 43) and ask(c), Expect())

        with self.assertRaisesRegex(j.JournalError, "cannot roll"):
            confirm(check_dice)

        def broken(ctx):
            ctx.tx.execute("RELEASE journal_preview")
            return Expect(), need

        with self.assertRaises(LostTransaction):
            confirm(broken)

        def conflict(ctx):
            with self.assertRaises(sqlite3.IntegrityError):
                ctx.tx.execute("INSERT OR ROLLBACK INTO spools(owner) SELECT owner FROM spools")
            return Expect(), need

        with self.assertRaises(LostTransaction):
            confirm(conflict)

        def stage(call):
            with one_tx(call.tx):
                call.tx.execute("UPDATE spools SET frills=8")
            call.journal.event("provisional", self.person)
            call.tx.commit()
            return ask(call)

        def preview(ctx):
            ctx.tx.execute("UPDATE spools SET note='temporary'")
            return preview_input(ctx, stage, Expect())

        self.assertEqual(confirm(preview).status, "done")
        self.assertEqual(self.rows("SELECT frills, note FROM spools"), [(37, None)])
        self.assertFalse(self.rows("SELECT * FROM events"))

    def test_binding(self):
        def writer(call):
            log = call.journal
            self.assertFalse(hasattr(log, "for_request"))
            with self.assertRaises(FrozenInstanceError):
                log.request = replace(self.req, actor="ghost")
            for req in (replace(self.req, request="ghost"), replace(self.req, actor="7"),
                        replace(self.req, action=Action("pleat", self.person+1))):
                with self.assertRaises(j.UnauthorizedRecord):
                    replace(log, request=req)
            with self.assertRaises(j.UnauthorizedRecord):
                log.event("edge", self.person+1)
            with self.assertRaises(j.UnauthorizedRecord):
                log.start("Felt", "tucked", 7)
            return pleat(call)

        run(self.db, self.req, writer)
        for table in ("tests", "test_versions", "events"):
            self.assertEqual(self.rows("SELECT request FROM " + table), [("stitch",)])

    def test_payment_scope(self):
        def disconnected(call):
            pay(call, None, None)
            return pleat(call, points=0)

        req = replace(self.req, action=replace(self.req.action, offer="stretch"),
                      expect=Expect((Version("rules", 1, 47),)))
        with self.assertRaises(j.WrongPayment):
            run(self.db, req, disconnected, quote=priced)
        need = Need(("loose",), "Pin?", {}, COST)
        button = Button.shown(run(self.db, self.req, lambda c: Outcome("needs", need=need)).confirmation)
        with self.assertRaises(j.WrongPayment):
            run(self.db, self.req, disconnected, confirm=button, preview=lambda ctx: (Expect(), need))
        test, = run(self.db, self.req, pleat).tests

        def extra(call):
            number = call.journal.reserve("edge", "Edge", replaces=test) if substitute else test
            version = 1 if substitute else 2
            payment = pay(call, number, version)
            call.journal.reading(number, {}, COST, (payment,))
            pay(call, None, None)
            return Outcome("done")

        for substitute in (False, True):
            with self.assertRaises(j.WrongPrice):
                run(self.db, self.offer(test), extra, quote=priced)
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])

    def test_answer_once(self):
        req = replace(self.req, action=Action("wave", typed_name="Flax"))
        need = Need(("loose",), "Wave?", {})

        def ask(key):
            parts = run(self.db, replace(req, request=key), lambda c: Outcome("needs", need=need), clock=lambda: 817)
            return Button.decode(Button.shown(parts.confirmation).encode())

        first, second = ask("scallop"), ask("curl")
        self.assertNotEqual(first, second)
        other = replace(req, request="other", actor="657")
        self.assertEqual(run(self.db, other, self.fail, confirm=first, preview=self.fail,
                             clock=lambda: 818).why, "unavailable")

        def answer(key, button=first):
            return run(self.db, replace(req, request=key), lambda c: pleat(c, points=0),
                       preview=lambda ctx: (Expect(), need), confirm=button, clock=lambda: 818)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(answer, ("yes", "again")))
        self.assertEqual(sorted(r.status for r in results), ["done", "replayed"])
        self.assertEqual(results[0].tests, results[1].tests)
        self.assertEqual(answer("another", second).status, "done")
        self.assertEqual(self.rows("SELECT count(*) FROM tests"), [(2,)])
        self.assertEqual(self.rows("SELECT count(confirmation) FROM receipts"), [(2,)])

    def test_savepoint(self):
        def nested(call):
            with get_conn(self.db) as borrowed:
                self.assertIs(borrowed, call.tx)
                with one_tx(borrowed, dry=True):
                    pleat(call)
            with one_tx(call.tx):
                return pleat(call)

        actual = run(self.db, self.req, nested)
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])
        self.assertEqual(len(actual.tests), 1)


if __name__ == "__main__":
    game.resolve_startup()
    assert not game.facilities.outbox and not game.facilities.questions
    if using_journal:
        for broken, field in (
            (replace(game, schema=Schema((str(root),))), "schema.folders"),
            (replace(game, schema=Schema(folders + ("engine/schema",))), "repeats"),
            (replace(game, commands=Commands((), ("__main__:create",))), "value_list"),
        ):
            with unittest.TestCase().assertRaisesRegex(SystemExit, field):
                broken.resolve_startup()
        for filename in ("044_torn.sql", "9_tuck.py", "1047_purl.sql"):
            path = root / filename
            path.touch()
            with unittest.TestCase().assertRaisesRegex(SystemExit, filename):
                game.resolve_startup()
            path.unlink()
        with unittest.TestCase().assertRaisesRegex(SystemExit, "field make_change"):
            replace(game, make_change="__main__:bad_target").resolve_startup()
        with unittest.TestCase().assertRaisesRegex(SystemExit, "rules_in_force"):
            replace(game, rules_in_force=None).resolve_startup()
        assert migrate.MIGRATIONS_DIR == root
        unittest.main(argv=[sys.argv[0]])
    else:
        replace(game, rules_in_force=None).resolve_startup()
        with get_conn(root / "plain.db") as conn:
            assert bootstrap(conn) == ["001_pleats.sql"]
            assert bootstrap(conn) == []
            assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='receipts'").fetchall()
            (root / "100_more.sql").write_text("CREATE TABLE trims(id INTEGER)", encoding="utf8")
            assert bootstrap(conn) == ["100_more.sql"]
            (root / "099_wrong.sql").touch()
            with unittest.TestCase().assertRaisesRegex(RuntimeError, "099_wrong.sql"):
                bootstrap(conn)
