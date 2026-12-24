"""Confirm leaving a campaign, removing a player or ending the campaign.

Each is a decision on the shared decision post (engine/discord/decisions.py) and a confirmation (Confirm, Cancel):
this module supplies what is the game's own, the prompt, who may answer (the stored audiences `opener` and
`opener_keeper`), whether the confirmation still stands (the campaign and its participants, `questions.campaign_terms`),
and the action with its public line. Live and after a restart it acts when the terms stand, asks again when the
participants changed, says why when it can no longer be done, and says it was cancelled after a Cancel.

The old-id adapter for the three kinds is `_old_choice`: a post made before they moved carries
`question:<row>:<random suffix>` ids (`apps/discord_bot/posts/panels.py::ConfirmView`), and the red button of its
pair was Confirm.
"""
from __future__ import annotations

import re
from uuid import uuid4

import discord

from cocbot.campaigns.journal import perform

from engine.discord import controls, decisions, replies
from apps.discord_bot.posts.panels import Ctx
from engine.discord.channels import gm_mention, post_channels
from engine.storage import campaigns
from cocbot.campaigns import questions as store
from cocbot.campaigns.carried import end_lines, leave_line
from cocbot.campaigns.lifecycle import check_end, end as end_campaign, closing
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.storage.requests import current
from engine.storage.channel_links import thread_parent
from engine.text import limits
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, label, render
from cocbot.rolls.improvement import ticks as held_ticks
from engine.table.console_text import mention

AUDIENCE = {"leave": "opener", "remove": "opener_keeper", "end": "opener_keeper"}   # stored names, frozen


def press(ctx, interaction, cid, kind, writer, *, question=None, **kwargs):
    return perform(ctx.db_path, getattr(interaction, "id", None) or uuid4(), interaction.user.id,
                   getattr(interaction, "channel_id", ctx.channel_id), cid, kind, writer,
                   question=question.question_id if question else None, **kwargs)


# --- asking -------------------------------------------------------------------------------------------------------

def _read(tx, cid, kind, actor, target):
    svc = CampaignService(tx)
    if kind == "end":
        camp, _ = check_end(tx, actor, cid)
    else:
        if kind == "leave":
            svc.check_leave(actor, cid)
            target = actor
        else:
            if not str(target).isdecimal():
                raise InvalidState(Msg("camp_missing_target"))
            svc.check_remove(actor, cid, target)
        camp = svc._campaign(cid)
    return store.campaign_terms(tx, camp, target, held_ticks)


def _names(names):
    return ", ".join(f"**{n}**" for n in names) or "—"


def _prompt(kind, terms, lang):
    camp = terms["name"]
    if kind == "leave":
        return render("camp_leave_confirm", lang, campaign=camp)
    if kind == "remove":
        member, = terms["members"]
        user = mention(member["user"])
        if member["state"] == "invited":
            return render("camp_revoke_invite", lang, user=user, campaign=camp)
        if member["state"] == "requested":
            pending = member["pending"] or {}
            if not pending.get("name"):
                return render("camp_close_request_plain", lang, user=user, campaign=camp)
            return render("camp_close_request", lang, user=user, campaign=camp, who=_names([pending["name"]]))
        return render("kp_confirm_remove_player", lang, user=user, campaign=camp)
    names = [m["name"] for m in terms["members"]]
    prompt = render("sw_k_end_confirm", lang, campaign=camp, n=len(names), who=_names(names), id=terms["cid"])
    for state, code in (("requested", "camp_end_requests"), ("invited", "camp_end_invites")):
        users = [mention(m["user"]) for m in terms["pending"] if m["state"] == state]
        if users:
            prompt += "\n" + render(code, lang, n=len(users), who=", ".join(users))
    if terms["ticks"]:
        prompt += "\n" + render("cs_k_end_ticks", lang, who=_names(terms["ticks"]))
    return prompt


