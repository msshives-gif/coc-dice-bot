"""A required owner decision and optional controls on a public roll."""
from functools import partial
import json
import logging
import sqlite3
import re

import discord

from engine.discord import (
    announcer, campaign_requests, decisions, decision_types, recovery, replies, roll_posts, roll_address, rolls,
    sheets,
)
from engine.errors import InvalidState
from engine.storage import questions
from engine.storage.one_tx import one_tx
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.table.contracts import Change
from engine.text.i18n import Msg, render
from apps.mosh_bot import care, contractors, death, downtime
from moshbot import care as procedures, campaigns, crew, gear, sheet
from moshbot.content import content


def draw(ask, viewer, lang):
    label = ask.snapshot["label"]
    form = None
    if ask.snapshot["subject"] != "panic":
        form = decision_types.Form(render("crew_form", label=label), (
            decision_types.Field("skill", render("crew_skill"), required=False, max_length=40,
                            placeholder=render("crew_skill_hint")),
            decision_types.Field("bonus", render("crew_bonus"), required=False, max_length=3),
            decision_types.Field("reason", render("crew_reason"), required=False, max_length=60),
        ))
    choices = [decision_types.Choice("check", render("crew_required", label=label), "danger", form=form),
               decision_types.Choice("plus", label + " [+]", form=form),
               decision_types.Choice("minus", label + " [−]", form=form)]
    if ask.snapshot["subject"] == "panic" and ask.snapshot.get("class_use"):
        choices.extend(decision_types.Choice(key, render("crew_" + key)) for key in ("class", "class_minus"))
    text = render("crew_prompt", label=label, sheet=ask.character)
    if ask.snapshot.get("note"):
        text += "\n" + ask.snapshot["note"]
    return decision_types.Drawn(text, tuple(choices))


def validate(tx, ask, channel):
    if (not linked_to_campaign(tx, channel, ask.campaign)
            or campaigns.player(tx, ask.campaign, ask.character) != ask.user):
        raise InvalidState(Msg("crew_closed"))


def answer(call):
    # The roll consumes the question under its own journal lock, only on success.
    fields = {k: v.strip() for k, v in call.typed.items() if v.strip()}
    if bonus := fields.get("bonus"):
        if not bonus.isascii() or not bonus.isdecimal() or not int(bonus):
            raise InvalidState(Msg("roll_need_reason"))
        fields["bonus"] = int(bonus)
    return decision_types.Outcome("", pending=True, result=(call.choice, fields))


async def complete(it, path, ask, lang, outcome, host):
    choice, fields = outcome.result
    options = dict(question=ask.key, advantage=choice == "plus", disadvantage=choice in ("minus", "class_minus"),
                   session_edge=choice in ("class", "class_minus"), **fields)
    return await rolls.start(it, ask.snapshot["subject"], options, character=ask.character)


def kinds():
    return (decision_types.Kind("crew_check", audience.ACTOR, draw, lambda *_: None, answer,
                           lambda ask, viewer, lang: ask.snapshot["label"], complete=complete, validate=validate,
                           about=lambda ask: audience.About(ask.channel, ask.campaign, ask.user, in_play=True,
                                                            name=ask.name)),)


def question_view(path, tx, ask):
    view = decisions.View(path, [ask], "en")
    if ask.snapshot.get("class_use") and not crew.can_spend(tx, ask.campaign, ask.channel, ask.character, ask.user):
        for button in view.children:
            if button.custom_id.endswith((":class", ":class_minus")):
                button.disabled = True
    return view


def remember(view, path, event, question=None):
    """The shared sender calls on_held only for the public message with the controls."""
    def posted():
        try:
            with get_conn(path) as conn, one_tx(conn) as tx:
                if question is not None:
                    questions.posted(tx, question, str(view.message.id), None)
                else:
                    procedures.remember_post(tx, event, view.message.id)
        except sqlite3.Error:
            logging.getLogger(__name__).warning("Could not save control address for event %s", event)
    view.on_held = posted
    return view


