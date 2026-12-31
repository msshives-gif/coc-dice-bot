"""Offers on a roll. A host supplies the surrounding card and its post-commit messages."""
from __future__ import annotations

import logging
import secrets
import time
from datetime import timedelta
from functools import partial

import discord

from engine.config import GAME
from engine.discord import announcer, controls, decisions, delivery, replies
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, receipts, results
from engine.table.confirmation import OfferButton
from engine.table.records import About, Action, LineForm, Menu, Offer, Request, Viewer
from engine.text import limits
from engine.text.i18n import Msg, label, localize, render

PREFIX = "jg:"


def caption(text, lang, limit):
    if isinstance(text, Msg):
        return label(text.code, lang, limit, **text.params)
    return limits.fit(localize(text, lang), limit)


def control(offer, about, lang, address, press):
    """One renderer for hosted actions, ordinary offers, invitations and named follow-ups."""
    shown = OfferButton.shown(about, offer)
    return offered(offer, lang, address(shown), press)


def offered(offer, lang, custom, press):
    """Draw an offer at a journal address or a stored decision's own address."""
    item = discord.ui.Button(label=localize(offer.label, lang), emoji=offer.emoji, row=offer.row,
                             style=discord.ButtonStyle[offer.style], custom_id=custom)
    item.callback = partial(press, custom=item.custom_id)
    return item


def answer_control(offer, lang, press, *, about=None, address=None):
    """One kind of attack answer. A journal invitation carries a test version.
    A ruling after both rolls binds the same kind to the stored decision instead.
    """
    kind = offer.key.removeprefix(results.KIND)
    if kind == offer.key or not kind:
        raise ValueError("Expected an answer kind")
    if about is not None:
        return control(offer, about, lang, address, press)
    item = offered(offer, lang, kind, partial(press, key=kind))
    item.disabled = bool(offer.unavailable)
    return item


def primary(offers):
    """The sub-menu's priced choices appear only after its opener is pressed."""
    nested = {key for item in offers if isinstance(item.opens, Menu) for key in item.opens.keys}
    return tuple(item for item in offers if item.key not in nested)


def choices(tx, number, viewer, place, channel):
    return {item.key: item for item in results.offers_for(
        tx, About("test", number), viewer, place, int(time.time()), str(channel or ""))}


def button(parent, offer, *, private=False, group=None):
    prefix = PREFIX + ("p:" if private else "c:")
    item = control(offer, About("test", parent.roll_id), parent.lang,
                   lambda shown: prefix + shown.encode(), partial(press, parent=parent))
    item.label = limits.fit(item.label, limits.BUTTON_LABEL)
    if group is None:
        parent.add_item(item)
    else:
        parent.add_to(group, item)
    return item


async def deliver(it, result, path, about, followups, *, stage="send"):
    """Deliver after commit. Build posts lazily so edits can reread inside their own lock."""
    number = result.tests[0] if result.tests else about.id if about and about.kind == "test" else None
    return await deliver_followups(it, path, result, followups, number=number, stage=stage)


async def deliver_followups(it, path, result, followups, *, number=None, stage="send"):
    """An ordered sequence of posts after a roll or a screen decision commits."""
    async def show():
        status = None
        for post in followups(result):
            status = await post()
        return status

    return await replies.committed(it, show(), number=number, path=path, stage=stage)


class ReopenForm(announcer.View):
    """Discord requires another interaction to show a form from a follow-up."""

    def __init__(self, form, caption, opener):
        super().__init__(timeout=900)
        button = discord.ui.Button(label=caption, custom_id=form.custom_id)

        async def reopen(it):
            if not await replies.admit(it, *audience.private_copy(opener)):
                return
            await it.response.send_modal(form)

        button.callback = reopen
        self.add_item(button)


class Line(announcer.Modal):
    def __init__(self, parent, opener, custom, form, lang, source, nonce):
        super().__init__(title=caption(form.title, lang, limits.FORM_TITLE), custom_id=f"{custom}~{nonce:x}")
        self.parent, self.opener, self.source = parent, str(opener), source
        self.line = self.add_text(caption(form.field, lang, limits.FORM_LABEL), required=True,
                                  style=discord.TextStyle.paragraph, max_length=min(form.maximum, limits.TEXT_INPUT),
                                  placeholder=caption(form.placeholder, lang, limits.FORM_HINT))
        self.line.custom_id = "line"

    async def interaction_check(self, interaction):
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.opener, private=True),
                                   self.parent.db_path)

    async def on_submit(self, interaction):
        await press(interaction, controls.bare(self.custom_id).partition("~")[0], parent=self.parent,
                    line=self.line.value, source=getattr(interaction, "message", None) or self.source)


