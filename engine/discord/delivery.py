"""What one press has actually shown the person, apart from Discord's acknowledgement.

`watch` puts a recorder in front of the interaction's response, its followup webhook and its
original-response edit. A successful send, edit or form marks the press as shown; a defer only
acknowledges it; a send Discord refused is kept as the reason. Code that shows the result another
way (a public post through the channel) calls `shown`. A menu that only remembers a choice calls
`selection_only` after its defer. `engine/discord/replies.py::settle` reads the record once the
press is over and sends the one private note when nothing was shown.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field
from enum import Enum, auto
from weakref import WeakKeyDictionary, WeakValueDictionary

import discord

from engine.storage import builds, requests
from engine.text import box_text
from engine.text.i18n import both, localize, render

_SHOWS = {"send_message", "edit_message", "send_modal"}
_FIRST_ANSWERS = {discord.InteractionResponseType.channel_message, discord.InteractionResponseType.message_update,
                  discord.InteractionResponseType.modal}


class Status(Enum):
    """What happened to a request. Only REFUSED is safe to submit again."""
    REFUSED = auto()
    SAVED = auto()       # nothing delivered to the intended destination
    PARTIAL = auto()
    DELIVERED = auto()


_EDITS = WeakValueDictionary()


def edit_lock(path, channel, message_id):
    """Take before reading the current state and keep through the edit. No database lock across Discord."""
    # A Discord message ID is globally unique, including when a timeout has no channel or DB.
    key = str(message_id) if message_id is not None else (str(path), str(channel))
    return _EDITS.setdefault(key, asyncio.Lock())


def busy(lock) -> bool:
    """Someone holds the lock or is queued for it. In the turn the holder releases it, ``locked()`` is already False
    while a woken waiter has not yet taken it, and a newcomer still queues behind that waiter (asyncio's Lock keeps
    a waiter's place until it is cancelled), so it waits too."""
    return lock.locked() or any(not w.cancelled() for w in (getattr(lock, "_waiters", None) or ()))


@asynccontextmanager
async def card_edit(it, path, channel):
    """Acknowledge a queued component press before waiting. Both edits target the pressed card."""
    lock = edit_lock(path, channel, getattr(getattr(it, "message", None), "id", None))
    rec = record(it)
    task = asyncio.current_task()
    # A caller may already hold this press's lock across both rendering and delivery.
    if rec.editing is task:
        yield it.edit_original_response if it.response.is_done() else it.response.edit_message
        return
    if busy(lock) and not it.response.is_done():
        await it.response.defer()
    async with lock:
        rec.editing = task
        try:
            yield it.edit_original_response if it.response.is_done() else it.response.edit_message
        finally:
            rec.editing = None


@dataclass(frozen=True)
class SheetPress:
    """Identity and version on the control, scoped to one interaction.

    A private press acts for itself. Only dispatch supplies the checked,
    already locked sharing. Its revision can advance after a commit, while
    the version the person saw must never advance with it.
    """
    actor: str
    channel: str
    character: int
    revision: int
    sharing: builds.Press | None = None

    @property
    def owner(self):
        return self.sharing.build.owner if self.sharing else self.actor

    def check(self, it, character, revision=None):
        if (self.character != character or self.actor != str(it.user.id)
                or self.channel != str(it.channel_id) or self.sharing is not builds.current.get()
                or revision is not None and revision != self.revision):
            raise builds.Expired
        if self.sharing and (record(it).sheet is not self or self.sharing.request != str(it.id)
                             or not record(it).build):
            raise builds.Expired
        return self


@dataclass
class Record:
    status: Status | None = None
    continuation: _Press | None = None
    outcome: str = ""
    sent: int = 0
    shown: bool = False          # the person saw a result of this press
    replaced: bool = False       # a replacement view reached them, including by private fallback
    public_pending: bool = False  # a public deferred response can absorb the first followup
    reserved: bool = False       # a new private answer reserved by defer_private
    selection: bool = False      # a deliberate defer that only remembers a choice on the screen
    control: bool = False        # a button, menu or form
    notifying: bool = False
    noted: bool = False          # the one delivery note was sent (or tried)
    build: object = None
    build_id: str | None = None
    draft: object = None  # exact form input scoped to this submission or retry
    sheet: SheetPress | None = None
    form: bool = False           # the response successfully opened a modal
    editing: asyncio.Task | None = None  # this press's task inside card_edit
    retiring: str = ""  # inert status in place of expired private controls
    leave_source: bool = False  # recovery could not establish a private post for this reader
    watched: bool = False        # the recorder is installed, so the record alone says what was shown
    pings: dict[str, str] = field(default_factory=dict)  # per press, never saved
    refused: list = field(default_factory=list)   # sends and edits Discord refused, in order
    # What the interaction's original response became: "" not used yet, "update" the pressed message itself
    # (edited, or deferred as an update), "message" a new message (a reply sent, or a defer that will send one).
    original: str = ""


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


def shown(it, *, public=False) -> None:
    rec = record(it)
    if public and (request := requests.current.get()):
        request.posted = True
    rec.shown = True
    rec.sent += 1
    if rec.noted and not rec.notifying and rec.status is Status.SAVED:
        rec.status = Status.PARTIAL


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
    """Forward everything to the original object; record the outcome of the calls that can show something.
    On the response, also what the original response became (``Record.original``), a defer included."""

    def __init__(self, it, inner, shows, *, response=False):
        object.__setattr__(self, "_it", it)
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_shows", shows)
        object.__setattr__(self, "_response", response)

    def __getattr__(self, name):
        value = getattr(self._inner, name)
        if not callable(value) or (name not in self._shows and not (self._response and name == "defer")):
            return value
        return _Call(self._it, value, name if self._response else "", followup=name == "send")

    def __setattr__(self, name, value):
        setattr(self._inner, name, value)


_UPDATES = (discord.InteractionType.component, discord.InteractionType.modal_submit)


_RECEIPTS = {words["old_screen"]: words["recovered_screen"] for words in (box_text.ENGLISH, box_text.CHINESE)}


def acted():
    """Check the current press when reporting a result or updating a carried notice."""
    request = requests.current.get()
    return bool(request and (request.saved or request.posted))


def _continuation(message):
    if isinstance(message, _Continuation):
        return message
    if getattr(getattr(message, "flags", None), "ephemeral", False) is True:
        text = getattr(message, "content", None)
        if isinstance(text, str) and text.partition("\n")[0] in _RECEIPTS:
            return _Continuation(message)
    return message


class _Continuation:
    """A private recovery answer may outlive the press that produced its no-save line.

    Direct edits (including later confirmation callbacks) and interaction updates
    use the request active at edit time, never the one that opened the card.
    """
    def __init__(self, message):
        self.message = message
        self.press = None

    def __getattr__(self, name):
        return getattr(self.message, name)

    def receipt(self, fields):
        request = requests.current.get()
        if not request or not (request.saved or request.posted):
            return
        text = fields.get("content", self.content)
        if not text:
            return
        # A view-only edit would keep both the old lead and its now stale instructions.
        first = text.partition("\n")[0]
        if first in _RECEIPTS or self.press and text == self.press.card.receipt:
            fields["content"] = self.press.text(request) if self.press else _RECEIPTS[first]
            fields.setdefault("allowed_mentions", discord.AllowedMentions.none())

    async def edit(self, **fields):
        self.receipt(fields)
        target = self.press.card.message if self.press else self.message
        sent = await target.edit(**fields)
        if self.press:
            self.press.edited(fields)
        return sent


def _update(it, fields):
    message = getattr(it, "message", None)
    if isinstance(message, _Continuation) and not record(it).retiring:
        message.receipt(fields)


@dataclass
class _Card:
    message: object  # the sending webhook's editable message, never a channel fetch
    owner: int
    view: object
    lang: str
    receipt: str = ""


@dataclass
class _Press:
    card: _Card
    item: object
    action: str
    lang: str
    rec: Record
    next_prompt: bool = False
    updated: bool = False
    failed: bool = False

    def edited(self, fields):
        self.updated = True
        view = fields.get("view")
        if view and self.card.receipt and fields.get("content") == self.card.receipt:
            self.card.view = view
            view._recovery_card = self.card

    def text(self, request):
        self.card.receipt = self._line(request)
        return self.card.receipt

    def _line(self, request):
        if self.lang != "both":
            return self._language_line(request, self.lang, self.action)
        en, _, zh = self.action.partition("\n" if "\n" in self.action else " / ")
        if not any("一" <= c <= "鿿" for c in zh):
            en = zh = self.action  # A long button may have only one caption.
        return both(self._language_line(request, "en", en), self._language_line(request, "zh", zh))

    def _language_line(self, request, lang, action):
        if self.failed:
            return render("recovery_interrupted", lang, action=action)
        line = localize(self.rec.outcome, lang) or render("recovery_done", lang, action=action)
        failed = self.rec.status in (Status.SAVED, Status.PARTIAL)
        if failed or request.posted:
            if not line.endswith((".", "。", "!", "！", "?", "？")):
                line += "。" if lang == "zh" else "."
            return line + " " + render("recovery_failed" if failed else "recovery_posted", lang)
        if self.next_prompt and not self.rec.outcome:
            # Storing a question to answer next does not complete the action it asks about.
            return render("recovery_next", lang, action=action)
        return line


def bind_continuation(it, source):
    """Bind the actual private prompt and pressed choice, also across a modal submission."""
    from engine.discord import recovery
    rec = record(it)
    message = getattr(it, "message", None)
    if isinstance(source, discord.ui.Modal):
        origin = getattr(source, "_recovery_origin", None)
        if not origin:
            return
        card, item = origin
        action = source.title
    else:
        card = getattr(source, "_recovery_card", None)
        if not isinstance(card, _Card) or not recovery.only_you(it):
            return
        from engine.discord.controls import bare
        custom = (it.data or {}).get("custom_id")
        if not custom:
            return
        # Gateway dispatch strips the generation stamp from the admitted interaction.
        item = next((i for i in card.view.children if bare(getattr(i, "custom_id", "") or "") == bare(custom)), None)
        if item is None:
            return
        action = getattr(item, "label", None) or getattr(item, "placeholder", None)
    if card.owner != it.user.id or not action or item not in card.view.children or item.disabled:
        return
    if message is not None:
        if message.id != card.message.id or not getattr(getattr(message, "flags", None), "ephemeral", False):
            return
        if not isinstance(message, _Continuation):
            if not card.receipt or message.content != card.receipt:
                return
            message = it.message = _Continuation(message)
    rec.continuation = _Press(card, item, action, card.lang, rec)
    if message is not None:
        message.press = rec.continuation


async def finish_continuation(it, request):
    """After delivery, close a consumed prompt even when its answer went to a different message."""
    rec = record(it)
    press = rec.continuation
    card = press.card
    if press.failed and press.updated and (request.saved or request.posted):
        try:
            await card.message.edit(content=press.text(request), allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, OSError):
            from engine.discord import replies
            await replies.private(it, press.text(request))
        return
    if (press.updated or rec.form or rec.selection or rec.status is Status.REFUSED
            or not (request.saved or request.posted)):
        return
    from engine.discord import post_views, replies
    async with edit_lock(request.path, request.channel, card.message.id):
        if press.updated:
            return
        view = card.view
        joined = isinstance(view, post_views.JoinedView) and press.item in view.all_controls
        try:
            with view.without_group(press.item) if joined else nullcontext():
                remaining = view if joined and view.all_controls else None
                await card.message.edit(content=press.text(request), embeds=[], view=remaining,
                                        allowed_mentions=discord.AllowedMentions.none())
                press.updated = True
        except (discord.HTTPException, OSError):
            # Expired webhook token or dismissed card. The action is already committed.
            await replies.private(it, press.text(request), allowed_mentions=discord.AllowedMentions.none())


def _updated(it, fields):
    if press := record(it).continuation:
        press.edited(fields)


def _remember_prompt(it, view, sent):
    """Keep the webhook message for views that edit a private prompt after answering.
    The component's own Message would attempt an ordinary channel edit.
    """
    if view is None:
        return
    message = getattr(sent, "resource", sent)
    if (getattr(getattr(message, "flags", None), "ephemeral", False) is True
            and hasattr(message, "edit") and hasattr(message, "id")):
        if isinstance(_continuation(message), _Continuation):
            zh = box_text.CHINESE["old_screen"]
            lang = "zh" if message.content.startswith(zh) else "both" if zh in message.content.splitlines() else "en"
            view._recovery_card = _Card(message, it.user.id, view, lang)
        for part in getattr(view, "parts", (view,)):
            if hasattr(part, "private_prompt"):
                part.private_prompt = _continuation(message)


class _Call:
    """One recorded method. Other attributes (a test double's call count) read through to the method."""

    def __init__(self, it, method, response_call="", *, original=False, followup=False):
        self._it, self._method, self._name = it, method, response_call
        self._original = original
        self._followup = followup

    async def __call__(self, *args, **kwargs):
        try:
            if self._name == "edit_message" and kwargs == {"view": None} and (notice := record(self._it).retiring):
                # A component-only PATCH cannot overwrite newer content or embeds.
                from engine.discord import announcer
                status = announcer.View()
                status.add_item(discord.ui.Button(label=notice, disabled=True, custom_id="retired"))
                status.stop()
                kwargs["view"] = status
            elif self._name == "edit_message" or self._original and record(self._it).original == "update":
                _update(self._it, kwargs)
            card = record(self._it).build
            modal = self._name == "send_modal"
            target = (args[0] if args else kwargs["modal"]) if modal else kwargs.get("view")
            if modal and getattr(target, "keep_draft", False):
                # The opener can lose access to the sheet while typing.
                target.draft_user = self._it.user.id
            if card and modal:
                card.bind(target, modal=True)
                if getattr(target, "keep_draft", False):
                    target.build_user = self._it.user.id
                    target.private_retry = bool(record(self._it).draft)
            if card and target is not None:
                with builds.outside_press():
                    result = await self._method(*args, **kwargs)
            else:
                result = await self._method(*args, **kwargs)
        except discord.HTTPException as error:
            refused(self._it, error)
            raise
        rec = record(self._it)
        if self._name and (press := builds.current.get()):
            press.acknowledged = True
        if self._name == "defer":
            update = getattr(self._it, "type", None) in _UPDATES and not kwargs.get("thinking")
            rec.public_pending = not update and not kwargs.get("ephemeral", False)
            rec.original = rec.original or ("update" if update else "message")
            return result                # an acknowledgement, not an answer
        public = (self._name == "send_message" or self._followup) and not kwargs.get("ephemeral")
        rec.public_pending = False
        if self._name:
            rec.original = rec.original or ("update" if self._name == "edit_message" else "message")
        shown(self._it, public=public)
        if modal:
            rec.form = True
            if card:
                await card.opened(self._it)
        if rec.continuation and kwargs.get("ephemeral") and kwargs.get("view") is not None:
            rec.continuation.next_prompt = True
        if rec.continuation and modal:
            target._recovery_origin = rec.continuation.card, rec.continuation.item
        if self._name == "edit_message" or self._original and rec.original == "update":
            _updated(self._it, kwargs)
        _remember_prompt(self._it, kwargs.get("view"), result)
        return result

    def __getattr__(self, name):
        return getattr(self._method, name)


async def _edit_original(self, **kwargs):
    if record(self).original == "update":
        _update(self, kwargs)
    try:
        result = await _ORIGINAL_EDIT(self, **kwargs)
    except discord.HTTPException as error:
        refused(self, error)
        raise
    record(self).public_pending = False
    shown(self)
    if record(self).original == "update":
        _updated(self, kwargs)
    _remember_prompt(self, kwargs.get("view"), result)
    return result


_ORIGINAL_EDIT = discord.Interaction.edit_original_response
if not getattr(_ORIGINAL_EDIT, "records_delivery", False):
    _edit_original.records_delivery = True
    discord.Interaction.edit_original_response = _edit_original


def replaces_pressed(it) -> bool:
    """Whether this interaction's next private screen goes in place of the private message it was pressed on:
    only while its original response is unused or is that message (a deferred update). Once the original
    response is any other message (a public post, a private notice), never: that message is not the screen."""
    flags = getattr(getattr(it, "message", None), "flags", None)
    if getattr(it, "type", None) not in _UPDATES or getattr(flags, "ephemeral", False) is not True:
        return False
    rec = record(it)
    if rec.leave_source:
        return False
    if rec.original:
        return rec.original == "update"
    return not it.response.is_done()   # done unseen by the recorder: what it became is unknown, so not in place


def watch(it, *, control=False):
    """Install the recorder once per interaction. discord.py 2.7 caches the response and the followup in
    `_cs_response` and `_cs_followup`; test and offline interactions carry them as plain attributes."""
    rec = record(it)
    rec.control = rec.control or control
    if rec.watched:
        return rec
    real = isinstance(it, discord.Interaction)
    try:
        message = getattr(it, "message", None)
        if (continued := _continuation(message)) is not message:
            it.message = continued
        response = _Recorded(it, it.response, _SHOWS, response=True)
        followup = _Recorded(it, it.followup, {"send", "edit_message"})
        if real:
            it._cs_response = response
            it._cs_followup = followup
        else:
            it.response, it.followup = response, followup
            edit = getattr(it, "edit_original_response", None)
            if edit is not None and not isinstance(edit, _Call):
                it.edit_original_response = _Call(it, edit, original=True)
        rec.watched = True
    except (AttributeError, TypeError):
        pass  # an interaction stand-in without these parts: nothing to record
    return rec
