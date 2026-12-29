"""`/help`: a short private starting card chosen for the asker, with the game's topics one pick away.

A game declares its help (`Game.help`, a `Help`): a function that reads, for one request, which starting card fits
the asker in this place (a `Start`: a text key, at most one line pointing at another situation, and the flags its
topics' visibility rules read), and its topics in menu order, each one or more pages of text keys with a rule
saying who sees it. The engine draws the card or a page in the reader's language as one private embed in the game's
colour, with the topic menu under it, ◀ ▶ on a topic of several pages and Back to the starting card.

Nothing is stored. Every press reads the asker's situation again, so a press on an expired panel or after a restart
(routed by its id, engine/discord/recovery.py) draws the same page afresh for whoever pressed it, and a topic the
presser no longer sees gives way to the starting card.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from secrets import token_hex
from typing import Callable, NamedTuple

import discord

from engine.config import GAME, settings
from engine.discord import announcer, sheet_receipts, decision_types, replies
from engine.game import resolve
from engine.launch import current, logger
from engine.storage.connection import get_conn
from engine.text import limits, neutral
from engine.text.i18n import CATALOG, LANGS, Msg, label, render
from engine.text.preferences import get_language, language_from_locale

log = logger(__name__)
BUSY_MS = 300  # the answer is due within Discord's three seconds; a busy database must not hold it
PREFIX = "screen:jhelp:"
_KEY = re.compile(r"[a-z0-9]{1,16}")
_FLAG = re.compile(r"!?[a-z_]{1,32}")
_PAGE_DIGITS = 3
_MAX_PAGES = 10 ** _PAGE_DIGITS
_DRAW_DIGITS = 12
# The menu's id has a part new on every draw: a client keeps a menu's pick while its id is unchanged and sends
# nothing when that entry is picked again (after Back, or a page turn). Ids drawn before it ("m" alone) restore too.
_ADDRESS = re.compile(r"screen:jhelp:(?:(s)|(m)(?::[0-9a-f]{%d})?|p:([a-z0-9]{1,16}):([0-9]{1,%d}))"
                      % (_DRAW_DIGITS, _PAGE_DIGITS))


class Asker(NamedTuple):
    """Who asked, and where: what a game's start function reads."""
    user: int
    channel: int | None
    guild: int | None


@dataclass(frozen=True)
class Start:
    """The starting card for one asker: its text key and parameters, an optional line pointing at another of the
    asker's situations, and the flags the topics' rules read (`Topic.when`)."""
    card: str
    params: Mapping[str, object] = field(default_factory=dict)
    also: str = ""
    also_params: Mapping[str, object] = field(default_factory=dict)
    flags: frozenset[str] | None = frozenset()  # None when the situation could not be read


@dataclass(frozen=True)
class Page:
    """One page of a topic: its text key, an optional subtitle after the topic's heading, and the body's parameters,
    or a function giving them when they depend on loaded content (help is checked before start-up loads anything)."""
    body: str
    title: str = ""
    params: Mapping[str, object] | Callable[[], Mapping[str, object]] = field(default_factory=dict)
    lines: str = ""  # optional parameter to page by whole lines, e.g. a list supplied by the installation


@dataclass(frozen=True)
class Topic:
    """One entry of the topic menu. ``when``: the flag of the asker's `Start` the topic needs, or with a leading ``!``
    the flag it must lack; empty for everyone."""
    key: str
    heading: str
    pages: tuple[Page, ...]
    when: str = ""
    pings: bool = False
    giving: bool = False  # The first page describes the optional Give control.


@dataclass(frozen=True)
class Help:
    command: str     # text key of the command's description
    title: str       # text key of the starting card's title
    colour: int
    start: Callable[[object, Asker], Start]   # (connection, asker) -> Start, read only
    topics: tuple[Topic, ...]


def _ping_help(game, lang):
    key = game.roles.get(game.campaign_gm_role)
    if not key:
        return ""
    if lang == "both":
        return _ping_help(game, "en") + "\n" + _ping_help(game, "zh")
    return neutral.ping_text("help", lang).format(role=render(key, lang))


