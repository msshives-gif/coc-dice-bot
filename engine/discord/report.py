"""`/report`: a private bug report for whoever runs the bot, for a game that declares `Game.reports`.

The game stores the ticket in its own database (`save`) and may add a file the person can share (`snapshot`). The
engine checks the text, keeps one person to one ticket every WAIT_SECONDS, saves first and makes the file after, in
a second transaction, so a failed file never loses the saved ticket, and answers privately with the ticket number.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from io import BytesIO
from math import ceil
from typing import Optional
from urllib.parse import urlencode, urlsplit, urlunsplit

import discord
from discord import app_commands

from engine import launch, version
from engine.table import shown_ids
from engine.config import GAME, settings
from engine.launch import logger
from engine.game import resolve
from engine.storage.connection import busy, get_conn
from engine.storage.one_tx import one_tx
from engine.table.contracts import Filed, Ticket
from engine.text import limits
from engine.text.i18n import default_lang, render
from engine.text.preferences import get_language, language_from_locale

TEXT_LIMIT = 1000
WAIT_SECONDS = 20
log = logger(__name__)


@dataclass(frozen=True)
class Reply:
    """The private answer: the text, and the file to attach with ``fallback`` to send if the upload fails."""
    text: str
    filename: str | None = None
    body: str | None = None
    fallback: str | None = None


def issue_link(url):
    """Return the form URL and a startup diagnostic that never logs credentials or query values."""
    if not url:
        return None, render("rep_link_off")
    if not url.isprintable() or any(c in url for c in '()<> "\\`{}|^'):
        return None, render("rep_link_invalid")
    try:
        base = urlsplit(url)
        if base.scheme != "https":
            return None, render("rep_link_https")
        if base.username is not None or base.password is not None:
            return None, render("rep_link_auth")
        if not base.hostname or base.port == 0:
            return None, render("rep_link_invalid")
    except ValueError:
        return None, render("rep_link_invalid")
    return base, render("rep_link_on", host=base.hostname)


def _with_link(reply: str, ticket: Ticket, filed: Filed, filename: str | None = None, gm: bool = False) -> str:
    """The receipt with the optional issue form. The form carries the person's text and the ticket's plain facts,
    never a stored row or a Discord object; the text is shortened until the reply fits one message."""
    base, _ = issue_link(settings.ISSUES_URL)
    if not base:
        return reply
    lang, text = ticket.language, ticket.text
    language = default_lang() if lang == "both" else lang  # one form and one copy of the text in bilingual mode

    def message(length):
        excerpt = text[:length] + ("…" if length < len(text) else "")
        title = " ".join(excerpt.split()[:10])[:80]
        body = render("rep_body", language, text=excerpt, version=ticket.version, variant=filed.variant,
                      language=lang, place=render(filed.place, language))
        if filename:
            body += "\n" + render("rep_attach", language, filename=filename)
        query = urlencode(dict(title=title, body=body))
        if base.query:
            query = base.query + "&" + query
        link = urlunsplit((base.scheme, base.netloc, base.path, query, ""))
        result = reply + "\n" + render("rep_link", language, url=link)
        if filename:
            result += "\n" + render("rep_read_file", lang, filename=filename)
            if gm:
                result += "\n" + render("rep_gm_warning", lang)
        return result

    full = message(len(text))
    if len(full) <= limits.MESSAGE:
        return full
    low, high, best = 0, len(text) - 1, reply
    while low <= high:
        mid = (low + high) // 2
        candidate = message(mid)
        if len(candidate) <= limits.MESSAGE:
            best, low = candidate, mid + 1
        else:
            high = mid - 1
    return best


def file(conn, user, guild, channel, locale, text: str, number: int | None = None, *, code: str | None = None) -> Reply:
    """File one ticket on a connection this command owns: even the preference read can meet an exclusive lock."""
    if not launch._universal:
        conn.execute("PRAGMA busy_timeout=1000")  # the answer must reach Discord within its 3 seconds
    lang = language_from_locale(locale)
    has_reference = number is not None or code is not None
    try:
        lang = get_language(conn, user, locale)
        number, why = shown_ids.lookup(conn, number, code)
        if why == "jr_missing":
            number = 0  # The desk saves the report and notes the unavailable roll.
        elif why:
            return Reply(render(why, lang))
        return _file(conn, user, guild, channel, lang, text, number)
    except sqlite3.OperationalError as error:
        if has_reference and busy(error):
            raise  # Use the same private retry as other typed roll lookups.
        if (getattr(error, "sqlite_errorcode", 0) & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        return Reply(render("rep_busy", lang) + "\n" + text[:TEXT_LIMIT])


def _file(conn, user, guild, channel, lang, text, number):
    if not text.strip():
        return Reply(render("rep_empty", lang))
    if len(text) > TEXT_LIMIT:
        return Reply(render("rep_long", lang, limit=TEXT_LIMIT))
    desk = GAME.reports
    ticket = Ticket(str(user), None if guild is None else str(guild), None if channel is None else str(channel),
                    lang, text, version.bot_version(settings.ROOT), number)
    with one_tx(conn) as tx:
        since = resolve(desk.last)(tx, ticket.user)
        if since is not None and since < WAIT_SECONDS:
            return Reply(render("rep_slow", lang, seconds=ceil(round(WAIT_SECONDS - since, 3))) + "\n" + text)
        filed = resolve(desk.save)(tx, ticket)
    share = None
    if desk.snapshot:
        try:
            if not launch._universal:
                conn.execute("PRAGMA busy_timeout=300")  # the file is optional: do not spend the reply's time on it
            with one_tx(conn) as tx:
                share = resolve(desk.snapshot)(tx, ticket, filed)
        except Exception as exc:
            if not busy(exc):
                log.exception("Report #%s is saved, but its shareable file was not", filed.number)
            # SQLITE_FULL on the optional insert can roll back its whole transaction: the ticket has committed.
            share = None
    reply = "\n".join((render("rep_saved", lang, id=filed.number), render("rep_reader", lang), *filed.notes))
    try:
        if share:
            name = f"report-{filed.number}.txt"
            message = _with_link(reply, ticket, filed, name, gm=share.gm)
            if message != reply:
                return Reply(message, name, share.text, _with_link(reply, ticket, filed))
        return Reply(_with_link(reply, ticket, filed))
    except Exception:
        # The ticket has already committed. A broken optional form cannot undo that.
        return Reply(reply)


async def deliver(interaction: discord.Interaction, reply: Reply) -> None:
    """Send the reply privately. A file Discord refuses is dropped, and the saved ticket is still told."""
    if reply.body:
        try:
            attachment = discord.File(BytesIO(reply.body.encode("utf-8")), filename=reply.filename)
            await interaction.response.send_message(reply.text, file=attachment, ephemeral=True,
                                                    suppress_embeds=True)
            return
        except Exception:
            # Do not save twice or ask for an attachment that never arrived.
            if interaction.response.is_done():
                await interaction.followup.send(reply.fallback, ephemeral=True, suppress_embeds=True)
                return
    await interaction.response.send_message(reply.fallback or reply.text, ephemeral=True, suppress_embeds=True)


def register(bot) -> None:
    if GAME.reports is None:
        return

    # No sheet edits. Even checking for pending announcements could block again after a busy refusal.
    @bot.tree.command(name="report", description=render("rep_command"), announce=False)
    @app_commands.describe(text=render("rep_text", limit=TEXT_LIMIT), roll=render("rep_roll"),
                           code=render("roll_code"))
    async def report(interaction: discord.Interaction, text: app_commands.Range[str, 1, TEXT_LIMIT],
                     roll: Optional[int] = None, code: Optional[str] = None) -> None:
        with get_conn(bot.db_path) as conn:
            reply = file(conn, interaction.user.id, interaction.guild_id, interaction.channel_id,
                         getattr(interaction, "locale", None), text, roll, code=code)
        await deliver(interaction, reply)
