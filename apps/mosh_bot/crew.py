"""A required owner decision and optional controls on a public roll."""
from functools import partial
import json
import logging
import sqlite3
import re
from weakref import WeakValueDictionary

import discord

from engine.discord import (
    announcer, campaign_requests, decisions, decision_types, recovery, replies, roll_posts, roll_address, rolls, tasks,
    sheets,
)
from engine.errors import InvalidState
from engine.storage import campaigns as records, questions
from engine.storage.one_tx import one_tx
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.storage.connection import get_conn
from engine.table import audience, lifecycle, results
from engine.table.contracts import Change
from engine.text.i18n import Msg, render, stored_time
from engine.text.post_text import escape_typed
from apps.mosh_bot import care, contractors, death, downtime
from moshbot import care as procedures, campaigns, crew, gear, sheet, warden
from moshbot.content import content
from moshbot.rolls import unfinished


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
                           check_archive=True,
                           ended=lambda ask, lang: render("camp_closed") if ask.answer == "campaign.end" else None,
                           about=lambda ask: audience.About(ask.channel, ask.campaign, ask.user, in_play=True,
                                                            name=escape_typed(ask.name) if ask.name else None)),)


def question_view(path, tx, ask):
    view = decisions.View(path, [ask], "en")
    if ask.snapshot.get("class_use") and not crew.can_spend(tx, ask.campaign, ask.channel, ask.character, ask.user):
        for button in view.children:
            if button.custom_id.endswith((":class", ":class_minus")):
                button.disabled = True
    return view


# Shared prompts have one button for several questions, not a separate post per row.
# Remember their live hosts without changing the stored addresses of individual checks.
_shared = WeakValueDictionary()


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


async def refresh_post(it, channel, message, *, roll=None, closed=False, event=None):
    """Best-effort cleanup after the receipt. A missing old post is not a delivery failure."""
    try:
        if str(it.channel_id) == channel:
            target = roll_address.public_message(it, channel, message)
        else:
            target = it.client.get_partial_messageable(int(channel)).get_partial_message(int(message))
        if roll is None:
            fields = {}
            if event:
                with get_conn(it.client.db_path) as tx:
                    row = tx.execute(warden.EVENTS + "AND e.event_id=?", (event,)).fetchone()
                    if row and row[5] in ("crew", "call"):
                        text = warden.notice(tx, row, revealed={}, settled=True) + "\n" + render("camp_closed")
                        fields.update(content=text, allowed_mentions=discord.AllowedMentions.none())
            await target.edit(view=None, **fields)
        else:
            # Keep the current page and other live actions. redraw() also sends a private delivery alert.
            posts = roll_posts.Posts(it, rolls.press)
            posts.channel = channel
            async with posts.lock(message):
                page = posts.pages().get((channel, int(message)), 0)
                if not (data := posts.draw(roll, public=True, page=page)):
                    raise LookupError("Roll no longer visible")
                if closed:
                    data.update(view=None, content=render("camp_closed"))
                await target.edit(**data)
    except (discord.HTTPException, OSError, LookupError):
        logging.getLogger(__name__).warning("Could not refresh completed controls on %s in %s", message, channel)


def end_cleanup(tx, campaign):
    # Leaving closes the rows and unlinks the rooms. Read the addresses before either happens.
    calls = tx.execute(
        "SELECT channel_id,message_id,question_id,CASE WHEN json_extract(snapshot,'$.note') IS NULL "
        "THEN event_id END FROM question_records WHERE campaign_id=? AND kind='crew_check' "
        "AND status='open' ORDER BY question_id", (campaign,)).fetchall()
    posts = {}
    for number, channel in tx.execute(
            "SELECT DISTINCT t.test_id,t.channel FROM mosh_offers o JOIN tests t USING(test_id) "
            "WHERE t.campaign_id=? AND t.subject='ship' AND o.status='open' ORDER BY t.test_id", (campaign,)):
        if message := results.post_id(tx, number, channel):
            posts[channel, message] = number

    def retire_posts(it):
        addresses = {}
        for channel, message, key, event in calls:
            if message:
                addresses[channel, message] = event
            elif view := _shared.get((it.client.db_path, key)):
                addresses[channel, str(view.message.id)] = None
        for (channel, message), event in addresses.items():
            # A shared post or a hazard receipt carries other information. Remove only its controls.
            tasks.schedule(refresh_post(it, channel, message, event=event))
        for (channel, message), number in posts.items():
            tasks.schedule(refresh_post(it, channel, message, roll=number, closed=True))

    return retire_posts


