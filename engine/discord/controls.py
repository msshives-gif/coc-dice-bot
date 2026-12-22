"""Wire IDs for the one database served by this process."""
from __future__ import annotations

from engine.storage.generation import BARE_LIMIT, MARKER, STAMP_WIDTH, Generation

# Installed before the gateway opens, also available to timeout edits without an interaction.
active: Generation | None = None


def bare(custom: str) -> str:
    """For already admitted controls and local references to a view after publication."""
    return custom[STAMP_WIDTH:] if custom.startswith(MARKER) else custom


def stamped(custom: str) -> str:
    if active is None:
        raise RuntimeError("Control generation has not been loaded")
    if custom.startswith(MARKER) and not custom.startswith(active.stamp):
        raise ValueError("Cannot republish a control from another generation")
    value = bare(custom)
    if not value or value.startswith(MARKER) or len(value) > BARE_LIMIT:
        raise ValueError("Invalid or oversized control ID")
    return active.stamp + value


def prepare(view, *, form=False):
    """Change the actual dispatch keys before discord.py serializes and registers them."""
    if form:
        view.custom_id = stamped(view.custom_id)
    for item in view.walk_children():
        custom = getattr(item, "custom_id", None)
        if custom is not None:
            item.custom_id = stamped(custom)
