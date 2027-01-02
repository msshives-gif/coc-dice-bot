"""Private answers, the presser's language and errors for Discord. Public posts share send_parts."""
from __future__ import annotations

from contextlib import asynccontextmanager, nullcontext
from io import BytesIO
from sqlite3 import Connection

import discord

from engine.table import shown_ids
from engine.config import GAME
from engine.launch import logger
from engine.discord import delivery, game_free, notifications, tasks
from engine.game import resolve
from engine.errors import CharacterError
from engine.storage.channel_links import in_thread
from engine.storage.requests import current
from engine.storage.connection import PathLike, busy, get_conn
from engine.table import audience
from engine import launch
from engine.text.i18n import Msg, default_lang, localized_names, localize, render
from engine.text.preferences import get_language, language_from_locale
from engine.text.variant_text import readable_variants
from engine.text import refusals
from engine.text.post_text import split_message

log = logger(__name__)
_CONTROLS = {discord.InteractionType.component, discord.InteractionType.modal_submit}


def language(db: PathLike | Connection | None, interaction: discord.Interaction) -> str:
    """Use the presser's preference, falling back to Discord's locale on a sheet without a database."""
    if card := getattr(getattr(interaction, "extras", {}).get("delivery"), "build", None):
        return card.lang
    locale = getattr(interaction, "locale", None)
    if db is None:
        return language_from_locale(locale)
    with (nullcontext(db) if isinstance(db, Connection) else get_conn(db)) as conn:
        return get_language(conn, interaction.user.id, locale)


def error_text(err: Exception, lang: str, db_path: PathLike | None) -> str:
    """Only a rules refusal is safe to show. Keep unexpected details in the traceback."""
    if not isinstance(err, CharacterError):
        log.exception("Unhandled Discord error", exc_info=err)
        return f"⚠️ {render('unexpected_error', lang)}"
    payload = err.args[0] if err.args else str(err)
    names = None
    if isinstance(payload, Msg):
        payload = readable_variants(payload)
        if lang == default_lang():
            # Msg already contains the default spelling supplied by the rules.
            return f"⚠️ {payload}"
        if db_path is not None and launch.current().texts.names:
            try:
                with get_conn(db_path) as conn:
                    names = localized_names(conn)
            except Exception as exc:
                tasks.propagate(exc)
                if not busy(exc):
                    log.exception("Could not look up localized skill names")
    return f"⚠️ {localize(payload, lang, names)}"


async def database_busy(interaction):
    request = current.get()
    if request:
        request.private_only = True
    rec = delivery.record(interaction)
    saved = (request and request.saved) or rec.status in (
        delivery.Status.SAVED, delivery.Status.PARTIAL, delivery.Status.DELIVERED)
    return await game_free.reply(interaction, "busy_saved" if saved else "busy")


async def reply_error(interaction: discord.Interaction, err: Exception, db_path: PathLike | None) -> None:
    # Library-owned views, forms and game-specific recovery also end up here.
    if tasks.critical(interaction, err):
        return await game_free.reply(interaction)
    rec = delivery.record(interaction)
    if (not rec.shown and (busy(err) or isinstance(err, launch.WorkerBusy))
            and rec.status not in (delivery.Status.SAVED, delivery.Status.PARTIAL, delivery.Status.DELIVERED)
            and not getattr(current.get(), "saved", False)):
        from engine.discord import form_drafts
        if rec.draft:
            return await rec.draft.busy(interaction)
        if values := form_drafts.returned(interaction):
            return await form_drafts.give_back(interaction, values, header=render("box_busy", presser_language(None, interaction)))
    if isinstance(err, launch.WorkerBusy):
        return await game_free.reply(interaction, "worker_busy")
    if busy(err):
        return await database_busy(interaction)
    answer = _reply_error(interaction, err, db_path)
    if launch._universal:
        return await game_free.guard(interaction, answer)
    await answer