def _rename(before, after):
    """Only the name changed, on the same participant or pending request."""
    if not before or not after:
        return None
    was, now = before.get("pending") or before, after.get("pending") or after
    if not was.get("investigator") or not was.get("name") or not now.get("name"):
        return None
    renamed = dict(was, name=now["name"])
    if (dict(before, pending=renamed) if before.get("pending") else renamed) == after:
        return was["name"], now["name"]


def _changes(old, now, lang):
    review = render("camp_review_terms", lang)
    if not isinstance(old, dict) or old.keys() != now.keys() or old["cid"] != now["cid"]:
        return review
    lines = []
    if old["name"] != now["name"]:
        lines.append(render("camp_name_changed", lang, campaign=now["name"]))
    try:
        before = {m["user"]: m for m in old["members"]}
        after = {m["user"]: m for m in now["members"]}
        names, renamed = [], {}
        for user in sorted(before.keys() | after.keys()):
            if before.get(user) == after.get(user):
                continue
            member = after.get(user)
            if rename := _rename(before.get(user), member):
                former, current_name = rename
                renamed[former] = current_name
                lines.append(render("camp_investigator_renamed", lang, old=former, new=current_name))
            elif member and member["state"] in ("invited", "requested"):
                code = "camp_invite_changed" if member["state"] == "invited" else "camp_request_changed"
                lines.append(render(code, lang, user=mention(user)))
            else:
                affected = [m["name"] for m in (before.get(user), member) if m and m.get("name")]
                names.extend(dict.fromkeys(affected or [mention(user)]))
        if names:
            lines.append(render("camp_members_changed", lang, who=_names(names)))
        for state, added, gone in (("requested", "camp_request_changed", "camp_request_gone"),
                                   ("invited", "camp_invite_changed", "camp_invite_gone")):
            prior = {m["user"]: m for m in old.get("pending", ()) if m["state"] == state}
            latest = {m["user"]: m for m in now.get("pending", ()) if m["state"] == state}
            for user in sorted(prior.keys() | latest.keys()):
                if prior.get(user) != latest.get(user):
                    lines.append(render(added if user in latest else gone, lang, user=mention(user)))
        prior_ticks = {renamed.get(name, name) for name in old["ticks"]}
        if changed := sorted(prior_ticks ^ set(now["ticks"])):
            lines.append(render("camp_ticks_changed", lang, who=_names(changed)))
    except (KeyError, TypeError, AttributeError):
        return review
    return "\n".join(lines) or review


def _snapshot(kind, data, reading, lang, channel, *, previous=None):
    prompt = _prompt(kind, reading["terms"], lang)
    if previous:
        old = (previous.snapshot or {}).get("terms")
        prompt = _changes(old, reading["terms"], lang) + "\n" + prompt
    snapshot = dict(data=data, prompt=prompt, premises=None, sets=None, amounts=None, **reading)
    if parent := thread_parent(channel):
        snapshot["thread"] = {str(channel): parent}
    return snapshot


async def _confirm_command(interaction, ctx: Ctx, camp, data, kind) -> None:
    channel = ctx.channel_id
    if channel is None and (request := current.get()) is not None:
        channel = request.channel
    try:
        with get_conn(ctx.db_path) as conn, one_tx(conn) as tx:
            reading = _read(tx, camp.id, kind, ctx.owner_id, data.get("target"))
            snapshot = _snapshot(kind, data, reading, ctx.lang, channel)
            key = store.ask(tx, "campaign." + kind, snapshot, AUDIENCE[kind], campaign=camp.id,
                            user=ctx.owner_id, channel=channel)
    except CharacterError as exc:
        return await replies.reply_error(interaction, exc, ctx.db_path)
    await decisions.send(interaction, ctx.db_path, [key], ctx.lang)


async def confirm_leave(interaction, ctx, camp):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id, target=interaction.user.id, reason=None),
                           "leave")


async def confirm_remove(interaction, ctx, camp, user, reason):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id, target=user.id, reason=reason), "remove")


async def confirm_end(interaction, ctx, camp, names=None):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id), "end")


