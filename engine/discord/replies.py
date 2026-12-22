"""Private answers, the presser's language and errors for Discord. Public posts share send_parts."""
from __future__ import annotations

import logging
from contextlib import nullcontext
from sqlite3 import Connection

import discord

from engine.config import GAME
from engine.game import resolve
from engine.errors import CharacterError
from engine.storage.channel_links import in_thread
from engine.storage.requests import current
from engine.storage.connection import PathLike, get_conn
from engine import launch
from engine.text.i18n import DEFAULT_LANG, Msg, localized_names, localize, render
from engine.text.preferences import get_language, language_from_locale
from engine.text.variant_text import readable_variants
from engine.text.post_text import split_message

log = logging.getLogger(GAME.logger_name(__name__))


def language(db: PathLike | Connection | None, interaction: discord.Interaction) -> str:
    """Use the presser's preference, falling back to Discord's locale on a sheet without a database."""
    locale = getattr(interaction, "locale", None)
    if db is None:
        return language_from_locale(locale)
    with (nullcontext(db) if isinstance(db, Connection) else get_conn(db)) as conn:
        return get_language(conn, interaction.user.id, locale)


def error_text(err: Exception, lang: str, db_path: PathLike | None) -> str:
    """Only a rules refusal is safe to show. Keep unexpected details in the traceback."""
    if not isinstance(err, CharacterError):
        log.exception("Unhandled Discord error", exc_info=err)
        return "⚠️ Something went wrong. Please try again."
    payload = err.args[0] if err.args else str(err)
    names = None
    if isinstance(payload, Msg):
        payload = readable_variants(payload)
        if lang == DEFAULT_LANG:
            # Msg already contains the default spelling supplied by the rules.
            return f"⚠️ {payload}"
        if db_path is not None and launch.current().texts.names:
            try:
                with get_conn(db_path) as conn:
                    names = localized_names(conn)
            except Exception:
                log.exception("Could not look up localized skill names")
    return f"⚠️ {localize(payload, lang, names)}"


async def reply_error(interaction: discord.Interaction, err: Exception, db_path: PathLike | None) -> None:
    if isinstance(err, discord.HTTPException) and not in_thread():
        # Not answered again (the interaction may be dead, or half an answer arrived), but never silent:
        # private() logs its own failed sends and does not raise, so this one came from somewhere else.
        log.warning("Discord refused a send or an edit", exc_info=err)
        return
    lang = DEFAULT_LANG
    if isinstance(err, CharacterError):
        try:
            lang = language(db_path, interaction)
        except Exception:
            log.exception("Could not look up the presser's language")
            lang = language_from_locale(getattr(interaction, "locale", None))
            db_path = None  # Don't retry the failed database for skill names.
    elif isinstance(err, discord.InteractionResponded) or getattr(interaction.response, "type", None) in (
        discord.InteractionResponseType.channel_message, discord.InteractionResponseType.message_update
    ):
        # A later step can fail after the player has already seen a receipt. A defer alone isn't a receipt.
        log.exception("Discord error after answering the interaction", exc_info=err)
        return
    if in_thread() and isinstance(err, (discord.HTTPException, PermissionError)):
        log.warning("Thread refused delivery", exc_info=err)
        req = current.get()
        lang = language(db_path, interaction)
        if req and req.roll_id:
            await private(interaction, f"⚠️ {render('kv_roll_stored', lang)}")
            return
        if req and req.path and GAME.facilities.outbox:
            with get_conn(req.path) as conn:
                if conn.execute("SELECT 1 FROM sheet_outbox WHERE interaction_id=? AND delivery='pending'",
                                (req.key,)).fetchone():
                    return  # The dispatcher's finally block delivers the actual changes, privately if needed.
        await private(interaction, render("reply_refused", lang))
        return
    await private(interaction, error_text(err, lang, db_path))


async def private(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None, *,
                  track: bool = False, **options):
    """Answer only the presser. None means delivery failed, so leave any receipt unclaimed."""
    first = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    return await send_parts(first, interaction.followup.send, text, view, track=track, ephemeral=True, **options)


async def edit_private(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None, *,
                       clear_embed: bool = False, log_failure: bool = True):
    """Replace a private prompt, clearing its old controls. Send overflow privately."""
    edit = interaction.edit_original_response if interaction.response.is_done() else interaction.response.edit_message

    async def replace(part, *, ephemeral, view=None):
        if clear_embed:
            return await edit(content=part, view=view, embed=None)
        return await edit(content=part, view=view)

    return await send_parts(replace, interaction.followup.send, text, view, track=False, ephemeral=True,
                            log_failure=log_failure)


async def send_parts(first, rest, text: str, view: discord.ui.View | None, *, parts=None, track=True,
                     log_failure=True, **options):
    """Return the last send with the controls. Private delivery failures return None. Public failures propagate."""
    # Resolve before sending. JoinedView depends on the announcer, which also uses this sender.
    hold = resolve("engine.discord.post_views:hold")
    parts = [part for part in (parts or split_message(text)) if part.strip()]
    if not parts:
        return None
    earlier = []
    for n, part in enumerate(parts):
        last = n == len(parts) - 1
        extra = dict(options)
        if not last:
            for key in ("embed", "embeds", "file", "files"):
                extra.pop(key, None)
        elif view is not None:
            extra["view"] = view
        try:
            sent = await (first if n == 0 else rest)(part, **extra)
        except discord.HTTPException:
            if not options.get("ephemeral"):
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
