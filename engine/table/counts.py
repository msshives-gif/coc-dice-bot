"""Campaign counts. Append one revision on the caller's locked transaction.

A hold earmarks a unit for a later action. Price every debit against the
opening balances, even when the same action credits another count.
"""
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
import json

from engine.table import audience, signed
from engine.table.records import Need, Outcome


def _units(items):
    if isinstance(items, Mapping):
        amounts = dict(items)
    elif isinstance(items, (str, bytes)):
        raise ValueError("Pass a collection of count names")
    else:
        amounts = Counter(items)
    if any(not isinstance(key, str) or not key.strip() or type(n) is not int or n <= 0
           for key, n in amounts.items()):
        raise ValueError("Expected count names with positive whole quantities")
    return amounts


@dataclass(frozen=True)
class Hold:
    name: str
    actor: str
    character: int | None


@dataclass(frozen=True)
class Counts:
    revision: int = 0
    values: dict[str, int] = field(default_factory=dict)
    holds: tuple[Hold, ...] = ()

    def available(self, name):
        return self.values.get(name, 0) - sum(h.name == name for h in self.holds)

    def check(self):
        if any(not isinstance(key, str) or not key.strip() or type(n) is not int or n < 0 for key, n in self.values.items()):
            raise ValueError("Expected non-negative whole counts")
        if any(self.available(h.name) < 0 for h in self.holds):
            raise ValueError("A reserved unit is unavailable")

    def hold(self, item):
        after = replace(self, holds=(*self.holds, item))
        after.check()
        return after

    def release(self, item):
        remaining = list(self.holds)
        remaining.remove(item)
        return replace(self, holds=tuple(remaining))

    def spend(self, debits, credits=()):
        """Return a quote. To spend a held unit, release it on this quote first."""
        values = Counter(self.values)
        values.subtract(_units(debits))
        after = replace(self, values=dict(values))
        after.check()
        values.update(_units(credits))
        after = replace(self, values=dict(values))
        after.check()
        return after


@dataclass(frozen=True)
class Entry:
    actor: str
    when: int
    operation: str
    reason: str
    previous: dict[str, int]
    state: Counts


def recent(tx, campaign, limit=5):
    rows = tx.execute("SELECT actor,created_at,operation,reason,previous,revision,balances,holds "
                      "FROM campaign_counts WHERE campaign_id=? ORDER BY revision DESC LIMIT ?", (campaign, limit))
    for actor, when, operation, reason, old, revision, values, holds in rows:
        state = Counts(revision, json.loads(values), tuple(Hold(**item) for item in json.loads(holds)))
        yield Entry(actor, when, operation, reason, json.loads(old), state)


def current(tx, campaign):
    entry = next(recent(tx, campaign, 1), None)
    return entry.state if entry else Counts()


def append(tx, campaign, actor, when, operation, reason, before, after, *, request=None):
    """Append even when simultaneous exchanges leave the balances unchanged."""
    after.check()
    if before != current(tx, campaign) or before.revision != after.revision:
        raise ValueError("Stale campaign counts")
    tx.execute("INSERT INTO campaign_counts "
               "(campaign_id,revision,actor,request,created_at,operation,reason,previous,balances,holds) "
               "VALUES(?,?,?,?,?,?,?,?,?,?)",
               (campaign, before.revision + 1, str(actor), request, when, operation, reason,
                json.dumps(before.values), json.dumps(after.values), json.dumps([asdict(h) for h in after.holds])))


def preview(text, before, **terms):
    """Bind the opening revision into a journal confirmation, including a check's preview."""
    return Need(("counts",), text, dict(terms, counts_revision=before.revision))


def apply(call, operation, reason, before, after, *, gm=False):
    """The runner re-quotes under lock. Refuse a stale quote even if a writer omitted that step."""
    if gm and not audience.is_gm(call.tx, call.campaign, call.actor):
        raise ValueError("Expected a campaign GM")
    if not call.confirmed or call.confirmed.need.shown.get("counts_revision") != before.revision:
        raise ValueError("Unconfirmed campaign counts")
    append(call.tx, call.campaign, call.actor, call.now, operation, reason, before, after, request=call.request)


def signed_change(call, operation, reason, before, after, text, *, notify=(), gm=False, **terms):
    """Quote and sign one change. The game's tell callback delivers the signed event."""
    if not call.confirmed:
        return Outcome("needs", need=preview(text, before, **terms))
    apply(call, operation, reason, before, after, gm=gm)
    call.journal.event("counts", None, lines=(signed.notice(text),))
    return signed.delivered(call, notify)
