"""Public journal messages, private copies and recent rolls."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import replace
from functools import partial

import discord

from engine.config import GAME
from engine.game import resolve
from engine.discord import action_groups, announcer, cards, confirm as confirmation, delivery, interactions, replies
from engine.discord.campaign_screen import text as campaign_text
from engine.text import limits
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, contracts, results
from engine.table.confirmation import OfferButton
from engine.table.records import About, Viewer
from engine.text.i18n import localize, render

log = logging.getLogger(GAME.logger_name(__name__))
PUBLIC = Viewer("")
PREFIX = "jr:"
TURN = PREFIX + "n:"  # jr:n:<c or p>:<number>:<page>, a page of a roll's buttons on the post or a private copy
_TURN = re.compile(r"jr:n:([cp]):([1-9][0-9]{0,18}):([0-9]{1,9})")
_PAGES_KEPT = 500  # posts whose turned page a redraw keeps, in memory
NOTICE_WHYS = ("expired", "closed", "already_answered", "out_of_date")  # refusals answered with the private copy


def code(button, place):
    return PREFIX + ("p:" if place == "private" else "c:") + button.encode()


def decode(custom):
    prefix, mode, value = custom.split(":", 2)
    if prefix + ":" != PREFIX or mode not in ("c", "p"):
        raise ValueError("Invalid roll control")
    button = OfferButton.decode(value)
    if button.about.kind == "contest" and button.key != "answer" and not button.key.startswith(results.KIND):
        raise ValueError("Invalid invitation")
    return button, "private" if mode == "p" else "channel"


def _rows(items, *, arrows):
    """Answers on rows of their own, apart from the roller's controls, when both fit on one message; else as
    Discord lays them out."""
    groups = [[i for i in items if getattr(i, "group", "own") == g] for g in ("answer", "own")]
    if any(item.row is not None for item in items):
        if (all(item.row is not None for item in items)
                and all(sum(item.row == row for item in items) <= limits.ROW_WIDTH for row in range(limits.ROWS))):
            return None
        # Mixed or overfull declarations can crowd out a later button. Use automatic rows.
        for item in items:
            item.row = None
    if not all(groups):
        return None
    need = sum(-(-len(g) // limits.ROW_WIDTH) for g in groups) + bool(arrows)
    if need > limits.ROWS:
        return None
    row = 0
    for group in groups:
        for n, item in enumerate(group):
            item.row = row + n // limits.ROW_WIDTH
        row += -(-len(group) // limits.ROW_WIDTH)
    return row  # the next free row, for the page arrows


class Controls(announcer.View):
    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


def _private_text(notice, content):
    """A private copy's text: its one-line notice whole, then the game's line and any warning, in one message."""
    rest = limits.fit(content, limits.MESSAGE - len(notice) - 1) if content and notice else content
    return "\n".join(filter(None, (notice, rest)))


def _viewer(tx, record):
    owned = tx.execute("SELECT character_id FROM characters WHERE character_id=? AND owner=?",
                       (record.character, record.roller)).fetchone()
    return Viewer(record.roller, owned[0] if owned else None)


def original(it, tx, number):
    """Only the public address in this channel can ever become an edit target."""
    dest = str(it.channel_id)
    mid = results.post_id(tx, number, dest)
    if mid is None:
        return None
    return public_message(it, dest, mid)


def public_message(it, dest, mid):
    """Resolve a saved public address in its original channel."""
    channel = getattr(it, "channel", None)
    if str(it.channel_id) != dest:
        raise LookupError("Different roll channel")
    if not hasattr(channel, "get_partial_message"):
        lookup = getattr(getattr(it, "client", None), "get_partial_messageable", None)
        channel = lookup(it.channel_id) if lookup else None
    if not hasattr(channel, "get_partial_message") or str(channel.id) != dest:
        raise LookupError("Unavailable roll channel")
    return channel.get_partial_message(int(mid))


def public_address(channel, message):
    """Check the returned message against the intended destination of a public send."""
    dest = getattr(getattr(message, "channel", None), "id", None) or getattr(message, "channel_id", channel)
    if (getattr(getattr(message, "flags", None), "ephemeral", False) or str(dest) != str(channel)
            or not getattr(message, "id", None) or dest is None):
        return None
    return str(dest), str(message.id)


def remember(path, channel, number, message, match=None, **metadata):
    """Called only for the result of a public send, never a copy or a recovery."""
    address = public_address(channel, message)
    if not address or not results.note_post(path, match, number, *address, **metadata):
        raise RuntimeError("Could not associate the roll message")


def invitation(match, viewer, own, public, tx):
    """The public card includes the respondent's controls even when posted by the starter."""
    if not match:
        return False
    named = match.may != audience.OTHERS
    answerer = named and not public and viewer.user in results.answerer(tx, match)[1]
    return ((match.state == "open" and (public or not own or answerer))
            or (match.state == "expired" and (public or results.may_settle(tx, match, viewer.user))))