async def refresh_post(it, channel, message, *, roll=None):
    """Best-effort cleanup after the receipt. A missing old post is not a delivery failure."""
    try:
        if str(it.channel_id) == channel:
            target = roll_address.public_message(it, channel, message)
        else:
            target = it.client.get_partial_messageable(int(channel)).get_partial_message(int(message))
        if roll is None:
            await target.edit(view=None)
        else:
            # Keep the current page and other live actions. redraw() also sends a private delivery alert.
            posts = roll_posts.Posts(it, rolls.press)
            async with posts._lock(message):
                page = posts._pages().get((channel, int(message)), 0)
                if not (data := posts.draw(roll, public=True, page=page)):
                    raise LookupError("Roll no longer visible")
                await target.edit(**data)
    except (discord.HTTPException, OSError, LookupError):
        logging.getLogger(__name__).warning("Could not refresh completed controls on %s in %s", message, channel)


def retire(tx, it, event):
    # The receipt hook is synchronous. Queue edits only once the change has committed.
    withdrawn = tx.execute("SELECT q.channel_id,q.message_id FROM question_records q JOIN events e "
                           "ON q.event_id=e.follows WHERE e.event_id=? AND e.kind='withdraw' "
                           "AND q.kind='crew_check' AND q.status='withdrawn'", (event,)).fetchone()
    if withdrawn and withdrawn[1]:
        recovery._schedule(refresh_post(it, *withdrawn))
    offer = tx.execute("SELECT * FROM mosh_care WHERE last_event=? AND event_id!=?", (event, event)).fetchone()
    if offer:
        if message := json.loads(offer["snapshot"]).get("care_post"):
            recovery._schedule(refresh_post(it, offer["channel"], message))
        if number := offer["test_id"]:
            if post := results.post_id(tx, number, offer["channel"]):
                recovery._schedule(refresh_post(it, offer["channel"], post, roll=number))


def called(it, outcome):
    path = it.client.db_path
    with get_conn(path) as tx:
        for event in outcome.events:
            source = tx.execute("SELECT json_extract(lines,'$[0].asked') FROM events "
                                "WHERE event_id=? AND kind='crew'", (event,)).fetchone()
            if source and source[0]:
                channel = str(it.channel_id)
                if message := results.post_id(tx, source[0], channel):
                    recovery._schedule(refresh_post(it, channel, message, roll=source[0]))
                break
        # With several owners, a single named set of dice buttons would
        # answer only the first call. Open the presser's own required check.
        if len(outcome.events) > 1 and sum(bool(tx.execute(
                "SELECT 1 FROM question_records WHERE event_id=? AND kind='crew_check'", (event,)).fetchone())
                for event in outcome.events) > 1:
            view = announcer.View(timeout=900)
            view.add_item(button(render("ship_required"), "crew:required"))
            return view
        for event in outcome.events:
            retire(tx, it, event)
            if view := contractors.on_event(tx, event, it):
                return view
            if view := downtime.on_event(tx, event):
                return view
            if view := care.on_event(tx, event):
                return remember(view, path, event)
            row = tx.execute("SELECT question_id FROM question_records WHERE kind='crew_check' AND event_id=?",
                             (event,)).fetchone()
            if row:
                return remember(question_view(path, tx, decision_types.read_in(tx, row[0])), path, event, row[0])
            hit = tx.execute("SELECT character_id FROM events WHERE event_id=? AND kind IN ('damage','fight')",
                             (event,)).fetchone()
            if hit:
                n = hit[0]
                pending = json.loads(gear.defence(tx, n)["pending"] or "{}")
                if not pending.get("items") and (pending.get("effects") or pending.get("excess")):
                    revision = sheet.sheet(tx, n)["revision"]
                    view = announcer.View(timeout=900)
                    for move, label in gear.payments(pending):
                        code = f"cost:{n}:{revision}:{move}"
                        item = discord.ui.Button(label=label, custom_id=code)
                        item.callback = partial(pay, custom=code)
                        view.add_item(item)
                    return death.on_event(tx, event, view)
            if view := death.on_event(tx, event):
                return view