async def _reply_error(interaction, err, db_path):
    rec = delivery.record(interaction)
    if rec.reserved and rec.noted:
        log.warning("Private answer already attempted for interaction %s", interaction.id, exc_info=err)
        return
    pending = rec.reserved and not rec.shown
    if isinstance(err, discord.HTTPException) and not in_thread() and not pending:
        # Discord refused a send or an edit. A control that showed nothing gets the one note (settle), once.
        log.warning("Discord refused a send or an edit for interaction %s", getattr(interaction, "id", None),
                    exc_info=err)
        if rec.control or getattr(interaction, "type", None) in _CONTROLS:
            await settle(interaction, "on_error", db_path)
        return
    lang = default_lang()
    if isinstance(err, CharacterError):
        try:
            lang = presser_language(db_path, interaction)
        except Exception as exc:
            tasks.propagate(exc)
            if busy(exc):
                return await database_busy(interaction)
            log.exception("Could not look up the presser's language")
            lang = language_from_locale(getattr(interaction, "locale", None))
            db_path = None  # Don't retry the failed database for skill names.
    elif (isinstance(err, discord.InteractionResponded) and not pending) or delivery.seen(interaction):
        # A later step can fail after the player has already seen a receipt. A defer alone isn't a receipt.
        log.exception("Discord error after answering interaction %s", getattr(interaction, "id", None),
                      exc_info=err)
        return
    else:
        lang = presser_language(db_path, interaction)
    if in_thread() and isinstance(err, (discord.HTTPException, PermissionError)):
        log.warning("Thread refused delivery", exc_info=err)
        req = current.get()
        lang = language(db_path, interaction)
        if req and req.roll_id:
            await private(interaction, f"⚠️ {render('roll_stored', lang)}")
            return
        if req and req.path and GAME.facilities.outbox:
            with get_conn(req.path) as conn:
                if conn.execute("SELECT 1 FROM sheet_outbox WHERE interaction_id=? AND delivery='pending'",
                                (req.key,)).fetchone():
                    return  # The dispatcher's finally block delivers the actual changes, privately if needed.
        await private(interaction, render("reply_refused", lang))
        return
    await private(interaction, error_text(err, lang, db_path))


def presser_language(db_path: PathLike | None, interaction: discord.Interaction) -> str:
    """The presser's saved language (the bot's database when none is given), else Discord's locale."""
    if db_path is None:
        db_path = getattr(getattr(interaction, "client", None), "db_path", None)
    try:
        if delivery.record(interaction).build and db_path:
            with get_conn(db_path) as conn:
                return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        return language(db_path, interaction)
    except Exception as exc:
        tasks.propagate(exc)
        if not busy(exc):
            log.exception("Could not look up the presser's language")
        return language_from_locale(getattr(interaction, "locale", None))


def refusal(reason: str, lang: str, audience: str | None = None, *, name: str | None = None,
            private: bool = False, **facts) -> str:
    return refusals.text(reason, lang, audience, name=name, private=private, **facts)


def on_private_control(interaction) -> bool:
    """A form, or a press on a message only its presser sees: someone else reaches one only through its id."""
    if getattr(interaction, "type", None) is discord.InteractionType.modal_submit:
        return True
    return getattr(getattr(getattr(interaction, "message", None), "flags", None), "ephemeral", False) is True


async def refuse(interaction: discord.Interaction, reason: str, db_path: PathLike | None = None, *,
                 audience: str | None = None, name: str | None = None, hidden: bool = False,
                 foreign: bool = False, **facts):
    """The one answer for a press that goes no further: its own private message (never an edit of the pressed
    screen), marked once, in the presser's language (saved choice, then Discord's). A typed reason of
    engine/text/refusals.py; ``not_yours`` is worded by the ``audience`` the presser is not in, naming who can act
    when ``name`` is given, and saying only who can use such a control when ``hidden``."""
    words = refusal(reason, presser_language(db_path, interaction), audience, name=name, private=hidden, **facts)
    if foreign:  # A known different recipient, even on an expired form with no live draft.
        return await private(interaction, f"⚠️ {words}")
    from engine.discord import form_drafts
    return await form_drafts.unavailable(interaction, f"⚠️ {words}")