async def restore(it, custom):
    custom = custom.partition("~")[0]
    if it.type is discord.InteractionType.modal_submit:
        fields = decisions.form_values(it.data)
        if not fields:
            return await press(it, custom, reopen=True)
        if len(fields) == 1:
            field, value = next(iter(fields.items()))
            if controls.bare(field) == "line" and isinstance(value, str):
                return await press(it, custom, line=value)
    elif it.data.get("component_type") == 2:
        return await press(it, custom)
    return await replies.private(it, render("action_gone", replies.language(it.client.db_path, it)))


async def press(it, custom, *, parent=None, line=None, source=None, reopen=False, request_id=None):
    path = parent.db_path if parent else it.client.db_path
    lang = replies.language(path, it)
    try:
        prefix, mode, encoded = custom.split(":", 2)
        shown = OfferButton.decode(encoded)
        if prefix + ":" != PREFIX or shown.about.kind != "test" or mode not in ("p", "c"):
            raise ValueError
        with get_conn(path) as tx:
            subject, sheet = results.test_subject(tx, shown.about.id)
            host = GAME.resolve_target("action_host", GAME.action_host)(tx, path, it, shown, parent, lang)
    except (ValueError, results.Unreadable):
        return await replies.private(it, render("action_gone", lang))
    if not await host.admit(it, subject, line is not None):
        return
    place = "private" if mode == "p" else "channel"
    request = Request(str(request_id or it.id), str(it.user.id), str(it.channel_id or ""), Action("inspect", sheet),
                      campaign=subject.campaign)
    offer = actions.inspect_button(path, request, shown, place, clock=time.time)
    if not isinstance(offer, Offer):
        return await host.refused(it, offer)
    if reopen:
        if not isinstance(offer.opens, LineForm):
            return await replies.private(it, render("action_gone", lang))
        return await host.reopen(it, Line(host.parent, it.user.id, custom, offer.opens, lang, None, it.id))
    if isinstance(offer.opens, LineForm):
        if line is None:
            return await it.response.send_modal(Line(host.parent, it.user.id, custom, offer.opens, lang,
                                                     getattr(it, "message", None), it.id))
        if len(line) > offer.opens.maximum:
            return await replies.private(it, render("action_gone", lang))
    elif line is not None:
        return await replies.private(it, render("action_gone", lang))
    elif isinstance(offer.opens, Menu):
        return await submenu(it, path, shown, offer, Viewer(request.actor, sheet), lang,
                             lambda b: PREFIX + "p:" + b.encode(), press, host=host)
    submit = partial(actions.answer, path, request, shown.about, shown, place=place, clock=time.time)
    return await host.answer(it, submit, line, source)


async def submenu(it, path, shown, opener, viewer, lang, address, callback, *, host=None):
    """Quote each choice again for the private message. A press uses the ordinary answer path."""
    with get_conn(path) as tx:
        quoted = choices(tx, shown.about.id, viewer, "private", it.channel_id)
    children = [quoted[k] for k in opener.opens.keys if k in quoted and k != opener.key]
    if (not children or len(children) > limits.ROWS * limits.ROW_WIDTH
            or any(sum(child.row == row for child in children) > limits.ROW_WIDTH for row in range(limits.ROWS))):
        return await replies.private(it, render("action_gone", lang))
    if host and hasattr(host, "open_menu"):
        return await host.open_menu(it, children)
    menu = announcer.View(timeout=None)
    menu_items(menu, children, shown.about, lang, address, callback)
    return await replies.private(it, localize(opener.label, lang), view=menu)


def menu_items(menu, children, about, lang, address, callback):
    """A host can supply a rich prompt and a cancellation control around the same choices."""
    labels = limits.distinct([localize(child.label, lang) for child in children], limits.BUTTON_LABEL, separators=())
    for child, text in zip(children, labels):
        item = control(child, about, lang, address, callback)
        if any(choice.row is None for choice in children):
            item.row = None
        item.label = text
        menu.add_item(item)
    return list(menu.children)