async def pay(it, custom):
    match = re.fullmatch(r"cost:(\d{1,19}):(\d{1,19}):(effect(?:_plus|_minus)?|reduce_[a-f0-9]{16})", custom)
    if not match or int(match[1]) >= 2**63 or it.type != discord.InteractionType.component:
        return await replies.private(it, render("hit_gone"))
    n, revision, move = int(match[1]), int(match[2]), match[3]
    data = dict(move=move, cost_revision=revision, quick=True)
    with get_conn(it.client.db_path) as tx:
        owner = tx.execute("SELECT owner FROM characters WHERE character_id=?", (n,)).fetchone()
        if owner and owner[0] == str(it.user.id):
            kind, cid = "damage", None
        else:
            link = linked_channel(tx, it.channel_id)
            if not link or not audience.is_gm(tx, link[0], it.user.id) or not campaigns.player(tx, link[0], n):
                return await replies.private(it, render("hit_only"))
            kind, cid = "gm", link[0]
            data.update(operation="fight", linked=True)
    return await sheets.change(it, Change(kind, n, (), "", data), campaign=cid, command=True)


async def reopen_call(it):
    path = it.client.db_path
    with get_conn(path) as tx:
        link = linked_channel(tx, it.channel_id)
        seat = link and campaigns.Roster(tx)._active_participant_of_user(link[0], it.user.id)
        if seat:
            for key, in campaigns.pending(tx, link[0], seat.character_id):
                ask = decision_types.read_in(tx, key)
                if ask.channel == str(it.channel_id):
                    view = question_view(path, tx, ask)
                    text = draw(ask, it.user.id, "en").text
                    if ask.snapshot["subject"] != "panic":
                        learned = [sheet.skill_line(content().skills[k]) for k in sheet.learned(tx, ask.character).values()]
                        text += "\n" + render("crew_learned", skills=", ".join(learned) or "—")
                    break
            else:
                seat = None
    if seat:
        return await replies.private(it, text, view)
    await replies.private(it, render("crew_none"))


def button(label, code, *, disabled=False):
    item = discord.ui.Button(label=label[:80], custom_id=code, disabled=disabled)
    item.callback = partial(take, custom=code)
    return item


def controls(tx, test, viewer=None):
    if button_override := contractors.override(tx, test, "history" if viewer else "override"):
        yield button_override
    yield from downtime.on_roll(tx, test)
    if offer := tx.execute("SELECT * FROM mosh_care WHERE test_id=?", (test.id,)).fetchone():
        yield from care.controls(tx, offer, viewer)
    for i, effect in enumerate(crew.effects(test), 1):
        slot = effect["slot"]
        active = crew.offer_available(tx, test, effect, viewer)
        if effect["scope"] == "aboard":
            label = render("ship_accept" if effect["amount"] else "ship_call")
            if not viewer or audience.is_gm(tx, test.campaign, viewer.user):
                yield button(render("ship_everyone"), f"crew:{test.id}:{slot}:all", disabled=not active)
        else:
            label = render("crew_take_all" if effect["scope"] == "all" else "crew_take", i=i)
        yield button(label, f"crew:{test.id}:{slot}", disabled=not active)


def private_controls(tx, state, viewer, place, buttons):
    if place == "private" and state.test and state.test.visibility == "concealed":
        return contractors.secret_controls(tx, state.test, viewer, buttons)
    if place == "private" and state.test and state.test.visibility == "public":
        buttons.extend(controls(tx, state.test, viewer))


