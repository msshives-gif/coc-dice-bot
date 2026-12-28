"""Find and take back consequences that leave a roll open to further offers."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from engine.table.contracts import Reader
from engine.table.journal import Journal, JournalError, Line, closed
from engine.table.records import Version


@dataclass(frozen=True)
class Standing:
    event: int
    kind: str
    lines: tuple[dict, ...]


def standing(tx: Reader, test: int, *, character: int, kinds: tuple[str, ...]) -> tuple[Standing, ...]:
    """Find consequences that read the roll and keep it open, newest first.

    The request must also write a version of the roll. Exclude only events that
    journal.closed identifies as locking this roll, even if they also read it.
    """
    if not kinds or isinstance(kinds, str):
        raise ValueError("Expected a nonempty tuple of event kinds")
    locks = {cause.event for cause in closed(tx, test)}
    slots = ",".join("?" for _ in kinds)
    rows = tx.execute(f"""
        SELECT DISTINCT e.event_id, e.kind, e.lines
        FROM events e JOIN test_versions v USING(request)
        WHERE v.test_id=? AND e.character_id=? AND e.kind IN ({slots})
          AND EXISTS (SELECT 1 FROM json_each(e.reads) d
                      WHERE json_extract(d.value, '$.kind')='test' AND json_extract(d.value, '$.id')=?)
          AND NOT EXISTS (SELECT 1 FROM event_reversals r WHERE r.event_id=e.event_id)
        ORDER BY e.event_id DESC
    """, (test, character, *kinds, test))
    return tuple(Standing(event, kind, tuple(json.loads(lines))) for event, kind, lines in rows if event not in locks)


def undoable(tx: Reader, test: int, *, character: int, kinds: tuple[str, ...]) -> tuple[Standing, ...]:
    """Require the latest roll, no intervening sheet change and no outstanding dependents.

    Batch undo only. Taking back just the newest item leaves a reversal on the
    sheet that blocks taking back older items in a subsequent action.
    """
    if tx.execute("SELECT 1 FROM tests WHERE character_id=? AND test_id>?", (character, test)).fetchone():
        return ()
    items = standing(tx, test, character=character, kinds=kinds)
    if not items:
        return ()
    targets = json.dumps([item.event for item in items])
    changed = tx.execute("""
        SELECT 1 FROM events e
        WHERE e.event_id>? AND e.event_id NOT IN (SELECT value FROM json_each(?))
          AND (e.character_id=? OR EXISTS (
              SELECT 1 FROM json_each(e.lines) line WHERE json_extract(line.value, '$.character')=?))
        LIMIT 1
    """, (items[-1].event, targets, character, character)).fetchone()
    if changed:
        return ()
    dependent = tx.execute("""
        WITH targets(id) AS (SELECT value FROM json_each(?))
        SELECT 1 FROM events e
        WHERE (e.follows IN targets
            OR e.event_id IN (SELECT event_id FROM event_causes WHERE kind='event' AND record_id IN targets)
            OR (e.reads<>'[]' AND EXISTS (
                SELECT 1 FROM json_each(e.reads) d
                WHERE json_extract(d.value, '$.kind')='event' AND json_extract(d.value, '$.id') IN targets)))
          AND NOT EXISTS (SELECT 1 FROM event_reversals r WHERE r.event_id=e.event_id)
        LIMIT 1
    """, (targets,)).fetchone()
    return () if dependent else items


def take_back(journal: Journal, character: int, items: tuple[Standing, ...], kind: str, *,
              reads: tuple[Version, ...], lines: Callable[[Standing], tuple[Line, ...]]) -> tuple[int, ...]:
    """Recheck the newest items before restoring values and writing reversals in order.

    The game must authorize the actor and sheet and reapply its own rules under
    the write lock. Supply the same transaction, character and roll in reads.
    """
    if not items:
        return ()
    kinds = tuple(dict.fromkeys(item.kind for item in items))
    if not any(undoable(journal.tx, read.id, character=character, kinds=kinds)[:len(items)] == items
               for read in reads if read.kind == "test"):
        raise JournalError("The selected events cannot be taken back on this sheet")
    return tuple(journal.event(kind, character, reverts=item.event, reads=reads, lines=lines(item))
                 for item in items)
