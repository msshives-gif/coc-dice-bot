"""Common replies from journal writers, before any game-specific event descriptions."""
from engine.table.records import Made, Outcome
from engine.text.i18n import Msg
from engine.text.post_text import display_name


def refuse(key, /, **params):
    return Outcome("refused", Msg(key, **params))


def direct_message(result, place):
    """A reason or private detail takes precedence over the event history."""
    if isinstance(result, Outcome):
        if result.status == "refused":
            return (result.why,) if isinstance(result.why, Msg) else ()
        if place == "private" and isinstance(result.detail, Msg):
            return (result.detail,)


def sheet_done(character, *, rows=None, detail=None):
    return Outcome("done", made=Made(rows=rows or {}), redraw=(f"sheet:{character}",), detail=detail)


def typed_copy(character, rows, guided, notice):
    """Only the source keeps its guided answers."""
    return sheet_done(character, rows=rows, detail=Msg(notice) if guided else None)


def finish_refusal(finished, key):
    if finished:
        return refuse(key)


def sheet_deleted(name, key, **params):
    return Outcome("done", redraw=("list",), detail=Msg(key, name=display_name(name, markdown=True), **params))