def dead_press(bot, it):
    custom = it.data.get("custom_id", "")
    if custom.startswith("ship:"):
        from apps.mosh_bot import ships
        return recovery.recover(it, ships.press, custom)
    if custom.startswith("hire:"):
        return recovery.recover(it, contractors.press, custom)
    if custom.startswith("dock:"):
        return recovery.recover(it, downtime.press, custom)
    if custom.startswith(("care:", "air:")):
        return recovery.recover(it, care.take, custom)
    if custom.startswith("vitals:"):
        return recovery.recover(it, death.press, custom)
    if custom.startswith("cost:"):
        return recovery.recover(it, pay, custom)
    recovery.recover(it, take if custom.startswith("crew:") else campaign_requests.reopen, custom)


async def take(it, custom):
    if custom == "crew:required":
        return await reopen_call(it)
    everyone = custom.endswith(":all")
    custom = custom.removesuffix(":all")
    match = re.fullmatch(r"crew:(\d{1,19}):(\d{1,9})(?::(\d{1,19})(?::([0-9]{1,9})(?::([a-z0-9_]{1,30}))?)?)?", custom)
    if (not match or it.type != discord.InteractionType.component
            or int(match[1]) >= 2**63 or int(match[3] or 0) >= 2**63):
        return await replies.private(it, render("crew_closed"))
    test, slot, target = int(match[1]), int(match[2]), int(match[3] or 0)
    expected, loss = int(match[4] or 0), match[5]
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
        cid = link and link[0]
        effect = cid and crew.lookup(tx, cid, it.channel_id, test, slot)
        if not effect:
            from moshbot import ships
            ship = tx.execute("SELECT character_id FROM tests WHERE test_id=? AND subject='ship'", (test,)).fetchone()
            if ship and (row := ships.card(tx, ship[0])) and not results.active(tx, row["campaign_id"]):
                return await replies.private(it, ships.unavailable(tx, it.channel_id, it.user.id, row))
            return await replies.private(it, render("crew_closed"))
        svc = campaigns.Roster(tx)
        choices = crew.open_for(tx, test, effect)
        gm = audience.is_gm(tx, cid, it.user.id)
        if everyone:
            if not gm or target:
                return await replies.private(it, render("refuse_gm"))
            action = Change("crew", None, (), "", dict(operation="crew", test=test, slot=slot, linked=True,
                                                       excess=0, everyone=True))
            return await sheets.change(it, action, command=True, campaign=cid)
        if gm and not target:
            view = announcer.View(timeout=900)
            offset = expected
            limit = 24
            if choices and crew.collective(effect):
                view.add_item(button(render("ship_everyone"), f"crew:{test}:{slot}:all"))
                limit -= 1
            for n in choices[offset:offset+limit]:
                view.add_item(button(f"#{n} {svc.sheet_name(n)}", f"crew:{test}:{slot}:{n}"))
            if offset + limit < len(choices):
                view.add_item(button(render("crew_next"), f"crew:{test}:{slot}:0:{offset+limit}"))
            if not view.children:
                return await replies.private(it, render("crew_closed"))
            return await replies.private(it, crew.description(effect), view)
        if not gm:
            member = svc._active_participant_of_user(cid, it.user.id)
            if not member or target and target != member.character_id:
                return await replies.private(it, render("crew_only"))
            target = member.character_id
        if target not in choices:
            return await replies.private(it, render("crew_closed"))
        excess = sheet.sheet(tx, target)["stress"] + effect["amount"] - content().rules["cap"]
        if loss and expected != excess:
            return await replies.private(it, render("crew_recheck"))
        if excess > 0 and not loss:
            view = announcer.View(timeout=900)
            for code, name in content().scores.items():
                view.add_item(button(f"{name} −{excess}", f"crew:{test}:{slot}:{target}:{excess}:{code}"))
            return await replies.private(it, render("roll_due", n=excess), view)
    change = Change("crew", target, (), "", dict(operation="crew", test=test, slot=slot, loss=loss,
                                               excess=expected, linked=True))
    return await sheets.change(it, change, command=True, campaign=cid)