def _q(ask):
    """The stored question as the game's own checks read it."""
    return dict(question_id=ask.key, kind=ask.kind, snapshot=ask.snapshot, campaign_id=ask.campaign,
                investigator_id=None, roll_id=None, damage_id=None, event_id=None, condition_id=None, bout_id=None,
                status=ask.status, answer=ask.answer, user_id=ask.user, channel_id=ask.channel, audience=None)


def _data(ask):
    data = (ask.snapshot or {}).get("data")
    return data if isinstance(data, dict) else {}


def _target(ask):
    if ask.kind == "campaign.leave":
        return ask.user
    if ask.kind == "campaign.remove":
        target = _data(ask).get("target")
        if str(target).isdecimal():
            return target
        terms = (ask.snapshot or {}).get("terms")
        members = terms.get("members") if isinstance(terms, dict) else None
        if isinstance(members, list) and len(members) == 1 and isinstance(members[0], dict):
            return members[0].get("user")
    return None


def _draw(ask, viewer, lang):
    return decisions.Drawn((ask.snapshot or {}).get("prompt") or "", decisions.confirmation(
        label("kp_btn_confirm", lang, 80), label("kp_btn_cancel", lang, 80), danger=True, emoji="✔️"))


def _still(tx, ask, presser):
    store.check_subject(tx, _q(ask))
    kind = ask.kind.split(".", 1)[1]
    reading = _read(tx, ask.campaign, kind, presser, _target(ask))
    if (not ask.snapshot or not ask.snapshot.get("prompt")
            or kind == "remove" and _data(ask).get("target") != _target(ask)
            or any(ask.snapshot.get(key) != value for key, value in reading.items())):
        return decisions.Changed(reading)
    return None


def _again(ask, reading, lang):
    data = _data(ask)
    if ask.kind == "campaign.remove":
        data = dict(data, target=_target(ask))
    return _snapshot(ask.kind.split(".", 1)[1], data, reading, lang, ask.channel, previous=ask)


def _leave(call):
    tx, cid, presser, lang = call.tx, call.ask.campaign, call.presser, call.lang
    svc = CampaignService(tx)
    camp = svc._campaign(cid)
    p = svc._active_participant_of_user(cid, presser)
    name = InvestigatorService(tx).get(presser, p.investigator_id).name if p else None
    svc.leave(presser, cid)
    keeper = gm_mention(tx, cid)
    carries = leave_line(tx, p.investigator_id, cid, lang) if p else None   # the marks it carries away
    user = mention(presser)
    post = (render("un_post_left", lang, name=name, user=user, campaign=camp.name, keeper=keeper) if name
            else render("un_post_left_none", lang, user=user, campaign=camp.name, keeper=keeper))
    reply = render("camp_left", lang, campaign=camp.name)
    if carries:
        post, reply = f"{post}\n{carries}", f"{reply}\n{carries}"
    return decisions.Outcome(limits.fit(reply, limits.MESSAGE), (decisions.Post(limits.fit(post, limits.MESSAGE),
                                                                                campaign=cid),), stored="leave")


def _remove(call):
    tx, cid, lang = call.tx, call.ask.campaign, call.lang
    data = call.ask.snapshot.get("data") or {}
    target = data["target"]
    svc = CampaignService(tx)
    camp = svc._campaign(cid)
    p = svc._active_participant_of_user(cid, target)
    inv = repo.get(tx, p.investigator_id) if p else None
    svc.remove_player(call.presser, cid, target, reason=data.get("reason"))
    state = call.ask.snapshot["terms"]["members"][0]["state"]
    if state in ("invited", "requested"):
        code = "camp_invite_revoked" if state == "invited" else "camp_request_closed"
        reply = render(code, lang, user=mention(target), campaign=camp.name)
        return decisions.Outcome(reply, (decisions.Post(reply, cid),), stored="remove")
    carries = leave_line(tx, inv.id, cid, lang) if inv else None             # the marks it carries away
    named = {c: render("un_post_removed_name", c, name=inv.name) if inv else "" for c in ("en", "zh")}
    post = render("un_post_removed", lang, user=mention(target), campaign=camp.name, name=named)
    if carries:
        post = limits.fit(f"{post}\n{carries}", limits.MESSAGE)
    reply = render("kp_removed", lang, user=mention(target), campaign=camp.name)
    return decisions.Outcome(reply, (decisions.Post(post, campaign=cid),), stored="remove")


