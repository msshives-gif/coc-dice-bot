"""Resolve the GM's choices without writing. Confirm reconstructs the proposal under the campaign lock."""
from copy import deepcopy
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from engine.storage.one_tx import one_tx
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import patron_pdf as pdf, patron_reveals, patrons
from imbot.patrons import catalogue, label, require


@dataclass
class Pick(Exception):
    position: tuple
    typed: str
    names: list
    free: bool
    grant: bool = False


def _resolve(key, text, choices, answers, *, index=0, free=False, current=None):
    if not text or text in choices or (free and text == current):
        return text
    position = (key, index)
    if position in answers:
        answer = answers[position]
        require(not answer or answer in choices or (free and answer == text))
        return answer
    # Ranking affects the menu only. Even a single close spelling needs a press.
    def similarity(name):
        return SequenceMatcher(None, text.casefold(), name.casefold()).ratio()

    names = sorted(choices, key=similarity, reverse=True)
    if free and (not names or similarity(names[0]) < .65):
        return text
    raise Pick(position, text, names, free)


def _rows(fields, old, answers):
    rows, contacts = [], set()
    data = catalogue()
    for i, boxes in enumerate(pdf.GRID):
        cells = [fields[name].strip() for name in boxes]
        if not any(cells):
            rows.append(None)
            continue
        cells[2], is_contact = patron_reveals.decode_contacts(cells[2])
        if is_contact:
            contacts.add(i)
        faction, number, contact, intel = cells
        require(re.fullmatch(r"[+-]?[0-9]{1,5}", number) and data["low"] <= int(number) <= data["high"],
                "pdf_bounds", row=i+1, low=data["low"], high=data["high"])
        for box, value, limit in zip(boxes, cells, (64, 6, 120, 180)):
            require(len(value) <= limit, "pdf_length", field=box, limit=limit)
        if not faction:
            # Unassigned contact rows in an unfinished draft still need a GM before Accept rows.
            require(not old.finished, "pdf_faction", row=i+1)
            rows.append(["", int(number), contact, intel])
        else:
            previous = (old.secret["rows"][i:i+1] or [None])[0]
            faction = _resolve("row", faction, data["factions"], answers, index=i, free=True,
                               current=previous and previous[0])
            cells[0] = faction
            rows.append(patrons.influence(cells) if faction else None)
    return rows, patron_reveals.file_contacts(old, rows, contacts)


def _choices(doc, old, fields, answers, actor):
    p, data = doc.public, catalogue()
    for key in ("faction", "duty", "motivation", "demeanour", "payment", "name", "background"):
        text = fields[pdf.FIELDS[key]].strip()
        if key == "payment" and text not in doc.options(key):
            # Recognise either order on an older party copy. Never interpret an amount as a grade.
            text = next((grade for grade in doc.options(key) for order in (False, True)
                         if text == doc.pay(grade, day_first=order, compact=True)), text)
        if key in patrons.TEXT:
            limit = patrons.TEXT[key]
            require(len(text) <= limit, "pdf_length", field=pdf.FIELDS[key], limit=limit)
        if key == "duty":
            names = data["factions"].get(p.get("faction"), {})
        elif key in ("name", "background"):
            names = ()
        else:
            names = doc.options(key)
        if key not in ("name", "background"):
            free = key == "demeanour" or key == "motivation" and not doc.route
            text = _resolve(key, text, names, answers, free=free, current=old.public.get(key))
        # Dropping a scalar leaves the current choice in place if still valid.
        if not text:
            text = old.public.get(key)
            if key == "duty" and text not in names:
                text = None
            if key == "motivation" and (bool(doc.route) != bool(old.route) or doc.route and text not in names):
                text = None
        if not text:
            require(not doc.finished or key == "motivation" and key not in old.public,
                    "pdf_required", field=pdf.FIELDS[key])
            p.pop(key, None)
            p["by"].pop(key, None)
            if key == "duty":
                p.pop("grant", None)
            continue
        if text != old.public.get(key):
            p["by"][key] = str(actor)
        p[key] = text
        if key == "faction":
            p["alternative"] = bool(doc.route)
        if key == "duty":
            p["grant"] = names[text]


