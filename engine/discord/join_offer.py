"""An owner can join from a private Finish receipt, even after a restart."""
from functools import partial
import time

import discord

from engine.discord import confirm, controls, delivery, replies
from engine.discord.campaign_screen import screen
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import actions, prompts
from engine.table.confirmation import Button
from engine.table.records import Action, Need, Outcome, Request, in_time
from engine.table.roster import eligible_joins
from engine.text import limits
from engine.text.i18n import render


def request(it, character, campaign, *, opening=False):
    data = {screen().action_character: character, "target": None, "question": None}
    key = f"join-{it.id}-{campaign}" if opening else str(it.id)
    return Request(key, str(it.user.id), str(it.channel_id), Action("campaign.join", data=data), campaign=campaign)


def terms(character, campaign):
    return Need(("join",), "", dict(character=character, campaign=campaign))


async def unavailable(it, lang, reason):
    lead = render("recovered_screen" if delivery.acted() else "old_screen", lang)
    return await replies.private(it, "\n".join((lead, reason, render("steps_open", lang))))


async def join(it, button, asked, *, recovered=False):
    from engine.discord.campaign_commands import join_action
    if not await confirm.prompt_answers(it, button):
        return
    ctx = screen().context(it.client.db_path, it)
    character, campaign = asked.terms["character"], asked.terms["campaign"]
    req = request(it, character, campaign)
    response = None

    def accept(call):
        nonlocal response
        response = join_action(call.tx, it.user.id, campaign, character, ctx.lang)
        return Outcome("done")

    try:
        result = actions.run(ctx.db_path, req, accept, confirm=button,
                             preview=lambda context: (req.expect, terms(character, campaign)))
    except CharacterError as exc:
        if recovered:
            return await unavailable(it, ctx.lang, replies.error_text(exc, ctx.lang, ctx.db_path))
        return await replies.reply_error(it, exc, ctx.db_path)
    if result.status != "done" or not response:
        if recovered:
            return await unavailable(it, ctx.lang, confirm.settled(result.status, result.why, ctx.lang))
        return await replies.private(it, render("action_gone", ctx.lang))
    reply, post, offers, notify = response
    if recovered or delivery.record(it).continuation:
        # Finish offered the pre-join sheet. Recheck access and draw its current page
        # without running Finish again or issuing another set of join decisions.
        from engine.discord import sheets
        text, view = sheets.draw(it, character)
        if view:
            _remaining(it, view, character, campaign, ctx.lang)
        await replies.in_place(it, "\n".join(filter(None, (reply, text))), view)
    else:
        await replies.private(it, reply)
    await screen().announce_join(it, ctx, campaign, post, offers, notify=notify)


def _remaining(it, view, character, chosen, lang):
    """Restore only unspent offers on this receipt, using their original confirmations."""
    path = it.client.db_path
    with get_conn(path) as tx:
        eligible = {c.id: c for c in eligible_joins(tx, it.user.id, it.channel_id, character) or ()
                    if c.id != chosen}
    if not eligible:
        return
    for row in getattr(it.message, "components", ()):
        for item in row.children:
            if getattr(item, "disabled", False):
                continue
            try:
                other = Button.decode(controls.bare(getattr(item, "custom_id", None) or ""))
                if (other.kind != "join" or other.actor != str(it.user.id) or other.channel != str(it.channel_id)
                        or not in_time(int(time.time()), other.until)):
                    continue
                saved = prompts.recall(path, other)
            except (ValueError, prompts.Unreadable):
                continue
            if not saved or saved.status != "open" or saved.asker != "join_offer":
                continue
            if saved.terms.get("character") != character:
                continue
            if camp := eligible.pop(saved.terms.get("campaign"), None):
                label = render("join_offer", lang, campaign=camp.name)
                button = prompts.for_screen(other, saved)
                control = view.add(label, partial(join, button=button, asked=saved, recovered=True),
                                   style=discord.ButtonStyle.success)
                control.custom_id = button.encode()


def attach(it, character, text, view):
    """Keep the sheet controls. Store the same campaign action the command will check under lock."""
    if not view:
        return text, view
    path = it.client.db_path
    lang = replies.language(path, it)
    with get_conn(path) as tx:
        offers = eligible_joins(tx, it.user.id, it.channel_id, character)
    if offers is None:
        return text, view
    labels = [render("join_offer", lang, campaign=camp.name) for camp in offers]
    added = False
    for camp, label in zip(offers, labels, strict=True):
        req = request(it, character, camp.id, opening=True)
        need = terms(character, camp.id)
        try:
            result = actions.run(path, req, lambda call: Outcome("needs", need=need), ask_only=True)
        except CharacterError:
            continue
        if result.status != "needs":
            continue
        asked = confirm.Ask("join_offer", need.shown).stored()
        button = prompts.for_screen(Button.shown(result.confirmation), asked)
        if labels.count(label) > 1:
            suffix = f" #{camp.id}"
            label = limits.fit(label, limits.BUTTON_LABEL - len(suffix), separators=()) + suffix
        item = view.add(label, partial(join, button=button, asked=asked), style=discord.ButtonStyle.success)
        item.custom_id = button.encode()
        prompts.remember(path, button, asked)
        added = True
    if not added:
        text += "\n" + render("join_hint", lang, id=character)
    return text, view


confirm.asks("join_offer", "sheet_view", partial(join, recovered=True), shared=True)
