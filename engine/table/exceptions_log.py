"""Durable, private sheet exceptions. A GM acknowledges only the entry actually shown."""
import json
from typing import NamedTuple

from engine import launch
from engine.table import audience
from engine.table.console_text import Waiting
from engine.table.journal import Line
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render


class Flag(NamedTuple):
    text: str
    field: str
    value: str | int


def warning(call, notes=(), loss="", *, reason="exception", stamp="", changes=()):
    notes = tuple(dict.fromkeys(notes))
    if not notes and not loss:
        return
    texts = launch.current().texts.exceptions
    flags = [n if isinstance(n, Flag) else Flag(n, "", "") for n in notes]
    lines = [render(texts.line, detail=n.text) for n in flags]
    if not call.confirmed:
        text = "\n".join(filter(None, (loss, *lines, render(texts.notice) if notes else "")))
        return Outcome("needs", need=Need((reason,), text, {"terms": text, "version": stamp}))
    record_flags(call, flags, changes=changes)


def record_flags(call, flags, *, changes=()):
    """Record only confirmed terms, including a previously confirmed conditional consequence."""
    if flags:
        texts = launch.current().texts.exceptions
        call.journal.event("outside", call.character, lines=tuple(
            Line("flag", flag.value, render(texts.line, detail=flag.text), flag.field) for flag in flags) + changes)


def pending(tx, character):
    """Use only live field values. Never replay an older identical flag after a correction or review."""
    game = launch.current()
    active = game.resolve_target("texts.exceptions.active", game.texts.exceptions.active)
    seen = set()
    for request, raw, created, reviewed in tx.execute("""
            SELECT request, lines, created_at, request IN (
                SELECT json_extract(lines,'$[0].old') FROM events
                WHERE character_id=? AND kind='outside_seen')
            FROM events WHERE character_id=? AND kind='outside' ORDER BY event_id DESC
            """, (character, character)):
        lines = []
        for v in json.loads(raw):
            if v["key"] != "flag":
                continue
            line = Line(**v)
            if line in seen:
                continue
            seen.add(line)
            if not reviewed and (not line.asked or active(tx, character, line.asked, line.old)):
                lines.append(line)
        if lines:
            yield request, lines, created


def latest(tx, character):
    for request, lines, created in pending(tx, character):
        return request, " · ".join(line.new for line in lines), created


def inherit(tx, journal, source, target):
    """A new sheet gets its own review request for retained values, never source events or IDs."""
    game = launch.current()
    active = game.resolve_target("texts.exceptions.active", game.texts.exceptions.active)
    kept = tuple(line for _, lines, _ in pending(tx, source) for line in lines
                 if line.asked and active(tx, target, line.asked, line.old))
    if kept:
        journal.event("outside", target, lines=kept)


def clear(call):
    n = call.character
    if not audience.sheet_access(call.tx, call.actor, n, call.campaign, gm_page=True):
        return Outcome("refused", "unavailable")
    note = latest(call.tx, n)
    if not note or note[0] != call.action.data["entry"]:
        return Outcome("refused", "out_of_date")
    call.journal.event("outside_seen", n, lines=(Line("seen", note[0], None),))
    return Outcome("done", detail=Msg(launch.current().texts.exceptions.cleared))


def waiting(tx, campaign, viewer):
    if not audience.is_gm(tx, campaign, viewer):
        return
    for n, in tx.execute("SELECT character_id FROM campaign_cast WHERE campaign_id=? "
                         "AND status='active' ORDER BY character_id", (campaign,)):
        if audience.sheet_access(tx, viewer, n, campaign, gm_page=True) and (note := latest(tx, n)):
            yield Waiting("outside", detail=f"#{n} · {note[1]}", asked_at=note[2], key=f"outside:{n}:{note[0]}")