def party_copy(old, fields):
    """Distinguish a clean projection from one that may contain hand edits."""
    projection = pdf.values(old, gm=False)
    discoveries = pdf.entries(fields["LIABILITIES"])
    note = fields["NOTES 2"].strip()
    if discoveries != pdf.entries(projection["LIABILITIES"])[:len(discoveries)]:
        return None
    if any(fields[k].strip() for row in pdf.GRID for k in row[2:]):
        return None
    if not any(fields[k].strip() for k in pdf.ROW_BOXES):
        return None if note else "party"
    pairs = []
    for name, score, *_ in pdf.GRID:
        faction, number = fields[name].strip(), fields[score].strip()
        if re.fullmatch(r"\+?[0-9]{1,5}", number):
            number = f"{int(number):+d}"
        pairs.append((faction, number))
    if old.revision:
        expected = [(projection[name], projection[score]) for name, score, *_ in pdf.GRID]
        if (pairs == expected and note in ("", projection["NOTES 2"])) or (tuple(pairs), note) in old.earlier_grids:
            return "party"
        if note:
            return None
        if any(name and (name == expected[i][0] or (name, score) in expected)
               for i, (name, score) in enumerate(pairs)):
            return "edited"
        return None
    # Without a previous projection only compact, positive pairs look like a party export.
    if note:
        return None
    while pairs and pairs[-1] == ("", ""):
        pairs.pop()
    if all(name and re.fullmatch(r"\+[0-9]{1,5}", score) and 0 < int(score) <= catalogue()["high"]
           for name, score in pairs):
        return "party"
    return None


def _lists(doc, old, fields, answers, actor, public_only):
    p, s, data = doc.public, doc.secret, catalogue()
    for key, bucket in (("boons", p), ("liabilities", s)):
        boons = key == "boons"
        if not boons and public_only:
            if not doc.finished and not doc.route:
                require(not any(data[key][v].get("guide") for v in s[key] if v), "pdf_route")
            break
        limit = patrons.LIST_LIMIT if doc.finished else data["extra"] if boons else 1 + len(p["boons"])
        box = pdf.FIELDS[key]
        items = []
        grant_seen = False
        entries = pdf.entries(fields[box])
        previous = pdf.entries(pdf.values(old, gm=not public_only)[box])
        former = old.public.get("grant")
        held = {v for v in bucket[key] if v and (doc.finished or doc.route or not data[key][v].get("guide"))}
        grant = p.get("grant") if boons else None
        for i, entry in enumerate(entries):
            if entry is None:
                require(not boons, "pdf_value", field=box)
                items.append(None)
                continue
            if boons and former and former != grant and entry == pdf.list_text([former]):
                if entries == previous:
                    continue
                # The GM may have deliberately retained the former grant as an extra.
                position = ("grant", 0)
                if position not in answers and former in doc.available(key, items):
                    raise Pick(position, former, [former], False, grant=True)
                if not answers.get(position):
                    continue
            names = doc.available(key, items)
            # Retained choices and the printed grant round-trip but are never new menu suggestions.
            allowed = set(names) | held | {grant}
            if entry.startswith(("\\-", "\\\\")) and entry[1:] in allowed:
                if entry in allowed and (i >= len(previous) or previous[i] != entry):
                    position = (key, i)
                    if position not in answers:
                        raise Pick(position, entry, [entry, entry[1:]], False)
                    entry = answers[position]
                else:
                    entry = entry[1:]
            if entry in allowed:
                value = entry
            else:
                value = _resolve(key, entry, [v for v in names if v not in items and v != grant], answers, index=i)
            if not value:
                continue
            if value == grant and not grant_seen:
                grant_seen = True
                continue
            require(value not in items and value != grant, "pdf_duplicate", field=box)
            items.append(value)
        require(len(items) <= limit, "pdf_limit", field=box, limit=limit)
        if items != bucket[key]:
            authors = dict(zip(bucket[key], bucket["authors"]))
            bucket[key] = items
            bucket["authors"] = [authors.get(item, str(actor)) for item in items]


def _draft(old, doc, supplied, public_only):
    p, s = doc.public, doc.secret
    if p["boons"] != old.public["boons"] or p.get("grant") != old.public.get("grant") or (
            doc.route and ("motivation" not in p or doc.needs_first())):
        p["locked"] = False
    changed = set(_changes(old, doc, public_only))
    dependencies = {pdf.FIELDS[k] for k in ("faction", "duty", "boons", "liabilities", "motivation")}
    empty_auto = not public_only and not s.get("manual") and not any(s["rows"])
    if old.revision and not empty_auto and not (dependencies | pdf.ROW_BOXES).intersection(changed):
        return
    # Unedited exports carry the previous proposal. A GM may also have filled in
    # the new one. Ignore trailing empty slots, but preserve gaps in the middle.
    if supplied and not s.get("manual"):
        rows = s["rows"].copy()
        while rows and rows[-1] is None:
            rows.pop()
        kinds = patron_reveals.draft_contacts(s)
        proposed = old.secret.get("proposal", [])
        if (kinds != {i for i, row in enumerate(rows) if row and not row[0]} or
                rows != proposed and (not p.get("grant") or rows != patrons.starting_rows(doc))):
            s["manual"] = True
    previous_adjustments = s.get("adjustments", [])
    patrons.reconcile(doc)
    if not p.get("grant") or not s.get("manual"):
        return
    pending = set(s.get("pending", []))
    for i, boxes in enumerate(pdf.GRID):
        row = (s["rows"][i:i+1] or [None])[0]
        expected = (s["proposal"][i:i+1] or [None])[0]
        if row == expected and previous_adjustments == s["adjustments"]:
            pending.discard(i)
        elif not old.revision or changed.intersection(boxes):
            pending.add(i)
    s["pending"] = sorted(pending)


