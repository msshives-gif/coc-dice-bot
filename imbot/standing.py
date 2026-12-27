"""The character's own relationships. No patron document is consulted here."""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256

from engine.table import contracts as c
from engine.table.records import Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown as escape
from imbot import talents
from imbot.content import content
from imbot.standing_data import bounded, clean, legacy


FIELDS = ("standing_faction", "standing_contact", "standing_rating", "standing_temp")


@dataclass(frozen=True)
class Row:
    id: int
    faction: str
    contact: str
    rating: int | None
    temporary: int

    @property
    def key(self):
        return clean(self.faction).casefold(), clean(self.contact).casefold()

    def text(self):
        if not self.contact:
            return render("standing_base", faction=escape(self.faction), rating=self.rating)
        rating = f"{self.rating:+}" if self.rating is not None else render("standing_unrated")
        line = render("standing_person", name=escape(self.contact), faction=escape(self.faction), rating=rating)
        if self.temporary:
            line += render("standing_bonus", bonus=self.temporary)
        return line


def rows(tx, n):
    return [Row(*r) for r in tx.execute("SELECT standing_id,faction,contact,rating,temporary FROM im_standing "
                                       "WHERE character_id=? ORDER BY standing_id", (n,))]


def values(tx, n, put):
    for key in FIELDS:
        put(key, None)
    for r in rows(tx, n):
        for key, value in zip(FIELDS, (r.faction, r.contact, r.rating, r.temporary or "")):
            put(key, str(value) if value is not None else "", number=r.id)


class Book:
    def __init__(self, tx, n):
        self.rows = rows(tx, n)
        self.names = {}
        self.base = {}
        self.contacts = defaultdict(list)
        self.bonus = defaultdict(int)
        self.notes = []
        for row in self.rows:
            k = row.key[0]
            self.names[k] = row.faction
            if row.contact:
                self.contacts[k].append(row)
            else:
                self.base[k] = row
        for held in talents.rows(tx, n):
            effect = talents.effects(held)
            if not effect.get("influence"):
                if content().talents.entries[held["entry"]]["option"] == "pair":
                    self.notes.append(render("standing_disguise", talent=escape(talents.label(held))))
                continue
            option = clean(held["option"])
            label = escape(talents.label(held))
            if effect.get("conditional") or not option:
                self.notes.append(render("standing_conditional", talent=label, rating=effect["influence"]))
                continue
            k = option.casefold()
            self.names.setdefault(k, option)
            self.bonus[k] += effect["influence"]
            self.notes.append(render("standing_grant", talent=label, rating=effect["influence"]))

    def raw(self, k):
        return (self.base[k].rating if k in self.base else 0) + self.bonus.get(k, 0)

    def total(self, k):
        return bounded(self.raw(k), content().personal)

    def group(self, k, sign):
        return [r for r in self.contacts.get(k, ()) if sign * (r.rating or 0) >= content().personal["step"]]

    def reminders(self, k):
        scale = content().personal
        if not scale:
            return
        name = escape(self.names[k])
        if self.total(k) > scale["usual"]:
            yield render("standing_exception", faction=name, limit=scale["usual"])
        if self.total(k) != self.raw(k):
            yield render("standing_capped", faction=name, rating=self.total(k))
        for sign, key in ((1, "standing_positive"), (-1, "standing_negative")):
            if len(self.group(k, sign)) >= scale["contacts"]:
                yield render(key, faction=name, count=scale["contacts"], step=scale["step"])

    def lines(self):
        scale = content().personal
        if scale:
            yield render("standing_how", low=scale["low"], high=scale["high"])
        else:
            yield render("standing_off")
        yield render("standing_manual")
        yield render("standing_expiry")
        yield from self.notes
        for k in self.names:
            if k in self.bonus or self.total(k) != self.raw(k):
                yield render("standing_total", faction=escape(self.names[k]), rating=self.total(k))
            yield from self.reminders(k)


