"""Shared text for table and console messages."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Waiting:
    """One viewer's visible reminder. Only public_post may become a link. A label can itself give instructions."""
    kind: str
    label: str = ""
    params: dict = field(default_factory=dict)
    decision: int | None = None
    asked_at: str | int | datetime | None = None
    name: str | None = None
    subject: str = ""
    player_roll: bool = False
    guild: str | None = None
    channel: str | None = None
    public_post: str | None = None
    number: str | None = None
    reopen: str = ""
    instruction: str = ""
    detail: str = ""  # full, already localized instructions for a standalone list
    actions: tuple[tuple[str, str], ...] = ()  # labels and restartable control IDs
    link_label: str = "↗"
    key: str = ""
    source_event: int | None = None
    # Presentation only. Neither alternative menu wording nor passenger names are dismissal terms.
    menu_text: str = ""
    menu_people: tuple[str, ...] = ()
    joint: str = ""  # Alternative answers on one post, grouped only after viewer admission.


def entry_key(item: Waiting) -> str:
    """One occurrence, shared by every screen that lists it."""
    return item.key or (f"q{item.decision}" if item.decision is not None else "")


def mention(user_id: object) -> str:
    return "Host" if user_id == "host" else f"<@{user_id}>"
