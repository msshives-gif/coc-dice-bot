"""Private live rows and the party's last disclosure for each permanent row ID."""
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import json

from engine.storage.one_tx import one_tx
from engine.table.secrecy import Disclosure
from engine.text.i18n import render
from engine.text.post_text import escape_markdown


def encode_contacts(text, contact):
    """A GM file has a contacts cell but no dedicated kind box."""
    if not contact and not text.startswith(("[contact]", "[faction]")):
        return text
    return (("[contact] " if contact else "[faction] ") + text).rstrip()


def decode_contacts(text):
    for kind in ("[contact]", "[faction]"):
        if text == kind or text.startswith(kind + " "):
            return text[len(kind):].strip(), kind == "[contact]"
    return text, False


def file_contacts(old, rows, marked):
    """A note edit can add or erase the prefix. Reserve the same standing in place.

    A faction and a contact with identical scores can also trade places. Honour
    both markers when the file still identifies both sides of that swap.
    """
    before = old.secret["rows"]
    contacts = ({i for i, row in old.known.live.items() if row.contact} if old.finished
                else draft_contacts(old.secret))
    old_keys = [(r[0], i in contacts) for i, r in enumerate(before) if r]
    file_keys = [(r[0], i in marked) for i, r in enumerate(rows) if r]
    result = marked.copy()
    for i, (prior, cells) in enumerate(zip(before, rows)):
        if not prior or not cells or prior[:2] != cells[:2] or (i in contacts) == (i in marked):
            continue
        if all(keys.count((cells[0], kind)) == 1 for keys in (old_keys, file_keys) for kind in (False, True)):
            continue
        if i in contacts:
            result.add(i)
        else:
            result.discard(i)
    return result


def today():
    return datetime.now(timezone.utc).date().isoformat()


def title(name, contact):
    return name + (" " + render("patron_contact_score") if contact else "")


@dataclass
class Live:
    id: int
    contact: bool
    cells: list

    def title(self):
        return title(self.cells[0], self.contact)

    def key(self):
        return self.cells[0], self.contact


@dataclass
class Score(Disclosure):
    id: int = 0
    name: str = ""
    contact: bool = False
    unplaced: bool = False

    def title(self):
        return title(self.name, self.contact)

    def line(self):
        return f"{escape_markdown(self.title())} {self.shown:+} · {self.date}"

    def current(self, row):
        return (self.name, self.contact, self.shown) == (*row.key(), row.cells[1])

    def share(self, row, date):
        if self.current(row):
            return False
        self.name, self.contact = row.key()
        self.reveal(row.cells[1], date)
        self.date = date  # A new label is a disclosure even when the number didn't change.
        return True


@dataclass
class Knowledge:
    scores: list[Score] = field(default_factory=list)
    liabilities: list[str] = field(default_factory=list)
    daily: bool = False
    retired: list[str] = field(default_factory=list)
    live: dict[int, Live] = field(default_factory=dict)
    next_id: int = 1
    warning: str = ""

    def new(self, cells, contact):
        row = Live(self.next_id, contact, cells)
        self.next_id += 1
        return row

    def at(self, slot):
        if row := self.live.get(slot):
            return next((s for s in self.scores if s.id == row.id), None)

    def assign(self, slot):
        score = Score(id=self.live[slot].id)
        self.scores.append(score)
        return score

    def save(self, tx, doc, pause=""):
        # Keep the four-cell grid in gm_data readable by older releases. The private
        # copy here lets us tell exactly which rows such a writer left untouched.
        party = dict(scores=[asdict(s) for s in self.scores], liabilities=self.liabilities,
                     daily=self.daily, retired=self.retired)
        private = dict(live={i: asdict(row) for i, row in self.live.items()}, next_id=self.next_id,
                       warning=self.warning, pause=pause)
        tx.execute("INSERT INTO im_patron_reveals VALUES (?,?,?,?)",
                   (doc.campaign, doc.revision, json.dumps(party), json.dumps(private)))

    def edit(self, slot, cells, contact):
        if not cells:
            self.live.pop(slot, None)
        elif slot in self.live:
            self.live[slot].cells = cells
        else:
            self.live[slot] = self.new(cells, contact)

    def move(self, source, target):
        row = self.live.pop(source)
        if target in self.live:
            self.live[source] = self.live.pop(target)
        self.live[target] = row

    def replace(self, rows, contacts, *, rollback=False):
        """Reserve exact slots first. Only pairs unique in both grids can move."""
        old, self.live = self.live, {}
        pending = {}
        keys = [(r[0], i in contacts) for i, r in enumerate(rows) if r]
        for i, cells in enumerate(rows):
            if not cells:
                continue
            row = old.get(i)
            unchanged = row and row.cells == cells
            if row and not rollback:
                unchanged = row.cells[:2] == cells[:2] and row.contact == (i in contacts)
            if unchanged:
                row.cells = cells
                self.live[i] = row
            else:
                pending[i] = (cells[0], i in contacts)
        for i, key in pending.items():
            options = [r for r in old.values() if r.key() == key]
            if not rollback and len(options) == 1 and keys.count(key) == 1:
                self.live[i] = Live(options[0].id, key[1], rows[i])
            else:
                prior = old.get(i)
                kind = prior.contact if rollback and prior and prior.cells[0] == key[0] else key[1]
                self.live[i] = self.new(rows[i], kind)

    def sync(self, liabilities, *, rollback=False):
        """Derive the same consequences for a preview, a save and a returning GM."""
        notices, compact, warnings, paused = [], [], [], []
        remaining = {r.id: r for r in self.live.values()}
        for score in self.scores.copy():
            if score.unplaced:
                continue
            name = escape_markdown(score.title())
            row = remaining.get(score.id)
            if not row:
                self.scores.remove(score)
                if score.following:
                    paused.append(name)
                warnings.append(render("patron_drop_followed" if score.following else "patron_drop_known",
                                       score=score.line()))
                if score.following:
                    notices.append(render("patron_no_longer", name=name))
                    compact.append(render("patron_stopped", name=name))
            elif score.following and not rollback and not score.current(row):
                old = score.line()
                score.share(row, today())
                warnings.append(render("patron_import_follow", old=old, score=score.line()))
                compact.append(f"{escape_markdown(score.title())} {score.shown:+}")
                if name != escape_markdown(score.title()):
                    notices.append(render("patron_renamed", name=name, score=score.line()))
                else:
                    notices.append(render("patron_disclosed", score=score.line()))
        retired = [name for name in self.liabilities if name not in liabilities]
        for name in retired:
            if name not in self.retired:
                warnings.append(render("patron_keep_entry", name=escape_markdown(name)))
        self.retired = retired
        if len(notices) > 1:
            notices = [render("patron_shared_rows", scores=", ".join(compact))]
        pause = render("patron_rollback", rows=", ".join(paused)) if rollback and paused else ""
        return notices, warnings, pause


