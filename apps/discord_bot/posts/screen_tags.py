"""Add screen navigation to the custom IDs of controls and forms."""
from __future__ import annotations

import discord


def tag(view, screen, iid=0, detail="", *, ctx=None):
    """Keep the random component suffix and leave stored decisions alone."""
    ctx = ctx or getattr(view, "ctx", None)
    channel = getattr(ctx, "channel_id", None) or 0
    prefix = f"screen:{screen}:{channel}:{iid or 0}:{detail}:"
    if len(prefix) > 84:
        prefix = f"screen:{screen}:{channel}:{iid or 0}::"
    view.recovery_prefix = prefix
    for item in ([view] if isinstance(view, discord.ui.Modal) else view.children):
        if item.custom_id and ":" not in item.custom_id:
            item.custom_id = (prefix + item.custom_id)[:100]
    return view


def tag_form(form, parent):
    prefix = getattr(parent, "recovery_prefix", None)
    if prefix:
        form.custom_id = (prefix + form.custom_id.split(":")[-1])[:100]


def tag_step(view, iid, step, state):
    # Carry navigation only. Never put free text, form fields or an answer in a custom id.
    detail = ""
    if step == "choices" and state.get("group") is not None:
        detail = f"{state['group']}.{state.get('category') or ''}"
    elif step == "occupation":
        detail = state.get("card") or ""
    elif step == "archetype":
        detail = state.get("preview") or ""
    elif step == "allocation":
        detail = state.get("screen") or ""
    return tag(view, step, iid, detail)
