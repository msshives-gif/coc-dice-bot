"""Public journal messages, private copies and recent rolls."""
from __future__ import annotations

import re
import time
from contextlib import nullcontext
from dataclasses import replace
from functools import partial

import discord

from engine.table import journal, pings, shown_ids
from engine.config import GAME
from engine.launch import logger
from engine.game import resolve
from engine.discord import (
    action_groups, announcer, sheet_receipts, cards, confirm as confirmation, delivery, interactions, notifications, replies,
)
from engine.discord.campaign_screen import text as campaign_text
from engine.text import limits
from engine.storage.channel_links import thread_parent
from engine.storage.connection import busy, get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, contracts, results
from engine.table.console_text import mention
from engine.table.confirmation import OfferButton
from engine.table.records import About, Viewer
from engine.text.i18n import localize, render
from engine.discord.roll_layout import _rows, _private_text, _viewer, invitation, _windows
from engine.discord.roll_address import public_address, remember

log = logger(__name__)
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


class Controls(announcer.View):
    async def on_error(self, interaction, error, item):
        await replies.reply_error(interaction, error, interaction.client.db_path)


class RevealRefused(sheet_receipts.DestinationChanged):
    """Keep the refusal that stopped a send, even if the link changes again."""

    def __init__(self, reason, *, blocked=False):
        super().__init__(reason)
        self.reason = reason
        self.blocked = blocked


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

    def draw(self, number, *, public=False, follow=False, page=0, reveal=False):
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
            if not results.readable(tx, number, self.user, place):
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
            if reveal and GAME.commands.reveal_notify:
                people = resolve(GAME.commands.reveal_notify)(tx, state)
                if people is None:
                    return dict(embed=embed)
                notify = pings.recipients(self.user, waiting=people)
                return dict(embed=embed, notify=notify, content=" ".join(map(mention, dict.fromkeys(people))) or None)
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
                    warnings.append(self.publication_text(why or note))
            links = {n[:2] for n in card.notes if isinstance(n, tuple)}
            if replacement:
                warnings.append(render("jr_replaced", self.lang, id=shown_ids.shown(tx, replacement[0])))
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
            if (named and GAME.answer_with and match.state == "open" and not public
                    and results.may_settle(tx, match, self.user)):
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

    def _shown(self, number):
        with get_conn(self.path) as tx:
            return shown_ids.shown(tx, number)

    def _notice(self, number, text):
        """The fixed notice a private copy of roll ``number`` begins with, whole (in two languages it may take two
        lines): the roll's number, why it came privately, or why a press was refused. None when it begins with
        none of them."""
        shown = self._shown(number)
        for notice in (render("roll_footer", self.lang, id=shown), replies.uncertain_post(self.lang, "jr_private", id=shown),
                       *(interactions.reason(why, self.lang, roll=True) for why in NOTICE_WHYS)):
            if text == notice or text.startswith(notice + "\n"):
                return notice
        return None

    def lock(self, post):
        return delivery.edit_lock(self.path, self.channel, post)

    def pages(self):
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
                pages = self.pages()
                pages.pop((self.channel, getattr(message, "id", None)), None)
                pages[self.channel, getattr(message, "id", None)] = page
                while len(pages) > _PAGES_KEPT:
                    pages.pop(next(iter(pages)))
            return sent

    def _elsewhere(self, tx, number):
        # A hint confirms existence. Require both the roll audience and access to
        # the original room. A cache miss cannot establish either permission.
        row = tx.execute("SELECT channel FROM tests WHERE test_id=?", (number,)).fetchone()
        if not row or not row[0] or row[0] == self.channel or not results.readable(tx, number, self.user, "private"):
            return False
        guild = getattr(self.it, "guild", None)
        find = getattr(guild, "get_channel_or_thread", None)
        channel = find(int(row[0])) if find and row[0].isdecimal() else None
        if not channel or isinstance(channel, discord.Thread) and not channel.parent:
            return False
        permissions = channel.permissions_for(self.it.user)
        if isinstance(channel, discord.Thread) and channel.is_private() and not permissions.manage_threads:
            if channel.get_member(self.it.user.id) is None:
                return False
        return permissions.view_channel and permissions.read_message_history

    async def recent(self):
        with get_conn(self.path) as tx, one_tx(tx, dry=True):
            rows = results.recent(tx, self.user, self.channel, per_channel=GAME.commands.rolls_per_channel)
            shown = shown_ids.shown_many(tx, rows)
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
                except Exception as exc:
                    if busy(exc):
                        raise
                    log.exception("Could not read roll %s for request %s", number, self.it.id)
                    text = render("jr_unknown", self.lang)
                lines.append(f"#{shown[number]} · {text}")
        return await replies.private(self.it, "\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    async def private(self, number, notice="", *, saved=False, follow=False):
        try:
            data = self.draw(number, follow=follow)
        except Exception as exc:
            if saved or busy(exc):
                raise
            log.exception("Could not read roll %s for request %s", number, self.it.id)
            return await replies.private(self.it, render("jr_unknown", self.lang))
        if data is None:
            if saved:
                raise ValueError("Missing committed result")
            with get_conn(self.path) as tx:
                exists = self._elsewhere(tx, number)
            return await replies.private(self.it, render("jr_channel" if exists else "jr_missing", self.lang))
        text = _private_text(notice or render("roll_footer", self.lang, id=self._shown(number)), data.pop("content"))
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
        text = _private_text(notice or render("roll_footer", self.lang, id=self._shown(number)), data.pop("content"))
        return text, data.pop("view"), data

    async def here(self, number, notice="", *, follow=False, late=False):
        """The private copy in place of the private message pressed (a question, or the copy it replaced), so one
        private message holds the roll; as a new one when that message cannot be edited."""
        screen = self.copy(number, notice, follow=follow)
        if screen is None:
            raise ValueError("Missing committed result")
        text, view, fields = screen
        return await confirmation.deliver(self.it, text, view, late=late, **fields)

    def publication_text(self, key):
        return render("jr_missing", self.lang) if key == "jr_missing" else campaign_text(key, self.lang)

    def _publication(self, number, campaign, *, again=False, disabled=False):
        action = "repost" if again else "reveal"
        custom = f"{PREFIX}{action}:{campaign}:{number}"
        item = discord.ui.Button(label=campaign_text("secret_" + action, self.lang), custom_id=custom,
                                 style=discord.ButtonStyle.primary if again else discord.ButtonStyle.danger,
                                 disabled=disabled)
        item.callback = partial(self.press, custom=custom)
        return item

    def begin_reveal(self, number, campaign, *, again):
        """Commit before delivery, including before waiting to edit an existing copy."""
        return results.reveal(self.path, number, campaign, self.channel, self.user,
                              again=again, parent=thread_parent(self.channel))

    def check_reveal(self, number, campaign):
        """Recheck the committed publication before each send or edit."""
        with get_conn(self.path) as tx:
            if why := results.reveal_refusal(tx, number, campaign, self.channel, self.user, again=True):
                raise RevealRefused(why, blocked=True)
            sheet_receipts.guard_link(tx, self.channel, campaign=campaign, require_link=True)

    async def send_reveal(self, number, campaign, *, again, prepared, content=None, view=None, embed=None):
        """Commit and send, or send a card already prepared under the editor's lock.

        A prepared card has passed begin_reveal before the edit. Both paths
        recheck the committed result and the destination on every attempt.
        """
        if not prepared and (why := self.begin_reveal(number, campaign, again=again)):
            raise RevealRefused(why)
        try:
            # Serialize retries from different private copies without holding a transaction across Discord.
            tracked = not prepared and GAME.commands.reveal_notify
            async with self.lock(f"reveal:{self.path}:{number}") if tracked else nullcontext():
                pending = False
                if tracked:
                    with get_conn(self.path) as tx:
                        pending = not results.reveal_delivered(tx, number, self.channel)
                if pending and not again:
                    data = self.draw(number, public=True, reveal=True)
                else:
                    data = dict(embed=embed if prepared else self.draw(number, public=True)["embed"])
                if prepared or content is not None:
                    data["content"] = content
                if prepared or view is not None:
                    data["view"] = view
                sent = await announcer.announce(self.it, self.channel, check=partial(self.check_reveal, number, campaign),
                                                allowed_mentions=discord.AllowedMentions.none(),
                                                fallback_on_forbidden=True, **data)
                address = public_address(self.channel, sent)
                if pending and address:
                    results.note_reveal_delivery(self.path, number, self.channel)
                return address
        except Exception as error:
            if prepared:
                raise  # The editor owns its retry.
            log.warning("Public copy of roll %s not confirmed (%s)", number, type(error).__name__)
            if isinstance(error, RevealRefused):
                raise
            return None

    async def reveal(self, number, campaign, *, again=False):
        """The public reading survives a failed send, a lost reply or a restart."""
        args = number, campaign, self.channel, self.user
        if not self.it.response.is_done():
            try:
                await self.it.response.defer()
            except (discord.HTTPException, OSError):
                return await replies.private(self.it, campaign_text("secret_ack", self.lang))
        blocked = None
        try:
            if await self.send_reveal(number, campaign, again=again, prepared=False):
                return
        except RevealRefused as error:
            if not error.blocked:
                return await self._refused_reveal(number, campaign, error.reason)
            blocked = error.reason
        with get_conn(self.path) as tx:
            why = blocked or results.reveal_refusal(tx, *args, again=True)
        view = Controls(timeout=900)
        view.add_item(self._publication(number, campaign, again=True, disabled=bool(why)))
        text = (campaign_text("secret_blocked", self.lang) if blocked else
                campaign_text("secret_failed", self.lang, number=self._shown(number)))
        text = notifications.failure(self.it, self.lang, text)
        if why:
            text += "\n" + self.publication_text(why)
        return await replies.private(self.it, text, view)

    async def _refused_reveal(self, number, campaign, why):
        args = number, campaign, self.channel, self.user
        text = self.publication_text(why)
        if why == "secret_done":
            with get_conn(self.path) as tx:
                allowed = not results.reveal_refusal(tx, *args, again=True)
            if allowed:
                view = Controls(timeout=900)
                view.add_item(self._publication(number, campaign, again=True))
                return await replies.private(self.it, text + "\n" + campaign_text("secret_retry", self.lang), view)
        return await replies.private(self.it, text)

    async def publish(self, number, match, *, from_private, notify=()):
        data = self.draw(number, public=True)
        if not data:
            raise ValueError("Missing committed result")
        it = self.it
        if data["view"] is None:
            del data["view"]
        try:
            sent = await interactions.send_public(it, from_private=from_private, notify=notify, **data)
        except (discord.HTTPException, OSError):
            notice = replies.uncertain_post(self.lang, "jr_private", id=self._shown(number))
            notice = notifications.failure(self.it, self.lang, notice)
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
                # Retirement can close the controls without writing a new test version.
                retired = any(c.reason in ("deleted", "archived") for c in journal.closed(tx, number))
            if moved or retired:
                return await self.redraw(number, saved=True, controls_only=not moved)

    async def redraw_post(self, number, post, *, controls_only=False, resolve_channel=None, closed_text=None):
        """Edit one saved public post under its page lock. The caller handles failed delivery."""
        async with self.lock(post):
            try:
                data = self.draw(number, public=True, page=self.pages().get((self.channel, int(post)), 0))
            except Exception:
                log.exception("Could not draw roll %s on post %s for request %s", number, post, self.it.id)
                return False
            try:
                channel = resolve_channel() if resolve_channel else getattr(self.it, "channel", None)
                if not data or not hasattr(channel, "get_partial_message") or str(channel.id) != self.channel:
                    return False
                if closed_text is not None:
                    data.update(view=None, content=closed_text, allowed_mentions=discord.AllowedMentions.none())
                elif controls_only:
                    data = {"view": data["view"]}
                await channel.get_partial_message(int(post)).edit(**data)
                return True
            except (discord.HTTPException, OSError, LookupError):
                return False
            except Exception:
                log.exception("Could not redraw roll %s on post %s for request %s", number, post, self.it.id)
                return False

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
            if await self.redraw_post(side, post, controls_only=controls_only, resolve_channel=resolve_channel):
                delivery.shown(self.it)
                edited = True
            else:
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
                    shown = await interactions._dismiss(self.it, interactions._saved(self.path, outcome, self.lang))
                except Exception:
                    log.exception("Could not dismiss the question for roll %s", number)
                    shown = None
                if shown is None:
                    await replies.delivery_problem(self.it, number, stage="private", path=self.path)
            match = outcome.contests[0] if outcome.contests else None
            failed = None
            try:
                status = await self.publish(number, match, from_private=bool(confirm) or place == "private",
                                            notify=outcome.notify)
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
                sheet_receipts.guard_link(tx, self.channel, campaign=campaign, require_link=True)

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
                                         notify=outcome.notify, allowed_mentions=discord.AllowedMentions.none())
            except (discord.HTTPException, OSError):
                await replies.private(self.it, campaign_text("secret_unannounced", self.lang))
