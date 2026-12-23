"""What one press has actually shown the person, apart from Discord's acknowledgement.

`watch` puts a recorder in front of the interaction's response, its followup webhook and its
original-response edit. A successful send, edit or form marks the press as shown; a defer only
acknowledges it; a send Discord refused is kept as the reason. Code that shows the result another
way (a public post through the channel) calls `shown`. A menu that only remembers a choice calls
`selection_only` after its defer. `engine/discord/replies.py::settle` reads the record once the
press is over and sends the one private note when nothing was shown.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from weakref import WeakKeyDictionary

import discord

_SHOWS = {"send_message", "edit_message", "send_modal"}
_FIRST_ANSWERS = {discord.InteractionResponseType.channel_message, discord.InteractionResponseType.message_update,
                  discord.InteractionResponseType.modal}


@dataclass
class Record:
    shown: bool = False          # the person saw a result of this press
    selection: bool = False      # a deliberate defer that only remembers a choice on the screen
    control: bool = False        # a button, menu or form (a slash command is not settled here)
    noted: bool = False          # the one delivery note was sent (or tried)
    watched: bool = False        # the recorder is installed, so the record alone says what was shown
    refused: list = field(default_factory=list)   # sends and edits Discord refused, in order


_DETACHED = WeakKeyDictionary()   # stand-ins whose extras cannot be attached


def record(it) -> Record:
    extras = getattr(it, "extras", None)
    if not isinstance(extras, dict):
        try:
            it.extras = extras = {}
        except (AttributeError, TypeError):
            try:
                return _DETACHED.setdefault(it, Record())
            except TypeError:
                return Record()   # neither attributes nor weak references: nothing can be kept
    found = extras.get("delivery")
    if not isinstance(found, Record):
        found = extras["delivery"] = Record()
    return found


def shown(it) -> None:
    record(it).shown = True


def selection_only(it) -> None:
    record(it).selection = True


def refused(it, error) -> None:
    record(it).refused.append(error)


def not_an_answer(it) -> None:
    """The last success showed nothing the person asked for (taking dead buttons off a post)."""
    record(it).shown = False


def seen(it) -> bool:
    """The record; without a recorder, a first answer discord.py typed counts too."""
    rec = record(it)
    if rec.watched:
        return rec.shown
    return rec.shown or getattr(getattr(it, "response", None), "type", None) in _FIRST_ANSWERS


class _Recorded:
    """Forward everything to the original object; record the outcome of the calls that can show something."""

    def __init__(self, it, inner, shows):
        object.__setattr__(self, "_it", it)
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_shows", shows)

    def __getattr__(self, name):
        value = getattr(self._inner, name)
        if name not in self._shows or not callable(value):
            return value
        return _Call(self._it, value)

    def __setattr__(self, name, value):
        setattr(self._inner, name, value)


class _Call:
    """One recorded method. Other attributes (a test double's call count) read through to the method."""

    def __init__(self, it, method):
        self._it, self._method = it, method

    async def __call__(self, *args, **kwargs):
        try:
            result = await self._method(*args, **kwargs)
        except discord.HTTPException as error:
            refused(self._it, error)
            raise
        shown(self._it)
        return result

    def __getattr__(self, name):
        return getattr(self._method, name)


async def _edit_original(self, **kwargs):
    try:
        result = await _ORIGINAL_EDIT(self, **kwargs)
    except discord.HTTPException as error:
        refused(self, error)
        raise
    shown(self)
    return result


_ORIGINAL_EDIT = discord.Interaction.edit_original_response
if not getattr(_ORIGINAL_EDIT, "records_delivery", False):
    _edit_original.records_delivery = True
    discord.Interaction.edit_original_response = _edit_original


def watch(it, *, control=False):
    """Install the recorder once per interaction. discord.py 2.7 caches the response and the followup in
    `_cs_response` and `_cs_followup`; test and offline interactions carry them as plain attributes."""
    rec = record(it)
    rec.control = rec.control or control
    if rec.watched:
        return rec
    real = isinstance(it, discord.Interaction)
    try:
        response = _Recorded(it, it.response, _SHOWS)
        followup = _Recorded(it, it.followup, {"send", "edit_message"})
        if real:
            it._cs_response = response
            it._cs_followup = followup
        else:
            it.response, it.followup = response, followup
            edit = getattr(it, "edit_original_response", None)
            if edit is not None and not isinstance(edit, _Call):
                it.edit_original_response = _Call(it, edit)
        rec.watched = True
    except (AttributeError, TypeError):
        pass  # an interaction stand-in without these parts: nothing to record
    return rec
