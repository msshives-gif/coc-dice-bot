"""The Pleatworks fixture. Run in isolation through test_journal."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from functools import lru_cache
import json
from pathlib import Path
import sqlite3
import sys
from threading import Barrier, Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Import the sibling helper directly. Initializing the tests package would load CoC.
sys.path.insert(1, str(Path(__file__).resolve().parent))
from tools.packages import RULES
for package in ("discord", *RULES, "apps"):
    assert package not in sys.modules
    sys.modules[package] = None

from engine.game import Commands, Game, Schema, Texts
from engine.launch import choose
from engine.text import neutral

root = Path(sys.argv[1])
using_journal = sys.argv[2] == "journal"
folders = (str(root), "engine/schema") if using_journal else (str(root),)
# A language the engine does not speak supplies the shared wording too (here, the English).
entries = {key: (text,) for key, text in neutral.ENGLISH.items()}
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
    make_change="__main__:edit", may_unseal="__main__:may_unseal" if using_journal else None,
)
game_tests = ("check_options", "start_test", "read_result", "show_result", "offers_for", "answer")
if using_journal:
    game = replace(game, operations=("start_sheet", "copy_sheet", "forget_sheet", "make_change",
                                    "start_test", "answer", "show_result", "check_options"),
                   **{name: "__main__:" + name for name in game_tests})
else:
    game = replace(game, read_values=None, rules_in_force=None, start_sheet=None,
                   copy_sheet=None, forget_sheet=None, make_change=None)
choose(game)

from engine.bootstrap import bootstrap
from engine.storage import migrate
from engine.storage.connection import connect, get_conn, using_connection
from engine.storage.one_tx import one_tx
from engine.table import actions, contracts as sheets, receipts, results
from engine.table import records as r
from engine.table import journal as j
from engine.table.action_lock import LostTransaction
from engine.table.action_preview import preview_input
from engine.table.actions import run
from engine.table.confirmation import Button, OfferButton, fingerprint
from engine.storage.generation import BARE_LIMIT, read_generation
from engine.table.records import Action, Expect, Made, Need, Offer, Outcome, Request, Rules, Say, Subject, Version, Viewer

USER = "537614"
CHANNEL = "983644"
COST = ({"frills": -1},)


def may_unseal(tx, test, user):
    return user == GUEST


def install(conn, path):
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    conn.create_function("tally", 0, lambda: conn.execute("SELECT sum(frills) FROM spools").fetchone()[0])


def free(ctx):
    return Offer((), None, ctx.request.expect.versions, may="actor")


def priced(ctx):
    return Offer(COST, None, ctx.request.expect.versions)


def rules(tx, campaign, character):
    return Rules({"weave": "twill"}, 47)


def values(tx, character, keys, viewer, place, purpose):
    if path := faults.get("opening"):
        with get_conn(path) as borrowed:
            assert tx is borrowed
        tx.execute("UPDATE spools SET note='opening'")
    if faults.get("write_on_read"):
        tx.execute("UPDATE spools SET note='cached'")
        faults["order"].append("values")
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
        call.journal.reading(test, call.dice(1, 43), (), (), source="thrown")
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
        log.reading(test, {}, COST, (1,), source="chosen", choice=r.number_choice(9))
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
    log.reading(test, {"ridges": call.dice(1, 43)}, price, events, source="thrown")
    if fault == "twice":
        log.adjust(test, {}, (), ())
    return Outcome("done", redraw=(f"test:{test}",), say=(Say("snip", "channel"),))


def create(call):
    return sheets.start_sheet(call, "Taffeta", "tucked", limit=2)


SELVEDGE = Subject("weft", "scallop", "Scallop", 23, {})
GUEST = "923745"
WINDOW = 83
faults = {}
starts = []


def check_options(tx=None, character=None):
    return (r.Option("stiffen", "Stiffen", "toggle", False, conflicts=("lace",)),
            r.Option("lace", "Lace", "number", None, range=(1, 43)))


def _balance(call):
    return call.tx.execute("SELECT frills FROM spools WHERE owner=?", (call.character,)).fetchone()[0]


def start_test(call, subject, options, contest, replaces):
    starts.append(call.request)
    lace = options.get("lace")
    cost = COST if lace or options.get("stiffen") else ()
    if (subject.kind != "weft" or (lace and options.get("stiffen"))
            or (cost and (not call.character or not _balance(call)))):
        return Outcome("refused", "snag")
    reasons = tuple(k for k, needed in (("seal", subject.restriction), ("lace", lace)) if needed)
    if reasons and not call.confirmed and not faults.get("skip_confirm"):
        return Outcome("needs", need=Need(reasons, "Seal?", dict(options), cost, subject))
    n = call.journal.reserve(subject.key, subject.label, replaces=replaces)
    payments = (pay(call, n, 1),) if cost else ()
    if faults.get("snag"):
        assert payments and call.tx.execute("SELECT 1 FROM events WHERE event_id=?", payments).fetchone()
        assert _balance(call) == 36
        raise RuntimeError("Broken shuttle")
    face = lace or call.dice(1, 43)[0]
    call.journal.reading(n, dict(width=subject.value, face=face, stiff=bool(options.get("stiffen"))),
                         cost, payments, source="chosen" if lace else "thrown", choice=r.number_choice(lace))
    if contest == "open":
        if not faults.get("omit"):
            call.journal.open_contest(n, call.now + 47)
    elif contest is not None and not faults.get("omit"):
        if faults.get("wrong"):
            contest += 1
        if faults.get("twice"):
            call.journal.answer_contest(contest, n)
            n = call.journal.reserve(subject.key, subject.label)
            call.journal.reading(n, {}, (), (), source="thrown")
        if call.journal.answer_contest(contest, n) != 2:
            raise AssertionError("Answer version missing")
    return Outcome("done")


def read_result(tx, record, now, sides):
    if faults.get("write_on_read"):
        tx.execute("UPDATE spools SET frills=37")
        faults["order"].append("result")
    if "evaluations" in faults:
        faults["evaluations"].append((type(record).__name__, record.id, record.version))
    if isinstance(record, r.Test):
        if faults.get("lost"):
            raise results.Unreadable(record.id)
        if "width" not in record.history[0].record:
            return r.Result(record.id, record.version, True, "pleat", False, (), None)
        assert sides == (None, None)
        if faults.get("partial") == "test":
            return {"word": "spiral"}
        width = record.history[0].record["width"]
        extra = int(record.history[0].record["stiff"])
        for item in record.history:
            if item.kind == "adjust":
                extra += item.record.get("lift", 0)
            else:
                face = item.record["face"]
                pledged = item.source == "chosen"
        score = face % 17 + extra
        passed = score >= 11
        result = r.Result(record.id, record.version, passed, "frayed" if not passed else "smooth",
                          not passed, (), dict(width=width, score=score, face=face, pledged=pledged))
        return replace(result, **faults.get("result", {}))
    if faults.get("partial") in ("contest", record.state):
        return {"state": record.state}
    assert all(s.counts_as_failed == (not s.passed) for s in sides if s)
    names = ("first", "second")
    promised = tuple(name for name, side in zip(names, sides) if side and side.detail["pledged"])
    winner = by = margin = None
    if sides[1]:
        left, right = (item.detail for item in sides)
        if len(promised) == 1:
            winner, by = promised[0], "lace"
        elif left["score"] != right["score"]:
            winner, by = names[left["score"] < right["score"]], "ridge"
        elif left["width"] != right["width"]:
            winner, by = names[left["width"] > right["width"]], "narrow"
        else:
            winner, by = "gm", "tie"
        if winner != "gm":
            margin = sides[names.index(winner)].detail["score"]
    result = r.Comparison(record.id, record.state, record.version, record.until, sides, promised, winner, by, margin)
    return replace(result, **faults.get("comparison", {}))


def show_result(tx, position, viewer, place, size):
    if faults.get("write_on_read"):
        tx.execute("UPDATE spools SET note='display'")
    result = position.result
    side = result if isinstance(result, r.Result) else result.sides[0]
    fields = tuple((test.label, str(test.history[0].record["face"])) for test in position.histories)
    return r.Display("Textile", 837, (side.word, size, place, str(position.now)), fields, f"Swatch #{side.test}")


def offers_for(tx, position, viewer, place, now):
    assert not faults.get("no_quote"), "Stale versions must stop before a fresh quote"
    reads = position.reads
    if not position.test:
        invite = Offer((), position.contest.until, reads, "answer", "Weave", "anyone")
        return (replace(invite, **faults.get("invite", {})),)
    end = position.last_roll_or_choice_at + WINDOW
    if faults.get("drop"):
        reads = reads[:-1]
    if faults.get("extra"):
        reads += (Version("rules", 1, 47),)
    if faults.get("history"):
        return ()
    test = position.test
    options = []
    if not position.result.detail["pledged"]:
        options.append(Offer((), end, reads, "turn", "Turn", "roller"))
    balance = tx.execute("SELECT frills FROM spools WHERE owner=?", (test.character,)).fetchone()
    if faults.get("force") or (balance and balance[0]):
        lift = Offer(() if faults.get("free") else COST, end, reads, "lift", "Lift")
        options.append(replace(lift, **faults.get("lift", {})))
        if faults.get("duplicate"):
            options.append(replace(lift, price=({"loops": -1},)))
        if position.result.counts_as_failed and sum(e.source == "thrown" for e in test.history) == 1:
            options.append(Offer(COST, end, reads, "recast", "Recast"))
        options.append(Offer(COST, end, reads, "lace", "Lace", confirm=True, choice=r.NUMBER))
    return tuple(options)


def answer(call, about, key, typed):
    test = about.id
    version = j.version_of(call.tx, test)
    if key == "lace" and not call.confirmed and not faults.get("skip_confirm"):
        return Outcome("needs", need=Need(("lace",), "Lace?", {"frills": _balance(call)}, COST))
    payment = () if key == "turn" else (pay(call, test, version + 1, causes=(Version("test", test, version),)),)
    if key == "lift":
        call.journal.adjust(test, {"lift": 1}, COST, payment)
    else:
        old = results.position(call.tx, about, call.now).test
        prior = next(e for e in reversed(old.history) if e.kind == "reading")
        if key == "turn":
            call.journal.reading(test, {"face": 44 - prior.record["face"]}, (), (),
                                 source="same", rereads=prior.version)
        elif key == "lace":
            if faults.get("throw_lace"):
                call.dice(1, 43)
            call.journal.reading(test, {"face": typed.choice.value}, COST, payment, source="chosen", choice=typed.choice)
        else:
            call.journal.reading(test, {"face": call.dice(1, 43)[0]}, COST, payment, source="thrown")
    return Outcome("done")


@lru_cache(maxsize=1)
def template():
    # Each test still opens its own file, including both connections in a race.
    path = root / "template.db"
    with get_conn(path) as tx:
        migrate.migrate(tx, through=1)
        bootstrap(tx)
        original = read_generation(tx)
        assert bootstrap(tx) == []
        assert read_generation(tx) == original
    person = run(path, Request("new", USER, CHANNEL, Action("start")), create).made.character
    return path.read_bytes(), person


class JournalTests(unittest.TestCase):
    def setUp(self):
        faults.clear()
        self.db = root / (self._testMethodName + ".db")
        data, self.person = template()
        from helpers import fixed_database_path
        self.db.write_bytes(data)
        self.enterContext(fixed_database_path(self.db))
        self.reader = connect(self.db)
        self.addCleanup(self.reader.close)
        self.req = Request("stitch", USER, CHANNEL, Action("pleat", self.person))

    def rows(self, sql, *params):
        return [tuple(row) for row in self.reader.execute(sql, params)]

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
                          action=Action("rethread_pleats", self.person, 2**63-1, "interweave_xx", -2**63))
        full = Button.shown(largest)
        self.assertEqual(len(full.encode()), BARE_LIMIT)
        with self.assertRaisesRegex(ValueError, "button limit"):
            replace(full, offer=full.offer + "x").encode()
        self.assertEqual(Button.decode(full.encode()), full)
        with self.assertRaisesRegex(ValueError, "target"):
            replace(full, target=2**63).encode()

        press = replace(req, request="confirm")
        for wrong in (replace(press, actor="888"), replace(press, channel="666")):
            self.assertEqual(run(self.db, wrong, self.fail, confirm=button, preview=self.fail,
                                 clock=lambda: 818).why, "unavailable")
        self.assertEqual(run(self.db, press, self.fail, confirm=button, preview=self.fail,
                             clock=lambda: 818).why, "expired")
        changed = replace(press, request="changed", action=replace(req.action, number=39))
        again = run(self.db, changed, self.fail, confirm=button, preview=preview, clock=lambda: 817)
        self.assertEqual((again.status, again.why), ("needs", "out_of_date"))
        # Asked again: the old question is closed as replaced under the same lock, and its Confirm says so.
        replaced = run(self.db, press, self.fail, confirm=button, preview=preview, clock=lambda: 817)
        self.assertEqual((replaced.status, replaced.why), ("cancelled", "replaced"))
        fresh = Button.decode(Button.shown(again.confirmation).encode())
        answered = replace(changed, request="confirm")
        self.assertEqual(run(self.db, answered, reconsider, confirm=fresh, preview=preview,
                             clock=lambda: 817).status, "done")
        self.assertEqual(run(self.db, answered, self.fail, confirm=fresh, clock=self.fail).status, "replayed")
        stale = run(self.db, replace(answered, request="repeat"), self.fail,
                    confirm=fresh, preview=preview, clock=lambda: 817)
        self.assertEqual(stale.status, "replayed")
        self.assertEqual(self.rows("SELECT confirmation FROM receipts WHERE request='confirm'"), [(fresh.encode(),)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,)])

    def test_game_managed_collection(self):
        from helpers import check_orphan_upgrade
        check_orphan_upgrade(self, "INSERT INTO folds(id,parent) VALUES({},42)", "folds rowid=998 -> folds", through=19)
        with get_conn(self.db) as db, one_tx(db) as tx:
            call = sheets.SheetWrite(tx, USER, Action("duplicate", self.person))
            target = sheets.copy_sheet(call, "Poplin", limit=None).made.character
            select = "INSERT INTO active_characters(user_id,scope,character_id) VALUES(?,?,?)"
            with self.assertRaises(sqlite3.IntegrityError):
                tx.execute(select, ("other", "workshop", target))
            tx.execute(select, (USER, "workshop", target))
            sheets.forget_sheet(replace(call, action=Action("remove", target)))
            self.assertIsNone(tx.execute("SELECT * FROM active_characters").fetchone())
            self.assertIsNone(tx.execute("SELECT * FROM spools WHERE owner=?", (target,)).fetchone())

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
            self.assertEqual(run(self.db, wrong, self.fail, quote=free).why,
                             "channel" if wrong.channel != CHANNEL else "unavailable")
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
            call.journal.reading(new, call.dice(1, 43), COST, (event,), source="thrown")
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

    def test_read_isolation(self):
        test, = run(self.db, self.req, lambda call: pleat(call, points=0)).tests
        ref = Version("frame", 916, 4)
        req = self.offer(test)
        req = replace(req, expect=Expect((*req.expect.versions, ref)))
        faults["opening"] = self.db

        def lookup(tx, kind, number):
            self.assertEqual((kind, number), ("frame", 916))
            tx.execute("UPDATE spools SET frills=99")
            return 4

        def quote(ctx):
            with get_conn(self.db) as borrowed:
                self.assertIs(ctx.tx, borrowed)
            ctx.tx.execute("UPDATE spools SET note='quote'")
            return free(ctx)

        def write(call):
            self.assertEqual(tuple(call.tx.execute("SELECT frills,note FROM spools").fetchone()), (37, None))
            return self.unpaid(call)

        result = run(self.db, req, write, lookup=lookup, quote=quote)
        self.assertEqual(result.status, "done")
        self.assertEqual(self.rows("SELECT frills, note FROM spools"), [(37, None)])

    def test_quoted_terms(self):
        test, = run(self.db, self.req, pleat).tests
        req = self.offer(test)
        missing = run(self.db, req, self.fail, quote=lambda ctx: replace(free(ctx), choice=r.NUMBER))
        self.assertEqual(missing.why, "number")
        selector = replace(req, action=replace(req.action, offer="answer"))
        with self.assertRaisesRegex(ValueError, "price"):
            run(self.db, selector, self.fail, quote=lambda ctx: replace(priced(ctx), key="answer"))
        self.assertEqual(self.rows("SELECT version FROM test_versions"), [(1,)])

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

        def caught(call):
            with self.assertRaises(j.MissingReading):
                call.journal.adjust(928, {}, (), ())
            return ask(call)

        with self.assertRaisesRegex(j.JournalError, "failed during preview"):
            confirm(lambda ctx: preview_input(ctx, caught, Expect()))
        self.assertFalse(self.rows("SELECT * FROM receipts WHERE request='accept'"))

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

        with self.assertRaises(j.JournalError):
            run(self.db, self.req, writer)
        self.assertFalse(self.rows("SELECT * FROM tests"))
        run(self.db, self.req, pleat)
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
            call.journal.reading(number, {}, COST, (payment,), source="chosen", choice=r.number_choice(7))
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


class ContestTests(unittest.TestCase):
    rows = JournalTests.rows

    def setUp(self):
        JournalTests.setUp(self)
        starts.clear()
        self.guest = run(self.db, Request("other", GUEST, CHANNEL, Action("start")), create).made.character
        self.a = Viewer(USER, self.person)
        self.b = Viewer(GUEST, self.guest)
        self.draws = []

    def request(self, name, viewer, channel=CHANNEL):
        return Request(name, viewer.user, channel, Action("weave", viewer.character,
                       typed_name=None if viewer.character else "Filament"))

    def dice(self, face):
        def throw(count, sides):
            self.draws.append((count, sides, face))
            return [face]
        return throw

    def start(self, name, viewer, face, contest="open", now=801, subject=SELVEDGE, **options):
        return actions.start_test(self.db, self.request(name, viewer), subject, options,
                                  contest=contest, clock=lambda: now, dice=self.dice(face))

    def open(self, face=12, name="first", viewer=None):
        result = self.start(name, viewer or self.a, face)
        return r.About("contest", result.contests[0]), r.About("test", result.tests[0])

    def state(self, about, now=812):
        return results.read_result(self.reader, about, now)

    def offers(self, about, viewer, now=812, channel=CHANNEL):
        return {o.key: o for o in results.offers_for(self.reader, about, viewer, "channel", now, channel)}

    def press(self, name, viewer, about, offer, now=813, face=16, typed=None, confirm=None):
        return actions.answer(self.db, self.request(name, viewer), about, offer, typed or r.Answer(),
                              clock=lambda: now, dice=self.dice(face), confirm=confirm)

    def test_sealed(self):
        def write(call):
            n = call.journal.reserve("width", "Width", visibility="sealed")
            call.journal.reading(n, dict(width=20, face=call.dice(1, 43)[0], stiff=False), (), (), source="thrown")
            return Outcome("done")

        n, = run(self.db, self.request("under", self.a), write, dice=self.dice(17)).tests
        record = results.recorded_test(self.reader, n)
        for shown in (False, True):
            for user in (USER, GUEST, "other"):
                for place in ("private", "channel"):
                    self.assertEqual(results.readable(self.reader, n, user, place), shown)
                    self.assertEqual(results.visible([record], user, place, tx=self.reader), shown)
            self.assertEqual(results.recent(self.reader, USER, CHANNEL, per_channel=True), [n] if shown else [])
            if not shown:
                self.assertEqual(results.unseal(self.db, n, CHANNEL, USER), "denied")
                self.assertEqual(results.unseal(self.db, n, "elsewhere", GUEST), "denied")
                self.assertIsNone(results.reveal_address(self.reader, n))
                self.assertEqual(results.unseal(self.db, n, CHANNEL, GUEST), "revealed")
        self.assertEqual(results.unseal(self.db, n, CHANNEL, GUEST), "published")

    def test_precedence(self):
        match, first = self.open()
        invitation = self.offers(match, self.b)["answer"]
        self.assertEqual(self.offers(match, self.a), {})
        self.assertEqual(self.offers(match, self.b, channel="away"), {})
        self.assertEqual(self.offers(first, self.b), {})
        self.assertEqual(self.offers(first, self.a, channel="away"), {})
        initial = self.state(match)
        self.assertEqual((initial.state, initial.until, initial.version), ("open", 848, 1))
        self.assertEqual(initial.sides, (self.state(first), None))
        self.assertEqual((initial.promised, initial.winner, initial.by, initial.margin), ((), None, None, None))
        stale = replace(invitation, reads=(Version("contest", match.id, 9),))
        req = self.request("second", self.b)

        def respond(request=req, offer=invitation, now=812, **options):
            return actions.answer(self.db, request, match, offer, r.Answer(SELVEDGE, options),
                                  clock=lambda: now, dice=self.dice(15))

        away = replace(req, channel="elsewhere")
        foreign = self.request("intruder", Viewer(GUEST, self.person))
        own = self.request("self", self.a)
        self.assertEqual(actions.start_test(self.db, away, SELVEDGE, {}, contest=942).why, "not_found")
        for wrong, reason in ((away, "channel"), (foreign, "sheet")):
            self.assertEqual(respond(wrong, stale, 849).why, reason)
        self.assertEqual(respond(own, stale, 849).why, "starter")
        self.assertEqual(respond(offer=stale, now=849).why, "expired")
        old = respond(offer=stale)
        self.assertEqual((old.why, old.current), ("out_of_date", initial))
        self.assertEqual(respond(offer=replace(stale, reads=())).why, "out_of_date")
        with get_conn(self.db) as tx, tx:
            tx.execute("UPDATE contests SET may='unrecognized'")
        self.assertFalse(self.offers(match, self.b))
        self.assertEqual(respond().why, "unavailable")
        with get_conn(self.db) as tx, tx:
            tx.execute("UPDATE contests SET may='others'")
        self.assertEqual(starts, ["first"])
        self.assertEqual(respond(lace=7, stiffen=True).why, "snag")
        self.assertEqual(respond(lace=7).status, "needs")
        self.assertEqual(len(self.draws), 1)
        paid = respond(now=848, stiffen=True)
        self.assertEqual((paid.status, paid.contests), ("done", (match.id,)))
        self.assertEqual(respond(now=999, stiffen=True).status, "replayed")
        self.assertEqual(self.rows("SELECT count(*) FROM events"), [(1,)])
        self.assertEqual(self.rows("SELECT count(*) FROM receipts WHERE request='second'"), [(1,)])
        reads, = self.rows("SELECT reads FROM events WHERE request='second'")
        self.assertEqual(json.loads(reads[0]), [dict(kind="contest", id=match.id, version=1),
                                               dict(kind="test", id=first.id, version=1)])
        self.assertEqual(self.offers(match, self.b), {})
        for wrong, reason in ((away, "channel"), (foreign, "sheet")):
            result = respond(replace(wrong, request="private"))
            self.assertEqual((result.why, result.current, result.tests, result.contests),
                             (reason, None, (), ()))
        for request in (own, replace(req, request="late")):
            already = respond(request, stale, 999)
            self.assertEqual((already.why, already.current), ("already_answered", self.state(match)))
        self.assertEqual(len(self.draws), 2)
        self.assertEqual(self.rows("SELECT contest_id FROM tests"), [(match.id,), (match.id,)])
        self.assertEqual(self.rows("SELECT state, version FROM contests"), [("answered", 2)])
        self.assertEqual(self.state(match).sides[1].test, paid.tests[0])
        self.assertTrue(results.note_post(self.db, match.id, first.id, CHANNEL, "738"))
        self.assertFalse(results.note_post(self.db, None, first.id, CHANNEL, "923"))
        self.assertTrue(results.note_post(self.db, match.id, paid.tests[0], CHANNEL, "952"))
        self.assertFalse(results.note_post(self.db, match.id, first.id, "away", "123"))
        self.assertFalse(results.note_post(self.db, match.id, 742, CHANNEL, "123"))
        self.assertEqual(self.rows("SELECT a.message_id,b.message_id,c.version FROM contests c "
                                   "JOIN posts a ON a.about_id=c.contest_id AND a.side=1 "
                                   "JOIN posts b ON b.about_id=c.contest_id AND b.side=2"), [("738", "952", 2)])

        self.assertEqual(self.rows("SELECT first_post,second_post FROM contests"), [("738", "952")])
        with get_conn(self.db) as db:
            with db:
                db.execute("DELETE FROM posts WHERE side=1")
                db.execute("UPDATE contests SET first_post='741',second_post='954'")
            self.assertEqual(results.post_id(db, first.id, CHANNEL), "741")
            self.assertEqual(results.post_id(db, paid.tests[0], CHANNEL), "954")
            from engine.storage.migrate import reconcile_posts
            reconcile_posts(db)
            self.assertEqual(self.rows("SELECT message_id FROM posts ORDER BY side"), [("741",), ("954",)])

    def test_direct_and_rollback(self):
        match, first = self.open()
        req = self.request("second", self.b)

        def direct(request=req, now=822):
            return actions.start_test(self.db, request, SELVEDGE, {"stiffen": True}, contest=match.id,
                                      clock=lambda: now, dice=self.dice(11))

        self.assertEqual(direct(replace(req, channel="away")).why, "channel")
        self.assertEqual(direct(self.request("starter", self.a)).why, "starter")
        self.assertEqual(direct(now=849).why, "expired")
        self.assertEqual(direct(replace(req, expect=Expect((Version("contest", match.id, 8),)))).why, "out_of_date")
        self.assertEqual(direct(replace(req, expect=Expect((Version("sheet", self.guest, 9),)))).why, "out_of_date")
        self.assertEqual(starts, ["first"])
        for fault, error in (("snag", RuntimeError), ("omit", j.InvalidContest),
                             ("wrong", j.InvalidContest), ("twice", j.TooLate)):
            faults[fault] = True
            with self.subTest(fault=fault), self.assertRaises(error) as caught:
                direct()
            self.assertIs(type(caught.exception), error)
            faults.clear()
            self.assertEqual(self.rows("SELECT test_id FROM tests"), [(first.id,)])
            self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.guest), [(37,)])
            self.assertEqual(self.rows("SELECT version, second_test_id FROM contests"), [(1, None)])
            self.assertFalse(self.rows("SELECT * FROM events"))
        faults["omit"] = True
        with self.assertRaises(j.InvalidContest):
            self.start("omit", self.a, 15)
        faults.clear()
        # SQLite can also decline the update without raising an exception.
        with get_conn(self.db) as tx, tx:
            tx.execute("CREATE TRIGGER skip BEFORE UPDATE ON contests BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaises(j.TooLate):
            direct()
        with get_conn(self.db) as tx, tx:
            tx.execute("DROP TRIGGER skip")
            tx.execute("CREATE TRIGGER halt BEFORE INSERT ON receipts BEGIN SELECT RAISE(ABORT, 'halt'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "halt"):
            direct()
        with get_conn(self.db) as tx, tx:
            tx.execute("DROP TRIGGER halt")
        self.assertEqual(self.rows("SELECT state, version, second_test_id FROM contests"), [("open", 1, None)])
        self.assertEqual(self.rows("SELECT test_id FROM tests"), [(first.id,)])
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.guest), [(37,)])
        self.assertFalse(self.rows("SELECT * FROM events"))
        self.assertEqual(direct().status, "done")
        self.assertEqual(direct(replace(req, request="again")).why, "already_answered")

    def test_competing_answers_and_presses(self):
        match, first = self.open()
        invitation = self.offers(match, self.b)["answer"]
        barrier = Barrier(2, timeout=5)

        def compete(i):
            barrier.wait()
            if i:
                return self.start("direct", self.b, 15, match.id, now=812, stiffen=True)
            return self.press("button", self.b, match, invitation, 812, 15, r.Answer(SELVEDGE, {"stiffen": True}))

        with ThreadPoolExecutor(2) as workers:
            pair = list(workers.map(compete, range(2)))
            done, refused = sorted(pair, key=lambda v: v.status)
            self.assertEqual((done.status, refused.why), ("done", "already_answered"))
            self.assertEqual(refused.current, self.state(match))
            self.assertEqual(len(self.draws), 2)
            self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.guest), [(36,)])
            second = r.About("test", done.tests[0])
            sides = [(self.a, first), (self.b, second)]
            offers = [self.offers(t, v)["lift"] for v, t in sides]
            required = {Version("test", first.id, 1), Version("test", second.id, 1),
                        Version("contest", match.id, 2)}
            for offer in offers:
                self.assertEqual(set(offer.reads), required)
            faults["drop"] = True
            self.assertFalse(self.offers(first, self.a))
            faults.clear()

            def change(i):
                barrier.wait()
                viewer, test = sides[i]
                return self.press(f"change{i}", viewer, test, offers[i])

            done, refused = sorted(workers.map(change, range(2)), key=lambda v: v.status)
        self.assertEqual((done.status, refused.why), ("done", "out_of_date"))
        self.assertEqual(refused.current, self.state(match))
        self.assertEqual(self.rows("SELECT count(*) FROM events"), [(2,)])
        reads, = self.rows("SELECT reads FROM events WHERE event_id=?", done.events[0])[0]
        self.assertEqual({Version(**v) for v in json.loads(reads)}, required)
        self.assertFalse(self.state(first).closed or self.state(second).closed)


    def test_verdict(self):
        with get_conn(self.db) as tx:
            self.assertEqual(sheets.check_options()[0].conflicts, ("lace",))
            missing = results.read_result(tx, r.About("test", 761), 812)
            self.assertEqual((missing.passed, missing.word, missing.version, missing.detail),
                             ("waiting", "unknown", None, None))
            self.assertTrue(missing.closed)
        unknown = r.About("contest", 761)
        self.assertEqual(self.state(unknown), r.Comparison(761, "unknown", None, None, (None, None), (), None, None, None))
        self.assertFalse(self.offers(unknown, self.b))
        for name, left, right, width, winner, by, margin in (
                ("frayed", 9, 7, 23, "first", "ridge", 9),
                ("narrow", 14, 14, 21, "second", "narrow", 14),
                ("even", 13, 13, 23, "gm", "tie", None)):
            match, first = self.open(left, name)
            other = self.start(name+"b", self.b, right, match.id, subject=replace(SELVEDGE, value=width))
            second = r.About("test", other.tests[0])
            result = self.state(match, 999)
            self.assertEqual((result.state, result.version, result.until, result.promised), ("answered", 2, 848, ()))
            self.assertEqual((result.winner, result.by, result.margin), (winner, by, margin))
            self.assertEqual(result.sides, (self.state(first), self.state(second)))
            self.assertEqual(result.sides[0].passed, name != "frayed")
            self.assertEqual(result.sides[0].counts_as_failed, name != "even")
            self.assertEqual(result.sides[1].counts_as_failed, name == "frayed")
            self.assertEqual(self.rows("SELECT count(*) FROM events"), [(0,)])
            with get_conn(self.db) as tx:
                display = sheets.show_result(tx, results.position(tx, match, 999), self.a, "private", "full")
                self.assertEqual(display.footer, f"Swatch #{first.id}")
                self.assertEqual(display.lines[-1], "999")
                self.assertEqual(display.fields, (("Scallop", str(left)), ("Scallop", str(right))))
        for part in ("test", "contest"):
            faults["partial"] = part
            with self.assertRaises(results.InvalidResult):
                self.state(match)
        faults.clear()
        for broken in (dict(sides=(None, None)), dict(state="open"), dict(version=7),
                       dict(margin=1), dict(winner=None), dict(promised=("mystery",)), dict(winner="gm", by="ruling"),
                       dict(winner="first", by="tie", margin=7)):
            faults["comparison"] = broken
            with self.assertRaises(results.InvalidResult):
                self.state(match)
        faults.clear()
        faults["lost"] = True
        self.assertEqual(self.state(match).state, "unknown")
        self.assertTrue(self.state(first).closed)
        self.assertFalse(self.offers(first, self.a))

    def test_promises_and_stale_confirmations(self):
        match, first = self.open()
        invite = self.offers(match, self.b)["answer"]
        lace = self.offers(first, self.a)["lace"]
        choice = r.Answer(choice=r.number_choice(8))
        ask = self.press("ask", self.a, first, lace, typed=choice)
        self.assertEqual(ask.status, "needs")
        self.assertEqual(ask.confirmation.until, 884)
        seal = Button.shown(ask.confirmation)
        for name, expected in (("accept", "done"), ("accept", "replayed"), ("repeat", "replayed")):
            result = self.press(name, self.a, first, lace, 815, typed=choice, confirm=seal)
            self.assertEqual(result.status, expected)
        self.assertEqual(len(self.draws), 1)
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.person), [(36,)])
        self.assertEqual(self.rows("SELECT last_roll_or_choice_at FROM tests"), [(815,)])
        self.assertEqual(self.state(match, 818).promised, ("first",))
        self.assertNotIn("turn", self.offers(first, self.a, 818))
        self.assertEqual(self.state(match, 818).until, 848)
        other = self.press("guest", self.b, match, invite, 826, 16, r.Answer(SELVEDGE))
        second = r.About("test", other.tests[0])
        one = self.state(match, 827)
        self.assertEqual((one.winner, one.by, one.promised), ("first", "lace", ("first",)))
        self.assertTrue(one.sides[1].passed and one.sides[1].counts_as_failed)
        other_lace = self.offers(second, self.b, 827)["lace"]

        def decide(name, button=None, offer=other_lace):
            return self.press(name, self.b, second, offer, 832, typed=r.Answer(choice=r.number_choice(15)), confirm=button)

        stale = Button.shown(decide("choose").confirmation)
        self.press("lift", self.a, first, self.offers(first, self.a, 829)["lift"], 831)
        self.assertEqual(self.state(match).winner, "first")
        faults["no_quote"] = True
        old = decide("old", stale)
        faults.clear()
        self.assertEqual((old.why, old.current), ("out_of_date", self.state(match)))
        latest = self.offers(second, self.b, 832)["lace"]
        other_prompt = Button.shown(decide("another", offer=latest).confirmation)
        self.start("elsewhere", self.b, 14, None, 832, stiffen=True)
        changed = decide("changed", other_prompt, latest)
        self.assertEqual((changed.status, changed.why, changed.current),
                         ("refused", "out_of_date", self.state(match)))
        renewed = Button.shown(decide("renew", offer=latest).confirmation)
        self.assertEqual(decide("chosen", renewed, latest).status, "done")
        both = self.state(match, 833)
        self.assertEqual((both.promised, both.winner, both.by), (("first", "second"), "second", "ridge"))
        self.assertEqual(self.rows("SELECT count(*) FROM events"), [(4,)])
        self.assertEqual(len(self.draws), 3)

    def test_open_expired_and_deleted(self):
        match, first = self.open(7)
        invitation = self.offers(match, self.b)["answer"]
        recast = self.offers(first, self.a)["recast"]
        self.press("fresh", self.a, first, recast, 841)
        self.assertEqual(self.state(match, 848).state, "open")
        self.assertIn("answer", self.offers(match, self.b, 848))
        expired = self.state(match, 849)
        self.assertEqual(expired, r.Comparison(match.id, "expired", 1, 848, (self.state(first), None),
                                               (), None, None, None))
        self.assertFalse(self.offers(match, self.b, 849))
        late = self.press("late", self.b, match, invitation, 849, typed=r.Answer(SELVEDGE))
        self.assertEqual((late.why, late.current), ("expired", expired))
        self.assertEqual(self.rows("SELECT state, version, until FROM contests"), [("open", 1, 848)])
        self.assertEqual(self.offers(first, self.a, 849)["lift"].until, 924)
        for broken in (dict(winner="first"), dict(by="ridge"), dict(margin=0), dict(promised=("second",))):
            faults["comparison"] = broken
            with self.assertRaises(results.InvalidResult):
                self.state(match)
        faults.clear()
        match, first = self.open(name="again")
        lift = self.offers(first, self.a)["lift"]
        before = self.state(first)
        run(self.db, self.request("delete", self.a), sheets.forget_sheet)
        self.assertEqual(self.state(first), before)
        self.assertEqual(self.press("gone", self.a, first, lift).why, "unavailable")
        faults["force"] = True
        self.assertNotIn("lift", self.offers(first, self.a))
        faults["lift"] = dict(may="roller")
        self.assertEqual(list(self.offers(first, Viewer(USER))), ["turn"])
        self.assertEqual(self.press("absent", Viewer(USER), first, lift).why, "out_of_date")
        self.assertEqual(self.start("still", self.b, 13, match.id, 819).status, "done")
        with get_conn(self.db) as tx:
            view = results.position(tx, first, 819)
            self.assertEqual((view.test.label, view.result.detail["face"], view.comparison.winner),
                             ("Scallop", 12, "second"))

    def test_clocks_and_payment(self):
        match, first = self.open(12)
        other = self.start("reply", self.b, 15, match.id, now=841)
        second = r.About("test", other.tests[0])
        opts = self.offers(first, self.a, 842)
        self.assertEqual(opts["recast"].until, 924)
        self.assertEqual(self.state(first).passed, True)
        self.assertTrue(self.state(first).counts_as_failed)
        for name, viewer, test, key, now in (
                ("recast", self.a, first, "recast", 845), ("lift", self.b, second, "lift", 846)):
            offer = self.offers(test, viewer, now)[key]
            done = self.press(name, viewer, test, offer, now, 9)
            retry = self.press(name, viewer, test, offer, now+237, 17)
            self.assertEqual((done.status, retry.status, retry.events), ("done", "replayed", done.events))
            self.assertEqual(done.contests, (match.id,))
            self.assertEqual(retry.contests, done.contests)
        self.assertEqual(self.draws, [(1, 43, 12), (1, 43, 15), (1, 43, 9)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(36,), (36,)])
        self.assertNotIn("recast", self.offers(first, self.a, 847))
        self.assertEqual(self.press("old", self.a, first, opts["lift"], 847).why, "out_of_date")
        turn = self.offers(second, self.b, 847)["turn"]
        self.assertEqual(turn.until, 928)
        late = self.press("late", self.b, second, turn, 929)
        self.assertEqual((late.why, late.current), ("expired", self.state(match, 929)))
        self.assertFalse(self.offers(second, self.b, 929))
        self.assertEqual(self.press("turn", self.b, second, turn, 928).status, "done")
        self.assertEqual(self.rows("SELECT last_roll_or_choice_at FROM tests ORDER BY test_id"), [(845,), (841,)])
        self.assertFalse(self.offers(second, self.b, 929))
        self.assertEqual(self.rows("SELECT source, rereads, throws FROM test_versions WHERE version=3"),
                         [("same", 1, None)])
        self.assertFalse(self.state(first).closed or self.state(second).closed)

        def consequence(call):
            call.journal.event("bind", call.character, reason="joined",
                               causes=(Version("test", first.id, 2), Version("test", second.id, 3)))
            return Outcome("done")

        lift = self.offers(first, self.a, 928)["lift"]
        event, = run(self.db, self.request("bind", self.a), consequence).events
        for test, viewer in ((first, self.a), (second, self.b)):
            self.assertEqual(self.state(test).closed, (j.Dependency(event, "joined"),))
            self.assertFalse(self.offers(test, viewer, 928))
        refused = self.press("closed", self.a, first, lift, 928)
        self.assertEqual((refused.why, refused.current), ("closed", self.state(match, 928)))


    def test_sources(self):
        def invalid(call):
            n = call.journal.reserve("tuft", "Loop")
            payment = pay(call, n, 1)
            if when == "before":
                call.dice(1, 43)
            call.journal.reading(n, {"face": 4}, COST, (payment,), source=source, rereads=earlier,
                                 choice=r.number_choice(4) if source == "chosen" else None)
            if when == "after":
                call.dice(1, 43)
            return Outcome("done")

        for source, when, earlier in (("thrown", None, None), ("chosen", "before", None),
                                      ("chosen", "after", None), ("chosen", None, 1),
                                      ("same", None, 1), ("unwritten", None, None)):
            with self.subTest(source=source, when=when), self.assertRaises(j.InvalidSource):
                run(self.db, self.req, invalid)
            self.assertFalse(self.rows("SELECT * FROM tests"))
            self.assertFalse(self.rows("SELECT * FROM events"))

        def twice(call):
            n = call.journal.reserve("tuft", "Loop")
            faces = call.dice(2, 43)
            faces.clear()
            call.dice(1, 39)
            call.journal.reading(n, {"width": 22, "stiff": False, "face": 13}, (), (), source="thrown")
            return Outcome("done")

        with self.assertRaises(j.InvalidSource):
            run(self.db, self.req, twice, dice=lambda *a: [])
        n, = run(self.db, self.req, twice, dice=lambda n, s: [s-3] * n, clock=lambda: 811).tests
        with get_conn(self.db) as tx:
            history = results.position(tx, r.About("test", n), 822).test.history
        self.assertEqual(history[0].throws, (r.Throw(43, (40, 40)), r.Throw(39, (36,))))
        self.assertEqual(history[0].record["face"], 13)
        req = self.offer_request(n, 1)

        def reread(call):
            call.journal.reading(n, {}, (), (), source="same", rereads=old)
            call.dice(1, 43)
            return Outcome("done")

        old = 1
        with self.assertRaises(j.InvalidSource):
            run(self.db, req, reread, quote=free)
        run(self.db, req, JournalTests.unpaid, quote=free)
        old = 2
        with self.assertRaises(j.InvalidSource):
            run(self.db, self.offer_request(n, 2),
                lambda c: c.journal.reading(n, {}, (), (), source="same", rereads=old) and Outcome("done"), quote=free)

    def offer_request(self, test, version):
        return Request(f"bend{version}", USER, CHANNEL, Action("bend", self.person, test, "bend"),
                       Expect((Version("test", test, version),)))

    def test_typed_turns(self):
        a, b = Viewer(USER), Viewer(GUEST)
        match, first = self.open(22, viewer=a)
        second = r.About("test", self.start("other-side", b, 13, match.id).tests[0])
        for test, viewer, faces in ((first, a, (22, 22)), (second, b, (31, 13))):
            for n, expected in enumerate(faces):
                offers = self.offers(test, viewer)
                self.assertEqual(list(offers), ["turn"])
                self.press(f"turn{test.id}-{n}", viewer, test, offers["turn"])
                self.assertEqual(self.state(test).detail["face"], expected)
        self.assertEqual(len(self.draws), 2)
        self.assertFalse(self.rows("SELECT * FROM events"))

    def test_quotes(self):
        match, first = self.open()
        lift = self.offers(first, self.a)["lift"]
        for what in ("history", "extra", "drop", "free"):
            faults[what] = True
            result = self.press("stale", self.a, first, lift)
            self.assertEqual((result.why, result.current), ("out_of_date", self.state(match)))
            faults.clear()
        self.assertEqual(self.press("missing", self.a, first, replace(lift, key="missing")).why, "out_of_date")
        for altered in (replace(lift, confirm=True), replace(lift, may="roller")):
            self.assertEqual(self.press("wrong", self.a, first, altered).why, "out_of_date")
        extended = replace(lift, reads=(*lift.reads, Version("rules", 1, 47)))
        self.assertEqual(self.press("discarded", self.a, first, extended).why, "out_of_date")
        self.assertEqual(self.press("truncated", self.a, first, replace(lift, reads=lift.reads[1:])).why,
                         "out_of_date")
        self.assertEqual(run(self.db, self.offer_request(first.id, 1), self.fail, quote=free).why, "out_of_date")
        faults["skip_confirm"] = True
        with self.assertRaisesRegex(j.JournalError, "requires confirmation"):
            self.press("skip", self.a, first, self.offers(first, self.a)["lace"], typed=r.Answer(choice=r.number_choice(17)))
        faults.clear()
        self.assertEqual(self.rows("SELECT count(*) FROM events"), [(0,)])
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,), (37,)])
        with get_conn(self.db) as tx, tx:
            tx.execute("UPDATE spools SET frills=0")
        self.assertEqual(list(self.offers(first, self.a)), ["turn"])
        self.assertEqual(self.press("empty", self.a, first, lift).why, "out_of_date")
        self.assertEqual(self.start("empty", self.b, 12, match.id, stiffen=True).why, "snag")

    def test_waiting_answer(self):
        match, first = self.open()
        invite = self.offers(match, self.b)["answer"]
        reply = r.Answer(SELVEDGE, {"lace": 21})
        pending = Button.shown(self.press("pending", self.b, match, invite, typed=reply).confirmation)
        lace = self.offers(first, self.a)["lace"]
        pick = r.Answer(choice=r.number_choice(5))
        agreed = Button.shown(self.press("ask", self.a, first, lace, typed=pick).confirmation)
        self.press("pay", self.a, first, lace, typed=pick, confirm=agreed)
        stale = self.press("reply", self.b, match, invite, typed=reply, confirm=pending)
        self.assertEqual((stale.why, stale.current), ("out_of_date", self.state(match)))
        self.assertEqual(self.state(match).promised, ("first",))
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.guest), [(37,)])
        self.assertEqual(self.press("late", self.b, match, invite, 849, typed=reply, confirm=pending).why, "expired")
        self.assertEqual(self.start("accepted", self.b, 11, match.id, now=843).status, "done")
        self.assertEqual(self.press("taken", self.b, match, invite, 849, typed=reply,
                                    confirm=pending).why, "already_answered")

    def test_confirmed_invitation(self):
        match, _ = self.open()
        invitation = self.offers(match, self.b)["answer"]
        typed = r.Answer(replace(SELVEDGE, restriction="selvage", rollable="ask"), {"lace": 16})
        request = self.request("confirm", self.b)
        direct = actions.start_test(self.db, request, typed.subject, typed.options, contest=match.id,
                                    clock=lambda: 806, dice=self.fail)
        self.assertEqual(direct.confirmation.until, 848)
        need = self.press("ask", self.b, match, invitation, typed=typed)
        self.assertEqual(need.need.reasons, ("seal", "lace"))
        self.assertEqual(need.confirmation.until, 848)
        button = Button.shown(need.confirmation)
        self.assertEqual(button.target, match.id)
        self.assertEqual(Button.decode(button.encode()), button)

        def submit(req, value=typed):
            return actions.answer(self.db, req, match, invitation, value, confirm=button,
                                  clock=lambda: 827, dice=self.fail)

        for wrong in (replace(request, channel="away"), replace(request, actor=USER)):
            self.assertEqual(submit(wrong).why, "unavailable")
        self.assertEqual(submit(request, replace(typed, options={"lace": 8})).why, "out_of_date")
        self.assertFalse(self.rows("SELECT * FROM events"))
        self.assertEqual(submit(request).status, "done")
        self.assertEqual(submit(replace(request, request="repeat")).status, "replayed")
        self.assertEqual(self.rows("SELECT source, throws FROM test_versions WHERE source='chosen'"), [("chosen", None)])
        self.assertEqual(self.state(match).promised, ("second",))
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.guest), [(36,)])


    def test_expectations(self):
        match, first = self.open()
        invite = self.offers(match, self.b)["answer"]
        lift = self.offers(first, self.a)["lift"]
        for about, viewer, offer in ((match, self.b, invite), (first, self.a, lift)):
            for stale in (Expect((Version("sheet", viewer.character, 8),)), Expect(values={"frills": 28}),
                          Expect(until=805)):
                req = replace(self.request("stale", viewer), expect=stale)
                expected = "expired" if stale.until else "out_of_date"
                if about == match:
                    direct = actions.start_test(self.db, req, SELVEDGE, {}, contest=match.id,
                                                clock=lambda: 812, dice=self.fail)
                    self.assertEqual(direct.why, expected)
                for shown in (offer, OfferButton.shown(about, offer)):
                    refused = actions.answer(self.db, req, about, shown, r.Answer(SELVEDGE),
                                             clock=lambda: 812, dice=self.dice(9))
                    self.assertEqual((refused.why, refused.current), (expected, self.state(match)))
        self.assertEqual(starts, ["first"])
        fresh = Expect((Version("sheet", self.person, 0),), {"frills": 37}, 835)
        req = replace(self.request("priced", self.a), expect=fresh)
        done = actions.answer(self.db, req, first, lift, clock=lambda: 812)
        self.assertEqual(done.status, "done")
        refs = json.loads(self.rows("SELECT reads FROM events")[0][0])
        self.assertEqual(tuple(Version(**v) for v in refs), (*fresh.versions, *lift.reads))

    def test_identity(self):
        match, first = self.open()
        for state in ("open", "answered"):
            if state == "answered":
                self.start("guest", self.b, 16, match.id)
            before = self.state(match)
            with self.assertRaises(j.ContestReplacement):
                actions.start_test(self.db, self.request("swap", self.a), SELVEDGE, {"stiffen": True},
                                   replaces=first.id, shown=self.offers(first, self.a)["lift"],
                                   clock=lambda: 813, dice=self.dice(19))
            self.assertEqual(self.state(match), before)
            self.assertFalse(self.rows("SELECT * FROM events"))
            self.assertFalse(self.rows("SELECT * FROM tests WHERE replaces IS NOT NULL"))
        self.assertEqual(len(self.draws), 2)

    def test_validation(self):
        for broken in (dict(word=8), dict(version=7)):
            faults["result"] = broken
            with self.assertRaises(results.InvalidResult):
                self.start("single", self.a, 9, None, stiffen=True)
        faults.clear()
        faults["lost"] = True
        with self.assertRaises(results.InvalidResult):
            self.start("missing", self.a, 8, None, stiffen=True)
        faults.clear()
        self.assertFalse(self.rows("SELECT * FROM tests"))
        match, first = self.open()
        invitation = self.offers(match, self.b)["answer"]
        faults["lost"] = True
        for refusal in (self.start("direct", self.b, 8, match.id, stiffen=True),
                        self.press("press", self.b, match, invitation, typed=r.Answer(SELVEDGE))):
            self.assertEqual((refusal.why, refusal.current.state), ("unknown", "unknown"))
        self.assertEqual(starts[-1], "first")
        with self.reader:
            self.reader.execute("UPDATE tests SET visibility='concealed' WHERE test_id=?", (first.id,))
        hidden = self.start("unreadable", self.b, 8, match.id, stiffen=True)
        self.assertEqual((hidden.why, hidden.current), ("unknown", None))
        with self.reader:
            self.reader.execute("UPDATE tests SET visibility='public' WHERE test_id=?", (first.id,))
        faults.clear()
        faults["partial"] = "answered"
        with self.assertRaises(results.InvalidResult):
            self.start("guest", self.b, 8, match.id, stiffen=True)
        faults.clear()
        self.assertEqual(self.state(match).state, "open")
        self.assertEqual(self.rows("SELECT test_id FROM tests"), [(first.id,)])
        self.assertFalse(self.rows("SELECT * FROM events"))
        self.assertFalse(self.rows("SELECT * FROM receipts WHERE request IN ('guest','single','missing')"))
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,), (37,)])
        faults["evaluations"] = []
        second, = self.start("guest", self.b, 8, match.id, stiffen=True).tests
        self.assertEqual(faults["evaluations"], [
            ("Test", first.id, 1), ("Contest", match.id, 1),
            ("Test", first.id, 1), ("Test", second, 1), ("Contest", match.id, 2)])

    def test_vanished_question(self):
        match, first = self.open()
        seal = r.Answer(replace(SELVEDGE, restriction="lock"), {"stiffen": True})
        for about, who, key, typed, roll in (
                (match, self.b, "answer", seal, False),
                (first, self.a, "lace", r.Answer(choice=r.number_choice(13)), True),
                (first, self.a, "lace", r.Answer(choice=r.number_choice(13)), False)):
            button = OfferButton.shown(about, self.offers(about, who)[key])
            prompt = self.press("ask", who, about, button, typed=typed)
            faults["skip_confirm"] = True
            faults["throw_lace"] = roll
            refusal = self.press("yes", who, about, button, typed=typed, confirm=Button.shown(prompt.confirmation))
            self.assertEqual((refusal.why, refusal.current), ("out_of_date", self.state(match)))
            faults.clear()
        self.assertEqual(len(self.draws), 1)
        self.assertFalse(self.rows("SELECT * FROM events"))
        self.assertFalse(self.rows("SELECT * FROM receipts WHERE request='yes'"))
        self.assertEqual(self.rows("SELECT frills FROM spools"), [(37,), (37,)])

    def test_source_scope(self):
        n, = self.start("loose", self.a, 8, None).tests

        def adjust(call):
            payment = pay(call, n, 2)
            call.journal.adjust(n, {"lift": 1}, COST, (payment,))
            call.dice(1, 43)
            return Outcome("done")

        with self.assertRaises(j.InvalidSource):
            run(self.db, self.offer_request(n, 1), adjust, quote=priced, dice=self.dice(9))
        self.assertFalse(self.rows("SELECT * FROM events"))
        about = r.About("test", n)
        self.press("another", self.a, about, self.offers(about, self.a)["recast"])

        def choose_face(call):
            other = call.journal.reserve("knot", "Knot")
            call.journal.reading(other, {"face": 8}, (), (), source="chosen", choice=r.number_choice(8))
            return Outcome("done")

        other, = run(self.db, self.req, choose_face).tests

        def reread(call):
            call.journal.reading(other, {"face": 36}, (), (), source="same", rereads=version)
            return Outcome("done")

        for version in (2, 1):
            with self.subTest(version=version), self.assertRaises(j.InvalidSource):
                run(self.db, self.offer_request(other, 1), reread, quote=free)

    def test_distinct_keys(self):
        _, first = self.open()
        choices = self.offers(first, self.a)
        faults["duplicate"] = True
        with self.assertRaisesRegex(results.DuplicateOfferKey, "lift") as caught:
            self.offers(first, self.a)
        self.assertEqual([o.key for o in caught.exception.available], ["turn", "lace"])
        with self.assertLogs("engine.table.actions", "ERROR") as logs:
            self.assertEqual(self.press("bad", self.a, first, choices["lift"]).why, "out_of_date")
            self.assertEqual(self.press("ok", self.a, first, choices["turn"]).status, "done")
        self.assertTrue(all("lift" in text for text in logs.output))

    def test_offer_button(self):
        maximum = 2**63 - 1
        for kind in ("test", "contest"):
            target = r.About(kind, maximum)
            offer = Offer(COST, 919, (Version(kind, maximum, maximum),), "q"*20)
            button = OfferButton.shown(target, offer)
            self.assertLessEqual(len("jr:c:" + button.encode()), BARE_LIMIT)
            self.assertEqual(OfferButton.decode(button.encode()), button)
        for change in (dict(version=0), dict(key="z"*21), dict(digest=""), dict(about=r.About("test", maximum+1))):
            with self.assertRaises(ValueError):
                replace(button, **change).encode()
        with self.assertRaises(ValueError):
            OfferButton.decode(replace(button, version=4).encode().replace(":", ":0", 1))

        match, first = self.open()
        inv = OfferButton.shown(match, self.offers(match, self.b)["answer"])
        self.assertEqual(self.press("guest", self.b, match, inv, typed=r.Answer(SELVEDGE)).status, "done")
        again = self.press("later", self.b, match, inv, now=999, typed=r.Answer(SELVEDGE))
        self.assertEqual(again.why, "already_answered")
        lift = self.offers(first, self.a)["lift"]
        original = OfferButton.shown(first, lift)
        decoded = OfferButton.decode(original.encode())
        for change in (dict(until=885), dict(price=()), dict(may="roller"), dict(confirm=True),
                       dict(reads=(*lift.reads, Version("rules", 1, 47))), dict(key="trim"), dict(label="Loft")):
            faults["lift"] = change
            self.assertNotEqual(OfferButton.shown(first, replace(lift, **change)).digest, original.digest)
            stale = self.press("changed", self.a, first, decoded)
            self.assertEqual((stale.why, stale.current), ("out_of_date", self.state(match)))
        faults.clear()
        for wrong in (replace(decoded, version=3), replace(decoded, key="turn"), replace(decoded, digest="q"*16)):
            self.assertEqual(self.press("bad", self.a, first, wrong).why, "out_of_date")
        faults["lift"] = dict(reads=(*lift.reads, Version("rules", 1, 93)))
        invalid = OfferButton.shown(first, self.offers(first, self.a)["lift"])
        self.assertEqual(self.press("missing", self.a, first, invalid).why, "out_of_date")
        faults.clear()
        self.assertEqual(self.press("ok", self.a, first, decoded).status, "done")
        self.assertEqual(self.press("ok", self.a, first, decoded).status, "replayed")
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.person), [(36,)])
        refs = json.loads(self.rows("SELECT reads FROM events")[0][0])
        self.assertCountEqual([Version(**v) for v in refs], lift.reads)

    def test_storage(self):
        match, first = self.open()
        self.press("lift", self.a, first, self.offers(first, self.a)["lift"])
        self.start("other-test", self.b, 9, None)
        invalid = {
            "contests": ("state='stray'", "state='answered'", "second_test_id=2",
                         "state='answered', second_test_id=first_test_id", "second_post='missing'",
                         "until='later'", "version=0"),
            "test_versions": ("source='stray', throws=NULL", "source=NULL, throws=NULL",
                              "kind='adjust', source='chosen', throws=NULL", "source='chosen'",
                              "source='chosen', throws=NULL", "chosen=1", "source='chosen', throws=NULL, chosen=4.5",
                              "throws=NULL", "throws='[]'", "throws='{}'", "throws='bad'",
                              "source='same', throws=NULL", "source='chosen', throws=NULL, rereads=1",
                              "source='same', throws=NULL, rereads=version", "version=0"),
            "tests": ("last_roll_or_choice_at='later'",),
        }
        with get_conn(self.db) as tx:
            for table, assignments in invalid.items():
                for change in assignments:
                    with self.subTest(table=table, change=change), self.assertRaises(sqlite3.IntegrityError):
                        tx.execute(f"UPDATE {table} SET {change} WHERE rowid=1")
                    tx.rollback()
        for query, index in (("SELECT 1 FROM tests WHERE replaces=3", "tests_replaces"),
                             ("SELECT * FROM tests WHERE roller='a' ORDER BY test_id DESC LIMIT 7",
                              "tests_roller_latest")):
            plan = self.rows("EXPLAIN QUERY PLAN " + query)
            self.assertEqual(len(plan), 1)
            self.assertIn(index, plan[0][-1])



    def test_readers(self):
        faults.update(write_on_read=True, order=[])
        n, = self.start("paid", self.a, 14, None, stiffen=True).tests
        self.assertEqual(faults["order"], ["values", "result", "values"])

        def display(call):
            position = results.position(call.tx, r.About("test", n), call.now)
            sheets.show_result(call.tx, position, self.a, "private", "full")
            return Outcome("done")

        run(self.db, self.req, display)
        self.assertEqual(self.rows("SELECT frills, note FROM spools WHERE owner=?", self.person), [(36, None)])

    def test_caught(self):
        def writer(call):
            n = call.journal.reserve("loom", "Loom")
            if operation == "event":
                with self.assertRaises(j.InvalidCause):
                    pay(call, n, 1, causes=(Version("test", n, 7),))
            else:
                with self.assertRaises(j.InvalidSource):
                    call.journal.reading(n, {}, (), (), source="thrown")
            call.journal.reading(n, call.dice(1, 43), (), (), source="thrown")
            return Outcome("done")

        for operation in ("event", "reading"):
            with self.subTest(operation=operation), self.assertRaisesRegex(j.JournalError, "operation failed"):
                run(self.db, self.req, writer)
        self.assertFalse(self.rows("SELECT * FROM tests"))
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.person), [(37,)])

    def test_choice_number(self):
        def choose(call):
            n = call.journal.reserve("loop", "Loop")
            if source == "thrown":
                call.dice(1, 43)
            call.journal.reading(n, {}, (), (), source=source, choice=r.number_choice(value))
            return Outcome("done")

        for source, value in (("chosen", None), ("chosen", False), ("chosen", 3.5), ("chosen", 2**63), ("thrown", 7)):
            with self.subTest(source=source, value=value), self.assertRaises(j.InvalidSource):
                run(self.db, self.req, choose)
        source, value = "chosen", -12
        n, = run(self.db, self.req, choose).tests
        item = results.position(self.reader, r.About("test", n), 835).test.history[0]
        self.assertEqual((item.chosen, item.record), (-12, {}))
        _, first = self.open()
        lace = self.offers(first, self.a)["lace"]
        for shown in (lace, OfferButton.shown(first, lace)):
            self.assertEqual(self.press("empty", self.a, first, shown).why, "number")
        self.assertFalse(self.rows("SELECT * FROM events"))

    def test_selector(self):
        match, first = self.open()
        initial = self.offers(match, self.b)["answer"]
        for field, value in (("confirm", True), ("choice", r.NUMBER), ("price", COST)):
            faults["invite"] = {field: value}
            with self.assertRaisesRegex(ValueError, field):
                self.offers(match, self.b)
            faults.clear()
            with self.assertRaisesRegex(ValueError, field):
                self.press("bad", self.b, match, replace(initial, **{field: value}), typed=r.Answer(SELVEDGE))
        faults["invite"] = dict(label="Thread")
        for shown in (initial, OfferButton.shown(match, initial)):
            self.assertEqual(self.press("old", self.b, match, shown, typed=r.Answer(SELVEDGE)).why, "out_of_date")
        self.assertEqual(starts, ["first"])
        faults.clear()
        faults["lift"] = dict(key="")
        with self.assertRaisesRegex(ValueError, "Invalid choice"):
            self.offers(first, self.a)
        faults.clear()
        self.start("new-side", self.b, 3, match.id)
        faults["comparison"] = dict(by=17)
        with self.assertRaisesRegex(results.InvalidResult, "Incomplete verdict"):
            self.state(match)

    def test_receipt_shape(self):
        need = Need(("loop",), "Loop?", {})
        pending = run(self.db, self.req, lambda c: Outcome("needs", need=need))
        for fields in (dict(need=need), dict(confirmation=pending.confirmation), dict(redraw=None),
                       dict(redraw=(1,)), dict(made=Made(True)), dict(made=Made(rows={"tuft": {1: -1}})),
                       dict(made=None), dict(events=(False,)), dict(tests=None), dict(contests=(2**63,))):
            with self.subTest(fields=fields), self.assertRaisesRegex(j.JournalError, "completed outcome"):
                run(self.db, self.req, lambda c: replace(pleat(c), **fields))
        with patch.object(receipts, "_replay", return_value=Outcome("replayed")):
            with self.assertRaisesRegex(j.JournalError, "reconstruct"):
                run(self.db, self.req, pleat)
        self.assertFalse(self.rows("SELECT * FROM events"))
        self.assertFalse(self.rows("SELECT * FROM receipts WHERE request='stitch'"))
        self.assertEqual(self.rows("SELECT frills FROM spools WHERE owner=?", self.person), [(37,)])

    def test_cardinality(self):
        def write(call):
            for change in changes:
                if change == "advance":
                    call.journal.adjust(n, {}, (), ())
                else:
                    test = call.journal.reserve("knot", "Knot", replaces=n if change == "replace" else None)
                    call.journal.reading(test, {}, (), (), source="chosen", choice=r.number_choice(8))
            return Outcome("done")

        request = replace(self.req, action=Action("start_test", self.person))
        for changes in ((), ("new", "new")):
            with self.assertRaisesRegex(j.JournalError, "exactly one"):
                run(self.db, request, write)
        n, = self.start("single", self.a, 7, None).tests
        for changes in (("new", "advance"), ("replace", "advance"), ("replace", "replace"), ("replace", "new")):
            with self.subTest(changes=changes), self.assertRaises(j.ChangedOffer):
                run(self.db, self.offer_request(n, 1), write, quote=free)
        self.assertEqual(self.rows("SELECT test_id, version FROM test_versions"), [(n, 1)])



if __name__ == "__main__":
    game.resolve_startup()
    assert not game.facilities.outbox and not game.facilities.questions
    if using_journal:
        for name in game_tests:
            with unittest.TestCase().assertRaisesRegex(SystemExit, "field " + name):
                replace(game, **{name: "__main__:missing"}).resolve_startup()
        for broken, field in (
            (replace(game, schema=Schema((str(root),))), "schema.folders"),
            (replace(game, schema=Schema(folders + ("engine/schema",))), "repeats"),
            (replace(game, operations=("sheet_screens",)), "value_list"),
            # Start-up names the first missing callback in each family's own order.
            (replace(game, operations=("sheet_screens",), start_sheet=None), "start_sheet for sheet_screens"),
            (replace(game, operations=("roll_screens",)), "suggest_subjects for roll_screens"),
            (replace(game, operations=("pick_screens",), start_sheet=None), "start_sheet for pick_screens"),
            (replace(game, read_result=None), "read_result"),
            (replace(game, operations=("unknown",)), "unknown journal operation"),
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
        with get_conn(root / "plain.db") as conn:
            assert bootstrap(conn) == ["001_pleats.sql"]
            original = read_generation(conn)
            assert bootstrap(conn) == []
            assert read_generation(conn) == original
            assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='receipts'").fetchall()
            (root / "100_more.sql").write_text("CREATE TABLE trims(id INTEGER)", encoding="utf8")
            assert bootstrap(conn) == ["100_more.sql"]
            (root / "099_wrong.sql").touch()
            with unittest.TestCase().assertRaisesRegex(RuntimeError, "099_wrong.sql"):
                bootstrap(conn)
