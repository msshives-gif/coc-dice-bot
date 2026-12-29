"""Decision types describe the stored question, its available choices and the answer a game writes."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from engine.config import GAME
from engine.discord import confirm
from engine.table import audience
from engine.table.records import Post

TIMEOUT = 15 * 60       # a live view's life; after it, the same press is routed by its id


@dataclass(frozen=True)
class Field:
    """One field of a form a choice opens: its answer is `typed[key]`."""
    key: str
    label: str
    required: bool = True
    long: bool = False
    max_length: int | None = None
    default: str = ""
    placeholder: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Form:
    title: str
    fields: tuple[Field, ...]
    timeout: int | None = TIMEOUT
    missing: str | None = None  # submission lost its fields; offer this form again


@dataclass(frozen=True)
class Choice:
    """One answer to a decision, drawn as a button. Its key is stored for good (the id carries it)."""
    key: str
    label: str
    style: str = "secondary"        # a discord.ButtonStyle member name
    emoji: str | None = None
    disabled: bool = False          # the decision has it, but not now: shown greyed, and refused if pressed
    form: Form | None = None        # pressing it opens this form; the answer carries what was typed
    withdraws: bool = False         # a Cancel: closes the decision for good and writes nothing else
    settled_label: str | None = None


def confirmation(yes: str, no: str, *, danger: bool = False, emoji: str | None = None) -> tuple[Choice, Choice]:
    """A decision that is a confirmation: Confirm (red for a destructive action) and Cancel, as the shared
    confirmation draws them (engine/discord/confirm.py::buttons)."""
    return tuple(Choice(item.key, item.label, item.style.name, item.emoji, withdraws=item.withdraws)
                 for item in confirm.pair(yes, no, danger=danger, emoji=emoji))


@dataclass(frozen=True)
class Drawn:
    """A decision as a viewer sees it: the text (the question) and its choices."""
    text: str
    choices: tuple[Choice, ...]


@dataclass(frozen=True)
class Ask:
    """A stored decision as the engine reads it. ``snapshot`` is the game's, as it stored it."""
    key: int
    kind: str
    snapshot: dict | None   # None if unreadable. Never evidence that the terms stand.
    status: str
    answer: str | None
    user: str | None
    campaign: int | None
    channel: str | None
    message: str | None
    audience: str = ""
    character: int | None = None
    name: str | None = None
    event: int | None = None
    subject: int | None = None
    test: int | None = None
    answered_by: str | None = None


@dataclass(frozen=True)
class Outcome:
    """What an answer did: the lines the presser sees in place of the decision, the posts that follow it, and the
    word stored as the row's answer (the choice's key when None)."""
    lines: str
    follow_ups: tuple[Post, ...] = ()
    stored: str | None = None
    result: object = None           # data for the game's public presentation after commit
    pending: bool = False           # a second decision must settle this one with its own write
    language: str | None = None
    related: tuple[int, ...] = ()   # earlier posts settled by this answer
    after_commit: Callable | None = None  # (interaction) queue cleanup using addresses captured under the lock


@dataclass(frozen=True)
class Changed:
    terms: object


@dataclass(frozen=True)
class Legacy:
    prefix: str
    mine: Callable      # (bot, bare id) -> whether a moved kind owns this control
    key: Callable       # bare id -> question id or None
    choice: Callable    # (bare id, message, ask) -> choice key, (key, fields) or None
    language: Callable | None = None
    opening_form: Callable | None = None
    identify: Callable | None = None  # as choice, for redraws including disabled controls


@dataclass(frozen=True)
class Call:
    """One answer being written, under the lock: the transaction, the decision as stored, the choice pressed (its
    key), who pressed it and where, what a form carried, and the presser's language."""
    tx: object
    ask: Ask
    choice: str
    presser: str
    typed: dict
    lang: str
    path: object
    channel: object
    guild: object = None
    request: object = None
    legacy: bool = False
    action_call: object = None  # the journal call, for an answer with an action


@dataclass(frozen=True)
class Kind:
    name: str               # the stored kind (docs/code/stored-names.md)
    audience: str           # who may answer: a name of engine/table/audience.py
    draw: Callable          # (ask, viewer, lang) -> Drawn
    # (tx, ask, presser) -> None when it stands, Changed when it is to be asked again; raises CharacterError (its
    # reason, said in place) when it can no longer be answered. Read only: it writes nothing.
    still: Callable
    answer: Callable        # (Call) -> Outcome, under the lock; may raise CharacterError
    waiting_label: Callable  # (ask, viewer, lang) -> safe label, or None to omit it
    again: Callable | None = None   # (ask, current terms, lang) -> replacement snapshot
    old: Legacy | None = None
    action: Callable | None = None  # (ask) -> dict: the runner's action data; None answers outside the runner
    about: Callable | None = None   # (ask) -> audience.About; by default its channel, campaign and asker
    accepts: Callable | None = None  # (ask) -> bool for a stored kind shared with other screens
    complete: Callable | None = None  # async (it, path, ask, lang, outcome or None for Cancel, host)
    revisited: Callable | None = None  # (tx, ask) an undo made a follow-up available again
    expired: Callable | None = None  # (tx, ask) -> bool, also checked on Cancel
    summary: Callable | None = None  # (tx, ask, lang) -> private text for a repeated answer
    audiences: dict[str, str] | None = None  # when the stored audience varies by question
    present: Callable | None = None   # (interaction, path, ask, outcome, lang) after the write
    validate: Callable | None = None  # (tx, ask, channel) before a form, write or public delivery
    replay: Callable | None = None  # (it, path, ask, host) privately show a saved result
    read_label: Callable | None = None  # (ask) caption for a saved result, or None
    address: Callable | None = None  # (ask, choice, message) an additional public copy
    portable: bool = False  # standalone private decision that can be reopened in another place
    public_post: bool = False  # standalone buttons, acknowledged before the lock, complete edits the post
    check_archive: bool = False  # departure can settle a question before archival closes the rest
    ended: Callable | None = None   # (ask, lang) -> why a closed one can no longer be answered, or None
    close_invalid: Callable | None = None  # async (it, path, ask, lang) -> public expiry reason or None
    press: Callable | None = None  # choices with different audiences use a locked dispatch


def read_in(tx, key) -> Ask | None:
    row = tx.execute("SELECT question_id, kind, snapshot, status, answer, user_id, campaign_id, channel_id, message_id, "
                     "audience, character_id, CASE WHEN status='open' OR ? THEN (SELECT name FROM characters c "
                     "WHERE c.character_id=q.character_id AND c.owner=q.user_id) END, event_id, object_id, test_id, answered_by "
                     "FROM question_records q WHERE question_id=?", (not GAME.commands.cast_actions, key)).fetchone()
    if row is None:
        return None
    try:
        snapshot = json.loads(row[2])
    except (TypeError, ValueError):
        snapshot = None
    return Ask(row[0], row[1], snapshot if isinstance(snapshot, dict) else None, row[3], row[4], row[5], row[6],
               row[7], row[8], row[9], row[10], row[11], row[12], row[13], row[14], row[15])


def available(tx, kind, ask):
    """An undo can free another choice without changing the original settlement."""
    if kind.revisited and ask.status in ("open", "answered"):
        return kind.revisited(tx, ask)
    return ask.status == "open"


def _about(kind: Kind, ask: Ask) -> audience.About:
    if kind.about is not None:
        return kind.about(ask)
    return audience.About(channel=ask.channel, campaign=ask.campaign, actor=ask.user, in_play=ask.campaign is not None,
                          private=True)