def retire(tx, it, event):
    # The receipt hook is synchronous. Queue edits only once the change has committed.
    withdrawn = tx.execute("SELECT q.channel_id,q.message_id FROM question_records q JOIN events e "
                           "ON q.event_id=e.follows WHERE e.event_id=? AND e.kind='withdraw' "
                           "AND q.kind='crew_check' AND q.status='withdrawn'", (event,)).fetchone()
    if withdrawn and withdrawn[1]:
        tasks.schedule(refresh_post(it, *withdrawn))
    offer = tx.execute("SELECT * FROM mosh_care WHERE last_event=? AND event_id!=?", (event, event)).fetchone()
    if offer:
        if message := json.loads(offer["snapshot"]).get("care_post"):
            tasks.schedule(refresh_post(it, offer["channel"], message))
        if number := offer["test_id"]:
            if post := results.post_id(tx, number, offer["channel"]):
                tasks.schedule(refresh_post(it, offer["channel"], post, roll=number))


def called(it, outcome):
    path = it.client.db_path
    with get_conn(path) as tx:
        for event in outcome.events:
            source = tx.execute("SELECT json_extract(lines,'$[0].asked') FROM events "
                                "WHERE event_id=? AND kind='crew'", (event,)).fetchone()
            if source and source[0]:
                channel = str(it.channel_id)
                if message := results.post_id(tx, source[0], channel):
                    tasks.schedule(refresh_post(it, channel, message, roll=source[0]))
                break
        # With several owners, a single named set of dice buttons would
        # answer only the first call. Open the presser's own required check.
        calls = {}
        for event in outcome.events:
            row = tx.execute("SELECT question_id,campaign_id FROM question_records "
                             "WHERE event_id=? AND kind='crew_check'", (event,)).fetchone()
            if row:
                calls[event] = row
        if len(calls) > 1:
            view = announcer.View(timeout=900)
            campaign = next(iter(calls.values()))[1]
            view.add_item(button(render("ship_required"), f"crew:required:{campaign}"))

            def posted():
                for key, _ in calls.values():
                    _shared[path, key] = view

            view.on_held = posted
            return view
        for event in outcome.events:
            retire(tx, it, event)
            if view := contractors.on_event(tx, event, it):
                return view
            if view := downtime.on_event(tx, event):
                return view
            if view := care.on_event(tx, event):
                return remember(view, path, event)
            if event in calls:
                key, _ = calls[event]
                return remember(question_view(path, tx, decision_types.read_in(tx, key)), path, event, key)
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


async def reopen_call(it, *, campaign=None, legacy=False):
    path = it.client.db_path
    with get_conn(path) as tx:
        link = linked_channel(tx, it.channel_id)
        seat = link and campaigns.Roster(tx).seat(link[0], it.user.id)
        if (campaign and not results.active(tx, campaign)
                or legacy and not link and lifecycle.ended_here(tx, it.channel_id)):
            return await replies.private(it, render("camp_closed"))
        if legacy:
            # An unnumbered button predating this link cannot identify the current table.
            posted = stored_time(getattr(it.message, "created_at", None))
            linked = link and stored_time(records.linked_since(tx, link[0], link[1]))
            if not posted or not linked or posted < linked:
                return await replies.private(it, render("crew_wait"))
        if campaign and (not link or link[0] != campaign):
            return await replies.private(it, render("crew_closed"))
        if seat and (number := unfinished(tx, seat.character_id, it.channel_id)):
            return await roll_posts.Posts(it, rolls.press).private(number)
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
        if effect["scope"] == "aboard" and (not viewer or audience.is_gm(tx, test.campaign, viewer.user)):
            yield button(render("ship_everyone"), f"crew:{test.id}:{slot}:all", disabled=not active)
        yield button(crew.take_label(effect, i), f"crew:{test.id}:{slot}", disabled=not active)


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
        return await reopen_call(it, legacy=True)
    if match := re.fullmatch(r"crew:required:([1-9]\d{0,18})", custom):
        if int(match[1]) < 2**63:
            return await reopen_call(it, campaign=int(match[1]))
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
            ship = tx.execute("SELECT campaign_id FROM tests WHERE test_id=? AND subject='ship' AND channel=?",
                              (test, str(it.channel_id))).fetchone()
            if ship and not results.active(tx, ship[0]):
                return await replies.private(it, render("camp_closed"))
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
            member = svc.seat(cid, it.user.id)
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
