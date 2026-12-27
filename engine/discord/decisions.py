"""A stored decision (one question_records row) can be answered from any copy, even after restart.

Each Kind in engine/game.py::Commands.decisions declares its audience, drawing, validity check,
transactional answer, waiting label and legacy control mapping. The game owns the snapshot and
decides whether the terms still stand, have changed and need asking again, or have expired.

Several decisions can share a post with other controls. A choice may open a form. Both use
jd:<row>:<choice> so engine/discord/recovery.py can route them and older IDs to the live handler.
Cancel closes the decision permanently. Repeated presses report the outcome privately unless
the kind allows another choice after an undo.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from uuid import uuid4

import discord

from engine import launch
from engine.discord.registry import PerGame
from engine.config import GAME
from engine.launch import logger
from engine.discord import announcer, confirm, controls, delivery, post_views, replies
from engine.errors import CharacterError
from engine.game import resolve
from engine.storage import campaigns, questions
from engine.storage.connection import get_conn, using_connection
from engine.storage.one_tx import one_tx
from engine.table import actions, audience
from engine.table.records import Action, Offer, Outcome as Ran, Post, Request
from engine.text import limits
from engine.text.i18n import decode_msgs, encode_msgs, localize, render

log = logger(__name__)

PREFIX = "jd:"          # jd:<row>:<choice>, a button or the form it opens
TIMEOUT = 15 * 60       # a live view's life; after it, the same press is routed by its id
_ID = re.compile(r"jd:(\d{1,18}):([a-z][a-z0-9_]{0,19})")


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
    ended: Callable | None = None   # (ask, lang) -> why a closed one can no longer be answered, or None
    close_invalid: Callable | None = None  # async (it, path, ask, lang) -> public expiry reason or None


def _load_kinds() -> dict[str, Kind]:
    found: dict[str, Kind] = {}
    for name in GAME.commands.decisions:
        for kind in resolve(name)():
            if kind.name in found:
                raise ValueError(f"Duplicate decision kind {kind.name!r}")
            if kind.audience not in audience.AUDIENCES or any(
                    rule not in audience.AUDIENCES for rule in (kind.audiences or {}).values()):
                raise ValueError(f"Unknown audience {kind.audience!r} for decision {kind.name!r}")
            found[kind.name] = kind
    return found


_KINDS: dict[str, Kind] | None = None
_game_kinds = PerGame(_load_kinds)


def kinds() -> dict[str, Kind]:
    """Every kind the game moved onto the decision post, by stored name (`Commands.decisions`)."""
    global _KINDS
    if not launch._universal and _KINDS is None:
        _KINDS = _load_kinds()
    return _game_kinds.get(_KINDS)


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


def kind_for(ask):
    kind = kinds().get(ask.kind) if ask else None
    if kind and kind.accepts and not kind.accepts(ask):
        return None
    if kind and kind.audiences is not None:
        rule = kind.audiences.get(ask.audience)
        return replace(kind, audience=rule) if rule else None
    return kind


def read(path, key) -> Ask | None:
    with get_conn(path) as tx:
        return read_in(tx, key)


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


def custom_id(key: int, choice: str) -> str:
    return f"{PREFIX}{key}:{choice}"


def choice_button(choice, address, lang, may, press, row=None):
    """Render the same choice on an independent or a hosted decision."""
    from engine.discord.action_groups import offered  # action_groups uses the same form reader
    offer = Offer((), None, (), key=choice.key, label=limits.fit(choice.label, limits.BUTTON_LABEL),
                  may=may, style=choice.style, emoji=choice.emoji, row=row)
    button = offered(offer, lang, address, press)
    button.disabled = choice.disabled
    return button


def attach(view: discord.ui.View, path, ask: Ask, lang: str, *, viewer=None, row: int | None = None):
    """Add one decision's choices to a view: a post of its own, or a host post's view with its own controls. Each
    button is named ``<choice>_button`` on the view."""
    kind = kind_for(ask)
    disabled = ask.status != "open"
    if kind.revisited:
        with get_conn(path) as tx:
            disabled = not available(tx, kind, ask)
    for choice in kind.draw(ask, viewer, lang).choices:
        press = partial(_live, path=path, key=ask.key, choice=choice.key, view=view)
        button = choice_button(choice, custom_id(ask.key, choice.key), lang, kind.audience, press, row)
        button.disabled |= disabled
        if disabled and choice.settled_label:
            button.label = choice.settled_label
        view.add_item(button)
        setattr(view, f"{choice.key}_button", button)
    return view


class View(announcer.View):
    """A post of one decision or several (each on its own row)."""

    def __init__(self, path, asks, lang: str, *, viewer=None, grouped=False, timeout=TIMEOUT):
        super().__init__(timeout=timeout)
        for n, ask in enumerate(asks):
            attach(self, path, ask, lang, viewer=viewer, row=n if not grouped and len(asks) > 1 else None)

    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


async def send(it, path, keys, lang: str):
    """Draw stored decisions as a new private message to the presser: every one's text and choices. A private
    message is never linked (no one else can open it), so it is not recorded on the decision."""
    asks = [ask for ask in map(partial(read, path), keys) if ask is not None]
    text = "\n".join(kinds()[ask.kind].draw(ask, it.user.id, lang).text for ask in asks)
    return await replies.private(it, text, View(path, asks, lang, viewer=it.user.id))


async def _live(it, *, path, key, choice, view, custom):
    if not _button(it):
        return await replies.private(it, render("action_gone", replies.language(path, it)))
    return await press(it, path, key, choice, view=view)


def form_values(data) -> dict[str, str]:
    """What a submitted form carries, by field (a bare input, or one wrapped in a label)."""
    found = {}

    def walk(part):
        if not isinstance(part, dict):
            return
        if "custom_id" in part and isinstance(part.get("value"), str) and part.get("type") == 4:
            key = controls.bare(str(part["custom_id"]))
            found[key] = part["value"] if key not in found else None
        if isinstance(part.get("component"), dict):
            walk(part["component"])
        for child in part.get("components") or ():
            walk(child)
    for part in (data or {}).get("components") or ():
        walk(part)
    return found


def form(path, ask, choice, lang, host=None):
    """Open a stored form from another decision or a private list of offers."""
    drawn = kind_for(ask).draw(ask, None, lang)
    return _Form(path, ask, next(c for c in drawn.choices if c.key == choice and c.form), host)


_typed = form_values


class _Form(announcer.Modal):
    def __init__(self, path, ask: Ask, choice: Choice, host):
        self.host = host
        super().__init__(title=limits.fit(choice.form.title, limits.FORM_TITLE),
                         custom_id=custom_id(ask.key, choice.key), timeout=choice.form.timeout)
        self.path, self.key, self.choice = path, ask.key, choice.key
        self.inputs = {}
        for item in choice.form.fields:
            style = discord.TextStyle.paragraph if item.long else discord.TextStyle.short
            field = self.add_text(limits.fit(item.label, limits.FORM_LABEL), item.default or None,
                                  required=item.required, max_length=item.max_length, style=style,
                                  placeholder=item.placeholder, description=item.description)
            field.custom_id = item.key
            self.inputs[item.key] = field

    async def on_submit(self, interaction):
        if interaction.type is not discord.InteractionType.modal_submit:
            return await replies.private(interaction, render("action_gone", replies.language(self.path, interaction)))
        await press(interaction, self.path, self.key, self.choice, typed=form_values(interaction.data), view=self.host)


def _button(it):
    return (getattr(it, "type", None) is discord.InteractionType.component
            and (it.data or {}).get("component_type") == discord.ComponentType.button.value)


async def restore(it, custom: str):
    """A press, or a submitted form, of a decision no live view took: the same answer as live."""
    found = _ID.fullmatch(custom)
    path = it.client.db_path
    if not found:
        return await replies.private(it, render("action_gone", replies.language(path, it)))
    modal = it.type is discord.InteractionType.modal_submit
    if not modal and not _button(it):      # only a button presses a choice
        return await replies.private(it, render("action_gone", replies.language(path, it)))
    return await press(it, path, int(found[1]), found[2], typed=form_values(it.data) if modal else None)


def legacy():
    return tuple(dict.fromkeys((k.old.prefix, k.old.mine, k.old.key) for k in kinds().values() if k.old))


SHOW = object()


async def restore_old(it, custom: str, *, identify=None):
    """A game supplies the address reader and the exact legacy controls it recognizes."""
    path = it.client.db_path
    key = None
    if _button(it):
        for prefix, _, reader in legacy():
            if custom.startswith(prefix) and identify in (None, reader):
                key = reader(custom)
                break
    ask = read(path, key) if key else None
    kind = kind_for(ask)
    if kind and kind.old and kind.old.key(custom) == key and (not kind.present or ask.snapshot):
        choice = kind.old.choice(custom, getattr(it, "message", None), ask)
        if isinstance(choice, tuple):
            return await press(it, path, key, choice[0], typed=choice[1], legacy_id=custom)
        # A settled copy can have lost its controls. It can report its settlement, never act.
        if choice or ask.status != "open":
            return await press(it, path, key, choice, legacy_id=custom)
    return await replies.private(it, render("action_gone", replies.language(path, it)))


async def _closed(it, path, ask: Ask, choice, lang: str):
    """A late press never draws over the first answer."""
    kind = kind_for(ask)
    if kind and kind.summary:
        announcer.private_only()
        # A redrawn legacy message may have lost the pair that distinguished its two old IDs.
        # The original actor can still read the saved answer. No choice is inferred for an open question.
        if ask.status == "answered" and (choice is None or ask.answer == choice):
            with get_conn(path) as tx:
                text = kind.summary(tx, ask, lang)
            if text:
                return await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())
    text = kind.ended(ask, lang) if kind and kind.ended else None
    if kind and kind.present and ask.status == "answered" and not text:
        return await replies.refuse(it, "used", getattr(getattr(it, "client", None), "db_path", None))
    if ask.status == "stale" and ask.answer:
        if ask.answer.startswith("refused:"):
            return await replies.refuse(it, ask.answer[8:], audience=kind.audience, hidden=True)
        if ask.answer.startswith("reason:"):
            text = localize(decode_msgs(ask.answer[7:])[0], lang)
    return await confirm.deliver(it, text or confirm.settled(ask.status, ask.answer, lang), late=True)


def _terminal(kind, why):
    # Only a sole opener losing eligibility ends everyone's opportunity to answer.
    return kind.audience in (audience.ACTOR, audience.ACTOR_IF_GM) and why in (
        audience.LEFT, audience.NO_LONGER_GM)


def _retire_if_ended(path, it, kind, ask):
    if str(it.user.id) != ask.user or str(it.channel_id) != str(ask.channel):
        return
    with get_conn(path) as conn, one_tx(conn) as tx:
        current = read_in(tx, ask.key)
        if current and current.status == "open" and kind_for(current) == kind:
            why = audience.refusal(tx, kind.audience, _about(kind, current), it.user.id, channel=it.channel_id)
            if _terminal(kind, why):
                questions.finish(tx, current.key, "stale", str(it.user.id), "refused:" + why)


async def press(it, path, key, choice, *, typed=None, view=None, legacy_id=None):
    """Answer one choice of a stored decision: live, after a restart, or from an older id."""
    lang = replies.language(path, it)
    ask = read(path, key)
    kind = kind_for(ask)
    if ask is None:
        return await replies.private(it, render("action_gone", lang))
    if kind is None:                         # a kind this version does not answer: a newer version drew it
        return await replies.private(it, render("control_newer", lang))
    about = _about(kind, ask)
    if (kind.present or kind.public_post) and not ask.snapshot:
        return await replies.private(it, render("action_gone", lang))
    if kind.public_post:
        await replies.defer_private(it)
    if (kind.present or kind.public_post) and typed is None:
        from engine.discord.decision_posts import matches
        if not matches(it, ask, kind, choice, legacy_id or custom_id(key, choice)):
            return await replies.private(it, render("action_gone", lang))
    if legacy_id and kind.old and kind.old.language:
        lang = kind.old.language(it, ask, lang)
    open_now = ask.status == "open"
    if kind.revisited:
        with get_conn(path) as tx:
            # Archiving only closes open rows. Undo can leave an answered row actionable.
            campaign = campaigns.record(tx, ask.campaign) if ask.campaign else None
            ended = campaign and campaign[2] == "archived"
            open_now = not ended and available(tx, kind, ask)
        if ended and kind.ended and str(it.channel_id) == str(ask.channel):
            if reason := kind.ended(replace(ask, answer="campaign.end"), lang):
                return await replies.private(it, reason)
    if not open_now:
        # who it was asked of hears how it was settled, even after leaving the campaign it settled
        rule = audience.ACTOR if kind.audience == audience.ACTOR_IF_GM else kind.audience
        if not await replies.admit(it, rule, replace(about, in_play=False), path, channel=not kind.portable):
            return None
        if ask.status == "answered" and kind.replay and (not kind.read_label or kind.read_label(ask)):
            if not await replies.admit(it, kind.audience, about, path, channel=not kind.portable):
                return None
            try:
                with get_conn(path) as tx:
                    kind.validate(tx, ask, it.channel_id)
                return await kind.replay(it, path, ask, view)
            except CharacterError as exc:
                return await replies.reply_error(it, exc, path)
        return await _closed(it, path, ask, choice, lang)
    # Anyone at a verified public post can discover that its terms lapsed. Only the audience can answer.
    if kind.public_post and typed is None and kind.close_invalid:
        if reason := await kind.close_invalid(it, path, ask, lang):
            return await replies.private(it, reason)
    rule = kind.audience
    if kind.portable and rule == audience.ACTOR_OR_GM and str(it.user.id) != ask.user:
        rule = audience.GM  # a former GM on a private review is still its opener
    if not await replies.admit(it, rule, about, path, channel=not kind.portable):
        return None if kind.present else _retire_if_ended(path, it, kind, ask)
    chosen = next((c for c in kind.draw(ask, it.user.id, lang).choices if c.key == choice), None)
    if choice is SHOW:
        return await _settle(it, path, kind, ask, Choice(SHOW, ""), {}, lang, view)
    if chosen is None or chosen.disabled:
        return await replies.private(it, render("action_gone", lang))
    if chosen.key == "confirm" and chosen.style == "danger":
        if not controls.on_message(it, legacy_id or custom_id(key, choice)):
            return await replies.private(it, render("action_gone", lang))
    if chosen.form is not None and (typed is None or (not typed and chosen.form.missing)):
        if kind.validate:
            try:
                with get_conn(path) as conn, one_tx(conn) as tx:
                    kind.validate(tx, ask, it.channel_id)
                    if legacy_id and kind.old and kind.old.opening_form:
                        kind.old.opening_form(tx, ask, lang)
            except CharacterError as exc:
                return await replies.reply_error(it, exc, path)
        if typed is not None:
            return await replies.private(it, chosen.form.missing, View(path, [ask], lang))
        return await it.response.send_modal(_Form(path, ask, chosen, view))
    if typed is not None:
        fields = {f.key: f for f in chosen.form.fields} if chosen.form else {}
        if (not chosen.form or typed.keys() - fields.keys()
                or any(f.required and not (typed.get(k) or "").strip() for k, f in fields.items())
                or any(v is None or len(v) > (fields[k].max_length or 4000) for k, v in typed.items())):
            return await replies.private(it, render("action_gone", lang))
    try:
        return await _settle(it, path, kind, ask, chosen, typed or {}, lang, view, legacy=bool(legacy_id))
    except CharacterError as exc:
        await replies.reply_error(it, exc, path)


_SKIP = object()        # write(): nothing to write (settled meanwhile, or the presser may not answer it)


def _run(path, it, kind: Kind, ask: Ask, write, replacement):
    """The transaction an answer is written in: the shared runner when the kind names its action (so the game's
    event scope and receipt are kept), else one locked transaction. ``write(tx)`` returns None (written), _SKIP or a
    reason to persist (the decision closes as stale with it: it can no longer be answered)."""
    action = kind.action(ask) if kind.action else None
    if action is None:
        with get_conn(path) as conn, one_tx(conn) as tx:
            refused = write(tx)
            if refused is not None and refused is not _SKIP:
                if not questions.finish(tx, ask.key, "stale", str(it.user.id), refused):
                    raise RuntimeError("Expected one open decision")
                if refused == "replaced":
                    return questions.successor(tx, ask.key, json.dumps(replacement(tx), ensure_ascii=False))
        return
    data = dict(action, question=ask.key)
    request = Request(str(getattr(it, "id", None) or uuid4()), str(it.user.id), str(getattr(it, "channel_id", "")),
                      Action(ask.kind, data=data), campaign=ask.campaign)

    def runner(call):
        refused = write(call.tx, call)
        if refused is _SKIP:
            return Ran("refused", why="unavailable")       # undone, and no receipt
        return Ran("refused", why=refused, close_question=ask.key) if refused else Ran("done")
    return actions.run(path, request, runner, replacement=replacement).successor


async def _settle(it, path, kind: Kind, ask: Ask, chosen: Choice, typed, lang, view, *, legacy=False):
    presser = str(it.user.id)
    channel = getattr(it, "channel_id", None)
    said = {}

    def write(tx, action_call=None):
        current = read_in(tx, ask.key)
        if current is None or kind_for(current) != kind or not available(tx, kind, current):
            return _SKIP
        if kind.accepts and current != ask:
            return _SKIP
        if why := audience.refusal(tx, kind.audience, _about(kind, current), presser,
                                   channel=audience.ANYWHERE if kind.portable else channel):
            said["refused"] = why
            return "refused:" + why if not kind.present and _terminal(kind, why) else _SKIP
        if kind.expired and kind.expired(tx, current):
            said["gone"] = render("action_expired", lang)
            return "expired" if current.status == "open" else _SKIP
        if (kind.present or kind.public_post or kind.portable) and (
                not current.snapshot or chosen not in kind.draw(current, presser, lang).choices):
            said["refused"] = "gone"
            return _SKIP
        if chosen.withdraws:
            if questions.finish(tx, current.key, "withdrawn", presser, "cancel"):
                said["withdrawn"] = True
            return None
        tx.answering_id, tx.presser = current.key, presser     # the decision this transaction settles
        with using_connection(path, tx):
            if kind.validate:
                kind.validate(tx, current, channel)
            try:
                stands = kind.still(tx, current, presser)
            except CharacterError as exc:
                reason = exc.args[0] if exc.args else str(exc)
                said["gone"] = localize(reason, lang)
                return "reason:" + encode_msgs([reason])
            if isinstance(stands, Changed):
                said["again"] = current, stands.terms
                return "replaced"
            if chosen.key is SHOW:
                said["show"] = current
                return _SKIP
            done = kind.answer(Call(tx, current, chosen.key, presser, typed, lang, path, channel,
                                    getattr(it, "guild_id", None), getattr(it, "id", None), legacy, action_call))
            if not done.pending and not questions.finish(tx, current.key, "answered", presser, done.stored or chosen.key):
                raise RuntimeError("Expected one open decision")
            said["done"] = done
        return None

    def replacement(tx):
        current, terms = said["again"]
        return kind.again(current, terms, lang)

    if chosen.withdraws:
        with get_conn(path) as conn, one_tx(conn) as tx:
            reason = write(tx)
            if reason and reason is not _SKIP:
                questions.finish(tx, ask.key, "stale", presser, reason)
    else:
        successor = _run(path, it, kind, ask, write, replacement)
    if "show" in said:
        return await send(it, path, [ask.key], lang)
    if "refused" in said:
        return await replies.refuse(it, said["refused"], path, audience=kind.audience, hidden=True)
    if kind.complete and ("done" in said or "withdrawn" in said):
        return await kind.complete(it, path, ask, lang, said.get("done"), view)
    if "withdrawn" in said:
        return await _show(it, ask, view, render("action_cancelled", lang), cancelled=lang)
    if "gone" in said:
        if kind.complete:
            return await replies.private(it, said["gone"])
        if kind.present:
            from engine.discord.decision_posts import present
            return await present(it, path, ask, view, kind, None, lang, stale=said["gone"])
        return await _show(it, ask, view, said["gone"])
    if "again" in said:
        fresh = read(path, successor)
        drawn = kind.draw(fresh, it.user.id, lang)
        return await _show(it, ask, view, render("action_changed", lang) + "\n" + drawn.text,
                           View(path, [fresh], lang, viewer=it.user.id))
    if "done" not in said:
        # a second press, a competing copy, or the same press delivered again: what became of it
        return await _closed(it, path, read(path, ask.key) or ask, chosen.key, lang)
    done = said["done"]
    if kind.present:
        from engine.discord.decision_posts import present
        return await present(it, path, ask, view, kind, done, lang)
    try:
        await _show(it, ask, view, done.lines)
    except Exception:
        log.exception("Private answer failed for committed request %s", it.id)
        await confirm.deliver(it, done.lines, standalone=False)
    for post in done.follow_ups:
        if post.targets is None:
            await post_views.announce(it, path, post.campaign, post.text, lang)
        else:
            await post_views.publish(it, path, post.campaign, post.targets, post.text, lang, post.prior_links)
    return None


async def _show(it, ask, view, text, fresh=None, *, cancelled=None):
    kind = kinds()[ask.kind]
    old = kind.old

    def mine(code):
        return code.startswith(f"{PREFIX}{ask.key}:") or bool(old and old.key(code) == ask.key)

    standalone = ask.message is None and (view is None or isinstance(view, View))
    content = getattr(getattr(it, "message", None), "content", None)
    if standalone and content and view is None and not kind.portable:
        # On recovery there is no live view to distinguish a host with only this row.
        prompt = kind.draw(ask, it.user.id, replies.language(it.client.db_path, it)).text
        standalone = bool(prompt and (content == prompt or any(
            content == render("action_changed", lang) + "\n" + prompt for lang in ("en", "zh", "both"))))
    return await confirm.deliver(it, text, fresh, mine=mine, host=view, standalone=standalone,
                                 cancelled=cancelled, embed=None)


def waiting(tx, key, viewer, lang: str, *, campaign) -> str | None:
    """List an open decision only within its campaign and audience. Never fall back to its prompt."""
    ask = read_in(tx, key)
    if ask is None or ask.status != "open" or ask.campaign != campaign:
        return None
    kind = kind_for(ask)
    if kind is None or not audience.may(tx, kind.audience, _about(kind, ask), viewer):
        return None
    try:
        return kind.waiting_label(ask, viewer, lang)
    except KeyError:
        log.warning("Missing waiting label for a decision")
        return render("waiting_unknown", lang)