def propose(old, fields, answers, actor, *, public_only=None):
    """Retain post, authors, phase, frozen scores and all non-form state across an update."""
    doc = deepcopy(old)
    party = party_copy(old, fields)
    if public_only is None or not old.revision:
        public_only = bool(party)
    before = pdf.values(old, gm=not public_only)
    if old.revision and all(fields[k] == before[k] for k in pdf.NAMES if not public_only or k not in pdf.PRIVATE):
        return doc
    _choices(doc, old, fields, answers, actor)
    _lists(doc, old, fields, answers, actor, public_only)
    s = doc.secret
    supplied = False
    contacts = set()
    if not public_only:
        note = "" if party == "party" else fields["NOTES 2"]
        if note != before["NOTES 2"]:
            for key, value in zip(("notes", "notes2"), pdf.notes(note)):
                require(len(value) <= patrons.TEXT[key], "pdf_length", field=doc.title(key), limit=patrons.TEXT[key])
                s[key] = value
        supplied = party != "party" and any(fields[k].strip() for k in pdf.ROW_BOXES)
        if supplied:
            s["rows"], contacts = _rows(fields, old, answers)
        elif doc.finished or s.get("manual"):
            s["rows"] = []
        if doc.finished:
            doc.known.replace(s["rows"], contacts)
            doc.notices, doc.warnings, _ = doc.known.sync(s["liabilities"])
        elif supplied:
            s["contacts"] = sorted(contacts)
    if not doc.finished:
        if not old.revision and party:
            return doc
        _draft(old, doc, supplied, public_only)
    return doc


def current(tx, channel, actor, campaign, revision=None):
    cid = patrons.access(tx, channel, actor, campaign, gm=True)
    if tx.execute("SELECT 1 FROM im_patrons WHERE campaign_id=?", (cid,)).fetchone():
        doc = patrons.read(tx, channel, actor, cid, gm=True)
        require(revision is None or revision == doc.revision, "pdf_stale")
        post = doc.public.get("post")
        require(doc.phase == "private" or not post or post[0] == str(channel), "moved")
        if doc.finished:
            # Files have no revision. Compare complete prior party grids, including
            # renamed and retired lines, without treating a private grid as public.
            for party, in tx.execute("SELECT DISTINCT party FROM im_patron_reveals "
                                     "WHERE campaign_id=? AND revision<?", (cid, doc.revision)):
                known = patron_reveals.unpack(party)
                scores = known.scores[:pdf.ROWS]
                pairs = [(s.title(), f"{s.shown:+d}") for s in scores]
                grid = tuple(pairs + [("", "")] * (pdf.ROWS - len(pairs)))
                doc.earlier_grids.add((grid, pdf.omitted(known)))
        return doc
    require(not revision, "pdf_stale")
    return patrons.Patron(cid, 0, "private", dict(boons=[], authors=[], by={}),
                          dict(liabilities=[], authors=[], rows=[]))


def _changes(old, doc, public_only=False):
    before, after = pdf.values(old, gm=not public_only), pdf.values(doc, gm=not public_only)
    return [k for k in pdf.NAMES if (not public_only or k not in pdf.PRIVATE) and before[k] != after[k]]


def _boxes(doc, public_only):
    fields = pdf.values(doc, gm=not public_only)
    for name, value in fields.items():
        if public_only and name in pdf.PRIVATE:
            continue
        if name == "NOTES 2":
            for key in ("notes", "notes2"):
                yield doc.title(key), doc.secret.get(key, ""), True
        elif name == "BOONS":
            yield label("pdf_grant"), doc.public.get("grant", ""), False
            yield label("boons"), "\n".join(doc.public["boons"]), False
        else:
            yield name, value, name in pdf.PRIVATE


def _details(old, doc, public_only):
    for (name, was, private), (_, value, _) in zip(_boxes(old, public_only), _boxes(doc, public_only)):
        if was != value:
            yield name, was, value, private