def section(tx, n):
    book = Book(tx, n)
    listed = tuple(c.Row(r.id, *r.text().split(" · ", 1), detail=tuple(book.reminders(r.key[0])))
                   for r in book.rows)
    lines = list(book.lines())
    review, saved = legacy(tx, n)
    if saved:
        lines.insert(0, render("standing_legacy", saved=escape(saved)))
    if review:
        lines.insert(0, render("standing_notes"))
    if any(r.rating is None for r in book.rows):
        lines.append(render("standing_agree"))
    off = "" if content().personal else render("standing_off")
    section = c.Section("standing", render("standing_title"), listed, "standing", render("standing_empty"),
                        render("standing_add"), render("row_remove"), blocked=off,
                        intro=render("standing_notes") if review else "",
                        buttons=(("standing_checked", render("standing_dismiss")),) if review else ())
    return tuple(lines), (section,)


def choices(tx, n, *, proxy=False):
    """Core pp. 42, 192–195. The extra choice substitutes the patron for the faction only."""
    scale = content().personal
    if not scale:
        return
    book = Book(tx, n)
    for k, faction in book.names.items():
        level = book.total(k)
        capped = level != book.raw(k)
        contacts = [None, *book.contacts.get(k, ())]
        for row in contacts:
            if row and row.rating is None:
                continue
            name = row.contact if row else ""
            rating = row.rating if row else 0
            for replace in ((False, True) if proxy and row else (False,)):
                for temp in ((0, row.temporary) if row and row.temporary else (0,)):
                    own = 0 if replace else level
                    delta = (own + rating) * scale["test_sl_per_point"] + temp
                    data = dict(faction=faction, own=own, contact=name, rating=rating,
                                proxy=replace, temporary=temp, delta=delta)
                    if replace:
                        data.update(omitted=level, contribution=level * scale["test_sl_per_point"])
                    # Bind the suggestion to the values shown, even if the player edits before submitting.
                    token = sha256(repr(data).encode()).hexdigest()[:24]
                    label = render("standing_choice", delta=delta,
                                   mode=render("standing_proxy" if replace else "standing_own"),
                                   temp=render("standing_bonus", bonus=temp) if temp else "",
                                   name=" · ".join(filter(None, (name, faction))))
                    if capped:
                        label = render("standing_mark") + " · " + label
                    yield token, label, data


def selected(tx, n, token, *, proxy):
    if not content().personal:
        return Outcome("refused", Msg("standing_off"))
    for key, _, data in choices(tx, n, proxy=proxy):
        if key == token:
            return data
    return Outcome("refused", Msg("standing_stale"))


def delta(first):
    if "standing" not in first:
        return 0
    data = first["standing"]
    types = dict(faction=str, own=int, contact=str, rating=int, proxy=bool, temporary=int, delta=int)
    if isinstance(data, dict) and data.get("proxy") and "omitted" in data:
        types.update(omitted=int, contribution=int)
    if (not isinstance(data, dict) or data.keys() != types.keys()
            or any(type(data[k]) is not t for k, t in types.items())):
        raise ValueError("standing")
    return data["delta"]


def restored(test):
    return any(entry.kind == "adjust" and entry.record.get("restore") for entry in test.history[1:])


def current(test):
    data = test.history[0].record.get("standing")
    if data and restored(test):
        return dict(data, proxy=False, own=data["omitted"], delta=data["delta"] + data["contribution"])
    return data


def line(data, *, can_ask):
    source = render("standing_proxy") if data["proxy"] else f"{data['own']:+}"
    parts = [escape(data["faction"]) + " " + source]
    if data["contact"]:
        parts.append(escape(data["contact"]) + f" {data['rating']:+}")
    if data["temporary"]:
        parts.append(render("standing_bonus", bonus=data["temporary"]).strip(" ·"))
    result = render("standing_applied", parts=" · ".join(parts), delta=data["delta"])
    if data["temporary"]:
        result += "\n" + render("standing_expiry")
    if data["proxy"] and "omitted" in data:
        result += "\n" + render("standing_ask")
    elif can_ask:
        result += "\n" + render("standing_exclusive")
    return result
