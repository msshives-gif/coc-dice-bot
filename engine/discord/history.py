"""A private campaign history page and its stored undo decision."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
import logging
import re
from secrets import token_hex

import discord

from engine.config import GAME
from engine.discord import action_groups, announcer, sheet_receipts, decisions, decision_types, replies
from engine.errors import CharacterError
from engine.game import resolve
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.text import limits
from engine.text.i18n import label, render

log = logging.getLogger(__name__)
PAGE = 15
BODY = 3900  # reserve the rest of the description for the range in both languages
PREFIX = "screen:jh:"
_ADDRESS = re.compile(r"screen:jh:([bronp])((?::[0-9a-f]{1,16}){5})")
_MENU = re.compile(r"screen:jh:m((?::[0-9a-z]{1,13}){5}):[0-9a-f]{12}")
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _base36(n):
    if n < 0:
        raise ValueError(f"no base 36 digits for a negative number: {n}")
    digits = ""
    while True:
        n, digit = divmod(n, 36)
        digits = _DIGITS[digit] + digits
        if not n:
            return digits


@dataclass(frozen=True)
class Place:
    viewer: int
    channel: int | None
    campaign: int
    character: int | None
    start: int = 0

    def _parts(self):
        return (self.viewer, self.channel, self.campaign, self.character, self.start)

    def address(self, action):
        return PREFIX + action + "".join(f":{int(n or 0):x}" for n in self._parts())

    def menu(self):
        """The row menu's ID, new on every draw: a client keeps a menu's pick while its ID is unchanged and sends
        nothing when that row is picked again (after Cancel). The five numbers in base 36 leave room for the new
        part within BARE_LIMIT. Panels drawn before it carry address("p")."""
        return PREFIX + "m" + "".join(":" + _base36(int(n or 0)) for n in self._parts()) + ":" + token_hex(6)


@dataclass(frozen=True)
class Line:
    number: int
    text: str
    option: str | None = None  # None for a line that cannot be undone
    detail: str = ""


@dataclass(frozen=True)
class Reading:
    name: str
    lines: tuple[Line, ...]
    context: object = None
    people: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Browser:
    feed: Callable       # (tx, place, lang, limit) -> Reading, already filtered for this viewer
    back: Callable       # (interaction, path, place, lang) -> the game's host card and view
    save: Callable        # (tx, place, lang, line, context, previous, prompt, guild, terms) -> decision key
    warning: Callable    # (tx, place, line, lang) -> (extra prompt text, terms to save)
    followups: Callable  # (interaction, path, decision, lang, detail) -> ordered deliveries


def _browser():
    return resolve(GAME.history_browser)()


def _pages(lines):
    return limits.pages(lines, PAGE, measure=lambda line: len(line.text) + 1, limit=BODY)


def _previous(lines):
    """Rebuild earlier boundaries in one pass, outside any write transaction."""
    starts = []
    offset = 0
    for page in _pages(lines):
        if page:
            starts.append(offset)
            offset += len(page)
    return tuple(starts)


def panel(path, place, lang, previous=None):
    with get_conn(path) as tx:
        skip = place.start if previous is None else 0
        reading = _browser().feed(tx, replace(place, start=place.start - skip), lang,
                                  min(2**63 - 1, skip + PAGE + 1))
        if place.start and len(reading.lines) <= skip:
            place, previous, skip = replace(place, start=0), (), 0
            reading = _browser().feed(tx, place, lang, PAGE + 1)
        if previous is None:
            previous = _previous(reading.lines[:skip])
        pages = _pages(reading.lines[skip:])
        lines, older = pages[0], len(pages) > 1
    body = limits.fit("\n".join(line.text for line in lines), BODY, separators=()) or render("history_empty", lang)
    if place.start or older:
        body += "\n\n" + render("history_range", lang, page=len(previous) + 1,
                                first=place.start + 1, last=place.start + len(lines))
    card = discord.Embed(title=label("history_title", lang, limits.TITLE, name=reading.name),
                         description=body, color=discord.Color.dark_purple())
    return card, View(path, place, lang, lines, previous, older, reading.people)


def _option(line, people):
    text = re.sub(r"<@!?(\d+)>", lambda m: people.get(m[1], "@" + m[1][-4:]), line.option)
    return discord.SelectOption(label=text.replace("**", "").replace("_", "")[:limits.OPTION_TEXT],
                                value=str(line.number))


class View(announcer.View):
    def __init__(self, path, place, lang, lines, previous, older, people):
        super().__init__(timeout=decision_types.TIMEOUT)
        self.path, self.place, self.lang, self.previous = path, place, lang, previous
        options = [_option(line, people) for line in lines if line.option is not None]
        if options:
            menu = discord.ui.Select(placeholder=label("history_pick", lang, limits.PLACEHOLDER),
                                     row=0, options=options, custom_id=place.menu())
            menu.callback = self._pick
            self.add_item(menu)
            self.revert_select = menu

        def button(action, key, emoji, row, target=place, prev=previous, disabled=False):
            item = discord.ui.Button(label=label(key, lang, limits.BUTTON_LABEL), emoji=emoji, row=row,
                                     custom_id=target.address(action), disabled=disabled)
            item.callback = partial(_press, path=path, place=target, action=action, previous=prev)
            self.add_item(item)
            return item

        button("r", "history_refresh", "🔄", 1)
        button("b", "history_back", "⬅️", 1)
        if place.start or older:
            self.newer_button = button("n", "history_newer", "◀️", 2,
                                       replace(place, start=previous[-1] if previous else 0),
                                       previous[:-1], not place.start)
            self.older_button = button("o", "history_older", "▶️", 2,
                                       replace(place, start=place.start + len(lines)),
                                       previous + (place.start,), not older)

    async def _pick(self, it):
        await _press(it, path=self.path, place=self.place, action="p", previous=self.previous,
                     values=self.revert_select.values)


async def restore(it, custom):
    path = it.client.db_path
    match, menu = _ADDRESS.fullmatch(custom), _MENU.fullmatch(custom)
    action, numbers, base = (match[1], match[2], 16) if match else ("p", menu[1], 36) if menu else (None, "", 0)
    if not action or it.data.get("component_type") != (3 if action == "p" else 2):
        return await replies.refuse(it, "gone", path)
    viewer, channel, campaign, character, start = (int(n, base) for n in numbers[1:].split(":"))
    if not viewer or not 0 < campaign < 2**63 or max(viewer, channel, character, start) >= 2**63:
        return await replies.refuse(it, "gone", path)
    place = Place(viewer, channel or None, campaign, character or None, start)
    return await _press(it, path=path, place=place, action=action, values=it.data.get("values"))


async def open_panel(it, path, place):
    return await _press(it, path=path, place=place, action="open", previous=() if not place.start else None)


async def _press(it, *, path, place, action, previous=None, values=None):
    about = audience.About(actor=place.viewer, channel=place.channel, campaign=place.campaign, private=True)
    if not await replies.admit(it, audience.ACTOR_IF_GM, about, path, channel=True):
        return
    if previous is None and place.start and not it.response.is_done():
        await it.response.defer()
    lang = replies.language(path, it)
    try:
        if action == "b":
            card, view = _browser().back(it, path, place, lang)
        elif action == "p":
            if not values or len(values) != 1:
                return await replies.refuse(it, "gone", path)
            value = str(values[0])
            if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) >= 2**63:
                return await replies.refuse(it, "gone", path)
            with get_conn(path) as conn:
                if previous is None:
                    previous = (_previous(_browser().feed(conn, replace(place, start=0), lang, place.start).lines)
                                if place.start else ())
                with one_tx(conn) as tx:
                    reading = _browser().feed(tx, place, lang, 1, event=int(value))
                    chosen = next((line for line in reading.lines if line.option and str(line.number) == value), None)
                    if chosen:
                        warning, terms = _browser().warning(tx, place, chosen, lang)
                        prompt = render("history_confirm", lang, line=chosen.detail)
                        if warning:
                            prompt += "\n" + warning
                        key = _browser().save(tx, place, lang, chosen, reading.context, previous, prompt,
                                              it.guild_id, terms)
            if not chosen:
                card, view = panel(path, place, lang, previous)
                return await replies.in_place(it, render("action_changed", lang), view, embed=card)
            ask = decisions.read(path, key)
            card = discord.Embed(description=limits.fit(prompt, 4000, separators=()), color=discord.Color.orange())
            view = decisions.attach(announcer.View(timeout=decision_types.TIMEOUT), path, ask, lang, viewer=place.viewer, row=0)
        else:
            card, view = panel(path, place, lang, previous)
    except CharacterError as error:
        return await replies.reply_error(it, error, path)
    sheet_receipts.private_only()
    return await replies.in_place(it, None, view, embed=card)


async def complete(it, path, ask, lang, done, *, start, previous):
    """A failed private redraw must not suppress the committed post or its follow-ups."""
    place = Place(int(ask.user), int(ask.channel or 0) or None, ask.campaign, ask.character, start)
    if not done:
        sheet_receipts.private_only()
    text = done.lines if done else render("history_cancelled", lang)
    try:
        card, view = panel(path, place, lang, tuple(previous))
        await replies.in_place(it, text, view, embed=card)
    except Exception:
        log.exception("Unable to restore history after decision %s", ask.key)
        await replies.private(it, text)
    if done:
        followups = partial(_browser().followups, it, path, ask, lang)
        await action_groups.deliver_followups(it, path, done.result, followups)