async def admit(interaction: discord.Interaction, rule: str, about: audience.About, db_path: PathLike | None = None,
                *, channel: bool = False, words: str | None = None) -> bool:
    """Whether the presser is in the audience ``rule`` of the record ``about`` (engine/table/audience.py); if not,
    the typed refusal is sent. ``channel``: the press must come from the record's channel. A form or a private
    message is a private control: its refusal names no one. ``words``: the refusal's wording when it is not the
    audience's own (engine/text/refusals.py NOT_IN, such as a record its maker answers for)."""
    db = db_path if db_path is not None else getattr(getattr(interaction, "client", None), "db_path", None)
    why = audience.refusal(db, rule, about, interaction.user.id,
                           channel=getattr(interaction, "channel_id", None) if channel else audience.ANYWHERE)
    if why is None:
        return True
    hidden = about.private or on_private_control(interaction)
    await refuse(interaction, why, db, audience=words or rule, name=None if hidden else about.name, hidden=hidden,
                 foreign=rule == audience.ACTOR and why == audience.NOT_YOURS)
    return False


async def delivery_problem(it, number=None, *, partial=False, saved=True, path=None, stage="update"):
    """One private way back, even if another part already answered the interaction."""
    rec = delivery.record(it)
    partial = partial or rec.status is delivery.Status.PARTIAL
    rec.status = (delivery.Status.PARTIAL if partial else delivery.Status.SAVED) if saved else delivery.Status.REFUSED
    if rec.noted:
        return rec.status
    rec.noted = rec.notifying = True
    try:
        lang = presser_language(path, it)
        text = render("delivery_partial" if partial else "delivery_failed", lang)
        if number is not None:
            try:
                with get_conn(path or it.client.db_path) as tx:
                    shown = shown_ids.shown(tx, number)
                text = render(f"jr_{stage}_failed" if saved else "jr_refresh_failed", lang,
                              option=GAME.commands.roll_number, id=shown)
            except Exception as error:
                tasks.propagate(error)
                log.exception("Could not prepare a roll hint for request %s", it.id)
        text = notifications.failure(it, lang, text)
        if await private(it, text, log_failure=False, allowed_mentions=discord.AllowedMentions.none()) is None:
            log.warning("Delivery notice refused for request %s", it.id)
    except Exception as error:
        tasks.propagate(error)
        delivery.refused(it, error)
        log.exception("Delivery notice failed for request %s", getattr(it, "id", None))
        return rec.status
    finally:
        rec.notifying = False
    return rec.status


async def committed(it, send, *, number=None, path=None, stage="send"):
    """Guard the whole presentation, including rendering and remembering the address after sending.
    A private fallback can report the failure itself by returning SAVED or PARTIAL."""
    rec = delivery.watch(it)
    start = rec.sent
    try:
        status = await send
        if not delivery.seen(it) and not rec.noted:
            return await delivery_problem(it, number, path=path, stage=stage)
    except Exception as exc:
        tasks.propagate(exc)
        if not isinstance(exc, notifications.DestinationChanged) and not busy(exc):
            log.exception("Display failed for committed request %s", getattr(it, "id", None))
        return await delivery_problem(it, number, partial=rec.sent > start, path=path, stage=stage)
    if not rec.noted and rec.status is not delivery.Status.PARTIAL:
        rec.status = status if isinstance(status, delivery.Status) else delivery.Status.DELIVERED
    return rec.status


