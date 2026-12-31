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
        in_place = any(terms.get(k) is not None for k in ("page", "screen", "listing", "editor_page")) and (replies.on_private_screen(it) or bool(builds.current.get()))
    change = terms.get("change") or {}
    data = change.get("data")
    step = change.get("kind") == "step"
    if step:
        in_place = True
        terms["page"] = 0
        danger = danger or data.get("control") in launch.current().step_discards
    section = data.get("section") if isinstance(data, dict) else None
    name = "section_remove" if terms.get("token") and change.get("kind") == "remove" else "sheet"
    return Ask(name, terms, danger=danger, in_place=in_place, what=f"{terms['do']}:{section or ''}",
               attach_overflow=step or "campaign" in terms or terms["do"] in ("delete", "archive"))


def register_change(bot, kind):
    """Register a command's input-free sheet change for restart recovery."""
    changes = registry.sheet_changes(bot) if launch._universal else None
    if kind in ("edit", "start", "copy", "delete", "finish", "start_test", "answer", "answer_p"):
        raise ValueError("Reserved sheet action")
    (bot.sheet_changes if changes is None else changes).add(kind)
