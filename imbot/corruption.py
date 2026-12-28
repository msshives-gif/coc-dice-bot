"""What a character carries. Read pre-migration talent grants once, then keep a spendable total."""
from dataclasses import dataclass, field
import json

from engine.table import shown_ids
from engine.table import contracts as c
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import talents
from imbot.content import content
from imbot.wounds import bonus


FIELDS = ("aff_kind", "aff_name", "aff_summary")
KINDS = ("mutation", "malignancy")


def rows(tx, character):
    return tx.execute("SELECT affliction_id,kind,name,summary,extra FROM im_afflictions "
                      "WHERE character_id=? ORDER BY affliction_id", (character,)).fetchall()


def grant(held):
    effects = [talents.effects(row) for row in held]
    if any(e.get("immune") for e in effects):
        return 0
    return sum(e.get("corruption", 0) for e in effects)


def canonical(name):
    aliases = (content().corruption or {}).get("aliases", {})
    return next((v for k, v in aliases.items() if k.casefold() == name.casefold()), name).casefold()


def chart():
    cfg = content().corruption or {}
    return {canonical(row["name"]): [kind, row["name"], row["summary"], row.get("extra", 0)]
            for kind, key in zip(KINDS, ("mutations", "malignancies")) for row in cfg.get(key, ())}


def taking(row):
    # Removing a talent always removes its last taking. This key survives copies and option edits.
    return f'{row["entry"]}:{row["taking"]}'


def awards(held):
    if any(talents.effects(row).get("immune") for row in held):
        return {}
    return {taking(r): n for r in held if (n := talents.effects(r).get("corruption"))}


def threshold_field(key):
    return key.startswith("stat:") and any(key[5:] == content().wound_scores[role]
                                           for role in ("toughness", "willpower"))


def affects(row):
    cfg = content().corruption or {}
    effects = talents.effects(row)
    return (row["entry"] in (cfg.get("bonus"), cfg.get("advantage"), cfg.get("protected"))
            or any(effects.get(key) for key in ("corruption", "immune", "mutate")))


def busy(tx, character):
    """A due check alone hasn't started yet. All open decisions survive in these two fields."""
    row = tx.execute("SELECT pending,test_id FROM im_corruption WHERE character_id=? "
                     "AND (pending<>'{}' OR test_id IS NOT NULL)", (character,)).fetchone()
    if row:
        return Msg("corr_busy", decision=decision(json.loads(row[0]), shown_ids.shown(tx, row[1]) if row[1] else None))


def decision(pending, shown):
    if shown:
        return render("corr_exposure_test" if pending else "corr_threshold_test", id=shown)
    if "held" in pending and pending["stage"] == "draw":
        return render("corr_held_draw")
    return render("corr_"+pending["stage"])


def talent_busy(tx, character, rows, *, drawing=False):
    if why := busy(tx, character):
        for row in rows:
            if affects(row):
                return why
            if drawing and talents.effects(row).get("draw"):
                # A random automatic grant cannot be allowed to bypass its own taking guard.
                for result in content().talents.random:
                    if len(result["choices"]) == 1 and affects(dict(entry=result["choices"][0], taking=1, option="")):
                        return why