async def settle(interaction: discord.Interaction, where: object = None, db_path: PathLike | None = None):
    """The end of a press. If nothing was shown (delivery.seen), and it was no deliberate selection, log it with
    the interaction id and send ONE private note that claims no outcome: check before trying again, it may already
    be saved. Never a second note for the same press."""
    rec = delivery.record(interaction)
    if rec.noted or rec.selection or delivery.seen(interaction):
        return None
    rec.noted = True
    name = getattr(where, "__qualname__", where)
    log.warning("Interaction %s (%s) showed nothing%s; sending the delivery note", getattr(interaction, "id", None),
                name, f" after {len(rec.refused)} refused send(s)" if rec.refused else "",
                exc_info=rec.refused[-1] if rec.refused else None)
    sent = await private(interaction, f"⚠️ {refusal('unseen', presser_language(db_path, interaction))}")
    if sent is None:
        log.warning("Interaction %s: the delivery note was refused too", getattr(interaction, "id", None))
    return sent


async def defer_private(it):
    """Keep a private screen in place, or reserve a new private reply for a command."""
    if not it.response.is_done():
        rec = delivery.watch(it)
        if on_private_screen(it) or rec.build:
            await it.response.defer()
        else:
            await it.response.defer(ephemeral=True, thinking=True)
            rec.reserved = True


async def _clear_defer(interaction):
    # The first followup to a public defer inherits its visibility. Don't remove
    # an actual message if the send succeeded but its response was lost.
    try:
        original = await interaction.original_response()
        if getattr(getattr(original, "flags", None), "loading", False):
            await interaction.delete_original_response()
    except discord.NotFound:
        pass


async def private(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None, *,
                  track: bool = False, **options):
    """Answer only the presser. None means delivery failed, so leave any receipt unclaimed. A screen drawn as a card
    carries it on its controls (``view.card``), and the card goes with it."""
    rec = delivery.record(interaction)
    if interaction.response.is_done():
        if rec.public_pending and rec.pings and hasattr(interaction, "original_response"):
            await _clear_defer(interaction)
            rec.public_pending = False
    if rec.build and view and not (getattr(view, "build_card", None) is rec.build
                                   and getattr(view, "private_retry", False)
                                   and view.build_user == interaction.user.id):
        view = None  # No private fork of a shared working screen on a refusal.
    if rec.reserved and not rec.shown:
        try:
            sent = await edit_private(interaction, text, view, fallback=True, track=track, **options)
        except OSError:
            rec.noted = True
            raise
        if sent is None:
            rec.noted = True
            raise RuntimeError("Reserved answer and private fallback both failed")
        return sent
    sent = await _send_private(interaction, text, view, track=track, **options)
    if sent is None and rec.control and rec.original == "update" and not rec.shown and not rec.noted:
        # Early refusals and error handlers can run outside the dispatcher's final check.
        await settle(interaction, "private")  # the warning cannot claim the original delivery
    return sent


def sender(interaction):
    """Send a new message with the current press, including after a deferred update."""
    return interaction.followup.send if interaction.response.is_done() else interaction.response.send_message


async def _send_private(interaction, text, view, *, track=False, **options):
    first = sender(interaction)
    if getattr(view, "card", None) is not None and "embed" not in options:
        options["embed"] = view.card
    sent = await send_parts(first, interaction.followup.send, text, view, track=track, ephemeral=True, **options)
    if sent is None and options.get("log_failure", True) is not False:
        log.warning("Interaction %s: a private reply was refused", getattr(interaction, "id", None))
    return sent


@asynccontextmanager
async def host_lock(it):
    """Serialize a screen edit. A dispatched card already owns its message lock, even for a sourceless form."""
    if (subject := delivery.record(it).sheet) and subject.sharing:
        subject.check(it, subject.character)
        yield
        return
    path = getattr(getattr(it, "client", None), "db_path", None)
    async with delivery.card_edit(it, path, getattr(it, "channel_id", None)):
        yield