def _windows(buttons, notes, room, lang):
    """Pack a linked explanation and its button together. Repeat common controls when they fit."""
    linked = {b.link: b for b in buttons if getattr(b, "link", None)}
    common = tuple(b for b in buttons if not getattr(b, "link", None))
    pairs = []
    for note in notes:
        item = linked.get(note[:2]) if isinstance(note, tuple) else None
        text = localize(note[2] if isinstance(note, tuple) else note, lang)
        if item and item.disabled:
            text += " · " + item.reason
        pairs.append((text, item))
    size = limits.CONTROLS
    if len(buttons) <= size and sum(len(line) + 1 for line, _ in pairs) <= room:
        return [(buttons, [line for line, _ in pairs])]
    size -= 2
    pages = []
    if len(common) >= size and pairs or len(common) > size:
        pages.extend((group, ()) for group in limits.pages(common, size))
        common = ()
        if not pairs:
            return pages
    for group in limits.pages(pairs, max(1, size - len(common)), measure=lambda p: len(p[0]) + 1, limit=room):
        items = common + tuple(item for _, item in group if item is not None)
        pages.append((items, [line for line, _ in group]))
    return pages


class Posts:
    def __init__(self, it, press):
        self.it = it
        self.path = it.client.db_path
        self.channel = str(it.channel_id)
        self.user = str(it.user.id)
        self.lang = replies.language(self.path, it)
        self.press = press

    def _choices(self, tx, buttons, about, viewer, place, now, *, group="own", named_only=False, links=()):
        warning = ""
        try:
            declined = []
            offers = results.offers_for(tx, about, viewer, place, now, self.channel, declined=declined, display=True)
            offers += tuple(o for o in declined if (about.id, o.key) in links or results.unlinked(o.unavailable))
        except results.DuplicateOfferKey as exc:
            log.exception("Invalid buttons for request %s", self.it.id)
            offers = exc.available
            warning = render("jr_choices", self.lang)
        for offer in action_groups.primary(offers):
            if named_only and offer.may not in results.NAMED_AUDIENCES:
                continue
            address = partial(code, place=place)
            if about.kind == "contest" and offer.key.startswith(results.KIND):
                item = action_groups.answer_control(offer, self.lang, self.press, about=about, address=address)
            else:
                item = action_groups.control(offer, about, self.lang, address, self.press)
            # Another person's controls (a contest's answers, a named follow-up) keep rows apart from the roller's.
            item.group = "answer" if offer.may in results.NAMED_AUDIENCES else group
            item.record = offer.sheet if offer.may in results.NAMED_AUDIENCES else viewer.character
            if offer.show_unavailable and offer.unavailable is not None:
                item.disabled = True
            if results.unlinked(offer.unavailable):
                item.disabled = True
                warning = interactions.reason(offer.unavailable, self.lang, roll=True)
            if (about.id, offer.key) in links:
                item.link = (about.id, offer.key)
                if offer.unavailable is not None:
                    item.disabled = True
                    item.reason = interactions.reason(offer.unavailable, self.lang, roll=True)
            buttons.append(item)
        return warning

    def _paged(self, view, buttons, number, place, page, notes, room):
        """The buttons, a page at a time when one message cannot hold them all, with arrows between pages."""
        # A label is a name, not a list; two different choices never read the same once fitted.
        for item, text in zip(buttons, limits.distinct([b.label for b in buttons], limits.BUTTON_LABEL, separators=())):
            item.label = text
        windows = _windows(buttons, notes, room, self.lang)
        count = len(windows)
        page = min(page, count - 1)
        items, shown = windows[page]
        free = _rows(items, arrows=count > 1)
        for item in items:
            view.add_item(item)
        for key, to in (("sheets_previous", page - 1), ("sheets_next", page + 1)):
            if 0 <= to < count:
                custom = f"{TURN}{'p' if place == 'private' else 'c'}:{number}:{to}"
                item = discord.ui.Button(label=render(key, self.lang), custom_id=custom, row=free)
                item.callback = partial(self.press, custom=custom)
                view.add_item(item)
        return shown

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
            place = "channel" if public else "private"
            if GAME.commands.cast_actions and not results.readable(tx, number, self.user, place):
                return None
            now = int(time.time())
            state = results.position(tx, About("test", number), now)
            if not state.histories:
                raise results.Unreadable(number)
            match = state.contest
            if GAME.commands.cast_actions and not results.visible(state.histories, self.user, place, tx=tx):
                return None
            owned = [t for t in state.histories if t.roller == self.user]
            own = next((t for t in owned if t.id == number), owned[0] if owned else None)
            side = state.test if public else own
            viewer = _viewer(tx, side) if side else Viewer(self.user)
            if match:
                state = results.position(tx, About("contest", match.id), now)
            # A private copy needs the full comparison, even for a viewer who rolled neither side.
            state = replace(state, post=number if public else None)
            # A private reader can be responsible for a record without having rolled either test.
            size = "full" if not public and own is not None else "post"
            card = contracts.show_result(tx, state, PUBLIC if public else viewer, place, size)
            embed = cards.draw(card, self.lang)
            line = localize(card.content, self.lang) if card.content else None
            # Even an older reading with no live choices can have a public copy to recover.
            secret = None
            if not public and GAME.commands.cast_actions:
                secret = next((t for t in state.histories if t.id == number and t.visibility == "concealed"), None)
            if not state.reads and not (secret and results.reveal_address(tx, number)):
                return dict(content=limits.fit(line, limits.MESSAGE) if line else None, embed=embed, view=None,
                            allowed_mentions=discord.AllowedMentions.none())
            view = Controls(timeout=900)
            warnings, buttons = [], []
            if secret:
                campaign = secret.campaign
                again = bool(results.reveal_address(tx, number))
                if not again or (results.active(tx, campaign) and audience.is_gm(tx, campaign, self.user)):
                    why = results.reveal_refusal(tx, number, campaign, self.channel, self.user, again=again)
                    buttons.append(self._publication(number, campaign, again=again, disabled=bool(why)))
                    note = "secret_retry" if again else "secret_private"
                    warnings.append(self._publication_text(why or note))
            links = {n[:2] for n in card.notes if isinstance(n, tuple)}
            if replacement:
                warnings.append(render("jr_replaced", self.lang, id=replacement[0]))
            elif side:
                warnings.append(self._choices(tx, buttons, About("test", side.id), viewer, place, now, links=links))
                if public and side.visibility == "public" and GAME.commands.post_controls:
                    buttons.extend(resolve(GAME.commands.post_controls)(tx, side))
            # An open contest's answers for those who are not a side; once a contest that names its answerer has
            # expired, its settling for those authorized (and on the public post, where anyone sees what it offers).
            named = match is not None and match.may != audience.OTHERS
            if invitation(match, viewer, own, public, tx):
                answers = []
                warnings.append(self._choices(tx, answers, About("contest", match.id), PUBLIC if public else viewer,
                                              place, now, group="answer" if named else "own"))
                if named:  # a contest that names its answerer: its answers come first, on rows of their own
                    buttons[:0] = answers
                else:
                    buttons.extend(answers)
            if named and match.state == "open" and not public and results.may_settle(tx, match, self.user):
                # The closer's "no answer" exists but waits for time to run out: greyed on their private copy.
                # On the public post it stays hidden, an exception to greying: beside the answerer's own buttons
                # a greyed control of someone else's would read as theirs.
                item = discord.ui.Button(label=render("jr_unanswered_wait", self.lang), disabled=True,
                                         custom_id=f"{PREFIX}x:{match.id}")
                item.group = "answer"
                buttons.insert(0, item)
            if not public and not replacement:
                # Personal controls belong to one test. Named actions can sit on either side.
                for other in state.histories:
                    if other != side:
                        warnings.append(self._choices(tx, buttons, About("test", other.id), viewer, place, now,
                                                      named_only=True, links=links))
                records = {t.character for t in owned if t.character is not None}
                records.update(b.record for b in buttons if getattr(b, "record", None))
                if named and len(records) > 1:
                    for item in buttons:
                        row = tx.execute("SELECT name FROM characters WHERE character_id=?",
                                         (getattr(item, "record", None),)).fetchone()
                        if row:
                            item.label = f"{limits.fit(row[0], 16)} · {item.label}"
            if not replacement and GAME.commands.roll_controls:
                notice = resolve(GAME.commands.roll_controls)(tx, state, PUBLIC if public else viewer, place, buttons)
                if notice:
                    warnings.insert(0, notice)
            # Reserve space for a private notice. The card stays visible on every page.
            fixed = "\n".join(filter(None, (line, next(filter(None, warnings), None))))
            room = max(1, limits.MESSAGE - len(fixed) - 250)
            shown = self._paged(view, buttons, number, place, page, card.notes, room)
            content = limits.fit("\n".join(filter(None, (fixed, *shown))), limits.MESSAGE)
            return dict(content=content or None, embed=embed,
                        view=view if view.children else None, allowed_mentions=discord.AllowedMentions.none())

    def _notice(self, number, text):
        """The fixed notice a private copy of roll ``number`` begins with, whole (in two languages it may take two
        lines): the roll's number, why it came privately, or why a press was refused. None when it begins with
        none of them."""
        for notice in (render("roll_footer", self.lang, id=number), render("jr_private", self.lang, id=number),
                       *(interactions.reason(why, self.lang, roll=True) for why in NOTICE_WHYS)):
            if text == notice or text.startswith(notice + "\n"):
                return notice
        return None

    def _lock(self, post):
        return delivery.edit_lock(self.path, self.channel, post)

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
        message = getattr(self.it, "message", None)
        mid = getattr(message, "id", None)
        private = getattr(getattr(message, "flags", None), "ephemeral", None)
        if private is not (not public):
            return await replies.refuse(self.it, "not_yours", self.path, audience=audience.ACTOR)
        async with delivery.card_edit(self.it, self.path, self.channel) as edit:
            if public:
                with get_conn(self.path) as tx:
                    target = results.post_id(tx, number, self.channel)
                if not target or target != str(mid):
                    return await replies.refuse(self.it, "not_yours", self.path, audience=audience.ACTOR)
            data = self.draw(number, public=public, page=page)
            if data is None:
                with get_conn(self.path) as tx:
                    exists = self._elsewhere(tx, number)
                return await replies.private(self.it, render("jr_channel" if exists else "jr_missing", self.lang))
            message = getattr(self.it, "message", None)
            if not public:                  # the copy's fixed notice stays whole; the rest is replaced
                fresh, text = data.pop("content"), getattr(message, "content", None) or ""
                notice = self._notice(number, text)
                if notice is not None:
                    shown = _private_text(notice, fresh)
                else:                       # a beginning not known (the language changed since): nothing is lost
                    shown = text if not fresh or fresh in text else limits.fit(text + "\n" + fresh, limits.MESSAGE)
                if shown != text:
                    data["content"] = shown or None
            try:
                sent = await edit(**data)
            except Exception:
                log.exception("Could not turn roll %s", number)
                return await replies.delivery_problem(self.it, number, saved=False, path=self.path)
            if public:                      # the page a redraw keeps, once the post shows it
                pages = self._pages()
                pages.pop((self.channel, getattr(message, "id", None)), None)
                pages[self.channel, getattr(message, "id", None)] = page
                while len(pages) > _PAGES_KEPT:
                    pages.pop(next(iter(pages)))
            return sent

    def _elsewhere(self, tx, number):
        row = tx.execute("SELECT visibility FROM tests WHERE test_id=?", (number,)).fetchone()
        if not row or not GAME.commands.cast_actions:
            return bool(row)
        if row[0] == "concealed":
            return bool(results.reveal_address(tx, number))
        return results.readable(tx, number, self.user, "private")

    async def recent(self):
        with get_conn(self.path) as tx, one_tx(tx, dry=True):
            rows = results.recent(tx, self.user, self.channel, per_channel=GAME.commands.rolls_per_channel)
            lines = [render("jr_recent", self.lang) if rows else render("jr_empty", self.lang)]
            now = int(time.time())
            for number in rows:
                try:
                    state = results.position(tx, About("test", number), now)
                    if not state.histories:
                        raise results.Unreadable(number)
                    if GAME.commands.cast_actions and not results.visible(state.histories, self.user, "private", tx=tx):
                        continue
                    if GAME.commands.cast_actions and state.histories[0].visibility == "concealed":
                        viewer = Viewer(self.user)
                        if not results.reveal_address(tx, number):
                            lines[0] = campaign_text("secret_recent", self.lang)
                    else:
                        viewer = _viewer(tx, state.test or state.histories[0])
                    item = cards.draw(contracts.show_result(tx, state, viewer, "private", "line"), self.lang)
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
                exists = self._elsewhere(tx, number)
            return await replies.private(self.it, render("jr_channel" if exists else "jr_missing", self.lang))
        text = _private_text(notice or render("roll_footer", self.lang, id=number), data.pop("content"))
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

    def copy(self, number, notice="", *, follow=False):
        """The private copy of a roll as (text, view, fields), to draw in place of a private message; None when the
        roll is not in this channel."""
        data = self.draw(number, follow=follow)
        if data is None:
            return None
        text = _private_text(notice or render("roll_footer", self.lang, id=number), data.pop("content"))
        return text, data.pop("view"), data

    async def here(self, number, notice="", *, follow=False, late=False):
        """The private copy in place of the private message pressed (a question, or the copy it replaced), so one
        private message holds the roll; as a new one when that message cannot be edited."""
        screen = self.copy(number, notice, follow=follow)
        if screen is None:
            raise ValueError("Missing committed result")
        text, view, fields = screen
        return await confirmation.deliver(self.it, text, view, late=late, **fields)

    def _publication_text(self, key):
        return render("jr_missing", self.lang) if key == "jr_missing" else campaign_text(key, self.lang)

    def _publication(self, number, campaign, *, again=False, disabled=False):
        action = "repost" if again else "reveal"
        custom = f"{PREFIX}{action}:{campaign}:{number}"
        item = discord.ui.Button(label=campaign_text("secret_" + action, self.lang), custom_id=custom,
                                 style=discord.ButtonStyle.primary if again else discord.ButtonStyle.danger,
                                 disabled=disabled)
        item.callback = partial(self.press, custom=custom)
        return item

    async def reveal(self, number, campaign, *, again=False):
        """The public reading survives a failed send, a lost reply or a restart."""
        args = number, campaign, self.channel, self.user
        if not self.it.response.is_done():
            try:
                await self.it.response.defer()
            except (discord.HTTPException, OSError):
                return await replies.private(self.it, campaign_text("secret_ack", self.lang))
        if why := results.reveal(self.path, *args, again=again, parent=thread_parent(self.channel)):
            text = self._publication_text(why)
            if why == "secret_done":
                with get_conn(self.path) as tx:
                    allowed = not results.reveal_refusal(tx, *args, again=True)
                if allowed:
                    view = Controls(timeout=900)
                    view.add_item(self._publication(number, campaign, again=True))
                    return await replies.private(self.it, text + "\n" + campaign_text("secret_retry", self.lang), view)
            return await replies.private(self.it, text)

        blocked = None

        def check():
            nonlocal blocked
            with get_conn(self.path) as tx:
                blocked = results.reveal_refusal(tx, *args, again=True)
                if blocked:
                    raise announcer.DestinationChanged
                announcer.guard_link(tx, self.channel, campaign=campaign, require_link=True)

        try:
            data = self.draw(number, public=True)
            sent = await announcer.announce(self.it, self.channel, embed=data["embed"], check=check,
                                            allowed_mentions=discord.AllowedMentions.none(), fallback_on_forbidden=True)
            if public_address(self.channel, sent):
                return
        except Exception as error:
            log.warning("Public copy of roll %s not confirmed (%s)", number, type(error).__name__)
        with get_conn(self.path) as tx:
            why = blocked or results.reveal_refusal(tx, *args, again=True)
        view = Controls(timeout=900)
        view.add_item(self._publication(number, campaign, again=True, disabled=bool(why)))
        text = (campaign_text("secret_blocked", self.lang) if blocked else
                campaign_text("secret_failed", self.lang, number=number))
        if why:
            text += "\n" + self._publication_text(why)
        return await replies.private(self.it, text, view)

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
            return delivery.Status.SAVED
        try:
            message = getattr(sent, "resource", sent)
            if message is None:
                message = await it.original_response()
            remember(self.path, self.channel, number, message, match)
        except Exception:
            log.exception("Could not record message for roll %s request %s", number, it.id)
            await replies.delivery_problem(it, number, partial=True, stage="address", path=self.path)
        if match is not None:
            # A maker answering for a record needs the private details before acting on the result.
            with get_conn(self.path) as tx:
                row = tx.execute("""
                    SELECT r.variant FROM contests c JOIN tests t ON c.second_test_id=t.test_id
                    JOIN characters r ON r.character_id=t.character_id
                    WHERE c.contest_id=? AND t.test_id=? AND r.owner=?
                """, (match, number, self.user)).fetchone()
            if row and contracts.made(row[0]):
                await self._private_result(number, False)
        else:
            # A private press can advance or replace the initial reading while
            # we wait for Discord, before any redraw can find this message.
            with get_conn(self.path) as tx:
                moved = tx.execute("""
                    SELECT 1 FROM test_versions WHERE test_id=? AND version>1
                    UNION ALL SELECT 1 FROM tests WHERE replaces=? LIMIT 1
                """, (number, number)).fetchone()
            if moved:
                return await self.redraw(number, saved=True)

    async def redraw(self, number, *, saved=False, controls_only=False, resolve_channel=None):
        with get_conn(self.path) as tx:
            row = tx.execute("SELECT contest_id FROM tests WHERE test_id=? AND channel=?",
                             (number, self.channel)).fetchone()
            if not row:
                return
            match = results.contest(tx, row[0], int(time.time())) if row[0] else None
            targets = ((match.first, match.first_post), (match.second, match.second_post)) if match else (
                (number, results.post_id(tx, number, self.channel)),)
        failed = edited = False
        for side, post in targets:
            if not post or (controls_only and side != number):
                continue
            async with self._lock(post):
                try:
                    data = self.draw(side, public=True, page=self._pages().get((self.channel, int(post)), 0))
                except Exception:
                    log.exception("Could not redraw roll %s on post %s for request %s", side, post, self.it.id)
                    failed = True
                    continue
                try:
                    channel = resolve_channel() if resolve_channel else getattr(self.it, "channel", None)
                    if data and hasattr(channel, "get_partial_message") and str(channel.id) == self.channel:
                        if controls_only:
                            data = {"view": data["view"]}
                        await channel.get_partial_message(int(post)).edit(**data)
                        delivery.shown(self.it)
                        edited = True
                    else:
                        failed = True
                except (discord.HTTPException, OSError, LookupError):
                    failed = True
                except Exception:
                    log.exception("Could not edit post %s for request %s", post, self.it.id)
                    failed = True
        if failed:
            partial = edited or delivery.record(self.it).shown
            return await replies.delivery_problem(self.it, number, saved=saved, partial=partial, path=self.path)

    async def _private_result(self, number, here, *, late=False):
        try:
            if await (self.here(number, late=late) if here else self.private(number, saved=True)) is not None:
                return
        except Exception:
            log.exception("Could not send private answer for roll %s", number)
        await replies.delivery_problem(self.it, number, partial=delivery.seen(self.it),
                                       path=self.path, stage="private")

    async def committed(self, outcome, *, new, confirm, place, about=None):
        """Event-only actions reopen the test that hosted them."""
        number = outcome.tests[0] if outcome.tests else about.id if about and about.kind == "test" else None
        def followups(result):
            async def show():
                try:
                    return await self._show(result, number, new, confirm, place)
                finally:
                    if result.announcements:
                        await interactions.announcements(self.it, result)
            return (show,)

        return await action_groups.deliver(self.it, outcome, self.path, about, followups)

    async def _show(self, outcome, number, new, confirm, place):
        if number is None:
            raise ValueError("Missing committed result")
        if GAME.commands.cast_actions:
            with get_conn(self.path) as tx:
                hidden = tx.execute("SELECT campaign_id FROM tests WHERE test_id=? AND visibility='concealed'",
                                    (number,)).fetchone()
            if hidden:
                return await self._secret(outcome, number, hidden[0], confirm)
        if outcome.status == "replayed":
            await self._private_result(number, confirm, late=True)
            return
        with get_conn(self.path) as tx:
            previous, = tx.execute("SELECT CASE WHEN request=? THEN replaces END FROM tests WHERE test_id=?",
                                   (str(self.it.id), number)).fetchone()
        if new or previous:
            if confirm:
                try:
                    shown = await interactions._dismiss(self.it, interactions._saved(outcome, self.lang))
                except Exception:
                    log.exception("Could not dismiss the question for roll %s", number)
                    shown = None
                if shown is None:
                    await replies.delivery_problem(self.it, number, stage="private", path=self.path)
            match = outcome.contests[0] if outcome.contests else None
            failed = None
            try:
                status = await self.publish(number, match, from_private=bool(confirm) or place == "private")
            finally:
                if match:
                    failed = await self.redraw(number, saved=True)
                if previous:
                    failed = await self.redraw(previous, saved=True)
            return failed or status
        else:
            try:
                await self._private_result(number, confirm)
            finally:
                failed = await self.redraw(number, saved=True)
            return failed

    async def _secret(self, outcome, number, campaign, confirm):
        def check():
            with get_conn(self.path) as tx:
                announcer.guard_link(tx, self.channel, campaign=campaign, require_link=True)

        if outcome.status == "replayed" or not outcome.events:
            if confirm:
                return await confirmation.closed(self.it, outcome, self.lang)
            return await self.private(number)
        text = interactions._lines(self.it, outcome, Viewer(self.user), "channel", self.lang)
        try:
            await self._private_result(number, confirm)
        finally:
            try:
                await announcer.announce(self.it, self.channel, text, check=check, fallback_on_forbidden=True,
                                         allowed_mentions=discord.AllowedMentions.none())
            except (discord.HTTPException, OSError):
                await replies.private(self.it, campaign_text("secret_unannounced", self.lang))