class Withheld(Exception):
    """This receipt can no longer be delivered publicly."""


async def _search(target, bot, after, text, attempt):
    """An empty iterator is not evidence of an empty channel without history permission."""
    try:
        member = getattr(getattr(target, "guild", None), "me", None) or bot.user
        def require_history():
            permissions = target.permissions_for(member)
            if not permissions.read_message_history or not getattr(permissions, "view_channel", True):
                raise Withheld

        require_history()
        async for msg in target.history(after=discord.Object(id=after), limit=None):
            if msg.author.id != member.id or msg.content != text:
                continue
            if attempt:
                source = getattr(msg, "interaction_metadata", None) or getattr(msg, "interaction", None)
                if attempt["interaction"]:
                    if getattr(source, "id", None) == attempt["interaction"]:
                        return msg
                elif str(getattr(msg, "nonce", None)) == attempt["nonce"]:
                    return msg
            # An identical post without proof of identity cannot acknowledge this receipt.
            raise Withheld
        require_history()
    except Withheld:
        raise
    except Exception as exc:
        raise Withheld from exc
    if attempt:
        # Discord may still be processing a request when we inspect the channel.
        raise Withheld


async def publish(path, request, key, index, text, send, *, guard, delayed, it=None, channel=None, bot=None):
    """Only a known unsent part may be published. Match ambiguous sends by interaction or nonce."""
    target = channel or getattr(it, "channel", None)
    with get_conn(path) as tx:
        state = receipts.delivery(tx, request).get("progress", {}).get(key, {})
    if index + 1 < state.get("done", 0):
        return True  # a previous part, without controls

    def remember(value):
        with get_conn(path) as conn, one_tx(conn) as tx:
            receipts.progress(tx, request, key, value)

    if "message" in state and index == state["done"] - 1:
        return target.get_partial_message(state["message"]) if target else True
    attempt = state.get("attempt")
    sent = None
    if delayed or attempt:
        if it and not it.response.is_done():
            await it.response.defer()
        sent = await _search(target, bot or getattr(it, "client", None),
                             attempt["after"] if attempt else int(request),
                             attempt["text"] if attempt else text, attempt)
    guard()  # After history I/O, still under the receipt lock.
    if sent is None:
        nonce = str(secrets.randbits(64))
        after = discord.utils.time_snowflake(discord.utils.utcnow() - timedelta(seconds=5))
        remember(dict(done=index, attempt=dict(interaction=it.id if it else None, text=text,
                                              nonce=nonce, after=after)))
        try:
            sent = await send(**({} if it else {"nonce": nonce}))
        except discord.HTTPException as error:
            if 400 <= error.status < 500 and error.status != 408:
                remember(dict(done=index))
            raise
    msg = getattr(sent, "resource", sent)
    if msg is not None and getattr(msg, "id", None):
        remember(dict(done=index + 1, message=msg.id))
    return sent


async def finish(path, request, number, post, *, it=None):
    """Drain one receipt under the bot's per-destination lock, never a database lock.
    An inaccessible edit must not prevent the remaining notices from being sent.
    """
    lock = delivery.edit_lock(path, None, (str(path), request))
    if lock.locked() and it and not it.response.is_done():
        await it.response.defer()
    async with lock:
        with get_conn(path) as tx:
            saved = receipts.delivery(tx, request)
        if not saved:
            return
        for key, data in saved["steps"].items():
            try:
                if await post(key, data, saved) is False:
                    continue  # this destination is not available on the current interaction
                with get_conn(path) as conn, one_tx(conn) as tx:
                    receipts.acknowledge(tx, request, key)
            except Withheld:
                with get_conn(path) as conn, one_tx(conn) as tx:
                    receipts.withhold(tx, request)
                if it and await post("saved", True, saved) is not False:
                    with get_conn(path) as conn, one_tx(conn) as tx:
                        receipts.acknowledge(tx, request, "saved")
                return
            except Exception:
                logging.getLogger(__name__).exception("Could not deliver %s for %s", key, request)
                if it:
                    await replies.delivery_problem(it, number, partial=delivery.seen(it), path=path,
                                                   stage="update" if key in ("original", "copy") else "send")
