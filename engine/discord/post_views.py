"""Post campaign announcements, combine views and remove expired buttons."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional
from weakref import WeakValueDictionary

import discord

from engine.discord import announcer, delivery, replies
from engine.text import limits
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.discord.channels import THREADS, destination, post_channels
from engine.config import GAME
from engine.game import resolve
from engine.text.i18n import render

log = logging.getLogger(GAME.logger_name(__name__))


# --- public lines in the campaign's channel ----------------------------------------

async def announce(interaction: discord.Interaction, db_path: str, campaign_id: int, text: str, lang: str,
                   view: Optional[discord.ui.View] = None) -> bool:
    """Post one public line in the campaign's channel after the action has answered. The action
    stands whatever happens here: when the line cannot be posted (no channel, no permission, the channel gone), the
    person who acted is told privately that the other side was not notified. Returns whether it was posted."""
    here = getattr(interaction, "channel_id", None)
    try:
        channel = await destination(interaction, post_channels(db_path, campaign_id, here))
        # a dying hero's or a Sanity loss's buttons, on the last message of a long post (send_parts)
        if channel is None:
            status = await announcer.post(interaction, text, view, signed=True)
            return status is delivery.Status.DELIVERED
        else:
            await replies.send_parts(channel.send, channel.send, text, view)
            delivery.shown(interaction)   # the public line is what the press shows
        return True
    except Exception:                                   # noqa: BLE001 - any failure: the action stands; say so
        log.info("campaign %s: public line not posted", campaign_id, exc_info=True)
    try:
        await replies.private(interaction, render("un_not_notified", lang))
    except Exception:                                   # noqa: BLE001
        log.warning("campaign %s: could not tell the actor either", campaign_id)
    return False


class _Reassigned(Exception):
    """The original link was claimed by a different campaign before this part was sent."""


async def publish(interaction, path, campaign, targets, text: str, lang: str, prior_links=frozenset()) -> bool:
    """Publish once to a captured destination, without pinging. After a definite refusal
    before the first part, try the next eligible link. Never retry an ambiguous send."""
    sent = False
    for target in targets:
        try:
            channel = await destination(interaction, [target])
        except LookupError:
            continue
        except Exception:
            log.info("Could not resolve destination %s", target, exc_info=True)
            continue

        async def send(*args, **options):
            nonlocal sent
            # Fetching a channel and even sending an earlier part can outlive the original link.
            resolved = channel or getattr(interaction, "channel", None)
            with get_conn(path) as conn:
                link = linked_channel(conn, target, getattr(resolved, "parent_id", None))
            # Unlinking a thread can expose its existing parent link. Only a new claim bars the send.
            if link and link[0] != campaign and (link[0], link[1]) not in prior_links:
                raise _Reassigned
            if channel is not None:
                await channel.send(*args, **options)
            elif interaction.response.is_done():
                await interaction.followup.send(*args, **options)
            else:
                await interaction.response.send_message(*args, **options)
            sent = True
            delivery.shown(interaction)

        try:
            await replies.send_parts(send, send, text, None, allowed_mentions=discord.AllowedMentions.none())
            if sent:
                return True
        except Exception as exc:
            log.info("Public line not posted to %s", target, exc_info=True)
            if sent or not (isinstance(exc, _Reassigned)
                            or isinstance(exc, discord.HTTPException) and exc.status in (403, 404)):
                break
    try:
        await replies.private(interaction, render("un_not_notified", lang))
    except Exception:
        log.warning("Could not tell the actor either")
    return False


_held = WeakValueDictionary()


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
    if not current_view(view, message) or keeps_controls(view.children):
        return
    if GAME.commands.has_open_question and resolve(GAME.commands.has_open_question)(view):
        return
    # A group of buttons can outlast the rest of the post.
    keep = None
    if getattr(view, "run_buttons", None):
        if view.timeout and view.timeout < view.run_timeout:
            keep = announcer.View(timeout=view.run_timeout - view.timeout)
            for button in view.run_buttons:
                view.remove_item(button)
                keep.add_item(button)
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
    """Two views' buttons on one message (a change that marks a hero dying and loses Sanity at once). Each
    button keeps its own view's interaction_check (run before its callback), callback and on_error, and a press that
    closes its own view redraws the message with this whole view (shown_view). Each part keeps its own life:
    a part whose timeout is shorter than the post's loses its buttons when its own time is up (counted from the
    post, not from the last press), and a part that lives until a restart (timeout None) keeps the post's buttons
    alive that long. Each part's buttons go on a row of their own, in the order given."""

    def __init__(self, parts):
        timeouts = [p.timeout for p in parts if p.timeout is not None]
        forever = any(p.timeout is None for p in parts)
        super().__init__(timeout=None if forever or not timeouts else max(timeouts))
        self.message = None
        self.parts = tuple(parts)
        self._part_of = {}
        for n, part in enumerate(self.parts):
            part.joined = self
            for item in list(part.children):
                if item.row is None:
                    item.row = n                # each part on its own row (the first part first)
                self._part_of[id(item)] = part
                inner = item.callback

                async def run(interaction: discord.Interaction, _part=part, _inner=inner) -> None:
                    if await _part.interaction_check(interaction):
                        await _inner(interaction)
                item.callback = run  # type: ignore[assignment]
                self.add_item(item)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:                    # built outside the event loop: the post's own timeout only
            loop = None
        for part in self.parts:
            if loop is not None and part.timeout is not None and part.timeout != self.timeout:
                loop.call_later(part.timeout, lambda p=part: asyncio.ensure_future(self.expire(p)))

    async def expire(self, part) -> None:
        """One part's time is up: its buttons leave the post, the others' stay (none left: the post has none)."""
        async with delivery.edit_lock(None, None, getattr(self.message, "id", None)):
            if current_view(self, self.message):
                await self._expire(part)

    async def _expire(self, part):
        if self.is_finished():
            return
        mine = [i for i in self.children if self._part_of.get(id(i)) is part]
        if not mine or keeps_controls(mine):
            return
        for item in mine:
            self.remove_item(item)
        if not self.children:
            self.stop()
        if self.message is not None:
            try:
                await self.message.edit(view=self if self.children else None)
            except discord.HTTPException:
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
    """One view for one post from the views given (None ones left out): None when there is none, the view
    itself when there is one, else a JoinedView of them, in the order given. Raises ValueError when their buttons
    cannot fit one message (limits.CONTROLS): never one view silently in place of the other."""
    parts = [v for v in views if v is not None]
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    if sum(len(p.children) for p in parts) > limits.CONTROLS:
        raise ValueError("the joined buttons do not fit one message")
    return JoinedView(parts)
