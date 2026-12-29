"""Shared text for table and console messages."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Waiting:
    """One viewer's visible reminder. Only public_post may become a link. A label can itself give instructions."""
    kind: str
    label: str
    params: dict = field(default_factory=dict)
    decision: int | None = None
    asked_at: datetime | None = None
    name: str | None = None
    subject: str = ""
    player_roll: bool = False
    guild: str | None = None
    channel: str | None = None
    public_post: str | None = None
    number: str | None = None
    reopen: str = ""
    instruction: str = ""


def mention(user_id: object) -> str:
    return "Host" if user_id == "host" else f"<@{user_id}>"
