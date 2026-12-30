"""Progress on posted party prompts, for the private Console and overlapping presses."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from functools import partial
import time
from weakref import WeakValueDictionary

from cocbot.campaigns import questions
from cocbot.campaigns.service import CampaignService
from engine.discord.controls import bare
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
            if view.rolled.get(uid) or character and row.investigator_id != character:
                continue
            seat = svc.seat(campaign, uid)
            if seat and seat.character_id == row.investigator_id:
                yield _progress(Waiting("party", "wl_party", asked_at=view.asked_at, name=row.name,
                                        subject=row.label or view.ro.label, player_roll=True, guild=link[2],
                                        channel=channel, public_post=str(post)), done)