def check(declared: Help, game=None) -> None:
    """Start-up refuses a help that could not answer as declared."""
    if game is None:
        game = current()
    if not isinstance(declared, Help) or not callable(declared.start):
        raise SystemExit(f"{game.title} /help must be a Help with a start function (engine/discord/help.py).")
    for lang in LANGS:
        _checked(declared.title, lang, "title", limit=limits.TITLE)
        _checked(declared.command, lang, "command")
    keys = [topic.key for topic in declared.topics]
    if len(set(keys)) != len(keys) or not 0 < len(keys) <= limits.OPTIONS:
        raise SystemExit(f"{game.title} /help needs 1 to {limits.OPTIONS} topics with different keys.")
    for topic in declared.topics:
        if not _KEY.fullmatch(topic.key) or not topic.pages or not all(isinstance(p, Page) for p in topic.pages):
            raise SystemExit(f"{game.title} /help topic {topic.key!r} needs a short key (a-z, 0-9) and its pages.")
        if topic.when and not _FLAG.fullmatch(topic.when):
            raise SystemExit(f"{game.title} /help topic {topic.key!r} has an unreadable rule {topic.when!r}.")
        if len(topic.pages) > _MAX_PAGES:
            raise SystemExit(f"/help topic {topic.key!r} exceeds {_MAX_PAGES} pages.")
        for lang in LANGS:
            heading = _checked(topic.heading, lang, "heading", limit=limits.TITLE)
            for page in topic.pages:
                if page.title:
                    _checked(page.title, lang, "subtitle", limit=limits.TITLE - len(heading) - len(" · "))
                if callable(page.params):
                    # The catalogue must already exist. Its content comes later, at command registration.
                    if lang != "both":
                        _checked(page.body, lang, "body", template=True)
                else:
                    room = limits.DESCRIPTION
                    if topic.pings and page is topic.pages[0]:
                        room -= 2 + len(_ping_help(game, lang))
                    if topic.giving and page is topic.pages[0]:
                        for key in ("help_give", "give_disabled"):
                            _checked(page.body, lang, "body", dict(page.params, give=Msg(key)), limit=room)
                    else:
                        _checked(page.body, lang, "body", page.params, limit=room)
    if all(t.when for t in declared.topics):
        raise SystemExit(f"{game.title} /help needs a topic for everyone.")
    if not game.uses("help"):
        raise SystemExit(f"{game.title} needs screen help in operations: /help's controls open it.")


def _checked(key, lang, part, params=None, *, template=False, limit=limits.DESCRIPTION):
    try:
        if template:
            row = CATALOG.get(key)
            text = row[LANGS.index(lang)] if row else None
            if text is None:
                text = neutral.template(key, lang)
        else:
            text = render(key, lang, **(params or {}))
    except (KeyError, IndexError, ValueError, AttributeError, TypeError) as exc:
        raise SystemExit(f"/help cannot render {part} {key!r} in {lang}: {exc}") from None
    if not isinstance(text, str) or not text.strip():
        raise SystemExit(f"/help has a blank {part} ({key!r}, {lang}).")
    if len(text) > limit:
        raise SystemExit(f"/help {part} {key!r} in {lang} exceeds {limit} characters.")
    return text


def shown(topic: Topic, flags) -> bool:
    if not topic.when:
        return True
    if flags is None:
        return False
    return (topic.when[1:] not in flags) if topic.when.startswith("!") else topic.when in flags


