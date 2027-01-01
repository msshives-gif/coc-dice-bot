"""Host the journal's open invitations and game adjudications on a joined roll post."""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
import time
from functools import partial
from weakref import WeakValueDictionary

import discord

from engine.discord import (
    action_groups, announcer, sheet_receipts, controls, decisions, delivery, replies, roll_posts, roll_address,
    roll_layout, roll_access,
)
from engine.discord.post_views import JoinedView, current_view, hold
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.table.confirmation import OfferButton
from engine.table.records import About, Menu, Offer, Viewer
from engine.text import limits
from engine.text.post_text import split_message


def watch(it, view):
    """Release live receivers on raw deletion too. The journal survives the message."""
    client = getattr(it, "client", None)
    message = getattr(view, "message", None)
    if message is None or not hasattr(client, "add_listener"):
        return
    posts = getattr(client, "_contest_posts", None)
    if posts is None:
        posts = client._contest_posts = WeakValueDictionary()

        async def deleted(event):
            for mid in event.message_ids if hasattr(event, "message_ids") else (event.message_id,):
                removed = posts.pop(mid, None)
                if removed is not None:
                    removed.deleted = True
                    removed.stop()

        client.add_listener(deleted, "on_raw_message_delete")
        client.add_listener(deleted, "on_raw_bulk_message_delete")
    posts[message.id] = view


def live(bot, post):
    view = getattr(bot, "_contest_posts", {}).get(int(post)) if post else None
    if view and not view.is_finished() and current_view(view, view.message):
        return view


def position(tx, number):
    state = results.position(tx, About("contest", number), int(time.time()))
    if not state.reads or not results.visible(state.histories, "", "channel"):
        raise results.Unreadable(number)
    return state


class AnswerForm(announcer.Modal):
    """An invitation's form belongs to the person who opened it."""
    def __init__(self, parent, opener, lang, form, address, submit, source):
        super().__init__(title=limits.fit(form.title, limits.FORM_TITLE))
        self.custom_id = address(self.custom_id)
        self.parent, self.opener, self.lang = parent, opener, lang
        self.submit, self.source = submit, source
        self.inputs = {}
        for field in form.fields:
            item = self.add_text(limits.fit(field.label, limits.FORM_LABEL), required=field.required,
                                 default=field.default or None, max_length=field.max_length or 100)
            item.custom_id = field.key
            self.inputs[field.key] = item
            setattr(self, field.key, item)

    async def on_submit(self, interaction):
        await self.answer(interaction, {k: v.value for k, v in self.inputs.items()})

    async def answer(self, interaction, values):
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.opener, private=True),
                                   self.parent.db_path):
            return
        await self.submit(interaction, values)

    async def resume(self, it):
        fields = decisions.form_values(it.data)
        values = {controls.bare(key): value for key, value in fields.items()}
        if (len(values) != len(fields) or values.keys() - self.inputs.keys()
                or any(item.required and not (values.get(k) or "").strip()
                       or k in values and (values[k] is None or len(values[k]) > item.max_length)
                       for k, item in self.inputs.items())):
            return await replies.refuse(it, "gone", self.parent.db_path)
        await self.answer(it, {k: values.get(k, "") for k in self.inputs})