def initial(doc, date, *, legacy=False):
    state = Knowledge()
    rows = doc.secret["rows"]
    contacts = draft_contacts(doc.secret)
    # The old writer compacted positive pairs. Consume repeated matches in
    # grid order, skipping holes, unrelated edits and missing creation pairs.
    slots = {}
    for i, row in enumerate(rows):
        if row:
            state.live[i] = state.new(row, i in contacts)
            slots.setdefault(tuple(row[:2]), []).append(i)
    for i, (name, value) in enumerate(doc.public["starting"]):
        contact = i in doc.public.get("contact_scores", ())
        matches = slots.get((name, value))
        unplaced = not matches
        if matches:
            row = state.live[matches.pop(0)]
            if legacy:
                row.contact = contact
        else:
            row = state.new([name, value], contact)
        state.scores.append(Score(value, date, False, row.id, name, contact, unplaced))
    return state


def draft_contacts(secret):
    if "contacts" in secret:
        return set(secret["contacts"])
    return {i for i, row in enumerate(secret.get("proposal", [])) if row and not row[0]}


def unpack(party, positions=None):
    data = json.loads(party)
    state = Knowledge([Score(**s) for s in data["scores"]], data["liabilities"], data["daily"], data["retired"])
    if positions:
        private = json.loads(positions)
        state.next_id = private["next_id"]
        state.live = {int(i): Live(**row) for i, row in private["live"].items()}
        state.warning = private["warning"]
    return state


def _recover(conn, doc):
    """Fill a missing revision once. No public event, new revision or guessed publication."""
    with one_tx(conn) as tx:
        if tx.execute("SELECT 1 FROM im_patron_reveals WHERE campaign_id=? AND revision=?",
                      (doc.campaign, doc.revision)).fetchone():
            return
        prior = tx.execute("SELECT party,positions FROM im_patron_reveals WHERE campaign_id=? AND revision<? "
                           "ORDER BY revision DESC LIMIT 1", (doc.campaign, doc.revision)).fetchone()
        record = tx.execute("SELECT gm_data FROM im_patrons WHERE campaign_id=? AND revision=?",
                            (doc.campaign, doc.revision)).fetchone()
        if not record:
            return
        secret = json.loads(record[0])
        pause = ""
        if prior:
            state = unpack(*prior)
            rows = secret["rows"]
            state.replace(rows, set(), rollback=True)
            _, _, pause = state.sync(secret["liabilities"], rollback=True)
            if pause:
                state.warning = " ".join(filter(None, (state.warning, pause)))
        else:
            state = initial(replace(doc, secret=secret), render("patron_creation"), legacy=True)
        state.save(tx, doc, pause)


def announced_change(tx, doc):
    """Compare only party snapshots. Private edits and switching follow off stay on the board."""
    previous = tx.execute("SELECT party FROM im_patron_reveals WHERE campaign_id=? AND revision=?",
                          (doc.campaign, doc.revision - 1)).fetchone()
    if not previous:  # Finish posts the whole board.
        return False
    old = unpack(previous[0])
    before = {s.id: s for s in old.scores}
    for score in doc.known.scores:
        prior = before.pop(score.id, None)
        if not prior or (score.name, score.shown) != (prior.name, prior.shown) or (
                score.following and not prior.following):
            return True
    return any(s.following for s in before.values()) or bool(set(doc.known.liabilities) - set(old.liabilities))


def load(tx, doc):
    sql = ("SELECT party," + ("positions" if doc.secret is not None else "NULL") +
           " FROM im_patron_reveals WHERE campaign_id=? AND revision=?")
    args = doc.campaign, doc.revision
    row = tx.execute(sql, args).fetchone()
    if not row:
        _recover(tx, doc)
        row = tx.execute(sql, args).fetchone()
    return unpack(*row) if row else None


def acknowledge(conn, doc):
    with one_tx(conn) as tx:
        tx.execute("UPDATE im_patron_reveals SET positions=json_set(positions,'$.warning','') "
                   "WHERE campaign_id=? AND revision=?", (doc.campaign, doc.revision))
