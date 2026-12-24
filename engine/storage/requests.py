"""Interaction context shared by sheet writers, the recorder and delivery."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable
from uuid import uuid4

from engine.launch import current as game


@dataclass
class Request:
    actor: str
    channel: str | None
    locale: object
    key: str
    path: str | None = None
    quiet: bool = False
    private_only: bool = False
    reason: str | None = None
    roll_id: int | None = None
    option_question: int | None = None
    option_check: Callable | None = None
    option_parent: int | None = None
    # None uses normal delivery. An empty tuple means the action began without a link.
    guarded_link: tuple | None = None

    @property
    def sheet_delivery(self):
        if self.quiet:
            return "quiet"
        # A guarded change must be safe even if the process stops at commit.
        return "private" if self.guarded_link is not None else "pending"


current = ContextVar("sheet_request", default=None)
_copy = ContextVar("copying_sheet", default=False)


@contextmanager
def request(actor, channel, locale, interaction_id=None, path=None):
    req = Request(str(actor), str(channel) if channel is not None else None, locale,
                  str(interaction_id or uuid4()), path)
    token = current.set(req)
    try:
        yield req
    finally:
        current.reset(token)


def typed(reason, quiet=False):
    """Carry a typed adjustment through any subsequent marks in this interaction."""
    req = current.get()
    if req:
        req.quiet |= quiet
        req.reason = reason


def prune(conn):
    """Keep undelivered changes regardless of age."""
    if not game().facilities.outbox:
        return
    conn.execute("DELETE FROM sheet_outbox WHERE delivery <> 'pending' "
                 "AND created_at < strftime('%s','now','-30 days')")


@contextmanager
def copying():
    token = _copy.set(True)
    try:
        yield
    finally:
        _copy.reset(token)
