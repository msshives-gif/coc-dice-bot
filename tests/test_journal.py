"""Exercise the journal and run the isolated table fixture."""
import json
from pathlib import Path
import sys

import pytest

from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import journal, standing
from engine.table.records import Action, Choice, Request, Version
from tests import early
from tests.test_event_scope import workshop_image


def _other_table(mode, env):
    result = early.run([sys.executable, "-I", "-B", "tests/journal_game.py", str(early.folder()), mode],
                       cwd=Path(__file__).resolve().parents[1], env=env, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def _start(mode):
    env = {k: v for k, v in early.environ().items() if not k.startswith(("COC_", "DISCORD_"))}
    return early.start(("journal", mode), _other_table, mode, env)


@early.ahead(_start)
@pytest.mark.parametrize("mode", ["plain", "journal"])
def test_other_table(mode):
    _start(mode).result()


@pytest.fixture
def log(workshop_image):
    with get_conn(":memory:") as db:
        db.deserialize(workshop_image)
        with one_tx(db) as tx:
            tx._journal_request = Request("first", "A", "8", Action("roll", character=1))
            yield journal.Journal(tx, tx._journal_request, now=100, rules_version=1, touches=(2,))


def roll(log):
    test = log.reserve("width", "Width")
    log.reading(test, 3, (), (), source="chosen", choice=Choice("number", 3))
    return Version("test", test, 1)


def test_standing_requires_the_right_read_and_request(log):
    other, test = roll(log), roll(log)
    lock = log.event("cut", 1, causes=(test,))
    both = log.event("cut", 1, reads=(test,), causes=(test,))
    log.event("cut", 1, reads=(other,))
    log.event("cut", 2, reads=(test,))
    log.event("cut", 1, reads=(Version("event", test.id, 1),))
    kept = log.event("cut", 1, reads=(other, test))
    log.adjust(test.id, {}, (), ())  # Two versions in this request still give one consequence.
    log.tx._journal_request = Request("second", "A", "8", Action("edit", character=1))
    later = journal.Journal(log.tx, log.tx._journal_request, now=101, rules_version=1)
    later.event("cut", 1, reads=(test,))
    assert standing.standing(log.tx, test.id, character=1, kinds=("cut",)) == (standing.Standing(kept, "cut", ()),)
    assert journal.closed(log.tx, test.id) == (journal.Dependency(lock, "cut"), journal.Dependency(both, "cut"))


def test_take_back_keeps_the_roll_open(log):
    test = roll(log)
    first = log.event("cut", 1, reads=(test,), lines=(journal.Line("width", 8, 6),))
    second = log.event("fold", 1, reads=(test,), lines=(journal.Line("width", 6, 3),))
    items = standing.undoable(log.tx, test.id, character=1, kinds=("cut", "fold"))

    def restore(item):
        line, = item.lines
        return (journal.Line("width", line["new"], line["old"]),)

    ids = standing.take_back(log, 1, items, "restore", reads=(test,), lines=restore)
    rows = log.tx.execute("SELECT event_id, reverts, reads, lines FROM events WHERE kind='restore' ORDER BY event_id")
    assert [(n, prev, json.loads(reads), json.loads(lines)[0]["new"]) for n, prev, reads, lines in rows] == [
        (ids[0], second, [dict(kind="test", id=test.id, version=1)], 6),
        (ids[1], first, [dict(kind="test", id=test.id, version=1)], 8),
    ]
    assert not log.tx.execute("SELECT 1 FROM event_causes").fetchone()
    assert journal.closed(log.tx, test.id) == ()
    assert standing.standing(log.tx, test.id, character=1, kinds=("cut", "fold")) == ()


@pytest.mark.parametrize("later", ["roll", "event"])
def test_undo_vetoes(log, later):
    test = roll(log)
    log.event("cut", 1, reads=(test,))
    log.event("edit", 2)
    assert standing.undoable(log.tx, test.id, character=1, kinds=("cut",))
    if later == "roll":
        roll(log)
    else:
        log.event("edit", 1)
    assert standing.undoable(log.tx, test.id, character=1, kinds=("cut",)) == ()


def other_player(tx):
    tx._journal_request = Request("second", "B", "8", Action("use", character=2))
    return journal.Journal(tx, tx._journal_request, now=101, rules_version=1, touches=(1,))


def test_undo_cannot_overwrite_a_change_from_another_sheet(log):
    test = roll(log)
    log.tx.execute("UPDATE wallets SET tokens=8 WHERE character_id=1")
    spend = log.event("spend", 1, lines=(journal.Line("tokens", 10, 8),), reads=(test,))
    saved = standing.undoable(log.tx, test.id, character=1, kinds=("spend",))
    assert saved
    other = other_player(log.tx)
    other.tx.execute("UPDATE wallets SET tokens=5 WHERE character_id=1")
    other.event("use", 2, follows=spend, causes=(Version("event", spend, 1),),
                lines=(journal.Line("tokens", 8, 5, character=1),))
    log.tx._journal_request = Request("third", "A", "8", Action("answer", character=1, test=test.id))
    answer = journal.Journal(log.tx, log.tx._journal_request, now=102, rules_version=1)

    def restore(item):
        line, = item.lines
        answer.tx.execute("UPDATE wallets SET tokens=? WHERE character_id=1", (line["old"],))
        return (journal.Line("tokens", line["new"], line["old"]),)

    offered = standing.undoable(answer.tx, test.id, character=1, kinds=("spend",))
    if offered:
        standing.take_back(answer, 1, offered, "restore", reads=(test,), lines=restore)
    assert answer.tx.execute("SELECT tokens FROM wallets WHERE character_id=1").fetchone()[0] == 5
    assert not offered
    with pytest.raises(journal.JournalError):
        standing.take_back(answer, 1, saved, "restore", reads=(test,), lines=lambda _: pytest.fail("stale restore"))
    assert not answer.tx.execute("SELECT 1 FROM event_reversals").fetchone()


@pytest.mark.parametrize("link", ["follows", "causes", "reads"])
def test_only_outstanding_dependencies_block_undo(log, link):
    test = roll(log)
    spend = log.event("spend", 1, reads=(test,))
    other = other_player(log.tx)
    reference = spend if link == "follows" else (Version("event", spend, 1),)
    use = other.event("use", 2, **{link: reference})
    assert not standing.undoable(log.tx, test.id, character=1, kinds=("spend",))
    other.event("cancel", 2, reverts=use)
    assert standing.undoable(log.tx, test.id, character=1, kinds=("spend",))


def test_wrong_sheet_reversal_and_cross_sheet_line(log):
    test = roll(log)
    log.event("spend", 1, reads=(test,))
    saved = standing.undoable(log.tx, test.id, character=1, kinds=("spend",))
    other = other_player(log.tx)
    with pytest.raises(journal.JournalError):
        standing.take_back(other, 2, saved, "restore", reads=(test,), lines=lambda _: ())
    other.event("edit", 2, lines=(journal.Line("tokens", 8, 5, character=1),))
    assert not standing.undoable(log.tx, test.id, character=1, kinds=("spend",))
