"""Progress on posted party prompts, for the private Console and overlapping presses."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from functools import partial
import time
from types import SimpleNamespace

import discord
from weakref import WeakValueDictionary

from cocbot.campaigns import questions
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.party import Readout, Row
from engine.discord import delivery, roll_address, sheet_receipts, tasks
from engine.discord.controls import bare
from engine.text.preferences import get_language
from engine.storage.channel_links import linked_channel, thread_parent
from engine.storage.connection import get_conn
from engine.table import audience, shown_ids
from engine.table.console_text import Waiting, mention
from engine.text.i18n import render, stored_time


# Ordinary prompts have the lifetime of the live button. Only register a confirmed public post.
_posts = WeakValueDictionary()


def posted(view):
    view.asked_at = stored_time(int(time.time()))
    view.parent_channel = thread_parent(view._channel)
    _posts[str(view.db_path), str(view._channel), view.message.id] = view


def completed(view):
    """Retain the receipt briefly for presses in transit when Discord drops the button."""
    view.stop()
    if view.message is not None:
        key = str(view.db_path), str(view._channel), view.message.id
        if _posts.get(key) is view:
            view.receipt_until = time.monotonic() + 30
            asyncio.get_running_loop().call_later(30, _forget, key, view)


def _forget(key, view):
    if _posts.get(key) is view:
        del _posts[key]


def receipt(view, uid, lang):
    if view.rolled[uid] is None:
        return render("b15r_rolling", lang)
    with get_conn(view.db_path) as tx:
        shown = shown_ids.shown(tx, view.rolled[uid])
    return render("party_already_rolled", lang, name=view.prompted[uid].name,
                  actor=mention(view.rolled_by[uid]), roll=shown)


def saved_receipt(tx, group, user, channel, lang):
    """Only after recovery found no outstanding choice for this presser."""
    link = linked_channel(tx, channel, thread_parent(channel))
    if not link or link[0] != group[0]["campaign_id"]:
        return None
    lines = []
    for q in group:
        data = q["snapshot"]["data"]
        if (q["status"] != "answered" or data.get("award") or not data.get("result")
                or not questions.allowed(tx, q, user, channel)):
            continue
        for row in data["readout"]["rows"]:
            if row["user_id"] == q["user_id"] and row["investigator_id"] == q["investigator_id"]:
                lines.append(render("party_already_rolled", lang, name=row["name"],
                                    actor=mention(q["answered_by"]), roll=shown_ids.shown(tx, data["result"])))
                break
    return "\n".join(lines)


def finished_receipt(path, interaction, custom, lang):
    key = str(path), str(getattr(interaction, "channel_id", None)), getattr(interaction.message, "id", None)
    view = _posts.get(key)
    if not view or time.monotonic() >= getattr(view, "receipt_until", 0) or bare(view.roll_button.custom_id) != custom:
        return None
    uid = str(interaction.user.id)
    with get_conn(path) as tx:
        link = linked_channel(tx, view._channel, view.parent_channel)
        if not link or link[0] != view.ro.campaign_id:
            return None
        if uid not in view.prompted and not audience.is_gm(tx, link[0], uid):
            return None
    return "\n".join(receipt(view, user, lang) for user in view.rolled
                     if user in view.rolled_by and (user == uid or uid not in view.prompted))


def feed(path, saved):
    return partial(_waiting, str(path), saved)


def _progress(item, done):
    if not done:
        return item
    return replace(item, label="party_progress", params={"rolled": ", ".join(done)})


def _waiting(path, saved, tx, campaign, character, viewer, lang):
    # Saved prompts already have one row per outstanding player. Add the completed
    # names from the same group, including after a restart.
    groups = {}
    for item in saved(tx, campaign, character, viewer, lang):
        if item.kind == "party":
            q = questions.get(tx, item.decision)
            data = q["snapshot"]["data"]
            group = data["group"] or item.decision
            if group not in groups:
                done = {r["user_id"] for r in questions.party_group(tx, q) if r["status"] == "answered"}
                groups[group] = [r["name"] for r in data["readout"]["rows"] if r["user_id"] in done]
            item = _progress(item, groups[group])
        yield item

    if not _posts or not audience.is_gm(tx, campaign, viewer):
        return
    svc = CampaignService(tx)
    for (db, channel, post), view in list(_posts.items()):
        if (db != path or view.ro.campaign_id != campaign or view.questions or view.is_finished()
                or getattr(view, "_superseded", False)):
            continue
        link = linked_channel(tx, channel, view.parent_channel)
        if not link or link[0] != campaign:
            continue
        view._sync_slots()
        done = [row.name for uid, row in view.prompted.items() if view.rolled.get(uid)]
        for uid, row in view.prompted.items():
            if uid in view.departed or view.rolled.get(uid) or character and row.investigator_id != character:
                continue
            seat = svc.seat(campaign, uid)
            if seat and seat.character_id == row.investigator_id:
                yield _progress(Waiting("party", "wl_party", asked_at=view.asked_at, name=row.name,
                                        subject=row.label or view.ro.label, player_roll=True, guild=link[2],
                                        channel=channel, public_post=str(post), key=f"party:{post}:{uid}"), done)


def answered(view, message, reader):
    """A private copy is finished for its reader even while the group still has rolls to make."""
    view._sync_answers()
    view._sync_slots()
    if all(view.rolled.get(u) is not None for u in seated(view)):
        completed(view)
        return True
    return (getattr(getattr(message, "flags", None), "ephemeral", False) is True
            and view.rolled.get(reader) is not None)


def seated(view):
    with get_conn(view.db_path) as tx:
        svc = CampaignService(tx)
        return [uid for uid, row in view.prompted.items()
                if uid not in view.departed and (seat := svc.seat(view.ro.campaign_id, uid))
                and seat.character_id == row.investigator_id]


def progress(view, lines, done, complete):
    active = seated(view)
    left = [f"**{r.name}**" for uid, r in (view.departed | view.prompted).items() if uid not in active]
    waiting = [f"**{view.prompted[u].name}**" for u in active if view.rolled.get(u) is None]
    if left:
        lines.append(render("party_left", view.lang, list=", ".join(left)))
    if waiting and (done or left):
        lines.append(render("b15r_waiting", view.lang, list=", ".join(waiting)))
    if not waiting:
        lines.append(render(complete, view.lang))


def unanswered(ctx, post):
    """Only warn about answering both while the earlier invitation is still live."""
    view = _posts.get((str(ctx.db_path), str(ctx.channel_id), int(post)))
    if not view or view.is_finished():
        return set()
    return view.prompted.keys() - view.rolled.keys() - view.departed.keys()


def restore(conn, path, q, lang):
    from apps.discord_bot.keeper.party_prompts import PromptView, AwardPromptView
    data = q["snapshot"]["data"]
    ro = Readout(**dict(data["readout"], rows=tuple(Row(**r) for r in data["readout"]["rows"])))
    saved = {r["user_id"]: r for r in questions.party_group(conn, q)}
    rows = [r for r in ro.rows if r.user_id in saved and r.investigator_id == saved[r.user_id]["investigator_id"]]
    if len(rows) != len(saved):
        return None
    if data["award"]:
        view = AwardPromptView(None, path, ro, data["keeper"], rows, data["award"], [], [], lang, saved=saved)
    else:
        view = PromptView(None, path, ro, data["keeper"], rows, data["difficulty"], data["bp"], data["loss"],
                          False, [], [], lang, data["creature"], saved=saved)
    view.original_post = (q["channel_id"], q["message_id"], q["question_id"])
    return view


def leave_cleanup(call, character):
    from engine.storage.questions import finish

    tx, campaign, actor, path = call.tx, call.ask.campaign, call.presser, call.path
    posts = {}
    for key, in tx.execute("SELECT question_id FROM questions WHERE campaign_id=? AND investigator_id=? "
                           "AND kind='party' AND status IN ('open','answered')", (campaign, character)).fetchall():
        group = questions.party_group(tx, questions.get(tx, key))
        for row in group:
            if row["status"] == "open" and row["channel_id"] and row["message_id"]:
                posts[row["channel_id"], row["message_id"]] = row["question_id"]
                break
        # Keep the address (including the first member's ID) for the rest of the group.
        finish(tx, key, "stale", str(actor), "party.left")

    if not posts and not _posts:
        return None

    def redraw(it):
        for (db, channel, post), view in list(_posts.items()):
            if db != str(path) or view.ro.campaign_id != campaign or view.is_finished():
                continue
            for uid, row in view.prompted.items():
                if row.investigator_id == character:
                    view.departed[uid] = row
                    posts.setdefault((channel, str(post)), None)
        for (channel, message), key in posts.items():
            tasks.schedule(_refresh(it, path, channel, message, key))

    return redraw


async def _refresh(it, path, channel, message, key):
    async with delivery.edit_lock(path, channel, message):
        with get_conn(path) as tx:
            view = _posts.get((str(path), str(channel), int(message)))
            q = questions.get(tx, key) if key else None
            if q:
                if q["message_id"] != message or (q["status"] not in ("open", "answered")
                                                  and q["answer"] != "party.left"):
                    return
                parent = q["snapshot"].get("thread", {}).get(channel)
                campaign = q["campaign_id"]
            elif view:
                campaign, parent = view.ro.campaign_id, view.parent_channel
            else:
                return
            link = linked_channel(tx, channel, parent)
            if not link or link[0] != campaign:
                return
            if not view:
                lang = get_language(tx, q["snapshot"]["data"]["keeper"])
                view = restore(tx, path, q, lang)
                if not view:
                    return
                view._channel = channel
        if view.group:
            view._regroup(it, view.lang)
        try:
            target = view.message
            if target is None:
                if str(it.channel_id) == channel:
                    target = roll_address.public_message(it, channel, message)
                else:
                    target = it.client.get_partial_messageable(int(channel)).get_partial_message(int(message))
            async def overflow(text, *, allowed_mentions, wait):
                destination = it.channel if str(it.channel_id) == channel else it.client.get_partial_messageable(int(channel))
                return await destination.send(text, allowed_mentions=allowed_mentions)

            await view._parts(SimpleNamespace(message=target), overflow)
        except (discord.HTTPException, LookupError, OSError, sheet_receipts.DestinationChanged):
            return  # The post was removed or its channel reassigned.
