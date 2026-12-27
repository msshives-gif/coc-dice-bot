"""Read-only projections for patron screens."""
from typing import NamedTuple

from engine.discord import sheet_page
from engine.table.console_text import mention
from engine.table.contracts import Page
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import patron_pdf, patron_reveals, patrons
from imbot.patrons import label


def card(title, lines, footer="", *, fields=(), ready=False):
    page = Page(title, tuple(fields), tuple(lines), footer, (), tone="ready" if ready else "draft")
    sheet_page.checked(page)
    return sheet_page.card(page, page.lines)


def _choices(items, authors):
    return ", ".join(f"{escape_markdown(name or label('skip'))} {mention(user)}"
                     for name, user in zip(items, authors))


def sheet(doc, extra=()):
    gm = doc.secret is not None
    p = doc.public
    title = render("patron_for_gm" if gm else "patron_title", campaign=doc.campaign)
    lines = list(extra)
    fields = []
    if not doc.finished:
        lines.append(label("sealed" if doc.phase == "private" else "shared_gm" if gm else "public"))
        if not gm:
            missing = [s.title for s in doc.steps() if s.missing and s.key not in patrons.GM]
            if missing:
                lines.append(render("patron_missing", steps=", ".join(missing)))
            state = label("done" if p.get("influence_done") else "wait")
            lines.append(render("patron_work", state=state))
        key = doc.next_key()
        if not gm and key in patrons.GM:
            lines.append(label("gm_step"))
        else:
            step = next((s.title for s in doc.steps() if s.key == key), label("finish"))
            lines.append(render("patron_next" if gm else "patron_turn", step=step))
    for step in doc.steps():
        key = step.key
        if key in patrons.GM:
            continue
        if not step.summary:
            continue
        by = mention(p["by"][key]) if key in p["by"] else ""
        value = escape_markdown(doc.pay(step.summary) if key == "payment" and doc.finished else step.summary)
        if key == "boons" and p["boons"]:
            by = ""
            value = _choices(p["boons"], p["authors"])
        fields.append((step.title, f"{value} {by}" if by else value))
    if doc.finished:
        basic, fields = fields, []
        scores = [s.line() + (" · " + label("live") if s.following else "") for s in doc.known.scores]
        for i in range(0, len(scores), 5):
            fields.append((label("known"), "\n".join(scores[i:i+5])))
        if doc.known.liabilities:
            entries = [render("patron_past_entry", name=escape_markdown(name)) if name in doc.known.retired
                       else escape_markdown(name) for name in doc.known.liabilities]
            for i in range(0, len(entries), 6):
                fields.append((label("known_entries"), ", ".join(entries[i:i+6])))
        if gm and (warning := patron_pdf.overflow(doc)):
            lines.append(warning)
        fields = basic + fields if len(scores) <= patron_pdf.ROWS else fields + basic
    if gm:
        s = doc.secret
        fields.append((label("liabilities"), _choices(s["liabilities"], s["authors"]) or "—"))
        if s["rows"]:
            contacts = ({i for i, row in doc.known.live.items() if row.contact} if doc.finished
                        else patron_reveals.draft_contacts(s))
            fields.append((label("influence"), scores_text(s["rows"], contacts)))
        for key in ("notes", "notes2"):
            if s.get(key):
                fields.append((label(key), escape_markdown(s[key])))
        if s.get("pending"):
            lines.append(label("resolve"))
        if p.get("liabilities_done") and not doc.finished:
            grade, capped = doc.suggestion()
            lines.append(render("patron_grade", grade=grade))
            if capped:
                lines.append(label("capped"))
    footer = label("private_footer" if gm else "ready" if doc.finished else "draft")
    if gm and doc.finished:
        footer = label("visible_footer")
    return card(title, lines, footer, fields=fields, ready=doc.finished)


def finish_question(doc):
    rows = [render("patron_start_score", kind=label("new_contact" if contact else "faction"),
                   name=escape_markdown(name), value=value)
            for (name, value), contact in patrons.starting_disclosures(doc.secret)]
    return card(render("patron_for_gm", campaign=doc.campaign),
                [label("confirm_finish"), *(rows or [label("start_empty")])], label("finish_footer"))


def scores_text(rows, contacts=()):
    return ", ".join(" ".join(filter(None, (escape_markdown(row[0]), label("contact_score")
                     if i in contacts or not row[0] else "", f"{row[1]:+}")))
                     for i, row in enumerate(rows) if row) or "—"


class RowChoice(NamedTuple):
    """The standing on this copy of the GM panel, including where it was shown."""
    id: int
    slot: int
    name: str
    contact: bool
    score: int
    following: bool

    @classmethod
    def read(cls, known, slot):
        row = known.live[slot]
        score = known.at(slot)
        return cls(row.id, slot, *row.key(), row.cells[1], bool(score and score.following))

    def current(self, doc):
        if doc.known:
            for slot, row in doc.known.live.items():
                if row.id == self.id:
                    return self.read(doc.known, slot)


def row_options(doc):
    """Bind both menus to what the GM can see. Only drafts and empty slots lack IDs."""
    options, edits, choices = [], {}, {}
    rows = doc.secret["rows"]
    for i in range(patrons.ROWS):
        title = render("patron_row", n=i+1)
        if i < len(rows) and rows[i]:
            row = RowChoice.read(doc.known, i) if doc.finished else None
            key = f"row:{row.id}" if row else str(i)
            if row:
                choices[str(row.id)] = row
            edits[key] = (i, row, False)
            options.append((key, title, rows[i][0]))
        else:
            for contact, kind in ((False, "faction"), (True, "new_contact")):
                key = f"{kind}:{i}"
                edits[key] = (i, None, contact)
                options.append((key, title + " · " + label(kind), ""))
    return options, edits, choices


def influence_card(doc, lines):
    rows = doc.secret["rows"]
    contacts = ({i for i, row in doc.known.live.items() if row.contact} if doc.finished
                else patron_reveals.draft_contacts(doc.secret))
    compact = doc.finished and sum(len(str(r)) for r in rows) > 1600
    fields = []
    for i, row in enumerate(rows):
        if row:
            # Leave room for every disclosure on a full grid. The editor holds
            # the complete private notes even when they are long.
            cells = row[:2] if compact else row
            value = " · ".join(escape_markdown(str(x)) for x in cells if x != "")
            if i in contacts:
                value = label("contact_score") + " · " + value
            if doc.finished:
                score = doc.known.at(i)
                value += "\n" + (label("table") + " · " + score.line() if score else label("unseen"))
                if score and score.following:
                    value += " · " + label("live")
            fields.append((render("patron_row", n=i+1), value))
    return card(render("patron_for_gm", campaign=doc.campaign), lines,
                 label("visible_footer" if doc.finished else "private_footer"), fields=fields, ready=doc.finished)
