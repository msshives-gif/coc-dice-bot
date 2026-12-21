"""Private answers, the presser's language and errors for Discord. Public posts share send_parts."""
from __future__ import annotations

import logging
from contextlib import nullcontext
from sqlite3 import Connection

import discord

from cocbot.characters.service import CharacterError
from cocbot.db.connection import PathLike, get_conn
from cocbot.i18n import Msg, localized_names, localize
from cocbot.preferences import get_language, language_from_locale
from cocbot.ui.pulp_text import readable_rulesets, split_message

log = logging.getLogger(__name__)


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
        payload = readable_rulesets(payload)
        if lang != "en" and db_path is not None:
            with get_conn(db_path) as conn:
                names = localized_names(conn)
    return f"⚠️ {localize(payload, lang, names)}"


async def reply_error(interaction: discord.Interaction, err: Exception, db_path: PathLike | None) -> None:
    # A database failure must still reach the log and get an answer.
    lang = language(db_path, interaction) if isinstance(err, CharacterError) else "en"
    await private(interaction, error_text(err, lang, db_path))


async def private(interaction: discord.Interaction, text: str, view: discord.ui.View | None = None, *,
                  track: bool = False, **options):
    """Answer only the presser. A caller may acknowledge delivery only after all parts succeed."""
    try:
        first = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        return await send_parts(first, interaction.followup.send, text, view, track=track, ephemeral=True, **options)
    except Exception:
        log.exception("Could not send a private reply")
        raise


async def send_parts(first, rest, text: str, view: discord.ui.View | None, *, parts=None, track=True, **options):
    """Split at line ends unless given preformatted pages. Return the last send, which carries the controls."""
    from apps.discord_bot.posts.post_views import hold  # post_views uses this sender too

    parts = parts or split_message(text) or [""]
    earlier = []
    for n, part in enumerate(parts):
        last = n == len(parts) - 1
        extra = dict(options)
        if not last:
            extra.pop("embed", None)
        elif view is not None:
            extra["view"] = view
        sent = await (first if n == 0 else rest)(part, **extra)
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
