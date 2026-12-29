"""The patron form. Only a checked installation blank can become an outgoing file."""
import logging
import re

from engine import forms
from engine.config import settings
from engine.errors import InvalidState
from engine.text.i18n import Msg, render
from imbot import patron_form, patron_reveals
from imbot.patron_form import BLANK, FIELDS, GRID, NAMES, ROWS
from imbot.patrons import label, require

MAX_BYTES = 1024 * 1024
slots = forms.Slots()
_blank = forms.InstalledBlank("DATA_DIR", BLANK, "patron_pdf_missing")
ROW_BOXES = {name for row in GRID for name in row}
PRIVATE = ROW_BOXES | {FIELDS["notes"], FIELDS["liabilities"]}
log = logging.getLogger(__name__)


def list_text(items):
    # A dash records a deliberately skipped slot, distinct from an unfilled one.
    return "\n".join("-" if item is None else ("\\" if item.startswith(("-", "\\")) else "") + item
                     for item in items)


def entries(text):
    return [None if line == "-" else line for line in map(str.strip, text.splitlines()) if line]


def _notes(first, second):
    def protect(text):
        return re.sub(r"(?m)^(?=\\|[ \t]*---[ \t]*$)", lambda _: "\\", text)

    return protect(first) + ("\n---\n" + protect(second) if second else "")


def notes(text):
    parts = [[]]
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.rstrip(" \t")
        if line.strip(" \t") == "---":
            require(len(parts) == 1, "pdf_separator")
            parts.append([])
        else:
            if line.startswith("\\") and (line.startswith("\\\\") or line[1:].strip(" \t") == "---"):
                line = line[1:]
            parts[-1].append(line)
    return "\n".join(parts[0]), "\n".join(parts[1]) if len(parts) > 1 else ""


def values(doc, *, gm):
    """Explicit allowlist, even when a GM asks for a party copy of a private draft."""
    p = doc.public
    result = dict.fromkeys(NAMES, "")
    for key in ("name", "faction", "duty", "motivation", "demeanour", "payment", "background"):
        result[FIELDS[key]] = p.get(key, "")
    if not gm and doc.finished:
        result[FIELDS["payment"]] = doc.pay(p["payment"], compact=True)
    result[FIELDS["boons"]] = list_text(([p["grant"]] if "grant" in p else []) + p["boons"])
    if gm:
        require(doc.secret is not None, "gm")
        s = doc.secret
        result[FIELDS["notes"]] = _notes(s.get("notes", ""), s.get("notes2", ""))
        result[FIELDS["liabilities"]] = list_text(s["liabilities"])
        contacts = ({i for i, row in doc.known.live.items() if row.contact} if doc.finished
                    else patron_reveals.draft_contacts(s))
        rows = [[*row[:2], patron_reveals.encode_contacts(row[2], i in contacts), row[3]]
                if row else None for i, row in enumerate(s["rows"])]
    else:
        rows = []
        if doc.known:
            result[FIELDS["liabilities"]] = list_text(doc.known.liabilities)
            result[FIELDS["notes"]] = overflow(doc)
            rows = [(score.title(), score.shown) for score in doc.known.scores[:ROWS]]
    require(len(rows) <= ROWS, "pdf_rows")
    for boxes, row in zip(GRID, rows):
        if row:
            result.update(zip(boxes, (row[0], f"{row[1]:+d}", *row[2:])))
    return result


def overflow(doc):
    return omitted(doc.known) if doc.known else ""


def omitted(known):
    if len(known.scores) > ROWS:
        return render("patron_overflow", scores=", ".join(s.line() for s in known.scores[ROWS:]))
    return ""


def installed():
    def unavailable(path, error):
        if isinstance(error, patron_form.Failure):
            log.warning("%s during installation check of %s", error, path)
        else:
            log.warning("Cannot read official patron sheet %s (%s)", path, type(error).__name__)
        return InvalidState(Msg("patron_pdf_missing"))

    return _blank.get(log, lambda raw: patron_form.run("blank", raw), filename=BLANK, unavailable=unavailable)


def read(data):
    if problem := forms.precheck(len(data), MAX_BYTES, data):
        require(False, "pdf_" + problem)
    with slots.job("read", busy="patron_pdf_busy"):
        try:
            return patron_form.run("read", data)
        except patron_form.Failure as exc:
            log.warning("%s during patron upload", exc)
            reason = exc.reason
            if reason in patron_form.HELPER:
                reason = "damage" if reason in ("limit", "pypdf") else "complex"
            require(False, "pdf_" + reason, **({"field": exc.field} if reason == "value" else {}))


def fill(blank, fields):
    with slots.job("fill", busy="patron_pdf_busy"):
        try:
            return patron_form.run("fill", blank, fields)
        except patron_form.Failure as exc:
            log.warning("%s during patron export", exc)
            require(False, "pdf_write")