def _block(name, when, value):
    # A visible gutter keeps each line inside its block and prevents list/heading markup.
    shown = escape_markdown(value) if value else label("empty")
    return f"{name} · {label(when)}\n│ " + shown.replace("\n", "\n│ ")


def preview(old, doc, *, public_only=False, party=None):
    scope = label("pdf_public" if public_only else "pdf_all")
    lines = [render("patron_pdf_update", scope=scope) if old.revision else label("pdf_create")]
    lines.extend(doc.warnings)
    if warning := pdf.overflow(doc):
        lines.append(warning)
    details = list(_details(old, doc, public_only))
    clear = [name for name, _, value, _ in details if not value]
    if clear:
        lines.append(render("patron_pdf_clear", fields=", ".join(clear)))
    if old.revision and not public_only:
        replaced = [name for name, was, value, private in details if private and was and value]
        if replaced:
            lines.append(render("patron_pdf_replaced", fields=", ".join(replaced)))
        added = [name for name, was, value, _ in details if name in pdf.ROW_BOXES and not was and value]
        if added:
            lines.append(render("patron_pdf_fill_rows", fields=", ".join(added)))
    if old.revision and public_only:
        if party == "edited":
            lines.append(label("pdf_edited"))
        lines.append(label("pdf_kept" if doc.finished or doc.secret.get("manual") else "pdf_follow"))
    elif not old.revision and party:
        lines.append(label("pdf_todo"))
        if doc.public.get("grant"):
            lines.append(label("pdf_proposed"))
            for i, row in enumerate(patrons.starting_rows(doc)):
                lines.append(render("patron_row", n=i+1) + " · " +
                             escape_markdown(" ".join(filter(None, (row[0], f"{row[1]:+}", row[2])))))
    elif party == "party" and any(old.secret["rows"]) and not any(doc.secret["rows"]):
        lines.append(label("pdf_replace"))
    if old.revision and not details:
        lines.append(label("pdf_same"))
    if not doc.finished:
        reopened = [label(step) for key, step in (("locked", "lock"), ("liabilities_done", "liabilities"),
                                                  ("influence_done", "review"))
                    if old.public.get(key) and not doc.public.get(key)]
        if reopened:
            lines.append(render("patron_pdf_reopen", steps=", ".join(reopened)))
        if not doc.secret.get("manual") and not any(old.secret["rows"]) and any(doc.secret["rows"]):
            lines.append(label("pdf_proposed"))
        if public_only and old.secret["rows"] != doc.secret["rows"]:
            details.extend(change for change in _details(old, doc, False) if change[0] in pdf.ROW_BOXES)
        if doc.secret.get("pending"):
            lines.append(render("patron_pdf_pending", rows=", ".join(str(i+1) for i in doc.secret["pending"])))
        lines.append(label("pdf_draft"))
    if old.revision:
        count = len(pdf.NAMES) - (len(pdf.PRIVATE) if public_only else 0) - len(_changes(old, doc, public_only))
        lines.append(render("patron_pdf_unchanged", count=count))
        if old.public.get("grant") != doc.public.get("grant") and old.public["boons"] == doc.public["boons"]:
            lines.append(render("patron_pdf_extras", choices=escape_markdown(doc.summary("boons")) or label("none")))
    for name, was, value, _ in details:
        if old.revision:
            lines.append(_block(name, "pdf_was", was))
        lines.append(_block(name, "pdf_will", value))
    return "\n".join(lines)


def confirm(conn, channel, actor, campaign, revision, fields, answers, *, public_only):
    with one_tx(conn) as tx:
        old = current(tx, channel, actor, campaign, revision)
        doc = propose(old, fields, answers, actor, public_only=public_only)
        changed = _changes(old, doc, public_only)
        if revision and not changed:
            return None
        public = [doc.title(key) for key, name in pdf.FIELDS.items()
                  if name in changed and key not in patrons.GM
                  and (key != "boons" or old.public[key] != doc.public[key])]
        line = label("private_notice") if not revision else label("progress" if doc.phase == "private" else "changed")
        if public and doc.phase != "private":
            line += " · " + ", ".join(public)
        detail = render("patron_pdf_saved", fields=", ".join(changed) or "—")
        for name, was, value, private in _details(old, doc, public_only):
            if private and was:
                detail += "\n" + _block(name, "pdf_was", was)
        if doc.finished and not public_only:
            if doc.notices:
                line += " · " + " · ".join(doc.notices)
            for name, _, value, private in _details(old, doc, public_only):
                if private and value:
                    detail += "\n" + _block(name, "pdf_will", value)
        doc.revision += 1
        patrons.store(tx, doc, actor, not revision, line, detail)
        return doc.phase