async def in_place(interaction, text: str | None, view: discord.ui.View | None = None, *, log_failure: bool = True,
                   tries: int = 1, **fields):
    """In place of the private message pressed (a prompt, a screen), else (or when Discord refuses the edit, or it
    times out: the message dismissed, too old, or Discord busy) as a new private message with the same text and
    controls. Never onto a new message this interaction's response has already become (a public post, a notice).
    `tries` edits before falling back; `fields` are further message fields (a card, or `embed=None` to clear one)."""
    flags = getattr(getattr(interaction, "message", None), "flags", None)
    if getattr(flags, "ephemeral", False) and delivery.record(interaction).original != "message":
        for _ in range(tries):
            try:
                async with host_lock(interaction):
                    sent = await edit_private(interaction, text, view, log_failure=log_failure, **fields)
            except (TimeoutError, OSError):
                log.warning("Interaction %s: editing the private message timed out", getattr(interaction, "id", None))
                sent = None
            if sent is not None:
                return sent
        log.warning("Interaction %s: the private message could not be replaced; sending it anew",
                    getattr(interaction, "id", None))
    fields = {k: v for k, v in fields.items() if v is not None}     # a new message has no card to clear
    return await private(interaction, text, view, log_failure=log_failure, **fields)


def on_private_screen(interaction) -> bool:
    """A press on a private screen, or a form opened from one: its answer replaces that screen instead of piling
    up another message (Discord lets a form's submission edit the message its button was on)."""
    return delivery.replaces_pressed(interaction)


_QUOTE = "📎 Review.txt"


def quote_file(text):
    """Make a fresh upload for each delivery attempt, including private fallback."""
    return discord.File(BytesIO(text.encode("utf-8")), filename="Review.txt", description=_QUOTE)


def quote_edit(message, upload=None):
    """A full screen edit replaces its own quote only. Omission would leave the old file on Discord."""
    old = getattr(message, "attachments", ()) or ()
    # Discord may omit the description on a text upload. Preserve explicitly labelled namesakes.
    keep = [a for a in old if getattr(a, "filename", None) != "Review.txt"
            or getattr(a, "description", None) not in (None, "", _QUOTE)]
    if upload:
        keep.append(upload)
    return {"attachments": keep} if upload or len(keep) != len(old) else {}


async def _replace(it, **fields):
    """Only edits to an existing private host compete with a pending menu reset.
    Choose the route after acquiring the lock since a queued press defers first.
    """
    message = getattr(it, "message", None)
    private = (getattr(message, "id", None) is not None and getattr(getattr(message, "flags", None), "ephemeral", False)
               and delivery.record(it).original != "message")
    async with host_lock(it) if private else nullcontext():
        if not it.response.is_done():
            return await it.response.edit_message(**fields)
        sent = await it.edit_original_response(**fields)
        # Unlike response.edit_message, discord.py's @original edit does not untrack a cleared view.
        view = fields.get("view")
        if private and "view" in fields and (view is None or view.is_finished() or not view.is_dispatchable()):
            state = getattr(getattr(it, "client", None), "_connection", None)
            if state is not None:
                state.prevent_view_updates_for(message.id)
        return sent


async def update(interaction, **fields):
    """Replace the current card, retaining omitted fields on a partial edit."""
    if card := delivery.record(interaction).build:
        return await card.draw(interaction, fields.pop("content", None), fields.pop("view", None), **fields)
    if "view" in fields and "attachments" not in fields:
        fields.update(quote_edit(getattr(interaction, "message", None)))
    if interaction.response.is_done() and delivery.record(interaction).original != "update":
        raise discord.InteractionResponded(interaction)
    return await _replace(interaction, **fields)


async def screen(interaction, text: str, view: discord.ui.View | None = None):
    """Show a screen: in place of the private screen that was pressed, or as a new private message. An in-place
    edit Discord refuses (the screen dismissed or too old) is sent as a new private message, not left to the note.
    A screen's card goes with it (``private``, ``edit_private``)."""
    if card := delivery.record(interaction).build:
        if view is None:
            return await private(interaction, text)
        return await card.draw(interaction, text, view, embed=getattr(view, "card", None))
    if on_private_screen(interaction):
        clear = view is None and bool(getattr(interaction.message, "embeds", None))
        return await edit_private(interaction, text, view, fallback=True, clear_embed=clear)
    return await private(interaction, text, view)


