"""Sheet changes carry their confirmation terms and restart destinations with them."""
from __future__ import annotations

from engine import launch
from engine.storage import builds
from engine.discord import registry, replies
from engine.discord.confirm import Ask
from engine.table import contracts
from engine.table.records import Expect


def _finish_terms(context):
    state = contracts.creation_state(context.tx, context.request.action.character)
    return (Expect(), state.need) if state.need else None


def _ask(it, terms, *, danger=False, asked=None, attach_report=False):
    """A sheet screen's question. Asked from a private page or section, it replaces that screen, and Cancel puts it
    back. Asked again after a restart, it keeps where it was first shown."""
    if attach_report or (asked and asked.terms.get("attach_report")):
        terms["attach_report"] = True
    if asked is not None:
        in_place = asked.in_place
    else:
        in_place = any(terms.get(k) is not None for k in ("page", "screen", "listing")) and (replies.on_private_screen(it) or bool(builds.current.get()))
    data = (terms.get("change") or {}).get("data")
    section = data.get("section") if isinstance(data, dict) else None
    name = "section_remove" if terms.get("token") and (terms.get("change") or {}).get("kind") == "remove" else "sheet"
    return Ask(name, terms, danger=danger, in_place=in_place, what=f"{terms['do']}:{section or ''}",
               attach_overflow="campaign" in terms or terms["do"] in ("delete", "archive"))


def register_change(bot, kind):
    """Register a command's input-free sheet change for restart recovery."""
    changes = registry.sheet_changes(bot) if launch._universal else None
    if kind in ("edit", "start", "copy", "delete", "finish", "start_test", "answer", "answer_p"):
        raise ValueError("Reserved sheet action")
    (bot.sheet_changes if changes is None else changes).add(kind)
