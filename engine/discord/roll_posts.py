"""Public journal messages, private copies and recent rolls."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from functools import partial
from weakref import WeakValueDictionary

import discord

from engine.config import GAME
from engine.discord import announcer, interactions, limits, replies
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import contracts, results
from engine.table.confirmation import OfferButton
from engine.table.records import About, Display, Viewer
from engine.text.i18n import localize, render

log = logging.getLogger(GAME.logger_name(__name__))
PUBLIC = Viewer("")
PREFIX = "jr:"
TURN = PREFIX + "n:"  # jr:n:<c or p>:<number>:<page>, a page of a roll's buttons on the post or a private copy
_TURN = re.compile(r"jr:n:([cp]):([1-9][0-9]{0,18}):([0-9]{1,9})")
_PAGES_KEPT = 500  # posts whose turned page a redraw keeps, in memory


def code(button, place):
    return PREFIX + ("p:" if place == "private" else "c:") + button.encode()


def decode(custom):
    prefix, mode, value = custom.split(":", 2)
    if prefix + ":" != PREFIX or mode not in ("c", "p"):
        raise ValueError("Invalid roll control")
    button = OfferButton.decode(value)
    if button.about.kind == "contest" and button.key != "answer":
        raise ValueError("Invalid invitation")
    return button, "private" if mode == "p" else "channel"


class Controls(announcer.View):
    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


def _display(tx, state, viewer, place, size, lang):
    item = contracts.show_result(tx, state, viewer, place, size)
    if (not isinstance(item, Display) or type(item.colour) is not int or not 0 <= item.colour <= 0xffffff
            or not isinstance(item.lines, tuple) or not isinstance(item.fields, tuple)
            or any(not isinstance(pair, tuple) or len(pair) != 2 for pair in item.fields)):
        raise TypeError("Malformed show_result display")
    text = (item.title, *item.lines, *(v for pair in item.fields for v in pair), item.footer)
    if not all(isinstance(v, str) for v in text) or not any(v.strip() for v in text):
        raise ValueError("show_result needs text")
    embed = discord.Embed(title=localize(item.title, lang), colour=item.colour,
                          description="\n".join(localize(line, lang) for line in item.lines))
    for name, value in item.fields:
        embed.add_field(name=localize(name, lang), value=localize(value, lang), inline=False)
    embed.set_footer(text=localize(item.footer, lang))
    return embed


def _viewer(tx, record):
    owned = tx.execute("SELECT character_id FROM characters WHERE character_id=? AND owner=?",
                       (record.character, record.roller)).fetchone()
    return Viewer(record.roller, owned[0] if owned else None)


class Posts:
    def __init__(self, it, press):
        self.it = it
        self.path = it.client.db_path
        self.channel = str(it.channel_id)
        self.user = str(it.user.id)
        self.lang = replies.language(self.path, it)
        self.press = press

    def _choices(self, tx, buttons, about, viewer, place, now):
        warning = ""
        try:
            offers = results.offers_for(tx, about, viewer, place, now, self.channel)
        except results.DuplicateOfferKey as exc:
            log.exception("Invalid buttons for request %s", self.it.id)
            offers = exc.available
            warning = render("jr_choices", self.lang)
        for offer in offers:
            custom = code(OfferButton.shown(about, offer), place)
            item = discord.ui.Button(label=localize(offer.label, self.lang), custom_id=custom)
            item.callback = partial(self.press, custom=custom)
            buttons.append(item)
        return warning

    def _paged(self, view, buttons, number, place, page):
        """The buttons, a page at a time when one message cannot hold them all, with arrows between pages."""
        # A label is a name, not a list; two different choices never read the same once fitted.
        for item, text in zip(buttons, limits.distinct([b.label for b in buttons], limits.BUTTON_LABEL, separators=())):
            item.label = text
        windows = (limits.pages(buttons, limits.CONTROLS) if len(buttons) <= limits.CONTROLS
                   else limits.pages(buttons, limits.CONTROLS - 2))
        page = min(page, len(windows) - 1)
        for item in windows[page]:
            view.add_item(item)
        for key, to in (("sheets_previous", page - 1), ("sheets_next", page + 1)):
            if 0 <= to < len(windows):
                custom = f"{TURN}{'p' if place == 'private' else 'c'}:{number}:{to}"
                item = discord.ui.Button(label=render(key, self.lang), custom_id=custom)
                item.callback = partial(self.press, custom=custom)
                view.add_item(item)

    def draw(self, number, *, public=False, follow=False, page=0):
        """Both numbers resolve to the same comparison. Only the viewer's side gets full detail."""
        with get_conn(self.path) as tx, one_tx(tx, dry=True):
            if not tx.execute("SELECT 1 FROM tests WHERE test_id=? AND channel=?", (number, self.channel)).fetchone():
                return None
            replacement = tx.execute("SELECT test_id FROM tests WHERE replaces=? AND channel=?",
                                     (number, self.channel)).fetchone()
            while follow and replacement:
                number = replacement[0]
                replacement = tx.execute("SELECT test_id FROM tests WHERE replaces=? AND channel=?",
                                         (number, self.channel)).fetchone()
            now = int(time.time())
            state = results.position(tx, About("test", number), now)
            if not state.histories:
                raise results.Unreadable(number)
            match = state.contest
            own = next((t for t in state.histories if t.roller == self.user), None)
            side = state.test if public else own
            place = "channel" if public else "private"
            viewer = _viewer(tx, side) if side else Viewer(self.user)
            if match:
                state = results.position(tx, About("contest", match.id), now)
            private = not public and own is not None
            embed = _display(tx, state, viewer if private else PUBLIC, "private" if private else "channel",
                             "full" if private else "post", self.lang)
            if not state.reads:
                return dict(content=None, embed=embed, view=None, allowed_mentions=discord.AllowedMentions.none())
            view = Controls(timeout=900)
            warnings, buttons = [], []
            if replacement:
                warnings.append(render("jr_replaced", self.lang, id=replacement[0]))
            elif side:
                warnings.append(self._choices(tx, buttons, About("test", side.id), viewer, place, now))
            if match and match.state == "open" and (public or not own):
                warnings.append(self._choices(tx, buttons, About("contest", match.id),
                                              PUBLIC if public else viewer, place, now))
            self._paged(view, buttons, number, place, page)
            return dict(content=next(filter(None, warnings), None), embed=embed,
                        view=view if view.children else None, allowed_mentions=discord.AllowedMentions.none())

    def _lock(self):
        """One per channel: a read and the edit it makes finish before another read of that channel's rolls."""
        bot = self.it.client
        if not hasattr(bot, "roll_edits"):
            bot.roll_edits = WeakValueDictionary()
        return bot.roll_edits.setdefault(self.channel, asyncio.Lock())

    def _pages(self):
        """The page each turned public post shows, so that a redraw keeps it (kept in memory only)."""
        bot = self.it.client
        if not hasattr(bot, "roll_pages"):
            bot.roll_pages = {}
        return bot.roll_pages

    async def turn(self, custom):
        """An arrow redraws the message it is on at another page of the same roll's buttons. A private copy
        keeps its text (the roll's number, or why it was sent privately)."""
        match = _TURN.fullmatch(custom)
        if not match:
            return await replies.private(self.it, render("jr_denied", self.lang))
        public, number, page = match[1] == "c", int(match[2]), int(match[3])
        async with self._lock():
            data = self.draw(number, public=public, page=page)
            if data is None:
                with get_conn(self.path) as tx:
                    exists = tx.execute("SELECT 1 FROM tests WHERE test_id=?", (number,)).fetchone()
                return await replies.private(self.it, render("jr_channel" if exists else "jr_missing", self.lang))
            message = getattr(self.it, "message", None)
            if not public:
                warning, text = data.pop("content"), getattr(message, "content", None)
                if warning and text and warning not in text:
                    data["content"] = limits.fit(text + "\n" + warning, limits.MESSAGE)
                elif warning and not text:
                    data["content"] = warning
            sent = await self.it.response.edit_message(**data)
            if public:                      # the page a redraw keeps, once the post shows it
                pages = self._pages()
                pages.pop((self.channel, getattr(message, "id", None)), None)
                pages[self.channel, getattr(message, "id", None)] = page
                while len(pages) > _PAGES_KEPT:
                    pages.pop(next(iter(pages)))
            return sent

    async def recent(self):
        with get_conn(self.path) as tx, one_tx(tx, dry=True):
            rows = tx.execute("SELECT test_id FROM tests WHERE roller=? AND channel=? "
                              "ORDER BY test_id DESC LIMIT 10", (self.user, self.channel)).fetchall()
            lines = [render("jr_recent", self.lang) if rows else render("jr_empty", self.lang)]
            now = int(time.time())
            for number, in rows:
                try:
                    state = results.position(tx, About("test", number), now)
                    if not state.histories:
                        raise results.Unreadable(number)
                    item = _display(tx, state, _viewer(tx, state.test or state.histories[0]), "private", "line", self.lang)
                    text = item.description or item.title or item.footer.text
                    if not text:
                        raise results.Unreadable(number)
                except Exception:
                    log.exception("Could not read roll %s for request %s", number, self.it.id)
                    text = render("jr_unknown", self.lang)
                lines.append(f"#{number} · {text}")
        return await replies.private(self.it, "\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    async def private(self, number, notice="", *, saved=False, follow=False):
        try:
            data = self.draw(number, follow=follow)
        except Exception:
            if saved:
                raise
            log.exception("Could not read roll %s for request %s", number, self.it.id)
            return await replies.private(self.it, render("jr_unknown", self.lang))
        if data is None:
            if saved:
                raise ValueError("Missing committed result")
            with get_conn(self.path) as tx:
                exists = tx.execute("SELECT 1 FROM tests WHERE test_id=?", (number,)).fetchone()
            return await replies.private(self.it, render("jr_channel" if exists else "jr_missing", self.lang))
        text = notice or render("roll_footer", self.lang, id=number)
        text = "\n".join(filter(None, (text, data.pop("content"))))
        try:
            sent = await replies.private(self.it, text, log_failure=not saved, **data)
        except (OSError, discord.HTTPException):
            if saved:
                raise
            log.exception("Could not deliver roll %s for request %s", number, self.it.id)
            sent = None
        if sent is None and not saved:
            return await replies.private(self.it, render("jr_unknown", self.lang))
        return sent

    async def publish(self, number, match, *, from_private):
        data = self.draw(number, public=True)
        if not data:
            raise ValueError("Missing committed result")
        it = self.it
        if data["view"] is None:
            del data["view"]
        try:
            sent = await interactions.send_public(it, from_private=from_private, **data)
        except (discord.HTTPException, OSError):
            notice = render("jr_private", self.lang, id=number)
            if await self.private(number, notice, saved=True) is None:
                raise RuntimeError("Private roll delivery failed")
            return
        message = getattr(sent, "resource", sent)
        if message is None:
            message = await it.original_response()
        if (getattr(getattr(message, "flags", None), "ephemeral", False)
                or str(getattr(message, "channel_id", it.channel_id)) != self.channel):
            raise RuntimeError("Unexpected roll destination")
        if not results.note_post(self.path, match, number, self.channel, str(message.id)):
            raise RuntimeError("Could not associate the roll message")
        if match is None:
            # A private press can advance or replace the initial reading while
            # we wait for Discord, before any redraw can find this message.
            with get_conn(self.path) as tx:
                moved = tx.execute("""
                    SELECT 1 FROM test_versions WHERE test_id=? AND version>1
                    UNION ALL SELECT 1 FROM tests WHERE replaces=? LIMIT 1
                """, (number, number)).fetchone()
            if moved:
                await self.redraw(number, saved=True)

    async def redraw(self, number, *, saved=False, controls_only=False):
        # Serialize edits so a slow edit of an earlier reading cannot finish last.
        async with self._lock():
            with get_conn(self.path) as tx:
                row = tx.execute("SELECT contest_id, post FROM tests WHERE test_id=? AND channel=?",
                                 (number, self.channel)).fetchone()
                if not row:
                    return
                match = results.contest(tx, row[0], int(time.time())) if row[0] else None
                targets = ((match.first, match.first_post), (match.second, match.second_post)) if match else (
                    (number, row[1]),)
            failed = False
            for side, post in targets:
                if not post or (controls_only and side != number):
                    continue
                try:
                    data = self.draw(side, public=True, page=self._pages().get((self.channel, int(post)), 0))
                except Exception:
                    log.exception("Could not redraw roll %s on post %s for request %s", side, post, self.it.id)
                    failed = True
                    continue
                try:
                    channel = getattr(self.it, "channel", None)
                    if data and hasattr(channel, "get_partial_message") and str(channel.id) == self.channel:
                        if controls_only:
                            data = {"view": data["view"]}
                        await channel.get_partial_message(int(post)).edit(**data)
                    else:
                        failed = True
                except (discord.HTTPException, OSError, LookupError):
                    failed = True
                except Exception:
                    log.exception("Could not edit post %s for request %s", post, self.it.id)
                    failed = True
        if failed and saved:
            await replies.private(self.it, render("jr_update_failed", self.lang, id=number))

    async def committed(self, outcome, *, new, confirm, place):
        number = outcome.tests[0]
        if confirm:
            await interactions._dismiss(self.it, interactions._saved(outcome, self.lang))
        if outcome.status == "replayed":
            if await self.private(number, saved=True) is None:
                raise RuntimeError("Private roll reply failed")
            return
        with get_conn(self.path) as tx:
            previous, = tx.execute("SELECT CASE WHEN request=? THEN replaces END FROM tests WHERE test_id=?",
                                   (str(self.it.id), number)).fetchone()
        if new or previous:
            match = outcome.contests[0] if outcome.contests else None
            try:
                await self.publish(number, match, from_private=bool(confirm) or place == "private")
            finally:
                if match:
                    await self.redraw(number, saved=True)
                if previous:
                    await self.redraw(previous, saved=True)
        else:
            try:
                if await self.private(number, saved=True) is None:
                    raise RuntimeError("Private roll reply failed")
            finally:
                await self.redraw(number, saved=True)