@dataclass
class Track:
    total: int
    owed: bool
    pending: dict
    limits: dict
    grants: int
    held: list
    entries: list
    takings: dict = field(default_factory=dict)
    test: int | None = None
    shown: str | None = None

    def originals(self, held=None):
        """Pair results saved before the charts were installed. Never count a hand copy twice."""
        known = {canonical(r[2]) for r in self.entries}
        for row in self.held if held is None else held:
            pair = self.takings.get("pair:"+taking(row), {})
            if not talents.effects(row).get("mutate") or "rows" in pair:
                continue
            lookup = chart()
            for line in pair.get("rolled", row["rolled"]).splitlines():
                key = canonical(line.partition(" → ")[2].partition(" · ")[0])
                if key in lookup and key not in known:
                    known.add(key)
                    yield lookup[key]

    def all_entries(self):
        yield from self.entries
        for entry in self.originals():
            yield (None, *entry)

    @property
    def threshold(self):
        if None not in self.limits.values():
            return sum(self.limits.values())

    @property
    def immune(self):
        return any(talents.effects(row).get("immune") for row in self.held)

    @property
    def paired(self):
        return any(talents.effects(row).get("mutate") for row in self.held)

    def has(self, key):
        entry = (content().corruption or {}).get(key)
        return any(r["entry"] == entry for r in self.held)

    def check_gain(self):
        # Guide p. 67. Suppress new checks only. A saved check or held loss
        # from the earlier reading keeps its existing settlement controls.
        self.owed = self.above and not self.has("protected")
        if not self.above:
            self.takings.pop("suspended", None)

    def gain(self, amount):
        if amount > 0 and not self.immune:
            lookup = chart() if self.entries else {}
            self.total += amount + sum(match[3] if (match := lookup.get(canonical(row[2]))) else row[4]
                                       for row in self.all_entries())
            self.check_gain()
        elif amount < 0:
            self.total = max(0, self.total + amount)

    @property
    def above(self):
        return bool(self.total and (self.threshold is None or self.total > self.threshold))

    @property
    def due(self):
        """Hide the check while within threshold. Only a gain or settlement changes the saved debt."""
        return self.owed and self.above

    def save(self, tx, character):
        tx.execute("INSERT INTO im_corruption VALUES (?,?,?,?,?,?) ON CONFLICT(character_id) DO UPDATE SET "
                   "total=excluded.total,due=excluded.due,pending=excluded.pending,"
                   "takings=excluded.takings,test_id=excluded.test_id",
                   (character, self.total, int(self.owed), json.dumps(self.pending, ensure_ascii=False),
                    json.dumps(self.takings), self.test))

    def counts(self):
        # Core p. 224. Equality is still within the limit.
        for kind, limit in self.limits.items():
            count = sum(r[1] == kind for r in self.all_entries())
            yield render("corr_count", kind=render("corr_"+kind), count=count, limit=shown(limit))
            if limit is not None and count >= limit:
                if count > limit:
                    yield (content().corruption or {}).get("limit") or render("corr_over")
                else:
                    yield render("corr_at", kind=render("corr_"+kind))

    def status(self):
        if not content().corruption:
            yield render("corr_absent")
        if self.immune:
            yield render("corr_immune")
        for kind, name, summary, _ in self.originals():
            yield render("corr_written", kind=render("corr_"+kind), name=escape_markdown(name),
                         summary=escape_markdown(summary))
        if self.test and not self.can_apply:
            yield render("corr_cleared")
        elif self.test:
            yield render("corr_wait_roll", id=self.shown)
        if self.pending.get("stage") == "keep":
            for kind, name, summary, _ in self.pending["entries"]:
                yield render("corr_written", kind=render("corr_"+kind), name=escape_markdown(name),
                             summary=escape_markdown(summary))
        if self.pending:
            yield render("corr_pending", stage=render("corr_"+self.pending["stage"]))
        if self.has("protected") and "held" not in self.pending:
            entry = content().corruption["protected"]
            yield render("corr_protected", name=escape_markdown(content().talents.entries[entry]["name"]))
            if self.due and not self.pending:
                yield render("corr_old_check", cancel=render("corr_dismiss"), discard=render("corr_discard"))
        elif self.due and not self.test:
            yield render("corr_missing" if self.threshold is None else "corr_due")
        elif not self.test and not self.pending and self.threshold is not None and self.total > self.threshold:
            yield render("corr_wait")

    def line(self):
        return render("corr_total", total=self.total, threshold=shown(self.threshold), grants=self.grants)

    @property
    def can_apply(self):
        return self.pending.get("stage") == "exposure" or self.due and self.threshold is not None


def shown(n):
    return "—" if n is None else n


def limits(tx, character):
    stats = dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))
    return {k: bonus(stats.get(content().wound_scores[role]))
            for k, role in zip(KINDS, ("toughness", "willpower"))}


def read(tx, character, *, held=None):
    if held is None:
        held = talents.rows(tx, character)
    grants = grant(held)
    saved = tx.execute("SELECT total,due,pending,takings,test_id FROM im_corruption WHERE character_id=?", (character,)).fetchone()
    track = Track(0, False, {}, limits(tx, character), grants, held, rows(tx, character))
    if saved:
        track.total, track.owed, pending, takings, track.test = saved
        if track.test:
            track.shown = shown_ids.shown(tx, track.test)
        track.takings = json.loads(takings)
        track.pending = json.loads(pending)
    else:
        track.total = grants
        track.takings = awards(held)
        track.check_gain()
    return track


def section(track):
    items = tuple(c.Row(n, escape_markdown(name), render("corr_"+kind),
                        detail=(escape_markdown(summary),)) for n, kind, name, summary, _ in track.entries)
    return c.Section("afflictions", render("corr_rows"), items, "affliction", render("corr_empty"),
                     render("corr_add"), render("row_remove"))


def snapshot(tx, character, test, notes=()):
    names = [r[2] for r in read(tx, character).all_entries()]
    if notes:
        # Older renderers read the arithmetic too. Give them no talent or option names.
        labels = [(note["name"], note["text"]) for note in notes]
        names = dict(rows=names, labels=labels)
        for note in notes:
            note.update(name=render("corr_talent"), text="")
    if names:
        tx.execute("INSERT INTO im_test_afflictions VALUES (?,?)", (test, json.dumps(names, ensure_ascii=False)))


def is_test(tx, test):
    return tx.execute("SELECT 1 FROM events JOIN tests USING(request) "
                      "WHERE test_id=? AND kind='corruption'", (test,)).fetchone() is not None


def reminders(tx, test):
    row = tx.execute("SELECT names FROM im_test_afflictions WHERE test_id=?", (test,)).fetchone()
    saved = json.loads(row[0]) if row else []
    return saved if isinstance(saved, dict) else dict(rows=saved)


def named(notes, saved):
    if "labels" not in saved:
        return notes
    return [dict(note, name=name, text=text) for note, (name, text) in zip(notes, saved["labels"], strict=True)]


def reminder(names):
    return render("corr_remind", entries=", ".join(map(escape_markdown, names)))
