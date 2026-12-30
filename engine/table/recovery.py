"""Every decision has a deadline or a named way to end it during recovery."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from engine.storage import questions
from engine.table.journal import Line
from engine.table.records import in_time
from engine.text.i18n import Msg


class Deadline(Enum):
    NEVER = "never"


NEVER = Deadline.NEVER


@dataclass(frozen=True)
class Item:
    kind: str
    record: int
    until: int | Deadline
    settler: str
    control: str
    code: str
    description: str = ""
    finish: Callable | None = None
    details: dict = field(default_factory=dict, kw_only=True)
    manual: bool = field(default=False, kw_only=True)
    settler_id: str | None = field(default=None, kw_only=True)
    # Label for a permanent owner-only choice, when available.
    forfeit: Msg | None = field(default=None, kw_only=True)

    def __post_init__(self):
        if self.until is NEVER:
            if not self.description or self.settler == "wait":
                raise ValueError("Permanent work needs a settlement and a History entry")
        elif type(self.until) is not int:
            raise TypeError("Expected an epoch second or NEVER")
        if self.settler not in ("owner", "gm", "either", "wait", "specified") or not self.control.strip():
            raise ValueError("Name the decision maker and control")

    def expired(self, now):
        return self.until is not NEVER and not in_time(now, self.until)

    @property
    def refusal(self):
        if self.settler == "specified":
            action = self.control  # The game's own audience or prerequisite explanation.
        elif self.settler == "wait":
            action = Msg("give_wait", until=self.until)
        else:
            who = f"<@{self.settler_id}>" if self.settler_id else Msg("give_by_" + self.settler)
            if self.until is NEVER:
                action = Msg("give_settle", who=who, control=self.control)
            else:
                action = Msg("give_timed", who=who, control=self.control, until=self.until)
        return Msg(self.code, **self.details, action=action)

    def line(self):
        return Line("abandoned", self.kind, self.description, row=self.record)


def forfeited(tx, test):
    """An archive permanently ended the owner's optional controls on this reading."""
    return tx.execute("SELECT 1 FROM events WHERE kind='sheet.forfeit' AND ref=? AND campaign_id IS NULL "
                      "AND json_extract(lines,'$[0].new') IN ('archived','deleted')",
                      (test,)).fetchone() is not None


def abandoned(tx, character, kind, record):
    """A signed disposition for an immutable reading. Never edit the original roll."""
    return tx.execute("""
        SELECT e.event_id FROM events e, json_each(e.lines) l
        WHERE e.character_id=? AND e.kind='sheet.transfer' AND e.actor='host'
          AND json_extract(l.value,'$.key')='abandoned'
          AND json_extract(l.value,'$.old')=? AND json_extract(l.value,'$.row')=?
        UNION ALL
        SELECT event_id FROM events WHERE character_id=? AND kind='sheet.forfeit' AND ref=?
          AND json_extract(lines,'$[0].key')=? AND json_extract(lines,'$[0].new')='give'
        UNION ALL
        SELECT event_id FROM events WHERE character_id=? AND kind='sheet.retired' AND ref=?
          AND json_extract(lines,'$[0].key')=?
        LIMIT 1
    """, (character, kind, record, character, record, kind, character, record, kind)).fetchone()


def retirement_reason(tx, event):
    """Distinguish an owner retirement from a host abandonment of the same reading."""
    if event:
        row = tx.execute("SELECT json_extract(lines,'$[0].new') FROM events "
                         "WHERE event_id=? AND kind='sheet.retired'", event).fetchone()
        if row:
            return row[0]


def end_build(tx, character, event):
    tx.execute("DELETE FROM open_builds WHERE character_id=?", (character,))


def end_question(tx, key, event):
    if not questions.finish(tx, key, "stale", "host", "abandoned"):
        raise RuntimeError("Question changed during recovery")
