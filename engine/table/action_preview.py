"""Preview callbacks and version checks read an action’s terms before it can write."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from engine.storage.one_tx import Shared
from engine.table import contracts, results
from engine.table.confirmation import OfferButton
from engine.table.journal import Journal, JournalError, version_of
from engine.table.records import About, Call, Confirmation, Expect, Need, Offer, Outcome, Request, Rules, in_time


@dataclass(frozen=True)
class Context:
    """Read side of an action, available before granting access to dice."""
    tx: Shared
    request: Request
    now: int
    rules: Rules
    sheet: contracts.Values | None
    scope: contracts.EventScope | None = None
    touches: tuple[int, ...] = ()

    def confirmation(self, expect: Expect, need: Need, *, until: int | None = None,
                     offer: Offer | None = None, prompt: int | None = None) -> Confirmation:
        req = self.request
        if until is None:
            until = self.now + 30 * 60
            if expect.until is not None:
                until = min(until, expect.until)
            if offer is not None and offer.until is not None:
                until = min(until, offer.until)
        if prompt is None:
            prompt = int.from_bytes(hashlib.sha256(req.request.encode()).digest()[:4], "big") or 1
        return Confirmation(req.action, req.actor, req.channel, req.campaign,
                            self.sheet.revision if self.sheet else None, self.rules.version,
                            expect, need, until, prompt)


class _PreviewDice(JournalError):
    """The writer went past the point where it previously asked a question."""


class Preview(Protocol):
    def __call__(self, context: Context) -> tuple[Expect, Need] | None:
        """Read present state under the lock and rebuild all terms, including the displayed values."""
        ...


def preview_input(context: Context, write: Callable[[Call], Outcome], expect: Expect) -> tuple[Expect, Need] | None:
    """Ask a form writer for its current terms. Discard any provisional edits."""
    def no_dice(count, sides):
        raise _PreviewDice("A preview cannot roll")

    req = replace(context.request, expect=expect)
    if getattr(context.tx, "_preview_request", None) != context.request:
        raise JournalError("Preview outside its authorized request")
    context.tx._journal_request = req
    journal = Journal(context.tx, req, context.now, context.rules.version, scope=context.scope,
                      touches=context.touches)
    call = Call(req.request, req.actor, req.channel, req.action, expect, req.campaign,
                rules=context.rules, now=context.now, confirmed=None, dice=no_dice, journal=journal, tx=context.tx)
    result = write(call)
    if result.status == "needs" and result.need is not None:
        return expect, result.need
    return None


Quote = Callable[[Context], Offer | None]
VersionLookup = Callable[[Shared, str, int], int | None]


def matches(context: Context, expect: Expect, lookup: VersionLookup | None = None) -> bool:
    """Check every dependency. Unrecognized or missing records fail closed."""
    if not in_time(context.now, expect.until):
        return False
    for ref in expect.versions:
        if ref.kind == "test":
            actual = version_of(context.tx, ref.id)
        elif ref.kind == "contest":
            row = results.contest(context.tx, ref.id, context.now)
            actual = row.version if row else None
        elif ref.kind == "sheet":
            if ref.id == context.request.action.character and context.sheet is not None:
                actual = context.sheet.revision
            else:
                row = context.tx.execute("SELECT revision FROM characters WHERE character_id=?", (ref.id,)).fetchone()
                actual = row[0] if row else None
        elif ref.kind == "rules":
            actual = context.rules.version
        elif lookup:
            actual = lookup(context.tx, ref.kind, ref.id)
        else:
            return False
        if actual is None or actual != ref.version:
            return False
    if expect.values:
        if context.sheet is None:
            return False
        sheet = {v.key: v.now for v in context.sheet.items if v.row is None}
        if not expect.values.items() <= sheet.items():
            return False
    return True


def _validate_results(tx, tests, contests, now):
    # Each compared position covers both histories and the contest in one evaluation.
    written = [About("test", n) for n in tests]
    written.extend(About("contest", n) for n in contests)
    checked = set()
    for about in written:
        if about in checked:
            continue
        state = results.position(tx, about, now)
        if not state.reads:
            raise results.InvalidResult(f"Unreadable write to {about}")
        for test in state.histories:
            checked.add(About("test", test.id))
        if state.contest:
            checked.add(About("contest", state.contest.id))


def _include(expect: Expect, shown: Offer | OfferButton) -> Expect:
    if isinstance(shown, OfferButton):
        reads, until = (shown.target,), None
    else:
        reads, until = shown.reads, shown.until
    deadlines = (d for d in (expect.until, until) if d is not None)
    return replace(expect, versions=tuple(dict.fromkeys((*expect.versions, *reads))),
                   until=min(deadlines, default=None))