async def edit_private(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None, *,
                       clear_embed: bool = False, log_failure: bool = True, fallback: bool = False,
                       track: bool = False, **fields):
    """Replace a private prompt, clearing its old controls. Send overflow privately. With `fallback`, a replacement
    Discord refused (the prompt deleted or too old) is sent as a new private message instead. A new card goes with
    the controls on the last part. Clear an old sheet card on the original edit."""
    if card := delivery.record(interaction).build:
        return await card.draw(interaction, text, view, **fields)
    if clear_embed:
        fields.pop("embed", None)
    elif hasattr(view, "card"):
        if view.card is not None:
            fields.setdefault("embed", view.card)
        clear_embed = bool(getattr(getattr(interaction, "message", None), "embeds", None))

    async def replace(part, *, ephemeral, view=None, **more):
        # The first edit replaces the old card even when the controls and new card go on a followup.
        if clear_embed and "embeds" not in more:
            more.setdefault("embed", None)
        if "attachments" not in more:
            source = None if delivery.record(interaction).reserved else getattr(interaction, "message", None)
            upload = more.pop("file") if getattr(more.get("file"), "description", None) == _QUOTE else None
            more.update(quote_edit(source, upload))
        return await _replace(interaction, content=part, view=view, **more)

    try:
        sent = await send_parts(replace, interaction.followup.send, text, view, track=track, ephemeral=True,
                                log_failure=log_failure, **fields)
    except OSError as exc:
        if not fallback:
            raise
        delivery.refused(interaction, exc)
        sent = None
    if sent is None and fallback:
        log.warning("Interaction %s: the private prompt could not be replaced; sending it anew",
                    getattr(interaction, "id", None))
        sent = await _send_private(interaction, text, view, track=track, log_failure=log_failure,
                                   **{k: v for k, v in fields.items() if v is not None})
    if sent is not None and view is not None:
        delivery.record(interaction).replaced = True
    return sent


def uncertain_post(lang, fallback="post_private", **params):
    """The channel may have received the post even when the response was lost."""
    key = GAME.texts.uncertain_post
    return render(key, lang) if key else render(fallback, lang, **params)


async def addressed(it, send, args, options, notify, check=None):
    """Route a Discord payload through the same split and first-attempt accounting as text."""
    body = args[0] if args else options.pop("content", None)

    async def part(text, **fields):
        if args:
            return await send(text, **fields)
        if text is not None:
            fields["content"] = text
        return await send(**fields)

    return await send_parts(part, part, body, options.pop("view", None), notify=notify, ping_it=it,
                            track=False, check=check, **options)


