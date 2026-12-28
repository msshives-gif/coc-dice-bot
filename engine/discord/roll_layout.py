"""These functions arrange roll controls, invitations and explanatory text for public and private viewers."""
from __future__ import annotations

from engine.text import limits
from engine.table import audience, results
from engine.table.records import Viewer
from engine.text.i18n import localize


def _rows(items, *, arrows):
    """Answers on rows of their own, apart from the roller's controls, when both fit on one message; else as
    Discord lays them out."""
    groups = [[i for i in items if getattr(i, "group", "own") == g] for g in ("answer", "own")]
    if any(item.row is not None for item in items):
        if (all(item.row is not None for item in items)
                and all(sum(item.row == row for item in items) <= limits.ROW_WIDTH for row in range(limits.ROWS))):
            return None
        # Mixed or overfull declarations can crowd out a later button. Use automatic rows.
        for item in items:
            item.row = None
    if not all(groups):
        return None
    need = sum(-(-len(g) // limits.ROW_WIDTH) for g in groups) + bool(arrows)
    if need > limits.ROWS:
        return None
    row = 0
    for group in groups:
        for n, item in enumerate(group):
            item.row = row + n // limits.ROW_WIDTH
        row += -(-len(group) // limits.ROW_WIDTH)
    return row  # the next free row, for the page arrows


def _private_text(notice, content):
    """A private copy's text: its one-line notice whole, then the game's line and any warning, in one message."""
    rest = limits.fit(content, limits.MESSAGE - len(notice) - 1) if content and notice else content
    return "\n".join(filter(None, (notice, rest)))


def _viewer(tx, record):
    owned = tx.execute("SELECT character_id FROM characters WHERE character_id=? AND owner=?",
                       (record.character, record.roller)).fetchone()
    return Viewer(record.roller, owned[0] if owned else None)


def invitation(match, viewer, own, public, tx):
    """The public card includes the respondent's controls even when posted by the starter."""
    if not match:
        return False
    named = match.may != audience.OTHERS
    answerer = named and not public and viewer.user in results.answerer(tx, match)[1]
    return ((match.state == "open" and (public or not own or answerer))
            or (match.state == "expired" and (public or results.may_settle(tx, match, viewer.user))))


def _windows(buttons, notes, room, lang):
    """Pack a linked explanation and its button together. Repeat common controls when they fit."""
    linked = {b.link: b for b in buttons if getattr(b, "link", None)}
    common = tuple(b for b in buttons if not getattr(b, "link", None))
    pairs = []
    for note in notes:
        item = linked.get(note[:2]) if isinstance(note, tuple) else None
        text = localize(note[2] if isinstance(note, tuple) else note, lang)
        if item and item.disabled:
            text += " · " + item.reason
        pairs.append((text, item))
    size = limits.CONTROLS
    if len(buttons) <= size and sum(len(line) + 1 for line, _ in pairs) <= room:
        return [(buttons, [line for line, _ in pairs])]
    size -= 2
    pages = []
    if len(common) >= size and pairs or len(common) > size:
        pages.extend((group, ()) for group in limits.pages(common, size))
        common = ()
        if not pairs:
            return pages
    for group in limits.pages(pairs, max(1, size - len(common)), measure=lambda p: len(p[0]) + 1, limit=room):
        items = common + tuple(item for _, item in group if item is not None)
        pages.append((items, [line for line, _ in group]))
    return pages
