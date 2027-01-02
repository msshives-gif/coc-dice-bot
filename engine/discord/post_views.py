"""Post campaign sheet_receipts, combine views and remove expired buttons."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from copy import copy
import sqlite3
import time
from typing import Optional
from weakref import WeakValueDictionary

import discord

from engine.discord import announcer, sheet_receipts, campaign_screen, delivery, notifications, replies
from engine.text import limits
from engine.storage import builds, campaigns, requests
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, results
from engine.discord.channels import FORUMS, THREADS, _resolve, resolve_destination
from engine.config import GAME
from engine.launch import logger
from engine.game import resolve
from engine.text.i18n import render

log = logger(__name__)


def remember_event(view, path, event, purpose, *, multiple=False, closed=None):
    """Save the delivered public copy atomically. Return False if closure overtook delivery."""
    try:
        with get_conn(path) as conn, one_tx(conn) as tx:
            if closed and closed(tx, event):
                return False
            if multiple:
                count, = tx.execute("SELECT count(*) FROM posts WHERE about_kind='event' AND about_id=?",
                                    (event,)).fetchone()
                purpose = f"{purpose}:{count}"
            results.note_receipt(tx, event, purpose, str(view.post_channel_id), str(view.message.id))
            return True
    except sqlite3.Error:
        log.warning("Could not save control address for event %s", event)


async def edit_at(it, channel, message, *, content=None, view=None) -> bool:
    """Replace controls at a saved public address. Omitted text leaves the original body intact."""
    try:
        async with delivery.edit_lock(it.client.db_path, channel, message):
            target = it.channel if str(it.channel_id) == str(channel) else None
            if not hasattr(target, "get_partial_message"):
                target = it.client.get_partial_messageable(int(channel))
            if not hasattr(target, "get_partial_message") or str(target.id) != str(channel):
                return False
            fields = {} if content is None else dict(content=content, allowed_mentions=discord.AllowedMentions.none())
            await target.get_partial_message(int(message)).edit(view=view, **fields)
            return True
    except (discord.HTTPException, OSError, LookupError):
        return False


# --- public lines in the campaign's channel ----------------------------------------

async def _destination(interaction, targets, screen):
    target, channel = await resolve_destination(interaction, targets)
    if channel is None and screen and screen.standalone_posts:
        # A followup would refer to the private acknowledgement other players cannot see.
        channel = sheet_receipts._announcement_channel(interaction, str(interaction.channel_id))
    return target, channel


async def announce(interaction: discord.Interaction, db_path: str, campaign_id: int, text: str, lang: str,
                   view: Optional[discord.ui.View] = None, *, notify=()) -> bool:
    """Post one public line in the campaign's channel after the action has answered. The action
    stands whatever happens here: when the line cannot be posted (no channel, no permission, the channel gone), the
    person who acted is told privately that the other side was not notified. Returns whether it was posted."""
    here = getattr(interaction, "channel_id", None)
    notifications.pending(interaction, notify)
    try:
        screen = campaign_screen.screen() if GAME.commands.campaign_screen else None
        with get_conn(db_path) as tx:
            targets = dict(requests.destinations(tx, campaign_id, here))
        if not targets and screen and "no_post" in screen.words:
            await replies.private(interaction, notifications.failure(interaction, lang, render(screen.words["no_post"], lang)))
            return False
        target, channel = await _destination(interaction, targets, screen)
        check = notifications.link_guard(interaction, channel, path=db_path, target=target, expected=targets[target])
        # Controls belong on the last part of a long post (send_parts).
        # Sheet changes on a local notice still need their signed receipt and claim.
        receipt = (sheet_receipts.Receipt(interaction)
                   if channel is not None and GAME.facilities.outbox and target == str(here) else None)
        if channel is None or receipt and receipt.ids:
            status = await announcer.post(interaction, text, view, receipt=receipt, signed=True, check=check,
                                          standalone=channel is not None, notify=notify)
            return status is delivery.Status.DELIVERED
        else:
            standalone = screen and screen.standalone_posts
            options = {"allowed_mentions": discord.AllowedMentions.none()} if standalone else {}
            send = channel.send
            if standalone and target == str(here):
                send = sheet_receipts.campaign_sender(interaction, send, check)
            await replies.send_parts(send, send, text, view, notify=notify, ping_it=interaction,
                                     ping_channel=channel, check=check, **options)
            delivery.shown(interaction)   # the public line is what the press shows
        return True
    except Exception:                                   # noqa: BLE001 - any failure: the action stands; say so
        log.info("campaign %s: public line not posted", campaign_id, exc_info=True)
    try:
        await replies.private(interaction, notifications.failure(interaction, lang, render("un_not_notified", lang)))
    except Exception:                                   # noqa: BLE001
        log.warning("campaign %s: could not tell the actor either", campaign_id)
    return False


class _Reassigned(Exception):
    """The original link was claimed by a different campaign before this part was sent."""


def _check_notice(it, path, target, channel, campaign, notice):
    """Use the actual thread parent and fail closed on any unknown or competing claim."""
    from engine.discord import resolver

    kind = getattr(channel, "type", None)
    parent = getattr(channel, "parent_id", None) if kind in THREADS else None
    if (GAME.key != notice.game or str(getattr(channel, "id", None)) != target
            or kind is None or (kind in THREADS and not parent)):
        raise _Reassigned
    parent = str(parent) if parent else None
    with get_conn(path) as tx:
        record = campaigns.record(tx, campaign)
        if not record or record[1] != notice.campaign_name or record[2] != "active":
            raise _Reassigned
        links = {place: (cid, place, name) for place, cid, name in campaigns.active_links(tx, target, parent)}
    if (links.get(target) or links.get(parent)) != notice.effective:
        raise _Reassigned
    client = getattr(it, "client", None)
    if hasattr(client, "started"):
        if notice.game not in client.started or any(k not in client.without_campaigns for k in client.failed):
            raise _Reassigned
        if resolver.active_links(client, it, target, parent, writer=notice.game):
            raise _Reassigned
        if any(client.channel_games.get(p, notice.game) != notice.game for p in (target, parent) if p):
            raise _Reassigned


async def publish(interaction, path, campaign, targets, text: str, lang: str, prior_links=frozenset(), *,
                  receipt=None, notify=(), unposted=None, require_link=False, notice=None) -> bool:
    """Publish once to a captured destination. After a definite refusal
    before the first part, try the next eligible link. Never retry an ambiguous send.
    With an unposted callback, require a current link and build the replacement reply only on failure."""
    sent = False
    notifications.pending(interaction, notify)
    screen = campaign_screen.screen() if GAME.commands.campaign_screen else None
    if not targets and screen and "no_post" in screen.words:
        await replies.private(interaction, notifications.failure(interaction, lang, render(screen.words["no_post"], lang)))
        return False
    guards = {} if notice else {t: notifications.link_guard(interaction, path=path, target=t) for t in targets}
    warning = "channel_unposted"
    for target in targets:
        try:
            if notice:
                local = target == str(interaction.channel_id)
                destination = interaction.channel if local else await _resolve(interaction.client, int(target))
                if getattr(destination, "type", None) in FORUMS:
                    warning = "channel_forum"
                    break
                channel = sheet_receipts._announcement_channel(interaction, target) if local else destination
            else:
                _, channel = await _destination(interaction, [target], screen)
        except LookupError:
            if notice:
                warning = "channel_unverified"
            continue
        except Exception:
            log.info("Could not resolve destination %s", target, exc_info=True)
            if notice:
                warning = "channel_unverified"
            continue

        def check():
            nonlocal warning
            if notice:
                try:
                    return _check_notice(interaction, path, target, destination, campaign, notice)
                except Exception:
                    warning = "channel_unverified"
                    raise
            guards[target]()
            # Fetching a channel and even sending an earlier part can outlive the original link.
            resolved = channel or getattr(interaction, "channel", None)
            with get_conn(path) as conn:
                link = linked_channel(conn, target, getattr(resolved, "parent_id", None))
            if (require_link or unposted) and (not link or link[0] != campaign):
                raise _Reassigned
            # Unlinking a thread can expose its existing parent link. Only a new claim bars the send.
            if link and link[0] != campaign and (link[0], link[1]) not in prior_links:
                raise _Reassigned

        post = getattr(channel, "send", None) if channel is not None else None
        # A followup can reach only the invoking channel, never a remote link target.
        if post and target == str(interaction.channel_id) and (notice or screen and screen.standalone_posts):
            post = sheet_receipts.campaign_sender(interaction, post, check)

        async def send(*args, **options):
            nonlocal sent
            if channel is not None:
                await post(*args, **options)
            elif interaction.response.is_done():
                await interaction.followup.send(*args, **options)
            else:
                await interaction.response.send_message(*args, **options)
            sent = True
            delivery.shown(interaction)

        try:
            await replies.send_parts(send, send, text, None, notify=notify, ping_it=interaction,
                                     ping_channel=channel, check=check, allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            log.info("Public line not posted to %s", target, exc_info=True)
            if sent or not (isinstance(exc, _Reassigned)
                            or isinstance(exc, discord.HTTPException) and exc.status in (403, 404)):
                break
        else:
            if sent:
                if receipt:
                    await replies.private(interaction, render(receipt, lang, channel=target))
                return True
    try:
        if notice and not unposted:
            await replies.private(interaction, campaign_screen.text(warning, lang, channel=f"<#{target}>"))
        elif unposted:
            line = unposted(warning) if notice else unposted()
            await replies.edit_private(interaction, notifications.failure(interaction, lang, line), fallback=True,
                                       allowed_mentions=discord.AllowedMentions.none())
        else:
            await replies.private(interaction, notifications.failure(interaction, lang, render("un_not_notified", lang)))
    except Exception:
        log.warning("Could not tell the actor either")
    return False


_held = WeakValueDictionary()


def held(message_id):
    """The current live host, when it is still available."""
    return _held.get(message_id)


def current_view(view, message):
    """A timeout from a superseded view cannot retire the new controls."""
    # A recovered host can have a freshly reconstructed view that was never
    # held. Only a view actually displaced on this message is stale.
    held = getattr(view, "message", None)
    return (not getattr(view, "_superseded", False)
            and getattr(held, "id", None) in (None, getattr(message, "id", None)))


def hold(view, sent) -> None:
    """Keep the posted message on its view (``view.message``), so the buttons can be removed when the view times out.
    ``sent``: what sending returned (a message, or an interaction callback holding one); a private message is not
    held (it cannot be edited once its interaction has expired)."""
    msg = getattr(sent, "resource", sent)
    if msg is None or not hasattr(msg, "edit") or not hasattr(msg, "id"):
        return
    prior = _held.pop(msg.id, None)
    if prior is not None and prior is not view:
        prior._superseded = True
    if view is None:
        return
    _held[msg.id] = view
    channel = getattr(msg, "channel", None)
    if isinstance(view, announcer.View) and getattr(channel, "id", None) is not None:
        if str(channel.id) != str(view.post_channel_id):
            view.post_in_thread = getattr(channel, "type", None) in THREADS
        view.post_channel_id = channel.id
    if GAME.commands.posted:
        resolve(GAME.commands.posted)(view, msg)
    if getattr(getattr(msg, "flags", None), "ephemeral", False):
        return
    partial = getattr(channel, "get_partial_message", None)      # edited with the bot's own token, at any time
    view.message = partial(msg.id) if partial is not None else msg
    if isinstance(view, announcer.View):
        with builds.outside_press():
            view.on_held()


def keeps_controls(items):
    """Some recoverable actions have a receipt only after they are used."""
    return any((keep := getattr(item, "keep_on_timeout", None)) and not item.disabled and keep()
               for item in items)


async def drop_buttons(view) -> None:
    """A next-step view timed out: its buttons are removed from the message it holds, if any."""
    message = getattr(view, "message", None)
    if message is None:
        return
    async with delivery.edit_lock(None, None, getattr(message, "id", None)):
        await drop_current(view, message)


async def drop_current(view, message, *, interaction=None):
    """Caller holds the target lock."""
    if not current_view(view, message) or keeps_controls(getattr(view, "all_controls", view.children)):
        return
    if GAME.commands.has_open_question and resolve(GAME.commands.has_open_question)(view):
        return
    # A group of buttons can outlast the rest of the post.
    keep = None
    if not isinstance(view, JoinedView) and getattr(view, "run_buttons", None):
        if view.timeout and view.timeout < view.run_timeout:
            keep = announcer.View(timeout=view.run_timeout - view.timeout)
            for button in view.run_buttons:
                keep.add_item(copy(button))
    try:
        await message.edit(view=keep)
        hold(keep, message)
        if interaction is not None:
            delivery.shown(interaction)
    except (discord.HTTPException, OSError):
        if interaction is not None:
            raise
        log.warning("Could not remove expired next-step buttons")


def shown_view(view):
    """The view a message shows for ``view``: the JoinedView it is part of, else itself (a press that
    disables its own buttons redraws the message with this, so the other part's buttons stay)."""
    return getattr(view, "joined", None) or view


class JoinedView(announcer.View):
    """One message, with each part's checks, errors and lifetime. Only the visible page
    is registered with Discord. Packing never discards a control or splits a select.
    """

    def __init__(self, parts, *, compact=False, page_key=None, page_owner=None):
        self.page_key = page_key
        self.page_owner = page_owner
        self.parts = []
        self.compact = compact
        self._items = []
        self._part_of = {}
        self._requested = {}
        self._page = 0
        self._armed = False
        super().__init__(timeout=None)
        self.message = None
        for part in parts:
            self.include(part)

    def include(self, part):
        if isinstance(part, JoinedView):
            # Keep the original owners and callbacks, not another set of navigation buttons.
            if not self.page_key:
                self.page_key = part.page_key
                self.page_owner = part.page_owner
            for group in part.parts:
                group.joined = self
                self.parts.append(group)
            part.joined = self
            self._items.extend(part._items)
            self._part_of.update(part._part_of)
            self._requested.update(part._requested)
        else:
            self.parts.append(part)
            part.joined = self
            for item in part.children:
                self._bind(part, item)
        self._layout()

    def add_to(self, part, item):
        part.add_item(item)
        self._bind(part, item)
        self._layout()
        return self

    def remove_item(self, item):
        owner = self._part_of.pop(id(item), None)
        if owner is None:
            return super().remove_item(item)
        self._items.remove(item)
        owner.remove_item(item)
        self._requested.pop(id(item))
        self._layout(resize=False)
        return self

    def _bind(self, part, item):
        self._items.append(item)
        self._requested[id(item)] = item.row
        self._part_of[id(item)] = part
        inner = item.callback

        async def run(interaction):
            if await part.interaction_check(interaction):
                await inner(interaction)
        item.callback = run
        self._watch(item)

    @property
    def all_controls(self):
        return tuple(self._items)

    def _layout(self, *, resize=True):
        if resize:
            times = [p.timeout for p in self.parts if p.children]
            self.timeout = None if None in times else max(times, default=None)
        rows = []
        used = 0
        previous = None
        for item in self._items:
            owner = self._part_of[id(item)]
            if not rows or used + item.width > limits.ROW_WIDTH or (not self.compact and owner != previous):
                rows.append([])
                used = 0
            rows[-1].append(item)
            used += item.width
            previous = owner
        # Preserve deliberate placement on short posts if every row still fits.
        if not self.compact and len(self.parts) <= limits.ROWS:
            placed = [[] for _ in range(limits.ROWS)]
            for item in self._items:
                row = self._requested[id(item)]
                placed[self.parts.index(self._part_of[id(item)]) if row is None else row].append(item)
            if all(sum(i.width for i in line) <= limits.ROW_WIDTH for line in placed):
                rows = placed
        size = limits.ROWS if len(rows) <= limits.ROWS else limits.ROWS - 1
        self._pages = [rows[i:i + size] for i in range(0, len(rows), size)] or [[]]
        self._draw(min(self._page, len(self._pages) - 1))

    @property
    def paged(self):
        return len(self._pages) > 1

    def _draw(self, page):
        self._page = page
        self.clear_items()
        for row, items in enumerate(self._pages[page]):
            for item in items:
                item.row = None if self.compact else row
                super().add_item(item)
        if self.paged:
            for delta, icon in ((-1, "◀"), (1, "▶")):
                target = (page + delta) % len(self._pages)
                key = f"{self.page_key}:{target}:{delta}" if self.page_key else None
                button = discord.ui.Button(emoji=icon, row=limits.ROWS - 1, custom_id=key)
                async def change(it, to=target, arrow=button):
                    if replies.on_private_control(it) and self.page_owner is not None:
                        if not await replies.admit(it, *audience.private_copy(self.page_owner)):
                            return
                    async with delivery.card_edit(it, None, getattr(it, "channel_id", None)) as edit:
                        if not current_view(self, it.message) or self.is_finished() or arrow not in self.children:
                            return await replies.refuse(it, "gone")
                        with self._redraw(page=to):
                            await edit(view=self)
                button.callback = change
                super().add_item(button)

    def bind_pages(self, recipient, key):
        """Bind before publishing, even when more groups may be joined later."""
        self.page_owner, self.page_key = recipient, key
        if self.paged:
            self.open_page(self._page)

    def open_page(self, page):
        """Select a page on a newly reconstructed post, before sending it."""
        self._draw(min(page, len(self._pages) - 1))

    @contextmanager
    def _redraw(self, *, page=None, expired=None, removed=None):
        """The store dispatches the old items until an edit succeeds. Keep their
        receiver attached across the await, including the exact old arrows on failure.
        The caller owns the message lock. No other redraw can observe the draft.
        """
        before = self._items, self.parts, self._pages, self._page
        visible = [(i, i.row) for i in self.children]
        try:
            if removed is not None:
                self._items = [i for i in self._items if i is not removed]
                self._layout(resize=False)
            elif expired is None:
                self._draw(page)
            else:
                self._items = [i for i in self._items if self._part_of[id(i)] is not expired]
                self.parts = [p for p in self.parts if p is not expired]
                self._layout(resize=False)
            # clear_items disassociates a control even while ViewStore still
            # maps its ID. Restore that link synchronously before yielding.
            for item, _ in visible:
                if item.view is None:
                    item._update_view(self)
            yield
        except BaseException:
            self._items, self.parts, self._pages, self._page = before
            self.clear_items()
            for item, row in visible:
                item.row = row
                super().add_item(item)
            raise
        else:
            for item, _ in visible:
                if item not in self.children:
                    item._update_view(None)
            if not self._items:
                self.stop()

    def without_group(self, item):
        """Resolve a single choice and its alternatives, leaving independent questions live."""
        return self._redraw(expired=self._part_of[id(item)])

    def without(self, item):
        """Draft the removal of one independent control while its old receiver is still live."""
        return self._redraw(removed=item)

    def on_held(self):
        if self._armed:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._armed = True
        for part in self.parts:
            deadline = getattr(part, "deadline", None)
            if part.children and part.timeout is not None and (part.timeout != self.timeout or deadline):
                delay = max(0, deadline - time.time()) if deadline else part.timeout
                loop.call_later(delay, lambda p=part: asyncio.ensure_future(self.expire(p)))

    def expired_edit(self, part):
        """Extra fields to publish with the removal of a timed group."""
        return {}

    def expired_published(self, message):
        """A timed edit with replacement content reached this message."""

    async def expire(self, part):
        async with delivery.edit_lock(None, None, getattr(self.message, "id", None)):
            if not current_view(self, self.message) or self.is_finished():
                return
            mine = [i for i in self._items if self._part_of[id(i)] is part]
            if not mine or keeps_controls(mine):
                return
            if GAME.commands.has_open_question and resolve(GAME.commands.has_open_question)(part):
                return
            try:
                with self._redraw(expired=part):
                    if self.message is not None:
                        changes = self.expired_edit(part)
                        message = self.message
                        await message.edit(view=self if self._items else None, **changes)
                        if changes:
                            self.expired_published(message)
            except (discord.HTTPException, OSError):
                log.warning("Could not remove a joined post's expired buttons")

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:  # type: ignore[override]
        part = self._part_of.get(id(item))
        if part is not None:
            await part.on_error(interaction, error, item)
        else:
            await super().on_error(interaction, error, item)

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def join_views(*views):
    """Combine the controls, paging overflow on the same message."""
    parts = [v for v in views if v is not None]
    if len(parts) < 2:
        return parts[0] if parts else None
    return JoinedView(parts)