def _end(call):
    tx, cid, presser, lang = call.tx, call.ask.campaign, call.presser, call.lang
    targets = post_channels(call.path, cid, call.channel)     # before it is unlinked
    targets.extend(ch for ch in campaigns.channels(tx, cid) if ch not in targets)
    prior_links = campaigns.other_links(tx, cid)
    closed = closing(tx, cid)                                 # said in the end post
    done, freed, _ = end_campaign(tx, presser, cid)
    carries = end_lines(tx, cid, lang)                        # what each investigator carries away
    post = render("sw_k_ended_post", lang, keeper=mention(presser), campaign=done.name, n=len(freed))
    post += "\n" + render("fx13k_ended_post_more", lang, closed=closed)
    if carries:                                               # sent in parts (post_views.publish), nothing cut
        post = "\n".join([post, *carries])
    reply = render("sw_k_ended", lang, campaign=done.name, n=len(freed), id=done.id)
    return decisions.Outcome(reply, (decisions.Post(post, cid, tuple(targets), prior_links),), stored="end")


def _ended(ask, lang):
    """Why a closed one can no longer be answered, when the game knows better than "no longer available"."""
    return render("fxcc_ended", lang) if ask.status == "stale" and ask.answer == "campaign.end" else None


_OLD = re.compile(r"question:([1-9]\d{0,18}):([^:]{1,80})")


def _old_key(custom):
    match = _OLD.fullmatch(custom)
    return int(match[1]) if match and int(match[1]) < 2**63 else None


def _owns(bot, custom):
    key = _old_key(custom)
    if not key:
        return False
    with get_conn(bot.db_path) as tx:
        row = tx.execute("SELECT kind FROM question_records WHERE question_id=?", (key,)).fetchone()
    kind = decisions.kinds().get(row[0]) if row else None
    return kind is not None and kind.old is _LEGACY


def _old_choice(custom, message):
    key = _old_key(custom)
    items, ids = [], []
    for row in getattr(message, "components", None) or ():
        previous_row = bool(items)
        for button in getattr(row, "children", ()):
            code = controls.bare(getattr(button, "custom_id", "") or "")
            if _old_key(code) == key:
                if previous_row:   # a pair split across rows is ambiguous
                    return None
                items.append(button)
                ids.append(code)
    if (custom not in ids or len(set(ids)) != len(items)
            or any(not isinstance(b, discord.Button) or b.disabled for b in items)
            or any(not re.fullmatch("[0-9a-f]{32}", code.split(":")[-1]) for code in ids)):
        return None
    styles = [b.style for b in items]
    if styles == [discord.ButtonStyle.secondary]:
        if items[0].label in {label("con1c_resume", lang, 80) for lang in ("en", "zh", "both")}:
            return decisions.SHOW
    elif styles == [discord.ButtonStyle.danger, discord.ButtonStyle.secondary]:
        return "confirm" if custom == ids[0] else "cancel"
    return None


_LEGACY = decisions.Legacy("question:", _owns, _old_key, _old_choice)


def _action(ask):
    """What the runner's action carries (cocbot/campaigns/journal.py::event_scope reads it)."""
    target = _target(ask)
    return dict(target=None if target is None else str(target), hero=None)


def decision_kinds():
    """The three kinds of stored question this module answers on the shared decision post."""
    answers = {"leave": _leave, "remove": _remove, "end": _end}
    return tuple(decisions.Kind(
        name="campaign." + kind, audience=store.AUDIENCES[AUDIENCE[kind]], draw=_draw, still=_still,
        answer=answers[kind], waiting_label=lambda ask, lang: (ask.snapshot or {}).get("prompt") or "", again=_again,
        old=_LEGACY, action=_action, ended=_ended) for kind in ("leave", "remove", "end"))