class Invitation(JoinedView):
    """A game supplies the surrounding card, its form and the permanent test writer."""
    def __init__(self, path, number, lang, *, timeout, address, recovery=False):
        super().__init__([], compact=True)
        self.db_path, self.roll_id, self.lang = path, number, lang
        self.recovery, self.original = recovery, None
        with get_conn(path) as tx:
            state = position(tx, number)
            match = state.contest
            self.channel = match.channel
            self.starter = match.starter
            if not roll_layout.invitation(match, roll_posts.PUBLIC, True, True, tx):
                return
            offers = results.offers_for(tx, state.about, roll_posts.PUBLIC, "channel", state.now, match.channel)
        for offer in action_groups.primary(offers):
            shown = OfferButton.shown(state.about, offer)
            item = action_groups.control(offer, state.about, lang, address, partial(self.open, shown=shown))
            item.label = limits.fit(item.label, limits.BUTTON_LABEL)
            self.against_button = item
            self.add_group(timeout, item)

    def add_group(self, timeout, item):
        group = announcer.View(timeout=timeout)
        group.add_item(item)
        self.include(group)

    async def eligible(self, it, lang):
        return True

    async def open(self, it, *, shown, custom):
        lang = replies.language(self.db_path, it)
        if self.channel != str(it.channel_id):
            return await replies.refuse(it, "wrong_channel", self.db_path)
        with get_conn(self.db_path) as tx:
            state = position(tx, self.roll_id)
        if not await self.eligible(it, lang):
            return
        if state.contest.state == "answered":
            return await self.closed(it, state.comparison, lang)
        if await roll_access.answerer(it, shown, path=self.db_path) is False:
            return
        if state.contest.state != "open":
            return await self.closed(it, state.comparison, lang)
        source = self.original if self.recovery else getattr(it, "message", None)
        await self.present(it, lang, source)


def side(tx, number, user, sheet, channel, key, lang, *, private=False, address):
    """Quote the side for its actor, independent of who caused the comparison to be posted."""
    offer = action_groups.choices(tx, number, Viewer(str(user), sheet),
                                  "private" if private else "channel", channel).get(key)
    if not offer:
        return None
    about = About("test", number)
    shown = OfferButton.shown(about, offer)

    async def press(it, *, custom):
        # Opening a free menu makes no choice. The other side may have answered since the card was drawn.
        button = shown
        place = "private" if private else "channel"
        if isinstance(offer.opens, Menu) and not offer.price:
            with get_conn(item.host.db_path) as reader:
                fresh = action_groups.choices(reader, number, Viewer(str(it.user.id), sheet), place, channel).get(key)
            if fresh and isinstance(fresh.opens, Menu) and not fresh.price:
                button = OfferButton.shown(about, fresh)
        await action_groups.press(it, action_groups.PREFIX + ("p:" if private else "c:") + button.encode(),
                                  parent=item.host)

    item = action_groups.control(offer, about, lang, address, press)
    item.label = limits.fit(item.label, limits.BUTTON_LABEL)
    return item


def ruling(path, timeout, choices, question, judge, publish, *, number, lang, admit):
    """Bind the offered kinds to a single stored decision. A judge returns a committed comparison."""
    group = announcer.View(timeout=timeout)

    async def press(it, *, key, custom):
        if admit and not await replies.admit(it, *admit, path):
            return
        try:
            # Wait for the displayed decision's address before validating it. The
            # subsequent publication takes the same lock, outside the transaction.
            async with publication(it, path, number):
                with stored.answering(it, key) as tx:
                    outcome = judge(tx, it, key)
        except CharacterError as error:
            return await replies.reply_error(it, error, path)
        await publish(it, group, outcome)

    for choice in choices:
        if isinstance(choice, Offer):
            if choice.may != admit[0]:
                raise ValueError("Answer audience differs from the decision")
            item = action_groups.answer_control(choice, lang, press)
        else:
            item = decisions.choice_button(choice, choice.key, lang, admit[0], partial(press, key=choice.key))
        group.add_item(item)
    stored = question(*group.children)
    group.question_id = stored.question_id
    return group


def check_destination(path, channel):
    with get_conn(path) as tx:
        sheet_receipts.guard_link(tx, channel)


async def parts(interaction, send, text, view, *, path, fresh=False):
    """Attribute the receipt to the first part and the controls to the last.
    With no special sender (an edit or initial answer), post after the answer."""
    destination = None

    async def first(part, **kw):
        nonlocal destination
        check_destination(path, interaction.channel_id)
        if send is None:
            destination = await changes.followup(interaction, content=part, **kw)
        else:
            destination = await send(content=part, **kw)
        return destination

    async def more(part, **kw):
        check_destination(path, interaction.channel_id)
        return await changes.followup(interaction, content=part, **kw)

    changes = sheet_receipts.Receipt()
    text = changes.with_text(text)
    chunks = split_message(text)
    if view is not None:
        view.receipt = changes.text if len(chunks) == 1 else ""
    sent = await replies.send_parts(first, more, text, view, parts=chunks, ping_it=interaction if fresh else None,
                                    allowed_mentions=discord.AllowedMentions.none())
    changes.claim(message=destination)
    watch(interaction, view)
    return sent


