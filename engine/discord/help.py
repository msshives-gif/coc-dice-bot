"""`/help`: a private guide drawn from the sections a game declares (`Game.help`). A section may be for a GM alone.

The game words every heading and body in its own catalogue; the engine draws them in the reader's language, bold
heading over body, one blank line between sections, in one embed of the game's colour under the game's title line.
A guide too long for one embed continues in further embeds, whole sections at a time; a section too long for one
embed continues at its line breaks. Nothing is cut, and every reader gets an answer.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Callable, Literal

import discord

from engine.config import GAME
from engine.discord import replies
from engine.game import resolve
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text import limits
from engine.text.i18n import LANG_NAMES, render
from engine.text.preferences import get_language, language_from_locale

log = logging.getLogger(GAME.logger_name(__name__))
AUDIENCES = ("anyone", "gm")
BUSY_MS = 300  # the answer is due within Discord's three seconds; a busy database must not hold it


@dataclass(frozen=True)
class Section:
    """One part of the guide: text keys of the game's catalogue, and the body's parameters, or a function giving them
    when they depend on loaded content (the guide is declared, and checked, before start-up loads anything)."""
    heading: str
    body: str
    params: Mapping[str, object] | Callable[[], Mapping[str, object]] = field(default_factory=dict)
    audience: Literal["anyone", "gm"] = "anyone"


@dataclass(frozen=True)
class Guide:
    command: str    # text key of the command's description
    title: str      # text key of the line above the guide
    colour: int
    sections: tuple[Section, ...]


def check(guide: Guide, game=GAME) -> None:
    """Start-up refuses a guide that could not answer as declared."""
    if not render(guide.title).strip():
        raise SystemExit(f"{game.title} /help has a blank title ({guide.title!r}).")
    for section in guide.sections:
        if section.audience not in AUDIENCES:
            raise SystemExit(f"{game.title} /help section {section.heading!r} has an unknown audience "
                             f"{section.audience!r}; use one of {', '.join(AUDIENCES)}.")
        if section.audience == "gm" and not audience.gm_roles(game):
            raise SystemExit(f"{game.title} /help section {section.heading!r} is for a GM, but the game declares "
                             f"no GM role (gm_roles or campaign_gm_role).")


def text(guide: Guide, lang: str, gm: bool) -> list[str]:
    """The sections this reader sees, each drawn whole."""
    return [f"**{render(s.heading, lang)}**\n{render(s.body, lang, **(s.params() if callable(s.params) else s.params))}"
            for s in guide.sections if s.audience == "anyone" or gm]


def _pieces(part: str, room: int = limits.DESCRIPTION) -> list[str]:
    """A section in pieces of at most ``room`` characters: at the last line break, else at the last space (the
    break itself is where the embed ends), else at the limit. Every other character arrives, in order."""
    pieces: list[str] = []
    while len(part) > room:
        cut = max(part.rfind("\n", 0, room + 1), 0) or max(part.rfind(" ", 0, room + 1), 0)
        pieces.append(part[:cut or room])
        part = part[cut + 1:] if cut else part[room:]
    pieces.append(part)
    return pieces


def pages(parts: list[str]) -> list[list[str]]:
    """Sections into embed descriptions (whole sections, one blank line between), descriptions into messages."""
    pieces = [piece for part in parts for piece in _pieces(part)]
    descriptions = ["\n\n".join(page) for page in limits.pages(
        pieces, max(1, len(pieces)), measure=lambda s: len(s) + 2, limit=limits.DESCRIPTION + 2) if page]
    return [list(page) for page in limits.pages(descriptions, limits.EMBEDS, measure=len,
                                                limit=limits.EMBED_TOTAL) if page]


def _reader(db_path, interaction, guide: Guide):
    """(language, gm, note). No read when one language and no GM section leave nothing to ask; otherwise a short
    wait, and a busy database leaves the sections for anyone, with a note, in the language read before it was busy
    (else Discord's)."""
    locale = getattr(interaction, "locale", None)
    asks_gm = any(s.audience == "gm" for s in guide.sections)
    lang = language_from_locale(locale)
    if len(LANG_NAMES) < 2 and not asks_gm:
        return lang, False, None
    try:
        with get_conn(db_path) as conn:
            conn.execute(f"PRAGMA busy_timeout={BUSY_MS}")
            lang = get_language(conn, interaction.user.id, locale)
            return lang, asks_gm and audience.is_gm_anywhere(conn, interaction.user.id), None
    except sqlite3.OperationalError as error:
        if (getattr(error, "sqlite_errorcode", 0) & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        log.warning("/help for interaction %s: the database was busy", getattr(interaction, "id", None))
        return lang, False, render("help_busy", lang) if asks_gm else None


def register(bot) -> None:
    if GAME.help is None:
        return
    declared = resolve(GAME.help)  # checked before login by engine/discord/bot.py::GameBot (check)

    # Read-only: no sheet changes to deliver, so nothing waits on the outbox either.
    @bot.tree.command(name="help", description=render(declared().command), announce=False)
    async def help_page(interaction: discord.Interaction) -> None:
        guide = declared()
        lang, gm, note = _reader(bot.db_path, interaction, guide)
        title = render(guide.title, lang)
        messages = pages(text(guide, lang, gm))
        if not messages:
            await replies.private(interaction, f"{title}\n{note or render('help_empty', lang)}")
            return
        for n, message in enumerate(messages):
            embeds = [discord.Embed(colour=guide.colour, description=d) for d in message]
            line = f"{title}\n{note}" if note and n == 0 else title
            await replies.private(interaction, line, **({"embed": embeds[0]} if len(embeds) == 1 else
                                                        {"embeds": embeds}))