async def send_parts(first, rest, text: str | None, view: discord.ui.View | None, *, parts=None, track=True,
                     log_failure=True, notify=(), notify_parts=None, ping_it=None, ping_channel=None,
                     check=None, prepared=None, gm_subject=None, **options):
    """Return the last send with the controls. Private delivery failures return None. Public failures propagate."""
    # Resolve before sending. JoinedView depends on the announcer, which also uses this sender.
    hold = resolve("engine.discord.post_views:hold")
    notice = None
    instruction = None
    if (ping_it is not None and not options.get("ephemeral") and (view is not None or gm_subject is not None)
            and not notifications.addressed(options) and GAME.commands.gm_notice):
        notice = resolve(GAME.commands.gm_notice)(ping_it, view, gm_subject, options.get("embed"),
                                                  parts[0] if parts else text)
        if notice:
            # Keep the caller's rows and delivery state intact. A second recipient
            # gets a distinct post, never permission to ping on the player's part.
            original = (notifications.targets(ping_it, notify) if notify_parts is None else
                        notifications.targets(ping_it, [u for group in notify_parts for u in group]))
            separate = any(u != notice.user for u in original)
            instruction, body = notice.address(parts[0] if parts else text, separate=separate)
            if parts:
                parts = [body, *parts[1:]]
            else:
                text = body
            if not separate:
                notify, notify_parts = (notice.user,), None
                if parts:
                    parts = [*split_message(parts[0]), *parts[1:]]
    if notify and ping_it is not None and notify_parts is None:
        users = notifications.targets(ping_it, notify)
        if parts:
            missing = [u for u in users if not any(f"<@{u}>" in p for p in parts)]
            if missing:
                parts = [*split_message(notifications.tags(parts[0], missing)), *parts[1:]]
        else:
            text = notifications.tags(text, users)
    if notify_parts is not None:
        source = parts if parts is not None else split_message(text or "")
        pairs = [(part, tuple(ids)) for part, ids in zip(source, notify_parts, strict=True) if part.strip()]
        parts = [part for part, _ in pairs]
        notify_parts = [ids for _, ids in pairs]
    else:
        parts = [part for part in (parts or split_message(text or "")) if part.strip()]
    if not parts and (view is not None and text is None or options.get("embed") or options.get("embeds")):
        parts = [None if text is None else ""]    # a card with nothing above it
    if not parts:
        return None
    if notify_parts is not None:
        notify = [uid for group in notify_parts for uid in group]
    recipients = prepared
    if notify:
        if check is None and ping_it is not None:
            check = notifications.link_guard(ping_it, ping_channel)
        recipients = (await notifications.prepare(ping_it, notify, ping_channel,
                                                   new_request=bool(notice and not instruction)) if ping_it is not None
                      else notifications.Recipients(notify))
    # Keep the receipt, controls, attachments and tracked return value on
    # their original message. A GM-only follow-up must not rebind them.
    extra_parts = split_message(instruction) if instruction else []
    if extra_parts and notice.user not in original:
        gm = await notifications.prepare(ping_it, (notice.user,), ping_channel, new_request=True)
    else:
        gm = recipients
    earlier = []
    for n, part in enumerate([*parts, *extra_parts]):
        last = n == len(parts) - 1
        separate = n >= len(parts)
        extra = dict(options)
        if separate:
            extra["allowed_mentions"] = gm.part(part, owners=(int(notice.user),))
        elif recipients:
            owners = None if notify_parts is None else notify_parts[n]
            extra["allowed_mentions"] = recipients.part(part, owners=owners)
        quote = extra.pop("quote", None)
        if last and quote:
            extra["file"] = quote_file(quote)
        if not last:
            for key in ("embed", "embeds", "file", "files"):
                extra.pop(key, None)
        elif view is not None:
            extra["view"] = view
        try:
            if check:
                check()
            send = (first if n == 0 else rest) or sender(ping_it)
            with notifications.attempt(extra):
                delivered = await send(part, **extra)
            if separate:
                continue
            sent = delivered
        except (discord.HTTPException, OSError) as error:
            if separate:
                # A failed extra notice must not swallow the original delivery.
                # Its pending recipient is reported by the usual actor warning.
                continue
            if isinstance(error, OSError) or not options.get("ephemeral"):
                raise
            if log_failure:
                log.exception("Could not send a private reply")
            return None
        # A private copy of a public control must not replace its original message or question ID.
        if track and view is not None:
            if last:
                hold(view, sent)
                view.earlier_messages = earlier
            else:
                earlier.append(editable(sent))
    return sent


def editable(sent):
    """A public message that the bot can edit later with its own token, or None."""
    msg = getattr(sent, "resource", sent)
    if msg is None or not hasattr(msg, "edit") or not hasattr(msg, "id"):
        return None
    if getattr(getattr(msg, "flags", None), "ephemeral", False):
        return None
    partial = getattr(getattr(msg, "channel", None), "get_partial_message", None)
    return partial(msg.id) if partial is not None else msg