def _situation(db_path, it, declared: Help):
    """(language, start). A short wait; a busy database leaves the game's busy line as the card, with the topics for
    everyone, in Discord's language."""
    locale = getattr(it, "locale", None)
    asker = Asker(it.user.id, getattr(it, "channel_id", None), getattr(it, "guild_id", None))
    try:
        with get_conn(db_path) as conn:
            conn.execute(f"PRAGMA busy_timeout={BUSY_MS}")
            return get_language(conn, it.user.id, locale), declared.start(conn, asker)
    except sqlite3.OperationalError as error:
        if (getattr(error, "sqlite_errorcode", 0) & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        log.warning("/help for interaction %s: the database was busy", getattr(it, "id", None))
        return language_from_locale(locale), Start("help_busy", flags=None)


def _pages(topic):
    """Expand an installation's list using the same addresses as authored pages."""
    for page in topic.pages:
        params = page.params() if callable(page.params) else page.params
        if not page.lines:
            yield page, params
            continue
        lines = params[page.lines].split("\n")
        # Count a newline per item. The last line of each page has no trailing newline.
        for group in limits.pages(lines, len(lines), measure=lambda line: len(line) + 1, limit=800 + 1):
            yield page, {**params, page.lines: "\n".join(group)}


def draw(declared: Help, lang: str, start: Start, topic: str | None = None, page: int = 0):
    """The embed and controls of the starting card (``topic`` None, or a topic this asker does not see) or of one
    page of a topic."""
    topics = [t for t in declared.topics if shown(t, start.flags)]
    chosen = next((t for t in topics if t.key == topic), None)
    if chosen is None:
        title = render(declared.title, lang)
        body = render(start.card, lang, **start.params)
        if start.also:
            body += "\n\n" + render(start.also, lang, **start.also_params)
        footer, page = None, 0
    else:
        pages = list(_pages(chosen))
        page = min(max(page, 0), len(pages) - 1)
        at, params = pages[page]
        title = render(chosen.heading, lang) + (f" · {render(at.title, lang)}" if at.title else "")
        if chosen.giving and page == 0:
            params = dict(params, give=Msg("help_give" if settings.DISCORD_GIVE else "give_disabled"))
        body = render(at.body, lang, **params)
        if chosen.pings and page == 0:
            body += "\n\n" + _ping_help(GAME, lang)
        footer = f"{page + 1}/{len(pages)}" if len(pages) > 1 else None
    embed = discord.Embed(title=title, description=body, colour=declared.colour)
    if footer:
        embed.set_footer(text=footer)
    return embed, View(lang, topics, chosen, page, len(pages) if chosen else 0)


class View(announcer.View):
    """The topic menu; on a topic, ◀ ▶ when it has several pages (greyed at either end) and Back."""

    def __init__(self, lang, topics, chosen, page, count):
        super().__init__(timeout=decision_types.TIMEOUT)
        menu = discord.ui.Select(
            placeholder=label("help_pick", lang, limits.PLACEHOLDER), row=0,
            custom_id=f"{PREFIX}m:{token_hex(_DRAW_DIGITS // 2)}",
            options=[discord.SelectOption(label=label(t.heading, lang, limits.OPTION_TEXT), value=t.key)
                     for t in topics])
        menu.callback = self._pick
        self.add_item(menu)
        self.menu = menu
        if chosen is None:
            return
        last = count - 1
        if last:
            self.previous_button = self._button("sheets_previous", "◀️", f"p:{chosen.key}:{max(page - 1, 0)}",
                                                chosen.key, page - 1, lang, disabled=page == 0)
            self.next_button = self._button("sheets_next", "▶️", f"p:{chosen.key}:{min(page + 1, last)}",
                                            chosen.key, page + 1, lang, disabled=page == last)
        self.back_button = self._button("help_back", "↩️", "s", None, 0, lang)

    def _button(self, key, emoji, address, topic, page, lang, *, disabled=False):
        item = discord.ui.Button(label=label(key, lang, limits.BUTTON_LABEL), emoji=emoji, row=1,
                                 custom_id=PREFIX + address, disabled=disabled)

        async def press(it):
            await open_page(it, topic, page)
        item.callback = press
        self.add_item(item)
        return item

    async def _pick(self, it):
        await open_page(it, (self.menu.values or [None])[0], 0)


async def open_page(it, topic: str | None = None, page: int = 0):
    """Draw the starting card or a topic's page for the presser, in place of the panel pressed (a new private
    message for the command itself, or when the panel cannot be edited)."""
    declared = resolve(GAME.help)()
    lang, start = _situation(it.client.db_path, it, declared)
    embed, view = draw(declared, lang, start, topic, page)
    # The native option name remains correct in single-game installations.
    from engine.discord import merged
    enabled = getattr(it.client, "server_games", {}).get(str(it.guild_id), ())
    if enabled and merged.shared_join(it.client, enabled):
        embed.description = re.sub(r"/campaign join [a-z_]+:", f"/campaign join {merged.JOIN_OPTION}:",
                                   embed.description)
    sheet_receipts.private_only()
    await replies.in_place(it, None, view, embed=embed)


async def restore(it, custom):
    """A press no live panel took (it expired, or the bot restarted): the page its id names, drawn again."""
    match = _ADDRESS.fullmatch(custom)
    if not match or it.data.get("component_type") != (3 if match[2] else 2):
        return await replies.refuse(it, "gone", it.client.db_path)
    if match[2]:
        values = it.data.get("values") or [None]
        return await open_page(it, values[0] if isinstance(values[0], str) else None)
    return await open_page(it, match[3], int(match[4] or 0))


def register(bot) -> None:
    if GAME.help is None:
        return
    declared = resolve(GAME.help)()
    # Bootstrap has now loaded content. Check the resulting pages before the command tree is synced.
    for topic in declared.topics:
        if any(callable(p.params) or p.lines for p in topic.pages):
            for index, (page, params) in enumerate(_pages(topic)):
                if index >= _MAX_PAGES:
                    raise SystemExit(f"/help topic {topic.key!r} exceeds {_MAX_PAGES} pages.")
                for lang in LANGS:
                    _checked(page.body, lang, "body", params)

    # Read-only: no sheet changes to deliver, so nothing waits on the outbox either.
    @bot.tree.command(name="help", description=render(declared.command), announce=False)
    async def help_page(interaction: discord.Interaction) -> None:
        await open_page(interaction)


def campaign_start(tx, asker, *, gm, player, draft, default, has_draft):
    """Choose a linked role first, then a draft or a general starting card."""
    from engine.storage.channel_links import linked_channel
    from engine.table import audience

    if link := linked_channel(tx, asker.channel):
        if audience.is_gm(tx, link[0], asker.user):
            return Start(gm)
        if audience.role(tx, link[0], asker.user):
            return Start(player)
    return Start(draft if has_draft(tx, asker.user) else default)
