"""Add screen navigation to the custom IDs of controls and forms."""
from __future__ import annotations

import discord

from engine.storage.generation import BARE_LIMIT


PREFIX_LIMIT = 84  # leaves enough of the random suffix to keep IDs on one message distinct


def fits(screen, channel, character_id, detail):
    """Whether tag keeps this detail rather than dropping it."""
    return len(f"screen:{screen}:{channel or 0}:{character_id or 0}:{detail}:") <= PREFIX_LIMIT


def marked(custom, marker):
    """An optional route hint in the random suffix. Normal IDs use all available space, up to 32 digits."""
    head, _, tail = custom.rpartition(":")
    return tail.startswith(marker) and len(tail) == min(32, BARE_LIMIT - len(head) - 1) - 1


def _tagged(prefix, tail, marker):
    if marker:
        # Older readers ignore this hex suffix. Reserve the one-short length for a marked route.
        tail = (marker + tail)[:min(32, BARE_LIMIT - len(prefix)) - 1]
    return (prefix + tail)[:BARE_LIMIT]


def tag(view, screen, character_id=0, detail="", *, ctx=None, marker=""):
    """Keep the random component suffix and leave stored decisions alone."""
    ctx = ctx or getattr(view, "ctx", None)
    channel = getattr(ctx, "channel_id", None) or 0
    prefix = f"screen:{screen}:{channel}:{character_id or 0}:{detail}:"
    if len(prefix) > PREFIX_LIMIT:
        prefix = f"screen:{screen}:{channel}:{character_id or 0}::"
    view.recovery_prefix = prefix
    for item in ([view] if isinstance(view, discord.ui.Modal) else view.children):
        if item.custom_id and ":" not in item.custom_id:
            item.custom_id = _tagged(prefix, item.custom_id, marker)
    return view


def tag_item(item, screen, character_id=0, detail="", *, ctx=None, marker=""):
    """One control with an ID of its own, for a control that opens another screen than the one it is on (a tab
    names the page it opens). ``tag`` leaves it as it is afterwards."""
    channel = getattr(ctx, "channel_id", None) or 0
    if not fits(screen, channel, character_id, detail):
        raise ValueError("A control's screen does not fit its ID")
    item.custom_id = _tagged(f"screen:{screen}:{channel}:{character_id or 0}:{detail}:", item.custom_id, marker)
    return item


def tag_form(form, parent, *, marker=""):
    if (recipient := getattr(parent, "private_recipient", None)) is not None:
        form.private_recipient = recipient
    if guard := getattr(parent, "private_control", None):
        form.private_control = guard  # capture the edition that opened the form
    prefix = getattr(parent, "recovery_prefix", None)
    if prefix:
        form.custom_id = _tagged(prefix, form.custom_id.split(":")[-1], marker)


class StoredQuestion:
    """All copies address the same stored row, while each control keeps its random suffix."""

    question_db: str
    question_id: int

    def tag(self):
        for item in ([self] if isinstance(self, discord.ui.Modal) else self.children):
            item.question = self
            if getattr(item, "custom_id", None):
                item.custom_id = f"question:{self.question_id}:{item.custom_id.split(':')[-1]}"
        return self