@asynccontextmanager
async def publication(it, path, number):
    """Serialize the changing public address as well as edits of individual messages."""
    lock = delivery.edit_lock(path, it.channel_id, ("contest", str(path), number))
    queued = lock.locked() and not it.response.is_done()
    if queued:
        await it.response.defer()
    async with lock:
        yield queued


@dataclass
class Previous:
    """A public part of a comparison, resolved while holding its publication lock."""
    view: object
    message: object
    address: str | None

    @classmethod
    def find(cls, it, channel, view, address, hint=None):
        message = getattr(view, "message", None) or hint
        if getattr(getattr(message, "flags", None), "ephemeral", False):
            message = None
        if address and str(getattr(message, "id", None)) != address:
            try:
                message = roll_address.public_message(it, channel, address)
            except LookupError:
                message = None
        return cls(view, message, address)

    async def close(self, it, path):
        closed = await retire(it, path, self.message, view=self.view)
        return closed and not (self.address and self.message is None)


async def retire(it, path, message, *, view=None, pressed=False, cleanup=None, **fields):
    """A pressed copy is updated through its own interaction. Other targets must be public."""
    if getattr(view, "deleted", False):
        return False
    if message is None:
        if view:
            view.stop()
        return True
    if getattr(getattr(message, "flags", None), "ephemeral", False) and not pressed:
        return False
    try:
        if pressed:
            async with delivery.card_edit(it, path, it.channel_id) as edit:
                if not replies.on_private_control(it):
                    check_destination(path, it.channel_id)
                await edit(view=None, **fields)
        else:
            async with delivery.edit_lock(path, it.channel_id, getattr(message, "id", None)):
                if cleanup:
                    post = await roll_address.read_for_edit(message, it.channel_id)
                    if post is not None:
                        fields.update(cleanup(post))
                if view and not current_view(view, message):
                    return True
                check_destination(path, it.channel_id)
                fields.setdefault("allowed_mentions", discord.AllowedMentions.none())
                await message.edit(view=None, **fields)
                delivery.shown(it)
        hold(None, message)
        return True
    except (OSError, discord.HTTPException) as error:
        delivery.refused(it, error)
        return False
    finally:
        if view:
            view.stop()


def in_channel(it, number):
    """Only offer the same missing-invitation response across channel boundaries."""
    with get_conn(it.client.db_path) as tx:
        return tx.execute("SELECT 1 FROM contests WHERE contest_id=? AND channel=?",
                          (number, str(it.channel_id))).fetchone() is not None


def suggestions(it, current, now, *, own_prefix=None, named=False):
    """Public, live invitations here. Some games let a maker play both sides with different sheets."""
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("""
            SELECT contests.contest_id, label, campaign_id, contests.may
            FROM contests JOIN tests ON test_id=first_test_id
            WHERE contests.channel=? AND (starter<>? OR subject LIKE ?) AND state='open' AND until>=?
              AND (? OR campaign_id IS NULL OR contests.may='others')
            ORDER BY contests.contest_id DESC
        """, (str(it.channel_id), str(it.user.id), own_prefix, now, named))
        choices = []
        for number, label, campaign, may in rows:
            if current.casefold() not in f"{number} {label}".casefold():
                continue
            if results.invitation_refusal(tx, it.channel_id, campaign):
                continue
            if named and may != audience.OTHERS:
                match = results.contest(tx, number, now)
                if str(it.user.id) not in results.answerer(tx, match)[1]:
                    continue
            choices.append(discord.app_commands.Choice(name=f"#{number} · {label}"[:100], value=number))
            if len(choices) == 25:
                break
        return choices
