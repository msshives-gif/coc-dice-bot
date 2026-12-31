"""Read a personal investigator without changing the player's stored selection."""
from contextlib import contextmanager
from contextvars import ContextVar

from cocbot.characters.models import STATUS_DRAFT
from cocbot.characters.service import InvestigatorService
from engine.errors import InvalidState
from engine.text.i18n import Msg


class SeveralDrafts(Exception):
    """Only command entry points may ask. A background read never chooses arbitrarily."""


_choice = ContextVar("chosen_draft", default=None)


@contextmanager
def chosen(actor, iid, *, resume=False):
    """Carry an explicit draft through this invocation only, including nested transaction reads."""
    token = _choice.set((str(actor), int(iid), resume) if iid else None)
    try:
        yield
    finally:
        _choice.reset(token)


def drafts(conn, actor):
    return [inv for inv in InvestigatorService(conn).list(actor) if inv.status == STATUS_DRAFT]


def personal(conn, actor, guild, *, ambiguity="refuse", bound=None):
    """After campaign resolution. A bound prompt may resume its draft but never override a selection."""
    svc = InvestigatorService(conn)
    pick = _choice.get()
    if pick and pick[0] == str(actor) and pick[2]:
        bound = pick[1]
    elif pick and pick[0] == str(actor):
        inv = svc.get(actor, pick[1], include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("draft_expired"))
        return inv
    active = svc.active(actor, guild)
    if active:
        return active
    options = drafts(conn, actor)
    if bound is not None:
        for inv in options:
            if inv.id == bound:
                return inv
        raise InvalidState(Msg("pulp_changed"))
    if len(options) < 2:
        return options[0] if options else None
    if ambiguity == "ask":
        raise SeveralDrafts(options)
    if ambiguity == "suggest":
        return None
    raise InvalidState(Msg("draft_expired"))
